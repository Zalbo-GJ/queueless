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


async def load_prediction(
    session: AsyncSession, queue_id: uuid.UUID, clock: Clock
) -> dict[uuid.UUID, TicketEta | None]:
    states, waiting, stats = await _load_inputs(session, queue_id)
    return predict_queue(clock.now(), states, waiting, stats)


async def typical_waits(
    session: AsyncSession, queue_id: uuid.UUID, clock: Clock
) -> dict[uuid.UUID, EtaOut | None]:
    """The ETA range a ticket joining each service right now would get (None: no counter)."""
    states, waiting, stats = await _load_inputs(session, queue_id)
    last_key = max((w.position_key for w in waiting), default=0.0) + 1.0
    out: dict[uuid.UUID, EtaOut | None] = {}
    for sid in stats:
        probe = WaitingTicket(uuid.uuid4(), sid, last_key)
        out[sid] = eta_out(predict_queue(clock.now(), states, [*waiting, probe], stats)[probe.id])
    return out


def minutes(seconds: float) -> int:
    return max(0, round(seconds / 60))


def eta_out(eta: TicketEta | None) -> EtaOut | None:
    if eta is None:
        return None
    return EtaOut(
        position=eta.position,
        p10_min=minutes(eta.p10_s),
        p50_min=minutes(eta.p50_s),
        p90_min=minutes(eta.p90_s),
    )


def demo_clock(biz: Business, clock: Clock) -> DemoClock | None:
    """The public `demo` field: None unless `biz` is a sandbox; `clock` is its business clock."""
    sim = (biz.settings or {}).get("sim")
    if not biz.is_demo or not isinstance(sim, dict):
        return None
    return DemoClock(sim_now=clock.now(), scale=sim["scale"])


async def ticket_view(session: AsyncSession, token: str, clock: Clock) -> TicketView:
    ticket = (await session.scalars(select(Ticket).where(Ticket.token == token))).first()
    if ticket is None:
        raise NotFound()
    queue = await session.get(Queue, ticket.queue_id)
    assert queue is not None
    biz = await session.get(Business, queue.business_id)
    assert biz is not None
    svc = await session.get(Service, ticket.service_id)
    assert svc is not None
    eta: EtaOut | None = None
    leave: datetime | None = None
    if ticket.status == TicketStatus.WAITING:
        raw = (await load_prediction(session, queue.id, clock)).get(ticket.id)
        eta = eta_out(raw)
        if raw is not None and ticket.travel_time_min is not None:
            leave = leave_at(raw, ticket.travel_time_min, setting(biz, "leave_buffer_min"))
    counter_name: str | None = None
    if ticket.status in (TicketStatus.CALLED, TicketStatus.SERVING) and ticket.counter_id:
        counter = await session.get(Counter, ticket.counter_id)
        counter_name = counter.name if counter else None
    feed = await session.scalars(
        select(Notification)
        .where(
            Notification.ticket_id == ticket.id, Notification.channel == NotificationChannel.IN_APP
        )
        .order_by(Notification.created_at.desc(), Notification.id)
        .limit(20)
    )
    return TicketView(
        display_code=ticket.display_code,
        service_name=svc.name,
        status=ticket.status,
        position=eta.position if eta else None,
        eta=eta,
        counter_name=counter_name,
        queue_open=queue.is_open and is_within_hours(biz.opening_hours, biz.timezone, clock.now()),
        notifications=[
            NotificationOut(kind=n.kind.value, text=n.text, at=n.created_at) for n in feed
        ],
        travel_time_min=ticket.travel_time_min,
        leave_at=leave,
        still_coming_pending=ticket.status == TicketStatus.WAITING
        and ticket.still_coming_requested_at is not None,
        demo=demo_clock(biz, clock),
    )


async def build_public_snapshot(
    session: AsyncSession, queue_id: uuid.UUID, clock: Clock
) -> PublicSnapshot:
    queue = await session.get(Queue, queue_id)
    assert queue is not None
    biz = await session.get(Business, queue.business_id)
    assert biz is not None
    rows = await session.execute(
        select(Counter.name, Ticket.display_code)
        .join(Ticket, Ticket.id == Counter.current_ticket_id)
        .where(
            Counter.business_id == queue.business_id,
            Ticket.status.in_([TicketStatus.CALLED, TicketStatus.SERVING]),
        )
        .order_by(Counter.name)
    )
    counts = await session.execute(
        select(Service.name, func.count(Ticket.id))
        .join(Ticket, Ticket.service_id == Service.id)
        .where(Ticket.queue_id == queue_id, Ticket.status == TicketStatus.WAITING)
        .group_by(Service.name)
    )
    return PublicSnapshot(
        queue_id=queue_id,
        is_open=queue.is_open,
        now_serving=[NowServing(counter_name=n, display_code=c) for n, c in rows],
        waiting_count_by_service={name: n for name, n in counts},
        generated_at=clock.now(),
        demo=demo_clock(biz, clock),
    )


def _row(t: Ticket, eta: TicketEta | None) -> TicketRow:
    e = eta_out(eta)
    return TicketRow(
        id=t.id,
        display_code=t.display_code,
        service_id=t.service_id,
        customer_name=t.customer_name,
        status=t.status,
        position=e.position if e else None,
        eta=e,
        joined_at=t.joined_at,
        called_at=t.called_at,
        skip_count=t.skip_count,
    )


async def build_staff_snapshot(
    session: AsyncSession, business_id: uuid.UUID, clock: Clock
) -> StaffSnapshot:
    from app.queueing.operations import get_or_create_today_queue

    biz = await session.get(Business, business_id)
    assert biz is not None
    queue = await get_or_create_today_queue(session, biz, clock)
    prediction = await load_prediction(session, queue.id, clock)
    counters = list(
        await session.scalars(
            select(Counter).where(Counter.business_id == business_id).order_by(Counter.name)
        )
    )
    svc_ids: dict[uuid.UUID, list[uuid.UUID]] = {c.id: [] for c in counters}
    for cid, sid in await session.execute(
        select(CounterService.counter_id, CounterService.service_id).where(
            CounterService.counter_id.in_(list(svc_ids))
        )
    ):
        svc_ids[cid].append(sid)
    current_ids = [c.current_ticket_id for c in counters if c.current_ticket_id]
    current: dict[uuid.UUID, Ticket] = {}
    if current_ids:
        current = {
            t.id: t for t in await session.scalars(select(Ticket).where(Ticket.id.in_(current_ids)))
        }
    waiting = await session.scalars(
        select(Ticket)
        .where(Ticket.queue_id == queue.id, Ticket.status == TicketStatus.WAITING)
        .order_by(Ticket.position_key)
    )
    return StaffSnapshot(
        queue_id=queue.id,
        is_open=queue.is_open,
        counters=[
            CounterRow(
                id=c.id,
                name=c.name,
                status=c.status,
                service_ids=sorted(svc_ids[c.id], key=str),
                current=_row(current[c.current_ticket_id], None)
                if c.current_ticket_id in current
                else None,
            )
            for c in counters
        ],
        waiting=[_row(t, prediction.get(t.id)) for t in waiting],
        grace_period_s=setting(biz, "grace_period_s"),
        generated_at=clock.now(),
    )
