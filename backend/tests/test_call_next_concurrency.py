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


async def test_cancel_races_counter_operation_without_deadlock(
    sessionmaker: async_sessionmaker, session, biz, svc_a, counter1, clock: FixedClock
):
    from app.models import TicketStatus
    from app.queueing.errors import QueueError
    from app.queueing.operations import cancel_by_token, mark_no_show, start_service

    t = await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    await call_next(session, counter1, "user:x", clock)
    await session.commit()
    token, ticket_id, counter_id = t.token, t.id, counter1.id

    async def cancel() -> str:
        async with sessionmaker() as s:
            try:
                await cancel_by_token(s, token, clock)
                await s.commit()
                return "cancelled"
            except QueueError as e:
                await s.rollback()
                return e.code

    async def staff(op) -> str:
        async with sessionmaker() as s:
            try:
                counter = await s.get(Counter, counter_id)
                await op(s, counter, "user:x", clock)
                await s.commit()
                return "ok"
            except QueueError as e:
                await s.rollback()
                return e.code

    for op in (start_service, mark_no_show):
        results = await asyncio.gather(cancel(), staff(op))
        assert set(results) <= {"cancelled", "ok", "invalid_transition", "no_active_ticket"}
        async with sessionmaker() as s:
            ticket = await s.get(Ticket, ticket_id)
            counter = await s.get(Counter, counter_id)
            await s.refresh(ticket)
            await s.refresh(counter)
            if results[0] == "cancelled":
                assert ticket.status == TicketStatus.CANCELLED
                assert counter.current_ticket_id is None
            else:
                assert ticket.status in (TicketStatus.SERVING, TicketStatus.NO_SHOW)
            # reset for next iteration
            ticket.status = TicketStatus.CALLED
            ticket.cancelled_at = None
            counter.current_ticket_id = ticket_id
            await s.commit()
