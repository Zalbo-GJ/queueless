import uuid
from collections import Counter as Counter_
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import app.demo.sandbox as sb
from app.clock import FixedClock
from app.demo.sandbox import (
    CUSTOMERS,
    JOIN_SPAN,
    JOINS,
    SANDBOX_TTL,
    create_sandbox,
    delete_expired_sandboxes,
    sandbox_expires_at,
    sim_anchor_for,
)
from app.models import (
    Business,
    Counter,
    CounterService,
    Membership,
    Notification,
    NotificationChannel,
    NotificationKind,
    PushSubscription,
    Queue,
    QueueEvent,
    Role,
    Service,
    Ticket,
    TicketStatus,
    User,
)
from app.queueing import operations as ops
from tests.test_demo import demo_on  # noqa: F401


def test_sim_anchor_weekday() -> None:
    sat = datetime(2026, 11, 21, 15, 30, tzinfo=UTC)
    assert sim_anchor_for(sat) == datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    sun = datetime(2026, 11, 22, 1, 0, tzinfo=UTC)
    assert sim_anchor_for(sun) == datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    mon = datetime(2026, 11, 23, 23, 59, tzinfo=UTC)
    assert sim_anchor_for(mon) == datetime(2026, 11, 23, 10, 0, tzinfo=UTC)


async def test_sandbox_shape(session: AsyncSession) -> None:
    real = FixedClock(datetime(2026, 11, 21, 12, 0, tzinfo=UTC))  # a Saturday
    user, biz = await create_sandbox(session, real)
    await session.commit()

    assert biz.name == "Demo City Service Center"
    assert biz.timezone == "UTC"
    assert biz.is_demo is True
    assert user.email.endswith("@demo.queueless.invalid")
    sim = biz.settings["sim"]
    assert sim["running"] is False and sim["scale"] == 10 and sim["generation"] == 0
    assert sim["taken_over"] == []
    assert sim["sim_anchor"] == datetime(2026, 11, 20, 10, 0, tzinfo=UTC).isoformat()
    assert (
        sandbox_expires_at(biz)
        == biz.created_at + SANDBOX_TTL
        == biz.created_at + timedelta(minutes=60)
    )
    assert all(biz.opening_hours[d] == [["08:00", "22:00"]] for d in biz.opening_hours)
    assert len(biz.opening_hours) == 7

    svcs = (await session.scalars(select(Service).where(Service.business_id == biz.id))).all()
    assert {(s.name, s.prefix, s.default_duration_s) for s in svcs} == {
        ("Driving licence", "D", 720),
        ("Passports", "P", 1080),
        ("General enquiries", "G", 360),
    }
    by_id = {s.id: s.prefix for s in svcs}
    counters = (
        await session.scalars(
            select(Counter).where(Counter.business_id == biz.id).order_by(Counter.name)
        )
    ).all()
    assert [c.name for c in counters] == ["Counter 1", "Counter 2", "Counter 3"]
    served = {}
    for c in counters:
        ids = await session.scalars(
            select(CounterService.service_id).where(CounterService.counter_id == c.id)
        )
        served[c.name] = {by_id[i] for i in ids}
    assert served == {
        "Counter 1": {"D", "P", "G"},
        "Counter 2": {"D", "G"},
        "Counter 3": {"P", "G"},
    }

    sim_now = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    sim_date = sim_now.date()
    queue = await session.scalar(
        select(Queue).where(Queue.business_id == biz.id, Queue.date == sim_date)
    )
    assert queue is not None
    tickets = (await session.scalars(select(Ticket).where(Ticket.queue_id == queue.id))).all()
    waiting = [t for t in tickets if t.status == TicketStatus.WAITING]
    assert len(waiting) == 12
    for c in counters:
        assert c.current_ticket_id is not None
        cur = next(t for t in tickets if t.id == c.current_ticket_id)
        assert cur.status == TicketStatus.SERVING
        assert cur.started_at is not None and cur.started_at.date() == sim_date
    joined = sorted(t.joined_at for t in tickets)
    assert joined[0] == sim_now - timedelta(minutes=30)
    assert joined[-1] == sim_now - timedelta(minutes=2)
    assert len(set(joined)) == 15
    mix = Counter_([by_id[t.service_id] for t in tickets])
    assert mix == {"D": 4, "P": 4, "G": 7}
    events = (
        await session.scalars(select(QueueEvent).where(QueueEvent.queue_id == queue.id))
    ).all()
    assert {e.actor for e in events if e.type in ("called", "started")} == {"sim"}
    assert sum(e.type == "joined" for e in events) == 15
    # history: 14 closed queues on the 14 sim days before the sim date, none on the real date
    past = (
        await session.scalars(
            select(Queue.date).where(Queue.business_id == biz.id, Queue.is_open.is_(False))
        )
    ).all()
    assert set(past) == {date(2026, 11, 20) - timedelta(days=k) for k in range(1, 15)}
    assert date(2026, 11, 21) not in set(past)
    assert min(past) == date(2026, 11, 6) and max(past) == date(2026, 11, 19)
    assert all(t.phone is None for t in tickets)


