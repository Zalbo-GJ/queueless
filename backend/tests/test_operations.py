from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import FixedClock
from app.models import (
    Business,
    Counter,
    CounterStatus,
    QueueEvent,
    Service,
    Ticket,
    TicketStatus,
)
from app.queueing.errors import (
    CounterBusy,
    CounterNotOpen,
    InvalidTransition,
    NoActiveTicket,
    NotFound,
    QueueClosed,
)
from app.queueing.operations import (
    call_next,
    cancel_by_token,
    finish_service,
    get_or_create_today_queue,
    join_queue,
    mark_no_show,
    recall,
    set_counter_status,
    skip,
    start_service,
)

ACTOR = "user:x"


async def _join_n(session: AsyncSession, biz: Business, svc: Service, clock: FixedClock, n: int):
    out = []
    for i in range(n):
        out.append(await join_queue(session, biz, svc.id, f"C{i}", None, clock))
        clock.advance(1)
    return out


async def _waiting_codes(session: AsyncSession, queue_id) -> list[str]:
    rows = await session.scalars(
        select(Ticket)
        .where(Ticket.queue_id == queue_id, Ticket.status == TicketStatus.WAITING)
        .order_by(Ticket.position_key)
    )
    return [t.display_code for t in rows]


async def _event_types(session: AsyncSession, queue_id) -> list[str]:
    rows = await session.scalars(
        select(QueueEvent).where(QueueEvent.queue_id == queue_id).order_by(QueueEvent.created_at)
    )
    return [e.type for e in rows]


async def test_join_assigns_code_and_waiting(session, biz, svc_a, clock):
    t = await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    assert t.display_code == "A-001" and t.status == "waiting" and len(t.token) >= 22
    assert t.position_key == clock.now().timestamp()
    t2 = await join_queue(session, biz, svc_a.id, "Bo", "555", clock)
    assert t2.display_code == "A-002"


async def test_join_stores_prediction_when_counter_eligible(session, biz, svc_a, counter1, clock):
    t = await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    assert t.predicted_wait_s == 0.0
    assert t.predicted_p10_s == 0.0 and t.predicted_p90_s == 0.0


async def test_join_without_counters_has_no_prediction(session, biz, svc_a, clock):
    t = await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    assert t.predicted_wait_s is None and t.predicted_p10_s is None


async def test_join_closed_queue_raises(session, biz, svc_a, clock):
    clock_early = FixedClock(datetime(2026, 11, 23, 8, 30, tzinfo=UTC))
    with pytest.raises(QueueClosed):
        await join_queue(session, biz, svc_a.id, "Ira", None, clock_early)


async def test_join_manually_closed_queue_raises(session, biz, svc_a, clock):
    q = await get_or_create_today_queue(session, biz, clock)
    q.is_open = False
    await session.flush()
    with pytest.raises(QueueClosed):
        await join_queue(session, biz, svc_a.id, "Ira", None, clock)


async def test_join_unknown_or_inactive_service_not_found(session, biz, svc_a, clock):
    import uuid

    with pytest.raises(NotFound):
        await join_queue(session, biz, uuid.uuid4(), "Ira", None, clock)
    svc_a.is_active = False
    await session.flush()
    with pytest.raises(NotFound):
        await join_queue(session, biz, svc_a.id, "Ira", None, clock)


async def test_get_or_create_today_queue_idempotent(session, biz, clock):
    q1 = await get_or_create_today_queue(session, biz, clock)
    q2 = await get_or_create_today_queue(session, biz, clock)
    assert q1.id == q2.id and q1.date.isoformat() == "2026-11-23"


async def test_call_next_fifo_and_busy(session, biz, svc_a, counter1, clock):
    a1, a2 = await _join_n(session, biz, svc_a, clock, 2)
    called = await call_next(session, counter1, ACTOR, clock)
    assert called is not None and called.id == a1.id
    assert called.status == "called" and called.counter_id == counter1.id
    assert called.called_at == clock.now()
    assert counter1.current_ticket_id == a1.id
    with pytest.raises(CounterBusy):
        await call_next(session, counter1, ACTOR, clock)


