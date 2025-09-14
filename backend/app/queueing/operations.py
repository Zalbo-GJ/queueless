import logging
import secrets
import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.hours import is_within_hours, local_date
from app.clock import Clock, business_clock
from app.models import (
    Business,
    Counter,
    CounterService,
    CounterStatus,
    NotificationKind,
    Queue,
    Service,
    Ticket,
    TicketStatus,
)
from app.notifications.messages import message
from app.notifications.notify import notify
from app.prediction.estimator import update_ewma
from app.queueing.errors import (
    Conflict,
    CounterBusy,
    CounterNotOpen,
    InvalidTransition,
    NoActiveTicket,
    NotFound,
    QueueClosed,
)
from app.queueing.events import record_event
from app.queueing.numbering import next_ticket_number
from app.queueing.ordering import display_code, key_between, key_for_join
from app.queueing.snapshot import load_prediction

log = logging.getLogger(__name__)

DEFAULT_SKIP_PLACES = 3
CANCEL_ATTEMPTS = 3


async def get_or_create_today_queue(session: AsyncSession, biz: Business, clock: Clock) -> Queue:
    today = local_date(biz.timezone, clock.now())
    await session.execute(
        insert(Queue)
        .values(
            id=uuid.uuid4(), business_id=biz.id, date=today, is_open=True, created_at=clock.now()
        )
        .on_conflict_do_nothing(index_elements=[Queue.business_id, Queue.date])
    )
    return (
        await session.execute(
            select(Queue)
            .where(Queue.business_id == biz.id, Queue.date == today)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def join_queue(
    session: AsyncSession,
    biz: Business,
    service_id: uuid.UUID,
    customer_name: str,
    phone: str | None,
    clock: Clock,
    actor: str = "customer",
) -> Ticket:
    svc = await session.get(Service, service_id)
    if svc is None or svc.business_id != biz.id or not svc.is_active:
        raise NotFound()
    now = clock.now()
    queue = await get_or_create_today_queue(session, biz, clock)
    if not queue.is_open or not is_within_hours(biz.opening_hours, biz.timezone, now):
        raise QueueClosed()
    number = await next_ticket_number(session, queue.id, svc.id)
    ticket = Ticket(
        queue_id=queue.id,
        service_id=svc.id,
        number=number,
        display_code=display_code(svc.prefix, number),
        token=secrets.token_urlsafe(16),
        customer_name=customer_name,
        phone=phone,
        status=TicketStatus.WAITING,
        position_key=key_for_join(now),
        joined_at=now,
        skip_count=0,
    )
    session.add(ticket)
    await session.flush()
    eta = (await load_prediction(session, queue.id, clock)).get(ticket.id)
    if eta is not None:
        ticket.predicted_wait_s = eta.p50_s
        ticket.predicted_p10_s = eta.p10_s
        ticket.predicted_p90_s = eta.p90_s
    await record_event(session, queue.id, ticket.id, "joined", actor, at=clock.now())
    await notify(
        session,
        ticket,
        NotificationKind.JOINED,
        "joined",
        message(NotificationKind.JOINED, service=svc.name, code=ticket.display_code),
        now,
    )
    return ticket


# ---- counter helpers ----


async def _lock_counter(session: AsyncSession, counter: Counter) -> Counter:
    locked = (
        await session.execute(
            select(Counter)
            .where(Counter.id == counter.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    await _heal_current_ticket(session, locked)
    return locked


async def _heal_current_ticket(session: AsyncSession, counter: Counter) -> None:
    """Clear a current_ticket_id that no longer points at this counter's active ticket.

    Caller holds the counter lock, so nothing can make that ticket active *here* meanwhile.
    """
    if counter.current_ticket_id is None:
        return
    ticket = (
        await session.execute(
            select(Ticket)
            .where(Ticket.id == counter.current_ticket_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if (
        ticket is not None
        and ticket.status in (TicketStatus.CALLED, TicketStatus.SERVING)
        and ticket.counter_id == counter.id
    ):
        return
    log.warning(
        "counter %s had stale current_ticket_id %s (status=%s); clearing it",
        counter.id,
        counter.current_ticket_id,
        None if ticket is None else ticket.status.value,
    )
    counter.current_ticket_id = None
    await session.flush()


async def _queue_for(session: AsyncSession, counter: Counter, clock: Clock) -> Queue:
    biz = await session.get(Business, counter.business_id)
    assert biz is not None
    return await get_or_create_today_queue(session, biz, clock)


async def _active_ticket(session: AsyncSession, counter: Counter) -> Ticket:
    if counter.current_ticket_id is None:
        raise NoActiveTicket()
    ticket = await session.get(Ticket, counter.current_ticket_id, with_for_update=True)
    if ticket is None:
        raise NoActiveTicket()
    return ticket


def _user_id(actor: str) -> uuid.UUID | None:
    if actor.startswith("user:"):
        try:
            return uuid.UUID(actor[5:])
        except ValueError:
            return None
    return None


async def call_next(
    session: AsyncSession, counter: Counter, actor: str, clock: Clock
) -> Ticket | None:
    counter = await _lock_counter(session, counter)
    if counter.status != CounterStatus.OPEN:
        raise CounterNotOpen()
    if counter.current_ticket_id is not None:
        raise CounterBusy()
    queue = await _queue_for(session, counter, clock)
    service_ids = select(CounterService.service_id).where(CounterService.counter_id == counter.id)
    ticket = (
        await session.execute(
            select(Ticket)
            .where(
                Ticket.queue_id == queue.id,
                Ticket.status == TicketStatus.WAITING,
                Ticket.service_id.in_(service_ids),
            )
            .order_by(Ticket.position_key)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
    ).scalar_one_or_none()
    if ticket is None:
        return None
    ticket.status = TicketStatus.CALLED
    called_at = clock.now()
    ticket.called_at = called_at
    ticket.counter_id = counter.id
    # Being called supersedes any pending "Still coming?" check; a stale request must not
    # survive a later Skip and fire a miss on the waiting-again ticket.
    ticket.still_coming_requested_at = None
    counter.current_ticket_id = ticket.id
    await session.flush()
    await record_event(
        session,
        queue.id,
        ticket.id,
        "called",
        actor,
        payload={"counter_id": str(counter.id)},
        at=clock.now(),
    )
    await notify(
        session,
        ticket,
        NotificationKind.YOUR_TURN,
        f"turn:{called_at.isoformat()}",
        message(NotificationKind.YOUR_TURN, counter=counter.name),
        called_at,
    )
    return ticket


async def start_service(
    session: AsyncSession, counter: Counter, actor: str, clock: Clock
) -> Ticket:
    counter = await _lock_counter(session, counter)
    ticket = await _active_ticket(session, counter)
    if ticket.status != TicketStatus.CALLED:
        raise InvalidTransition()
    ticket.status = TicketStatus.SERVING
    ticket.started_at = clock.now()
    ticket.served_by_user_id = _user_id(actor)
    await session.flush()
    await record_event(session, ticket.queue_id, ticket.id, "started", actor, at=clock.now())
    return ticket


async def finish_service(
    session: AsyncSession, counter: Counter, actor: str, clock: Clock
) -> Ticket:
    counter = await _lock_counter(session, counter)
    ticket = await _active_ticket(session, counter)
    if ticket.status != TicketStatus.SERVING or ticket.started_at is None:
        raise InvalidTransition()
    now = clock.now()
    ticket.status = TicketStatus.DONE
    ticket.finished_at = now
    counter.current_ticket_id = None
    duration = max(0.0, (now - ticket.started_at).total_seconds())
    svc = await session.get(Service, ticket.service_id, with_for_update=True)
    assert svc is not None
    svc.ewma_mean_s, svc.ewma_var_s, svc.completions_count = update_ewma(
        svc.ewma_mean_s, svc.ewma_var_s, svc.completions_count, duration
    )
    await session.flush()
    await record_event(
        session,
        ticket.queue_id,
        ticket.id,
        "finished",
        actor,
        payload={"duration_s": duration},
        at=clock.now(),
    )
    return ticket


async def mark_no_show(session: AsyncSession, counter: Counter, actor: str, clock: Clock) -> Ticket:
    counter = await _lock_counter(session, counter)
    ticket = await _active_ticket(session, counter)
    if ticket.status != TicketStatus.CALLED:
        raise InvalidTransition()
    ticket.status = TicketStatus.NO_SHOW
    ticket.finished_at = clock.now()
    counter.current_ticket_id = None
    await session.flush()
    await record_event(session, ticket.queue_id, ticket.id, "no_show", actor, at=clock.now())
    await notify(
        session,
        ticket,
        NotificationKind.NO_SHOW,
        "no_show",
        message(NotificationKind.NO_SHOW),
        clock.now(),
    )
    return ticket


async def recall(session: AsyncSession, counter: Counter, actor: str, clock: Clock) -> Ticket:
    counter = await _lock_counter(session, counter)
    ticket = await _active_ticket(session, counter)
    if ticket.status != TicketStatus.CALLED:
        raise InvalidTransition()
    now = clock.now()
    await record_event(session, ticket.queue_id, ticket.id, "recalled", actor, at=now)
    # Re-notify the customer; the grace period is not restarted (called_at is kept).
    await notify(
        session,
        ticket,
        NotificationKind.YOUR_TURN,
        f"recall:{now.isoformat()}",
        message(NotificationKind.YOUR_TURN, counter=counter.name),
        now,
    )
    return ticket


async def skip(
    session: AsyncSession,
    counter: Counter,
    actor: str,
    clock: Clock,
    places: int | None = None,
) -> Ticket:
    counter = await _lock_counter(session, counter)
    ticket = await _active_ticket(session, counter)
    if ticket.status != TicketStatus.CALLED:
        raise InvalidTransition()
    if places is None:
        biz = await session.get(Business, counter.business_id)
        assert biz is not None
        places = int(biz.settings.get("skip_places", DEFAULT_SKIP_PLACES))
    ticket.status = TicketStatus.WAITING
    ticket.skip_count += 1
    ticket.counter_id = None
    ticket.called_at = None
    counter.current_ticket_id = None
    await move_back(session, ticket, places, actor, clock, event="skipped")
    return ticket


async def move_back(
    session: AsyncSession,
    ticket: Ticket,
    places: int,
    actor: str,
    clock: Clock,
    *,
    event: str = "moved_back",
) -> int:
    """Reposition `ticket` up to `places` places back among the waiting tickets of its service.

    Shared by staff Skip and the still-coming miss. Returns the number of places actually
    moved: min(places, waiting same-service tickets behind it). Flushes and records `event`;
    the caller holds the ticket lock and commits.
    """
    places = max(1, places)
    keys = list(
        await session.scalars(
            select(Ticket.position_key)
            .where(
                Ticket.queue_id == ticket.queue_id,
                Ticket.service_id == ticket.service_id,
                Ticket.status == TicketStatus.WAITING,
                Ticket.id != ticket.id,
            )
            .order_by(Ticket.position_key)
        )
    )
    ahead = sum(1 for k in keys if k < ticket.position_key)
    moved = min(places, len(keys) - ahead)
    if moved > 0:
        target = ahead + moved
        before = keys[target - 1]
        after = keys[target] if len(keys) > target else None
        ticket.position_key = key_between(before, after)
    await session.flush()
    await record_event(
        session,
        ticket.queue_id,
        ticket.id,
        event,
        actor,
        payload={"places": moved},
        at=clock.now(),
    )
    return moved


async def confirm_still_coming(session: AsyncSession, token: str, clock: Clock) -> Ticket:
    """Customer answered "Still coming?": mark seen and clear any pending check.

    Locks the ticket so a confirm racing still_coming_timeout is serialized. Also allowed after
    a timeout already moved the ticket back — it then only refreshes last_seen_at.
    """
    ticket = (
        await session.execute(
            select(Ticket)
            .where(Ticket.token == token)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if ticket is None:
        raise NotFound()
    if ticket.status != TicketStatus.WAITING:
        raise InvalidTransition()
    ticket.last_seen_at = clock.now()
    ticket.still_coming_requested_at = None
    await session.flush()
    return ticket


async def _peek_ticket(session: AsyncSession, token: str) -> Any:
    return (
        await session.execute(
            select(Ticket.id, Ticket.counter_id, Ticket.status).where(Ticket.token == token)
        )
    ).one_or_none()


async def _try_cancel(
    session: AsyncSession, token: str, clock: Clock, actor: str = "customer"
) -> Ticket | None:
    """One attempt; returns None if the peek went stale before the locks were taken."""
    # Lock order must match counter operations: counter first, then ticket.
    peek = await _peek_ticket(session, token)
    if peek is None:
        raise NotFound()
    counter: Counter | None = None
    if peek.status == TicketStatus.CALLED and peek.counter_id is not None:
        counter = (
            await session.execute(
                select(Counter)
                .where(Counter.id == peek.counter_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
    ticket = (
        await session.execute(
            select(Ticket)
            .where(Ticket.id == peek.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    if ticket.status == TicketStatus.CALLED and ticket.counter_id != (
        counter.id if counter is not None else None
    ):
        return None  # called/re-called by another counter after the peek: retry
    if ticket.status not in (TicketStatus.WAITING, TicketStatus.CALLED):
        raise InvalidTransition()
    if counter is not None and counter.current_ticket_id == ticket.id:
        counter.current_ticket_id = None
    ticket.status = TicketStatus.CANCELLED
    ticket.cancelled_at = clock.now()
    await session.flush()
    await record_event(session, ticket.queue_id, ticket.id, "cancelled", actor, at=clock.now())
    return ticket


async def cancel_by_token(
    session: AsyncSession, token: str, clock: Clock, actor: str = "customer"
) -> Ticket:
    for _ in range(CANCEL_ATTEMPTS):
        savepoint = await session.begin_nested()
        try:
            ticket = await _try_cancel(session, token, clock, actor)
        except BaseException:
            await savepoint.rollback()
            raise
        if ticket is not None:
            await savepoint.commit()
            return ticket
        # Rolling back the savepoint releases the (wrong) counter lock before retrying.
        await savepoint.rollback()
    raise Conflict("try_again")


async def set_counter_status(
    session: AsyncSession,
    counter: Counter,
    status: CounterStatus,
    actor: str,
    clock: Clock,
) -> Counter:
    counter = await _lock_counter(session, counter)
    if status != CounterStatus.OPEN and counter.current_ticket_id is not None:
        current = await session.get(Ticket, counter.current_ticket_id)
        if current is not None and current.status == TicketStatus.SERVING:
            raise CounterBusy()
    counter.status = status
    await session.flush()
    queue = await _queue_for(session, counter, clock)
    await record_event(
        session,
        queue.id,
        None,
        f"counter_{status.value}",
        actor,
        payload={"counter_id": str(counter.id)},
        at=clock.now(),
    )
    return counter


async def close_and_cancel(session: AsyncSession, biz: Business, actor: str, clock: Clock) -> int:
    """Close today's queue and cancel every waiting ticket; called/serving tickets stay.

    Only ticket rows are locked (no counter locks), so this can't deadlock with call_next,
    which locks counter then ticket with SKIP LOCKED.
    """
    queue = await get_or_create_today_queue(session, biz, clock)
    queue.is_open = False
    now = clock.now()
    tickets = (
        (
            await session.execute(
                select(Ticket)
                .where(Ticket.queue_id == queue.id, Ticket.status == TicketStatus.WAITING)
                .order_by(Ticket.position_key)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    text = message(NotificationKind.CANCELLED_BY_BUSINESS, business=biz.name)
    for ticket in tickets:
        ticket.status = TicketStatus.CANCELLED
        ticket.cancelled_at = now
        await session.flush()
        await record_event(
            session, queue.id, ticket.id, "cancelled", actor, at=now, payload={"by": "business"}
        )
        await notify(
            session,
            ticket,
            NotificationKind.CANCELLED_BY_BUSINESS,
            "cancelled_by_business",
            text,
            now,
        )
    return len(tickets)


async def expire_stale(session: AsyncSession, clock: Clock) -> list[uuid.UUID]:
    """Expire open tickets of queues dated before the business-local today. Returns queue ids.

    Each queue is judged by its own business's clock (a sandbox lives on simulated time).
    """
    rows = (
        await session.execute(
            select(Queue.id, Queue.date, Business)
            .join(Business, Business.id == Queue.business_id)
            .where(
                select(Ticket.id)
                .where(
                    Ticket.queue_id == Queue.id,
                    Ticket.status.in_(
                        [TicketStatus.WAITING, TicketStatus.CALLED, TicketStatus.SERVING]
                    ),
                )
                .exists()
            )
        )
    ).all()
    affected: list[uuid.UUID] = []
    for qid, qdate, biz in rows:
        try:
            now = business_clock(clock, biz).now()
            today = local_date(biz.timezone, now)
        except Exception:  # one bad business must not stop expiry for everyone
            log.exception("expire_stale: skipping queue %s of business %s", qid, biz.id)
            continue
        if qdate >= today:
            continue
        open_statuses = [TicketStatus.WAITING, TicketStatus.CALLED, TicketStatus.SERVING]
        open_ids = select(Ticket.id).where(Ticket.queue_id == qid, Ticket.status.in_(open_statuses))
        # Lock order must match staff operations: counters first (by id), then tickets.
        await session.execute(
            select(Counter.id)
            .where(Counter.current_ticket_id.in_(open_ids))
            .order_by(Counter.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        # Re-check after locking: staff may have finished/cancelled tickets meanwhile.
        tickets = (
            (
                await session.execute(
                    select(Ticket)
                    .where(Ticket.queue_id == qid, Ticket.status.in_(open_statuses))
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            )
            .scalars()
            .all()
        )
        if not tickets:
            continue
        ids = [t.id for t in tickets]
        await session.execute(
            update(Counter).where(Counter.current_ticket_id.in_(ids)).values(current_ticket_id=None)
        )
        for ticket in tickets:
            ticket.status = TicketStatus.EXPIRED
            ticket.finished_at = now
            await session.flush()
            await record_event(session, qid, ticket.id, "expired", "system", at=now)
        affected.append(qid)
    return affected


__all__ = [
    "call_next",
    "close_and_cancel",
    "expire_stale",
    "cancel_by_token",
    "confirm_still_coming",
    "finish_service",
    "get_or_create_today_queue",
    "join_queue",
    "mark_no_show",
    "move_back",
    "recall",
    "set_counter_status",
    "skip",
    "start_service",
]
