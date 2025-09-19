import uuid
from datetime import UTC, date, datetime

import httpx
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import FixedClock
from app.models import (
    Business,
    Counter,
    CounterService,
    CounterStatus,
    Queue,
    QueueEvent,
    Service,
    Ticket,
    TicketStatus,
)
from app.queueing.operations import call_next, expire_stale, join_queue
from app.queueing.snapshot import ticket_view
from tests.conftest import Account, FakePublisher, Seeded, _login

CLOSED_MSG = "City Clinic has closed the queue for today and cancelled your ticket."


async def _fresh(session: AsyncSession, model, pk):
    return (
        await session.execute(
            select(model).where(model.id == pk).execution_options(populate_existing=True)
        )
    ).scalar_one()


async def test_close_and_cancel(
    app: FastAPI,
    staff_client: httpx.AsyncClient,
    session: AsyncSession,
    seeded_biz: Seeded,
    clock: FixedClock,
    fake_publisher: FakePublisher,
) -> None:
    biz = await session.get(Business, seeded_biz.business_id)
    assert biz is not None
    tickets = []
    for n in ("a", "b", "c", "d"):
        tickets.append(await join_queue(session, biz, seeded_biz.svc_a, n, None, clock))
        clock.advance(1)
    await session.commit()
    counter = await session.get(Counter, seeded_biz.counter_id)
    assert counter is not None
    called = await call_next(session, counter, "system", clock)
    await session.commit()
    assert called is not None and called.id == tickets[0].id

    r = await staff_client.post("/api/business/queue/close-and-cancel")
    assert r.status_code == 403 and r.json()["detail"] == "owner_required"

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as owner_client:
        await _login(
            owner_client,
            Account("owner@test.dev", "ownerpass1", uuid.uuid4(), biz.id, uuid.uuid4()),
        )
        r = await owner_client.post("/api/business/queue/close-and-cancel")
    assert r.status_code == 200, r.text
    assert r.json() == {"is_open": False, "cancelled": 3}
    assert [c[1] for c in fake_publisher.calls] == ["queue_closed"]

    assert (await _fresh(session, Ticket, tickets[0].id)).status == TicketStatus.CALLED
    for t in tickets[1:]:
        fresh = await _fresh(session, Ticket, t.id)
        assert fresh.status == TicketStatus.CANCELLED
        assert fresh.cancelled_at == clock.now()
        view = await ticket_view(session, t.token, clock)
        assert [n.text for n in view.notifications if n.kind == "cancelled_by_business"] == [
            CLOSED_MSG
        ]
    q = await _fresh(session, Queue, tickets[0].queue_id)
    assert q.is_open is False
    ev = (
        await session.scalars(
            select(QueueEvent).where(QueueEvent.type == "cancelled", QueueEvent.actor != "x")
        )
    ).all()
    assert len(ev) == 3 and all(e.payload == {"by": "business"} for e in ev)


async def _kyiv(session: AsyncSession, clock: FixedClock):
    biz = Business(
        slug="kyiv",
        name="Kyiv Cafe",
        timezone="Europe/Kyiv",
        opening_hours={},
        settings={},
    )
    session.add(biz)
    await session.flush()
    svc = Service(business_id=biz.id, name="General", prefix="A", default_duration_s=300)
    counter = Counter(business_id=biz.id, name="C1", status=CounterStatus.OPEN)
    session.add_all([svc, counter])
    await session.flush()
    session.add(CounterService(counter_id=counter.id, service_id=svc.id))
    q23 = Queue(business_id=biz.id, date=date(2026, 11, 23), is_open=True, created_at=clock.now())
    q24 = Queue(business_id=biz.id, date=date(2026, 11, 24), is_open=True, created_at=clock.now())
    session.add_all([q23, q24])
    await session.flush()

    def mk(q: Queue, n: int, status: TicketStatus) -> Ticket:
        return Ticket(
            queue_id=q.id,
            service_id=svc.id,
            number=n,
            display_code=f"A-{n:03d}",
            token=uuid.uuid4().hex,
            customer_name=f"c{n}",
            status=status,
            position_key=float(n),
            joined_at=clock.now(),
        )

    waiting = mk(q23, 1, TicketStatus.WAITING)
    called = mk(q23, 2, TicketStatus.CALLED)
    other = mk(q24, 1, TicketStatus.WAITING)
    done = mk(q23, 3, TicketStatus.DONE)
    session.add_all([waiting, called, other, done])
    await session.flush()
    called.counter_id = counter.id
    counter.current_ticket_id = called.id
    await session.commit()
    return q23, counter, waiting, called, other, done


async def test_expire_in_business_timezone(session: AsyncSession, clock: FixedClock) -> None:
    clock.advance(0)
    clock._now = datetime(2026, 11, 23, 22, 5, tzinfo=UTC)
    q23, counter, waiting, called, other, done = await _kyiv(session, clock)
    assert await expire_stale(session, clock) == [q23.id]
    await session.commit()
    w = await _fresh(session, Ticket, waiting.id)
    c = await _fresh(session, Ticket, called.id)
    assert w.status == c.status == TicketStatus.EXPIRED
    assert w.finished_at == clock.now()
    assert (await _fresh(session, Counter, counter.id)).current_ticket_id is None
    assert (await _fresh(session, Ticket, other.id)).status == TicketStatus.WAITING
    assert (await _fresh(session, Ticket, done.id)).status == TicketStatus.DONE
    ev = (await session.scalars(select(QueueEvent).where(QueueEvent.type == "expired"))).all()
    assert len(ev) == 2 and all(e.actor == "system" for e in ev)


async def test_expire_not_yet_in_business_day(session: AsyncSession, clock: FixedClock) -> None:
    clock._now = datetime(2026, 11, 23, 21, 55, tzinfo=UTC)
    q23, counter, waiting, called, other, _ = await _kyiv(session, clock)
    assert await expire_stale(session, clock) == []
    await session.commit()
    assert (await _fresh(session, Ticket, waiting.id)).status == TicketStatus.WAITING
    assert (await _fresh(session, Ticket, called.id)).status == TicketStatus.CALLED
    assert (await _fresh(session, Counter, counter.id)).current_ticket_id == called.id


async def test_expire_is_idempotent(session: AsyncSession, clock: FixedClock) -> None:
    clock._now = datetime(2026, 11, 23, 22, 5, tzinfo=UTC)
    await _kyiv(session, clock)
    assert len(await expire_stale(session, clock)) == 1
    await session.commit()
    assert await expire_stale(session, clock) == []
    await session.commit()
    n = len((await session.scalars(select(QueueEvent).where(QueueEvent.type == "expired"))).all())
    assert n == 2