async def test_call_next_empty_returns_none(session, biz, svc_a, counter1, clock):
    assert await call_next(session, counter1, ACTOR, clock) is None


async def test_call_next_only_counter_services(session, biz, svc_a, counter1, clock):
    other = Service(business_id=biz.id, name="Other", prefix="B", default_duration_s=60)
    session.add(other)
    await session.flush()
    await join_queue(session, biz, other.id, "X", None, clock)
    assert await call_next(session, counter1, ACTOR, clock) is None


async def test_full_lifecycle_records_events(session, biz, svc_a, counter1, clock, make_owner):
    owner = await make_owner(slug="lifecycle-biz")
    t = await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    clock.advance(1)
    await call_next(session, counter1, f"user:{owner.user_id}", clock)
    clock.advance(30)
    await recall(session, counter1, ACTOR, clock)
    clock.advance(30)
    started = await start_service(session, counter1, f"user:{owner.user_id}", clock)
    assert started.status == "serving" and started.started_at == clock.now()
    assert started.served_by_user_id == owner.user_id
    clock.advance(120)
    done = await finish_service(session, counter1, ACTOR, clock)
    assert done.status == "done" and done.finished_at == clock.now()
    assert counter1.current_ticket_id is None
    assert await _event_types(session, t.queue_id) == [
        "joined",
        "called",
        "recalled",
        "started",
        "finished",
    ]
    await session.refresh(svc_a)
    assert svc_a.ewma_mean_s == 120.0 and svc_a.completions_count == 1


async def test_finish_updates_ewma_second_sample(session, biz, svc_a, counter1, clock):
    for dur in (100, 200):
        await join_queue(session, biz, svc_a.id, "X", None, clock)
        await call_next(session, counter1, ACTOR, clock)
        await start_service(session, counter1, ACTOR, clock)
        clock.advance(dur)
        await finish_service(session, counter1, ACTOR, clock)
    await session.refresh(svc_a)
    assert svc_a.completions_count == 2
    assert svc_a.ewma_mean_s == pytest.approx(120.0)


async def test_invalid_transitions(session, biz, svc_a, counter1, clock):
    with pytest.raises(NoActiveTicket):
        await start_service(session, counter1, ACTOR, clock)
    with pytest.raises(NoActiveTicket):
        await finish_service(session, counter1, ACTOR, clock)
    await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    await call_next(session, counter1, ACTOR, clock)
    with pytest.raises(InvalidTransition):
        await finish_service(session, counter1, ACTOR, clock)
    await start_service(session, counter1, ACTOR, clock)
    with pytest.raises(InvalidTransition):
        await start_service(session, counter1, ACTOR, clock)
    with pytest.raises(InvalidTransition):
        await recall(session, counter1, ACTOR, clock)
    with pytest.raises(InvalidTransition):
        await mark_no_show(session, counter1, ACTOR, clock)
    with pytest.raises(InvalidTransition):
        await skip(session, counter1, ACTOR, clock)


async def test_no_show_frees_counter(session, biz, svc_a, counter1, clock):
    t = await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    clock.advance(1)
    await call_next(session, counter1, ACTOR, clock)
    clock.advance(1)
    ns = await mark_no_show(session, counter1, ACTOR, clock)
    assert ns.status == "no_show" and counter1.current_ticket_id is None
    assert (await _event_types(session, t.queue_id))[-1] == "no_show"


async def test_skip_moves_back_three_same_service(session, biz, svc_a, counter1, clock):
    ts = await _join_n(session, biz, svc_a, clock, 5)
    await call_next(session, counter1, ACTOR, clock)
    skipped = await skip(session, counter1, ACTOR, clock)
    assert skipped.status == "waiting" and skipped.skip_count == 1
    assert skipped.counter_id is None and counter1.current_ticket_id is None
    assert await _waiting_codes(session, ts[0].queue_id) == [
        "A-002",
        "A-003",
        "A-004",
        "A-001",
        "A-005",
    ]