async def test_sandbox_history_present(
    client: httpx.AsyncClient,
    demo_on: None,  # noqa: F811
    clock: FixedClock,
) -> None:
    assert (await client.post("/api/auth/demo")).status_code == 201
    sim_date = datetime(2026, 11, 23, tzinfo=UTC).date()  # clock fixture: Monday 10:00
    r = await client.get(
        "/api/dashboard",
        params={"from": str(sim_date - timedelta(days=6)), "to": str(sim_date)},
    )
    assert r.status_code == 200
    assert r.json()["kpis"]["served"] > 0


async def test_sandbox_real_anchor(session: AsyncSession) -> None:
    real = FixedClock(datetime(2026, 11, 23, 10, 0, tzinfo=UTC))
    _, biz = await create_sandbox(session, real)
    assert biz.settings["sim"]["real_anchor"] == real.now().isoformat()


async def test_batched_joins_match_join_queue(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bulk join stores what ops.join_queue would: numbers, codes, keys, notifications."""
    real = FixedClock(datetime(2026, 11, 23, 10, 0, tzinfo=UTC))

    async def stored(biz: Business) -> list[tuple[object, ...]]:
        q = await session.scalar(select(Queue).where(Queue.business_id == biz.id, Queue.is_open))
        assert q is not None
        rows = (
            await session.scalars(
                select(Ticket).where(Ticket.queue_id == q.id).order_by(Ticket.joined_at)
            )
        ).all()
        notes = (
            await session.scalars(
                select(Notification.text).where(Notification.ticket_id.in_([t.id for t in rows]))
            )
        ).all()
        return [
            (
                t.customer_name,
                t.display_code,
                t.number,
                t.position_key,
                t.joined_at,
                t.skip_count,
                # predictions differ on purpose: the bulk path predicts with counters busy
                # until 10:00 (see test_seeded_predictions_match_seeded_waits)
                t.predicted_wait_s is not None,
            )
            for t in rows
        ] + [sorted(notes)]

    _, bulk = await create_sandbox(session, real)
    got = await stored(bulk)

    async def via_join_queue(
        session: AsyncSession, biz: Business, services: list[Service], start: datetime
    ) -> list[Ticket]:
        clock = FixedClock(start)
        out = []
        for idx, name in zip(JOINS, CUSTOMERS, strict=True):
            out.append(await ops.join_queue(session, biz, services[idx].id, name, None, clock))
            clock.advance(JOIN_SPAN.total_seconds() / len(JOINS))
        return out

    monkeypatch.setattr(sb, "_join_all", via_join_queue)
    _, ref = await create_sandbox(session, real)
    want = await stored(ref)
    assert got == want


async def test_hash_task_cancelled_when_setup_fails(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    async def boom(*a: object, **k: object) -> str:
        raise RuntimeError("slug failed")

    monkeypatch.setattr(sb, "_unique_slug", boom)
    before = asyncio.all_tasks()
    with pytest.raises(RuntimeError):
        await sb.create_sandbox(session, FixedClock(datetime(2026, 11, 23, 10, 0, tzinfo=UTC)))
    await asyncio.sleep(0)
    leftover = [t for t in asyncio.all_tasks() - before if not t.done()]
    assert leftover == []


async def _aged_sandbox(session: AsyncSession, real_now: datetime, age: timedelta) -> Business:
    _, biz = await create_sandbox(session, FixedClock(real_now - age))
    biz.created_at = real_now - age
    await session.commit()
    return biz


async def _live_rows(session: AsyncSession, biz: Business) -> None:
    """Push subscription + push notification on a serving ticket (on top of the seeded rows)."""
    serving = (
        await session.scalars(
            select(Ticket)
            .join(Queue, Queue.id == Ticket.queue_id)
            .where(Queue.business_id == biz.id, Ticket.status == TicketStatus.SERVING)
        )
    ).first()
    assert serving is not None
    sub = PushSubscription(
        ticket_id=serving.id, endpoint="https://push.test/x", p256dh="k", auth="a"
    )
    session.add(sub)
    await session.flush()
    session.add(
        Notification(
            ticket_id=serving.id,
            kind=NotificationKind.YOUR_TURN,
            dedupe_key="your_turn",
            text="x",
            channel=NotificationChannel.PUSH,
            push_subscription_id=sub.id,
        )
    )
    await session.commit()


async def _membership_users(session: AsyncSession, biz_id: uuid.UUID) -> list[uuid.UUID]:
    return list(
        await session.scalars(select(Membership.user_id).where(Membership.business_id == biz_id))
    )


async def _count(session: AsyncSession, model: Any, *where: Any) -> int:
    n = await session.scalar(select(func.count()).select_from(model).where(*where))
    return int(n or 0)


async def test_delete_expired_sandbox_with_live_rows(session: AsyncSession, biz: Business) -> None:
    real_now = datetime.now(UTC)
    old = await _aged_sandbox(session, real_now, timedelta(minutes=61))
    young = await _aged_sandbox(session, real_now, timedelta(minutes=59))
    await _live_rows(session, old)
    old_id, young_id, normal_id = old.id, young.id, biz.id
    (old_user,) = await _membership_users(session, old_id)
    (young_user,) = await _membership_users(session, young_id)
    old_queues = list(await session.scalars(select(Queue.id).where(Queue.business_id == old_id)))
    assert await _count(session, Ticket, Ticket.queue_id.in_(old_queues)) > 0
    assert await _count(session, QueueEvent, QueueEvent.queue_id.in_(old_queues)) > 0

    assert await delete_expired_sandboxes(session, real_now) == 1
    session.expunge_all()

    assert await session.get(Business, old_id) is None
    assert await session.get(User, old_user) is None
    assert await _count(session, Ticket, Ticket.queue_id.in_(old_queues)) == 0
    assert await _count(session, QueueEvent, QueueEvent.queue_id.in_(old_queues)) == 0
    assert await _count(session, Queue, Queue.business_id == old_id) == 0
    assert await _count(session, Counter, Counter.business_id == old_id) == 0
    assert await _count(session, Service, Service.business_id == old_id) == 0
    assert await _count(session, PushSubscription) == 0
    assert (
        await _count(session, Notification, Notification.channel == NotificationChannel.PUSH) == 0
    )

    assert await session.get(Business, young_id) is not None
    assert await session.get(User, young_user) is not None
    assert await session.get(Business, normal_id) is not None
    assert await delete_expired_sandboxes(session, real_now) == 0


async def test_delete_expired_removes_orphaned_members_only(
    session: AsyncSession, make_staff: Any, biz: Business
) -> None:
    real_now = datetime.now(UTC)
    old = await _aged_sandbox(session, real_now, timedelta(minutes=90))
    old_id = old.id
    (owner,) = await _membership_users(session, old_id)
    # staff only in the sandbox: orphaned by the deletion, so deleted too
    lone = await make_staff(business_id=old_id, email="lone@test.dev")
    # staff also in another business: survives
    shared = await make_staff(business_id=old_id, email="shared@test.dev")
    session.add(Membership(user_id=shared.user_id, business_id=biz.id, role=Role.STAFF))
    # a demo-domain user who still belongs to another business: survives
    demo_user = User(email=f"demo-keep{sb.DEMO_EMAIL_DOMAIN}", password_hash="x")
    session.add(demo_user)
    await session.flush()
    session.add_all(
        [
            Membership(user_id=demo_user.id, business_id=old_id, role=Role.STAFF),
            Membership(user_id=demo_user.id, business_id=biz.id, role=Role.STAFF),
        ]
    )
    biz.created_at = real_now - timedelta(days=3)  # an old normal business is never touched
    await session.commit()
    demo_user_id, normal_id = demo_user.id, biz.id

    assert await delete_expired_sandboxes(session, real_now) == 1
    session.expunge_all()
    assert await session.get(User, owner) is None
    assert await session.get(User, lone.user_id) is None
    assert await session.get(User, shared.user_id) is not None
    assert await session.get(User, demo_user_id) is not None
    assert await session.get(Business, normal_id) is not None
    assert await _count(session, Membership, Membership.business_id == normal_id) == 2


async def test_delete_expired_skips_locked_and_isolates_failures(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_now = datetime.now(UTC)
    a = await _aged_sandbox(session, real_now, timedelta(minutes=70))
    b = await _aged_sandbox(session, real_now, timedelta(minutes=80))
    c = await _aged_sandbox(session, real_now, timedelta(minutes=90))
    a_id, b_id, c_id = a.id, b.id, c.id

    real_delete = sb._delete_sandbox

    async def flaky(s: AsyncSession, bid: uuid.UUID) -> bool:
        if bid == b_id:
            raise RuntimeError("boom")
        return await real_delete(s, bid)

    monkeypatch.setattr(sb, "_delete_sandbox", flaky)
    # a running sim tick holds sandbox c's row (FOR NO KEY UPDATE): skipped, not waited on
    async with sessionmaker() as other:
        await other.execute(
            select(Business).where(Business.id == c_id).with_for_update(key_share=True)
        )
        assert await delete_expired_sandboxes(session, real_now) == 1
        await other.rollback()
    session.expunge_all()
    assert await session.get(Business, a_id) is None
    assert await session.get(Business, b_id) is not None
    assert await session.get(Business, c_id) is not None

    monkeypatch.setattr(sb, "_delete_sandbox", real_delete)
    assert await delete_expired_sandboxes(session, real_now) == 2


async def test_expire_sandboxes_job_and_cron(
    session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    from app.timers.jobs import expire_sandboxes_job
    from app.timers.scheduler import RecordingScheduler
    from app.worker import WorkerSettings
    from tests.conftest import FakePublisher
    from tests.test_triggers import _ctx

    real_now = datetime.now(UTC)
    old = await _aged_sandbox(session, real_now, timedelta(minutes=61))
    old_id = old.id
    ctx = _ctx(sessionmaker, FixedClock(real_now), RecordingScheduler(), FakePublisher())
    await expire_sandboxes_job(ctx)
    session.expunge_all()
    assert await session.get(Business, old_id) is None

    assert expire_sandboxes_job in WorkerSettings.functions
    crons = [c for c in WorkerSettings.cron_jobs if c.coroutine is expire_sandboxes_job]
    assert len(crons) == 1 and crons[0].second == 10 and crons[0].minute is None


async def test_seeded_predictions_match_seeded_waits(session: AsyncSession) -> None:
    """The three customers already served at 10:00 were predicted to wait about that long, so a
    fresh sandbox's Today accuracy is not 0% within range."""
    _, biz = await create_sandbox(session, FixedClock(datetime(2026, 11, 23, 10, 0, tzinfo=UTC)))
    q = await session.scalar(select(Queue).where(Queue.business_id == biz.id, Queue.is_open))
    assert q is not None
    called = (
        await session.scalars(
            select(Ticket).where(Ticket.queue_id == q.id, Ticket.called_at.is_not(None))
        )
    ).all()
    assert len(called) == 3
    for t in called:
        assert t.called_at is not None
        assert t.predicted_p10_s is not None and t.predicted_p90_s is not None
        actual = (t.called_at - t.joined_at).total_seconds()
        assert t.predicted_p10_s <= actual <= t.predicted_p90_s
