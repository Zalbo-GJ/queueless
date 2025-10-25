import asyncio
import logging
import uuid
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clock import FixedClock
from app.config import Settings
from app.models import (
    Business,
    Counter,
    CounterService,
    CounterStatus,
    Notification,
    NotificationChannel,
    Service,
    Ticket,
    TicketStatus,
)
from app.notifications.channels import ConsoleSmsProvider
from app.queueing.operations import call_next, join_queue, skip, start_service
from app.queueing.snapshot import build_staff_snapshot, ticket_view
from app.timers import jobs
from app.timers.jobs import grace_expiry, process_queue
from app.timers.scheduler import RecordingScheduler
from app.timers.triggers import evaluate_queue
from tests.conftest import FakePublisher

BASE = "http://localhost:5173"
_HOURS = {d: [["09:00", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri")} | {
    "sat": [],
    "sun": [],
}


@pytest_asyncio.fixture
async def city(session: AsyncSession) -> Business:
    b = Business(
        slug="city-clinic",
        name="City Clinic",
        timezone="UTC",
        opening_hours=_HOURS,
        settings={"grace_period_s": 180, "skip_places": 3},
    )
    session.add(b)
    await session.commit()
    return b


async def _service(session: AsyncSession, biz: Business, duration_s: int = 300) -> Service:
    s = Service(business_id=biz.id, name="General", prefix="A", default_duration_s=duration_s)
    session.add(s)
    await session.commit()
    return s


async def _counter(session: AsyncSession, biz: Business, svc: Service) -> Counter:
    c = Counter(business_id=biz.id, name="Counter 1", status=CounterStatus.OPEN)
    session.add(c)
    await session.flush()
    session.add(CounterService(counter_id=c.id, service_id=svc.id))
    await session.commit()
    return c


def _ctx(
    sm: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    sched: RecordingScheduler,
    pub: FakePublisher,
) -> dict[str, Any]:
    return {
        "sessionmaker": sm,
        "clock": clock,
        "scheduler": sched,
        "publisher": pub,
        "sms": ConsoleSmsProvider(),
        "push": None,
        "settings": Settings(database_url="x", redis_url="x", jwt_secret="x"),
    }


async def _rows(session: AsyncSession, ticket_id: uuid.UUID, kind: str) -> list[Notification]:
    return list(
        await session.scalars(
            select(Notification)
            .where(Notification.ticket_id == ticket_id, Notification.kind == kind)
            .execution_options(populate_existing=True)
        )
    )


async def _fresh(session: AsyncSession, model: Any, id_: uuid.UUID) -> Any:
    return await session.get(model, id_, populate_existing=True)


# ---- grace ----


async def test_grace_expiry_marks_no_show(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
) -> None:
    svc = await _service(session, city)
    counter = await _counter(session, city, svc)
    t = await join_queue(session, city, svc.id, "Ann", None, clock)
    await session.commit()
    called = await call_next(session, counter, "staff", clock)
    assert called is not None and called.called_at is not None
    iso = called.called_at.isoformat()
    await session.commit()

    sched = RecordingScheduler()
    changed = await evaluate_queue(session, t.queue_id, clock, sched, BASE)
    await session.commit()
    assert changed is False  # scheduling a timer alone is not a change
    grace = [c for c in sched.calls if c[0] == "grace_expiry"]
    assert grace == [("grace_expiry", (str(t.id), iso), 180.0, f"grace:{t.id}:{iso}")]

    clock.advance(180)
    pub = FakePublisher()
    await grace_expiry(_ctx(sessionmaker, clock, sched, pub), str(t.id), iso)

    ticket = await _fresh(session, Ticket, t.id)
    assert ticket.status == TicketStatus.NO_SHOW
    c = await _fresh(session, Counter, counter.id)
    assert c.current_ticket_id is None
    rows = await _rows(session, t.id, "no_show")
    assert [r.channel for r in rows] == [NotificationChannel.IN_APP]
    assert pub.calls == [(t.queue_id, "no_show")]


async def test_grace_expiry_counter_mismatch_warns_and_does_nothing(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    svc = await _service(session, city)
    counter = await _counter(session, city, svc)
    t = await join_queue(session, city, svc.id, "Ann", None, clock)
    await session.commit()
    called = await call_next(session, counter, "staff", clock)
    assert called is not None and called.called_at is not None
    iso = called.called_at.isoformat()
    counter.current_ticket_id = None  # inconsistent state: counter no longer holds the ticket
    await session.commit()

    clock.advance(180)
    pub = FakePublisher()
    with caplog.at_level(logging.WARNING, logger="app.timers.jobs"):
        await grace_expiry(_ctx(sessionmaker, clock, RecordingScheduler(), pub), str(t.id), iso)
    assert (await _fresh(session, Ticket, t.id)).status == TicketStatus.CALLED
    assert pub.calls == []
    assert any("grace_expiry" in r.message for r in caplog.records)


async def test_grace_defer_by_counts_down(
    session: AsyncSession, city: Business, clock: FixedClock
) -> None:
    svc = await _service(session, city)
    counter = await _counter(session, city, svc)
    t = await join_queue(session, city, svc.id, "Ann", None, clock)
    await session.commit()
    await call_next(session, counter, "staff", clock)
    await session.commit()
    clock.advance(200)  # past the deadline: floored at 0
    sched = RecordingScheduler()
    await evaluate_queue(session, t.queue_id, clock, sched, BASE)
    assert [c[2] for c in sched.calls if c[0] == "grace_expiry"] == [0.0]


async def test_grace_expiry_after_start_does_nothing(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
) -> None:
    svc = await _service(session, city)
    counter = await _counter(session, city, svc)
    t = await join_queue(session, city, svc.id, "Ann", None, clock)
    await session.commit()
    called = await call_next(session, counter, "staff", clock)
    assert called is not None and called.called_at is not None
    iso = called.called_at.isoformat()
    await session.commit()
    clock.advance(30)
    await start_service(session, counter, "staff", clock)
    await session.commit()

    clock.advance(150)
    pub = FakePublisher()
    await grace_expiry(_ctx(sessionmaker, clock, RecordingScheduler(), pub), str(t.id), iso)
    ticket = await _fresh(session, Ticket, t.id)
    assert ticket.status == TicketStatus.SERVING
    assert pub.calls == []
    assert await _rows(session, t.id, "no_show") == []


async def test_grace_expiry_for_old_call_does_nothing(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
) -> None:
    svc = await _service(session, city)
    counter = await _counter(session, city, svc)
    t = await join_queue(session, city, svc.id, "Ann", None, clock)
    await session.commit()
    first = await call_next(session, counter, "staff", clock)
    assert first is not None and first.called_at is not None
    iso1 = first.called_at.isoformat()
    await session.commit()
    clock.advance(20)
    await skip(session, counter, "staff", clock)
    await session.commit()
    clock.advance(20)
    second = await call_next(session, counter, "staff", clock)
    assert second is not None and second.id == t.id
    await session.commit()

    clock.advance(180)
    pub = FakePublisher()
    await grace_expiry(_ctx(sessionmaker, clock, RecordingScheduler(), pub), str(t.id), iso1)
    ticket = await _fresh(session, Ticket, t.id)
    assert ticket.status == TicketStatus.CALLED
    assert pub.calls == []


# ---- almost there ----


async def test_almost_fires_once(session: AsyncSession, city: Business, clock: FixedClock) -> None:
    svc = await _service(session, city)
    await _counter(session, city, svc)
    tickets = [
        await join_queue(session, city, svc.id, f"C{i}", "+15550001", clock) for i in range(3)
    ]
    await session.commit()
    qid = tickets[0].queue_id

    sched = RecordingScheduler()
    assert await evaluate_queue(session, qid, clock, sched, BASE) is True
    await session.commit()
    assert await evaluate_queue(session, qid, clock, sched, BASE) is False
    await session.commit()

    third = await _rows(session, tickets[2].id, "almost")
    assert sorted(r.channel.value for r in third) == ["in_app", "sms"]
    assert {r.text for r in third} == {"You're #3 in line at City Clinic — get ready."}
    second = await _rows(session, tickets[1].id, "almost")
    assert {r.text for r in second} == {"You're #2 in line at City Clinic — get ready."}
    assert await _rows(session, tickets[0].id, "almost") == []  # position 1


async def test_concurrent_evaluate_no_duplicates(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
) -> None:
    svc = await _service(session, city)
    await _counter(session, city, svc)
    tickets = [
        await join_queue(session, city, svc.id, f"C{i}", "+15550001", clock) for i in range(3)
    ]
    late = await join_queue(session, city, svc.id, "Late", "+15550002", clock)
    late.travel_time_min = 60  # leave_at is already in the past
    await session.commit()
    qid = tickets[0].queue_id

    async def run() -> bool:
        async with sessionmaker() as s:
            changed = await evaluate_queue(s, qid, clock, RecordingScheduler(), BASE)
            await s.commit()
            return changed

    results = await asyncio.gather(run(), run())
    assert sorted(results) == [False, True]
    for t in tickets[1:]:
        rows = await _rows(session, t.id, "almost")
        assert sorted(r.channel.value for r in rows) == ["in_app", "sms"]
    rows = await _rows(session, late.id, "leave_now")
    assert sorted(r.channel.value for r in rows) == ["in_app", "sms"]


# ---- leave now ----


async def _busy_counter_with_waiting(
    session: AsyncSession, city: Business, clock: FixedClock, travel: int
) -> Ticket:
    """Counter busy with a 20-min service called now, so the next ticket is up at now + 20 min."""
    svc = await _service(session, city, duration_s=1200)
    counter = await _counter(session, city, svc)
    await join_queue(session, city, svc.id, "First", None, clock)
    await session.commit()
    await call_next(session, counter, "staff", clock)
    t = await join_queue(session, city, svc.id, "Ann", None, clock)
    t.travel_time_min = travel
    await session.commit()
    return t


async def test_leave_now_when_due(session: AsyncSession, city: Business, clock: FixedClock) -> None:
    t = await _busy_counter_with_waiting(session, city, clock, travel=10)
    sched = RecordingScheduler()
    await evaluate_queue(session, t.queue_id, clock, sched, BASE)
    await session.commit()
    assert await _rows(session, t.id, "leave_now") == []  # leave_at = now + 5 min

    clock.advance(6 * 60)
    assert await evaluate_queue(session, t.queue_id, clock, sched, BASE) is True
    await session.commit()
    await evaluate_queue(session, t.queue_id, clock, sched, BASE)
    await session.commit()
    rows = await _rows(session, t.id, "leave_now")
    assert len(rows) == 1
    assert "you're up in about" in rows[0].text
    assert rows[0].text == "Time to leave for City Clinic — you're up in about 14 min."


async def test_leave_now_immediate_when_already_late(
    session: AsyncSession, city: Business, clock: FixedClock
) -> None:
    t = await _busy_counter_with_waiting(session, city, clock, travel=60)
    view = await ticket_view(session, t.token, clock)
    assert view.travel_time_min == 60
    assert view.leave_at is not None and view.leave_at < clock.now()

    await evaluate_queue(session, t.queue_id, clock, RecordingScheduler(), BASE)
    await session.commit()
    rows = await _rows(session, t.id, "leave_now")
    assert len(rows) == 1


async def test_no_leave_now_without_travel(
    session: AsyncSession, city: Business, clock: FixedClock
) -> None:
    t = await _busy_counter_with_waiting(session, city, clock, travel=0)
    t.travel_time_min = None
    await session.commit()
    clock.advance(30 * 60)
    await evaluate_queue(session, t.queue_id, clock, RecordingScheduler(), BASE)
    await session.commit()
    assert await _rows(session, t.id, "leave_now") == []
    view = await ticket_view(session, t.token, clock)
    assert view.travel_time_min is None and view.leave_at is None


# ---- travel endpoint ----


async def test_travel_endpoint_validates(
    client: httpx.AsyncClient,
    session: AsyncSession,
    city: Business,
    clock: FixedClock,
    fake_publisher: FakePublisher,
) -> None:
    svc = await _service(session, city)
    counter = await _counter(session, city, svc)
    first = await join_queue(session, city, svc.id, "First", None, clock)
    t = await join_queue(session, city, svc.id, "Ann", None, clock)
    await session.commit()
    first_token, token, qid = first.token, t.token, t.queue_id

    for bad in (241, -1, "x", None):
        r = await client.post(f"/api/public/tickets/{token}/travel", json={"travel_time_min": bad})
        assert r.status_code == 422, bad

    r = await client.post("/api/public/tickets/nope/travel", json={"travel_time_min": 5})
    assert r.status_code == 404

    await call_next(session, counter, "staff", clock)
    await session.commit()
    r = await client.post(f"/api/public/tickets/{first_token}/travel", json={"travel_time_min": 5})
    assert r.status_code == 409
    assert r.json()["detail"] == "invalid_transition"

    r = await client.post(f"/api/public/tickets/{token}/travel", json={"travel_time_min": 15})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["travel_time_min"] == 15
    assert body["leave_at"] is not None
    assert fake_publisher.calls == [(qid, "travel_set")]

    r = await client.post(f"/api/public/tickets/{token}/travel", json={"travel_time_min": 0})
    assert r.status_code == 200
    assert r.json()["travel_time_min"] == 0


# ---- process_queue / staff snapshot ----


async def test_process_queue_publishes_only_on_change(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
) -> None:
    svc = await _service(session, city)
    await _counter(session, city, svc)
    tickets = [
        await join_queue(session, city, svc.id, f"C{i}", "+15550001", clock) for i in range(2)
    ]
    await session.commit()
    qid = tickets[0].queue_id
    pub = FakePublisher()
    sched = RecordingScheduler()
    await process_queue(_ctx(sessionmaker, clock, sched, pub), str(qid))
    assert pub.calls == [(qid, "timers")]
    almost_sms = [
        r for r in await _rows(session, tickets[1].id, "almost") if r.channel.value == "sms"
    ]
    assert len(almost_sms) == 1
    assert f"deliver:{almost_sms[0].id}" in {c[3] for c in sched.calls}

    await process_queue(_ctx(sessionmaker, clock, sched, pub), str(qid))
    assert pub.calls == [(qid, "timers")]


async def test_process_queue_enqueues_deliveries_when_evaluation_fails(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    svc = await _service(session, city)
    t = await join_queue(session, city, svc.id, "Ann", "+15550001", clock)
    await session.commit()
    joined_sms = [r for r in await _rows(session, t.id, "joined") if r.channel.value == "sms"]
    assert len(joined_sms) == 1

    async def boom(*args: Any, **kwargs: Any) -> bool:
        raise RuntimeError("trigger bug")

    monkeypatch.setattr(jobs, "evaluate_queue", boom)
    pub = FakePublisher()
    sched = RecordingScheduler()
    with caplog.at_level(logging.ERROR, logger="app.timers.jobs"):
        with pytest.raises(RuntimeError, match="trigger bug"):
            await process_queue(_ctx(sessionmaker, clock, sched, pub), str(t.queue_id))
    assert ("deliver", (str(joined_sms[0].id),), 0.0, f"deliver:{joined_sms[0].id}") in sched.calls
    assert pub.calls == []
    assert any("evaluate_queue failed" in r.message for r in caplog.records)


async def test_staff_snapshot_has_called_at_and_grace(
    session: AsyncSession, city: Business, clock: FixedClock
) -> None:
    svc = await _service(session, city)
    counter = await _counter(session, city, svc)
    await join_queue(session, city, svc.id, "Ann", None, clock)
    await session.commit()
    await call_next(session, counter, "staff", clock)
    await session.commit()
    snap = await build_staff_snapshot(session, city.id, clock)
    assert snap.grace_period_s == 180
    current = snap.counters[0].current
    assert current is not None and current.called_at == clock.now()