async def test_skip_ignores_other_service_tickets(session, biz, svc_a, counter1, clock):
    other = Service(business_id=biz.id, name="Other", prefix="B", default_duration_s=60)
    session.add(other)
    await session.flush()
    a1 = await join_queue(session, biz, svc_a.id, "a1", None, clock)
    clock.advance(1)
    await join_queue(session, biz, other.id, "b1", None, clock)
    clock.advance(1)
    for i in range(4):
        await join_queue(session, biz, svc_a.id, f"a{i + 2}", None, clock)
        clock.advance(1)
    await call_next(session, counter1, ACTOR, clock)
    await skip(session, counter1, ACTOR, clock)
    assert await _waiting_codes(session, a1.queue_id) == [
        "B-001",
        "A-002",
        "A-003",
        "A-004",
        "A-001",
        "A-005",
    ]


async def test_skip_with_fewer_than_three_behind_goes_last(session, biz, svc_a, counter1, clock):
    ts = await _join_n(session, biz, svc_a, clock, 3)
    await call_next(session, counter1, ACTOR, clock)
    await skip(session, counter1, ACTOR, clock)
    assert await _waiting_codes(session, ts[0].queue_id) == ["A-002", "A-003", "A-001"]


async def test_skip_alone_stays_waiting(session, biz, svc_a, counter1, clock):
    (t,) = await _join_n(session, biz, svc_a, clock, 1)
    await call_next(session, counter1, ACTOR, clock)
    await skip(session, counter1, ACTOR, clock)
    assert await _waiting_codes(session, t.queue_id) == ["A-001"]


async def test_skip_explicit_places(session, biz, svc_a, counter1, clock):
    ts = await _join_n(session, biz, svc_a, clock, 4)
    await call_next(session, counter1, ACTOR, clock)
    await skip(session, counter1, ACTOR, clock, places=1)
    assert await _waiting_codes(session, ts[0].queue_id) == ["A-002", "A-001", "A-003", "A-004"]


async def test_cancel_called_ticket_frees_counter(session, biz, svc_a, counter1, clock):
    t = await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    clock.advance(1)
    await call_next(session, counter1, ACTOR, clock)
    clock.advance(1)
    c = await cancel_by_token(session, t.token, clock)
    assert c.status == "cancelled" and c.cancelled_at == clock.now()
    assert counter1.current_ticket_id is None
    assert (await _event_types(session, t.queue_id))[-1] == "cancelled"


async def test_cancel_waiting_and_invalid(session, biz, svc_a, counter1, clock):
    t = await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    assert (await cancel_by_token(session, t.token, clock)).status == "cancelled"
    with pytest.raises(InvalidTransition):
        await cancel_by_token(session, t.token, clock)
    with pytest.raises(NotFound):
        await cancel_by_token(session, "nope", clock)


async def test_cancel_serving_invalid(session, biz, svc_a, counter1, clock):
    t = await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    await call_next(session, counter1, ACTOR, clock)
    await start_service(session, counter1, ACTOR, clock)
    with pytest.raises(InvalidTransition):
        await cancel_by_token(session, t.token, clock)


async def test_pause_with_serving_ticket_raises_counter_busy(session, biz, svc_a, counter1, clock):
    await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    await call_next(session, counter1, ACTOR, clock)
    await start_service(session, counter1, ACTOR, clock)
    with pytest.raises(CounterBusy):
        await set_counter_status(session, counter1, CounterStatus.PAUSED, ACTOR, clock)
    with pytest.raises(CounterBusy):
        await set_counter_status(session, counter1, CounterStatus.CLOSED, ACTOR, clock)


async def test_pause_and_reopen_records_events(session, biz, svc_a, counter1, clock):
    q = await get_or_create_today_queue(session, biz, clock)
    c = await set_counter_status(session, counter1, CounterStatus.PAUSED, ACTOR, clock)
    assert c.status == CounterStatus.PAUSED
    clock.advance(1)
    await set_counter_status(session, counter1, CounterStatus.OPEN, ACTOR, clock)
    clock.advance(1)
    await set_counter_status(session, counter1, CounterStatus.CLOSED, ACTOR, clock)
    assert await _event_types(session, q.id) == [
        "counter_paused",
        "counter_open",
        "counter_closed",
    ]


