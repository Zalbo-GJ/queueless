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
