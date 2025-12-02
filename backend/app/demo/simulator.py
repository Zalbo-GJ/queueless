"""The sandbox simulator: drives a demo business's counters through the staff operations.

One tick (every TICK_REAL_S real seconds, 30 simulated seconds) cancels due waiting tickets,
lets new customers arrive and moves each open, not-taken-over counter one step:
idle -> call next; called and start delay over (and not a no-show) -> start;
serving and duration over -> finish. No-shows are never started; the grace timer marks them.
"""

import logging
import math
import random
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import Clock
from app.models import (
    Business,
    Counter,
    CounterStatus,
    QueueEvent,
    Service,
    Ticket,
    TicketStatus,
)
from app.queueing import operations as ops
from app.queueing.errors import Conflict, QueueClosed, QueueError

log = logging.getLogger(__name__)

TICK_REAL_S = 3.0
ACTOR = "sim"

DURATION_RANGE = (0.6, 1.4)
OVERRUN_RATE = 0.07
OVERRUN_FACTOR = 2.5
START_DELAY_RANGE_S = (20.0, 90.0)
NO_SHOW_RATE = 0.08
CANCEL_RATE = 0.05
CANCEL_AFTER_RANGE_S = (5 * 60.0, 30 * 60.0)
# Fallback / floor for a service default: a deactivated or 0 s service must not finish
# instantly or cancel at once.
MIN_DEFAULT_S = 60

NAMES = [
    "Alex", "Bea", "Carlos", "Dana", "Eli", "Fatima", "George", "Hana", "Igor", "Julia",
    "Kofi", "Liam", "Maya", "Nico", "Olga", "Priya", "Quinn", "Rosa", "Sam", "Tara",
    "Umar", "Vera", "Wes", "Xenia", "Yusuf", "Zoe",
]  # fmt: skip


@dataclass(frozen=True)
class Fate:
    duration_s: float
    start_delay_s: float
    no_show: bool
    cancel_after_s: float | None


def fate(ticket_id: uuid.UUID, default_duration_s: int) -> Fate:
    """The deterministic fate of a ticket (same id, same fate). Draws in a fixed order."""
    rng = random.Random(ticket_id.int)
    duration = default_duration_s * rng.uniform(*DURATION_RANGE)
    if rng.random() < OVERRUN_RATE:
        duration *= OVERRUN_FACTOR
    start_delay = rng.uniform(*START_DELAY_RANGE_S)
    no_show = rng.random() < NO_SHOW_RATE
    cancel = rng.random() < CANCEL_RATE
    cancel_after = rng.uniform(*CANCEL_AFTER_RANGE_S)  # always drawn: keeps the stream stable
    return Fate(duration, start_delay, no_show, cancel_after if cancel else None)


def arrivals(rng: random.Random, tick_s: float = 30.0, rate_per_min: float = 0.3) -> int:
    """Poisson-distributed number of arrivals in one tick of `tick_s` simulated seconds."""
    limit = math.exp(-rate_per_min * tick_s / 60.0)
    k, p = 0, rng.random()
    while p > limit:
        k += 1
        p *= rng.random()
    return k