async def test_paused_counter_cannot_call(session, biz, svc_a, counter1, clock):
    await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    await set_counter_status(session, counter1, CounterStatus.PAUSED, ACTOR, clock)
    with pytest.raises(CounterNotOpen):
        await call_next(session, counter1, ACTOR, clock)


async def test_counter_model_import_used(counter1: Counter):
    assert counter1.status == CounterStatus.OPEN


# ---- cancel races / wedged counters ----


async def test_cancel_with_stale_peek_frees_the_real_counter(
    session, biz, svc_a, counter1, counter2, clock, monkeypatch
):
    """Peek sees CALLED@C1, but by the time we lock, C1 skipped it and C2 called it."""
    from app.queueing import operations

    t = await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    await call_next(session, counter1, ACTOR, clock)
    await skip(session, counter1, ACTOR, clock)
    await call_next(session, counter2, ACTOR, clock)
    await session.commit()
    assert t.status == TicketStatus.CALLED and t.counter_id == counter2.id

    real_peek = operations._peek_ticket
    calls = 0

    async def stale_once(s, token):
        nonlocal calls
        calls += 1
        row = await real_peek(s, token)
        if calls == 1:
            return SimpleNamespace(id=row.id, counter_id=counter1.id, status=TicketStatus.CALLED)
        return row

    monkeypatch.setattr(operations, "_peek_ticket", stale_once)
    c = await cancel_by_token(session, t.token, clock)
    await session.commit()
    assert c.status == TicketStatus.CANCELLED
    await session.refresh(counter2)
    assert counter2.current_ticket_id is None
    # C2 is usable again: it can call the next ticket.
    await join_queue(session, biz, svc_a.id, "Next", None, clock)
    assert (await call_next(session, counter2, ACTOR, clock)) is not None


async def test_cancel_gives_up_with_conflict_when_peek_stays_stale(
    session, biz, svc_a, counter1, counter2, clock, monkeypatch
):
    from app.queueing import operations
    from app.queueing.errors import Conflict

    t = await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    await call_next(session, counter2, ACTOR, clock)
    await session.commit()
    real_peek = operations._peek_ticket

    async def always_stale(s, token):
        row = await real_peek(s, token)
        return SimpleNamespace(id=row.id, counter_id=counter1.id, status=TicketStatus.CALLED)

    monkeypatch.setattr(operations, "_peek_ticket", always_stale)
    with pytest.raises(Conflict) as e:
        await cancel_by_token(session, t.token, clock)
    assert e.value.code == "try_again"
    await session.refresh(t)
    assert t.status == TicketStatus.CALLED


async def test_wedged_counter_self_heals_on_call_next(session, biz, svc_a, counter1, clock, caplog):
    t1 = await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    t1.status = TicketStatus.CANCELLED
    counter1.current_ticket_id = t1.id  # wedged: points at a cancelled ticket
    await session.commit()
    t2 = await join_queue(session, biz, svc_a.id, "Bo", None, clock)
    caplog.set_level("WARNING", logger="app.queueing.operations")
    called = await call_next(session, counter1, ACTOR, clock)
    assert called is not None and called.id == t2.id
    assert counter1.current_ticket_id == t2.id
    assert any("stale current_ticket_id" in r.message for r in caplog.records)


async def test_counter_pointing_at_other_counters_ticket_self_heals(
    session, biz, svc_a, counter1, counter2, clock
):
    t = await join_queue(session, biz, svc_a.id, "Ira", None, clock)
    await call_next(session, counter2, ACTOR, clock)
    counter1.current_ticket_id = t.id  # points at a ticket called by C2
    await session.commit()
    with pytest.raises(NoActiveTicket):
        await start_service(session, counter1, ACTOR, clock)
    assert counter1.current_ticket_id is None
    await session.refresh(counter2)
    assert counter2.current_ticket_id == t.id
