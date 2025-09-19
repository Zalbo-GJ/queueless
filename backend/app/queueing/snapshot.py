import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.hours import is_within_hours
from app.business.schemas import setting
from app.clock import Clock
from app.models import (
    Business,
    Counter,
    CounterService,
    CounterStatus,
    Notification,
    NotificationChannel,
    Queue,
    Service,
    Ticket,
    TicketStatus,
)
from app.prediction.estimator import ServiceStats, service_stats
from app.prediction.eta import CounterState, TicketEta, WaitingTicket, leave_at, predict_queue
from app.queueing.errors import NotFound
from app.queueing.schemas import (
    CounterRow,
    DemoClock,
    EtaOut,
    NotificationOut,
    NowServing,
    PublicSnapshot,
    StaffSnapshot,
    TicketRow,
    TicketView,
)


async def _load_inputs(
    session: AsyncSession, queue_id: uuid.UUID
) -> tuple[list[CounterState], list[WaitingTicket], dict[uuid.UUID, ServiceStats]]:
    queue = await session.get(Queue, queue_id)
    assert queue is not None
    biz_id = queue.business_id

    counters = list(await session.scalars(select(Counter).where(Counter.business_id == biz_id)))
    svc_ids: dict[uuid.UUID, set[uuid.UUID]] = {c.id: set() for c in counters}
    rows = await session.execute(
        select(CounterService.counter_id, CounterService.service_id).where(
            CounterService.counter_id.in_(list(svc_ids))
        )
    )
    for cid, sid in rows:
        svc_ids[cid].add(sid)

    current_ids = [c.current_ticket_id for c in counters if c.current_ticket_id is not None]
    current: dict[uuid.UUID, Ticket] = {}
    if current_ids:
        current = {
            t.id: t for t in await session.scalars(select(Ticket).where(Ticket.id.in_(current_ids)))
        }

    states: list[CounterState] = []
    for c in counters:
        t = current.get(c.current_ticket_id) if c.current_ticket_id else None
        busy_service = busy_since = None
        if t is not None:
            busy_service = t.service_id
            busy_since = t.started_at if t.status == TicketStatus.SERVING else t.called_at
        states.append(
            CounterState(
                id=c.id,
                service_ids=frozenset(svc_ids[c.id]),
                is_open=c.status == CounterStatus.OPEN,
                busy_service_id=busy_service,
                busy_since=busy_since,
            )
        )

    waiting = [
        WaitingTicket(t.id, t.service_id, t.position_key)
        for t in await session.scalars(
            select(Ticket)
            .where(Ticket.queue_id == queue_id, Ticket.status == TicketStatus.WAITING)
            .order_by(Ticket.position_key)
        )
    ]

    stats: dict[uuid.UUID, ServiceStats] = {
        s.id: service_stats(s.default_duration_s, s.ewma_mean_s, s.ewma_var_s, s.completions_count)
        for s in await session.scalars(select(Service).where(Service.business_id == biz_id))
    }
    return states, waiting, stats
