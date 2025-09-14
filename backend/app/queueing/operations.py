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
