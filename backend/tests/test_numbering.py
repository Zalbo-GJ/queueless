import asyncio
from datetime import date

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Queue, Service
from app.queueing.numbering import next_ticket_number
from tests.conftest import MakeAccount


async def test_next_ticket_number_concurrent(
    app: FastAPI, session: AsyncSession, make_owner: MakeAccount
) -> None:
    acct = await make_owner()
    svc = Service(business_id=acct.business_id, name="GP", prefix="A", default_duration_s=600)
    queue = Queue(business_id=acct.business_id, date=date(2026, 11, 23))
    session.add_all([svc, queue])
    await session.commit()
    queue_id, service_id = queue.id, svc.id

    async def one() -> int:
        async with app.state.sessionmaker() as s:
            n = await next_ticket_number(s, queue_id, service_id)
            await s.commit()
            return n

    results = await asyncio.gather(*(one() for _ in range(20)))
    assert set(results) == set(range(1, 21))
    assert len(results) == 20
