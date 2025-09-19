import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.clock import FixedClock
from app.models import Counter, Ticket
from app.queueing.operations import call_next, join_queue


async def test_two_counters_never_get_same_ticket(
    sessionmaker: async_sessionmaker, session, biz, svc_a, counter1, counter2, clock: FixedClock
):
    for i in range(10):
        await join_queue(session, biz, svc_a.id, f"C{i}", None, clock)
        clock.advance(1)
    await session.commit()

    async def call_next_in_new_session(counter_id) -> Ticket | None:
        async with sessionmaker() as s:
            counter = await s.get(Counter, counter_id)
            t = await call_next(s, counter, "user:x", clock)
            await s.commit()
            return t

    results = await asyncio.gather(*[call_next_in_new_session(c.id) for c in (counter1, counter2)])
    assert all(r is not None for r in results)
    assert results[0].id != results[1].id
    assert {r.display_code for r in results} == {"A-001", "A-002"}
