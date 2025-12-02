import time
import uuid
from datetime import datetime, timedelta

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.hours import local_date
from app.clock import FixedClock
from app.demo.history import seed_history
from app.models import (
    Business,
    Counter,
    CounterService,
    Queue,
    QueueEvent,
    Service,
    Ticket,
    TicketStatus,
)
from tests.conftest import MakeAccount
from tests.test_demo import demo_on  # noqa: F401


async def _setup(
    session: AsyncSession, make_owner: MakeAccount, email: str, slug: str
) -> tuple[Business, list[Service], list[Counter], uuid.UUID]:
    acct = await make_owner(email=email, slug=slug)
    biz = await session.get(Business, acct.business_id)
    assert biz is not None
    services = [
        Service(business_id=biz.id, name="Haircut", prefix="H", default_duration_s=1200),
        Service(business_id=biz.id, name="Beard", prefix="B", default_duration_s=600),
    ]
    counters = [
        Counter(business_id=biz.id, name="Chair 1"),
        Counter(business_id=biz.id, name="Chair 2"),
    ]
    session.add_all([*services, *counters])
    await session.flush()
    session.add_all(CounterService(counter_id=counters[0].id, service_id=s.id) for s in services)
    session.add(CounterService(counter_id=counters[1].id, service_id=services[0].id))
    await session.flush()
    return biz, services, counters, acct.user_id


async def _summary(session: AsyncSession, biz: Business) -> list[tuple[str, str, float]]:
    rows = await session.execute(
        select(Ticket)
        .join(Queue, Queue.id == Ticket.queue_id)
        .where(Queue.business_id == biz.id)
        .order_by(Queue.date, Ticket.joined_at, Ticket.display_code)
    )
    out = []
    for t in rows.scalars():
        wait = (t.called_at - t.joined_at).total_seconds() if t.called_at else -1.0
        out.append((t.display_code, t.status.value, wait))
    return out


async def test_history_is_deterministic(
    session: AsyncSession, make_owner: MakeAccount, clock: FixedClock
) -> None:
    results = []
    for i in range(2):
        biz, services, counters, uid = await _setup(session, make_owner, f"o{i}@t.dev", f"b{i}")
        n = await seed_history(session, biz, services, counters, uid, clock)
        results.append((n, await _summary(session, biz)))
    assert results[0][0] == results[1][0] > 400
    assert results[0][1] == results[1][1]


async def test_history_shape(
    session: AsyncSession, make_owner: MakeAccount, clock: FixedClock
) -> None:
    biz, services, counters, uid = await _setup(session, make_owner, "o@t.dev", "b")
    await seed_history(session, biz, services, counters, uid, clock)
    today = local_date(biz.timezone, clock.now())

    queues = (
        (await session.execute(select(Queue).where(Queue.business_id == biz.id))).scalars().all()
    )
    assert len(queues) == 14
    assert all(
        q.date < today and q.date >= today - timedelta(days=14) and not q.is_open for q in queues
    )

    tickets = (
        (await session.execute(select(Ticket).join(Queue).where(Queue.business_id == biz.id)))
        .scalars()
        .all()
    )
    statuses = {t.status for t in tickets}
    assert statuses == {TicketStatus.DONE, TicketStatus.NO_SHOW, TicketStatus.CANCELLED}
    for t in tickets:
        if t.status == TicketStatus.DONE:
            assert t.called_at and t.started_at and t.finished_at
            assert t.joined_at < t.called_at <= t.started_at < t.finished_at
            assert t.served_by_user_id == uid and t.counter_id is not None
        assert t.display_code[1:2] == "-" and len(t.display_code) == 5

    # no overlap on one counter; counter serves the ticket's service; unique codes per queue
    links = set(
        (await session.execute(select(CounterService.counter_id, CounterService.service_id))).all()
    )
    by_counter: dict[uuid.UUID, list[tuple[datetime, datetime]]] = {}
    for t in tickets:
        if t.called_at:
            assert t.counter_id is not None and (t.counter_id, t.service_id) in links
            end = t.finished_at or (t.called_at + timedelta(seconds=180))
            by_counter.setdefault(t.counter_id, []).append((t.called_at, end))
    for spans in by_counter.values():
        spans.sort()
        for (_, e1), (s2, _) in zip(spans, spans[1:], strict=False):
            assert e1 <= s2
    codes = [(t.queue_id, t.display_code) for t in tickets]
    assert len(codes) == len(set(codes))

    called_ids = {t.id for t in tickets if t.called_at}
    counts = dict(
        (
            await session.execute(
                select(QueueEvent.ticket_id, func.count())
                .where(QueueEvent.type == "called")
                .group_by(QueueEvent.ticket_id)
            )
        ).all()
    )
    assert set(counts) == called_ids and set(counts.values()) == {1}
    ev = (
        await session.execute(
            select(QueueEvent.created_at).where(
                QueueEvent.ticket_id == next(t.id for t in tickets if t.called_at),
                QueueEvent.type == "called",
            )
        )
    ).scalar_one()
    assert ev == next(t.called_at for t in tickets if t.called_at)

    for s in services:
        await session.refresh(s)
        assert s.completions_count > 5
        assert s.ewma_mean_s is not None


async def test_dashboard_full_after_demo(
    client: httpx.AsyncClient,
    demo_on: None,  # noqa: F811
    clock: FixedClock,
) -> None:
    assert (await client.post("/api/auth/demo")).status_code == 201
    today = local_date("UTC", clock.now())
    r = await client.get(
        "/api/dashboard", params={"from": str(today - timedelta(days=7)), "to": str(today)}
    )
    assert r.status_code == 200
    d = r.json()
    assert d["kpis"]["served"] > 0
    for k in ("avg_wait_s", "mae_s", "within_range_pct"):
        assert d["kpis"][k] is not None
    assert d["queue_length"]


async def test_demo_is_fast(
    client: httpx.AsyncClient,
    demo_on: None,  # noqa: F811
    clock: FixedClock,
) -> None:
    t0 = time.perf_counter()
    assert (await client.post("/api/auth/demo")).status_code == 201
    assert time.perf_counter() - t0 < 2.0


async def test_history_predictions_are_mostly_but_not_always_in_range(
    session: AsyncSession, make_owner: MakeAccount, clock: FixedClock
) -> None:
    # A dashboard that always says 100% looks fabricated: most actual waits fall inside the
    # predicted p10-p90 range, some do not.
    biz, services, counters, uid = await _setup(session, make_owner, "o@t.dev", "b")
    await seed_history(session, biz, services, counters, uid, clock)
    tickets = (
        (await session.execute(select(Ticket).join(Queue).where(Queue.business_id == biz.id)))
        .scalars()
        .all()
    )
    called = [t for t in tickets if t.called_at]
    assert all(t.predicted_p10_s is not None and t.predicted_p90_s is not None for t in called)
    inside = [
        t
        for t in called
        if t.predicted_p10_s <= (t.called_at - t.joined_at).total_seconds() <= t.predicted_p90_s  # type: ignore[operator]
    ]
    pct = 100 * len(inside) / len(called)
    assert 75 <= pct <= 90, pct