async def run_tick(
    session: AsyncSession, biz: Business, clock: Clock, rng: random.Random, first: bool = False
) -> list[tuple[uuid.UUID, str]]:
    """One simulator step on `biz` at the business (simulated) clock. Does not commit.

    Each operation runs in its own savepoint: a QueueError (e.g. a visitor acted on the same
    ticket or counter concurrently) rolls back only that step and the tick carries on.
    Returns the (queue_id, event_type) pairs to publish after commit.

    `first` (the tick right after Run) always brings at least one walk-in, so pressing Run
    visibly changes the queue at once instead of waiting on the first Poisson arrival.
    """
    pairs: list[tuple[uuid.UUID, str]] = []
    now = clock.now()
    # A rolled-back savepoint expires ORM state (lazy loads are not allowed under asyncio),
    # so everything used across steps is captured as plain values first.
    biz_id = biz.id
    taken_over = set((biz.settings.get("sim") or {}).get("taken_over") or [])
    queue_id = (await ops.get_or_create_today_queue(session, biz, clock)).id
    services = (
        await session.execute(
            select(Service.id, Service.default_duration_s, Service.is_active)
            .where(Service.business_id == biz_id)
            .order_by(Service.prefix)
        )
    ).all()
    defaults: dict[uuid.UUID, int] = {sid: d for sid, d, _ in services}
    service_ids = [sid for sid, _, active in services if active]
    # Only tickets the simulator created (sandbox start, arrivals) may no-show or cancel; a
    # visitor's own ticket is still called, started and finished on its fate's timings.
    sim_tickets: set[uuid.UUID] = set(
        await session.scalars(
            select(QueueEvent.ticket_id).where(
                QueueEvent.queue_id == queue_id,
                QueueEvent.type == "joined",
                QueueEvent.actor == ACTOR,
                QueueEvent.ticket_id.is_not(None),
            )
        )
    )

    # 1. cancellations of waiting tickets whose patience ran out
    waiting = (
        await session.execute(
            select(Ticket.token, Ticket.id, Ticket.service_id, Ticket.joined_at)
            .where(Ticket.queue_id == queue_id, Ticket.status == TicketStatus.WAITING)
            .order_by(Ticket.position_key)
        )
    ).all()
    for token, tid, sid, joined_at in waiting:
        if tid not in sim_tickets:
            continue
        after = fate(tid, _default(defaults, sid)).cancel_after_s
        if after is None or (now - joined_at).total_seconds() < after:
            continue
        try:
            async with session.begin_nested():
                await ops.cancel_by_token(session, token, clock, ACTOR)
        except QueueError as exc:
            log.info("sim: cancel of ticket %s skipped (%s)", tid, exc.code)
            continue
        pairs.append((queue_id, "cancelled"))

    # 2. arrivals
    count = arrivals(rng)
    for _ in range(max(count, 1) if first else count):
        if not service_ids:
            break
        sid = rng.choice(service_ids)
        name = rng.choice(NAMES)
        try:
            async with session.begin_nested():
                await ops.join_queue(session, biz, sid, name, None, clock, actor=ACTOR)
        except QueueClosed:
            break
        except QueueError as exc:
            log.info("sim: arrival skipped (%s)", exc.code)
            await session.refresh(biz)
            continue
        pairs.append((queue_id, "joined"))

    # 3. counters, in a fixed order (by name) so lock order is stable across ticks
    counter_ids = (
        await session.scalars(
            select(Counter.id)
            .where(Counter.business_id == biz_id, Counter.status == CounterStatus.OPEN)
            .order_by(Counter.name, Counter.id)
        )
    ).all()
    for cid in counter_ids:
        if str(cid) in taken_over:
            continue
        counter = await session.get(Counter, cid, populate_existing=True)
        if counter is None or counter.status != CounterStatus.OPEN:
            continue
        try:
            async with session.begin_nested():
                event = await _step(session, counter, clock, defaults, sim_tickets)
        except QueueError as exc:
            log.info("sim: counter %s skipped this tick (%s)", cid, exc.code)
            continue
        if event is not None:
            pairs.append((queue_id, event))
    return pairs


def _default(defaults: dict[uuid.UUID, int], service_id: uuid.UUID) -> int:
    return max(MIN_DEFAULT_S, defaults.get(service_id, MIN_DEFAULT_S))


async def _step(
    session: AsyncSession,
    counter: Counter,
    clock: Clock,
    defaults: dict[uuid.UUID, int],
    sim_tickets: set[uuid.UUID],
) -> str | None:
    """Move one counter one step; returns the event type, or None if nothing was due.

    The counter is locked first (the order staff operations use), so the ticket whose fate
    is evaluated is still the counter's current ticket when Start / Finish runs.
    """
    counter = await ops._lock_counter(session, counter)
    if counter.current_ticket_id is None:
        called = await ops.call_next(session, counter, ACTOR, clock)
        return None if called is None else "called"
    ticket = await session.get(Ticket, counter.current_ticket_id, populate_existing=True)
    if ticket is None:
        return None
    f = fate(ticket.id, _default(defaults, ticket.service_id))
    now = clock.now()
    if ticket.status == TicketStatus.CALLED and ticket.called_at is not None:
        no_show = f.no_show and ticket.id in sim_tickets
        if no_show or (now - ticket.called_at).total_seconds() < f.start_delay_s:
            return None
        await _expect_current(session, counter, ticket.id)
        await ops.start_service(session, counter, ACTOR, clock)
        return "started"
    if ticket.status == TicketStatus.SERVING and ticket.started_at is not None:
        if (now - ticket.started_at).total_seconds() < f.duration_s:
            return None
        await _expect_current(session, counter, ticket.id)
        await ops.finish_service(session, counter, ACTOR, clock)
        return "finished"
    return None


async def _expect_current(session: AsyncSession, counter: Counter, ticket_id: uuid.UUID) -> None:
    """Re-check under the counter lock that the evaluated ticket is still current."""
    locked = await ops._lock_counter(session, counter)
    if locked.current_ticket_id != ticket_id:
        raise Conflict("sim_stale_ticket")
