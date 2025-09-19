from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.hours import is_within_hours
from app.clock import Clock, business_clock, get_clock
from app.db import get_session
from app.models import Business, Service, Ticket, TicketStatus
from app.queueing.clocks import clock_for_ticket_token
from app.queueing.errors import InvalidTransition, NotFound
from app.queueing.operations import (
    cancel_by_token,
    confirm_still_coming,
    get_or_create_today_queue,
    join_queue,
)
from app.queueing.schemas import (
    BusinessPublic,
    JoinIn,
    JoinOut,
    ServiceInfo,
    TicketView,
    TravelIn,
)
from app.queueing.snapshot import demo_clock, ticket_view, typical_waits
from app.ratelimit import rate_limit
from app.realtime.broker import Publisher, get_publisher

router = APIRouter(prefix="/api/public", tags=["public"])


async def _biz_by_slug(session: AsyncSession, slug: str) -> Business:
    biz = (await session.scalars(select(Business).where(Business.slug == slug))).first()
    if biz is None:
        raise NotFound()
    return biz


@router.get("/businesses/{slug}")
async def get_business(
    slug: str,
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> BusinessPublic:
    biz = await _biz_by_slug(session, slug)
    clock = business_clock(clock, biz)
    queue = await get_or_create_today_queue(session, biz, clock)
    await session.commit()
    waits = await typical_waits(session, queue.id, clock)
    counts = {
        sid: n
        for sid, n in await session.execute(
            select(Ticket.service_id, func.count(Ticket.id))
            .where(Ticket.queue_id == queue.id, Ticket.status == TicketStatus.WAITING)
            .group_by(Ticket.service_id)
        )
    }
    services = await session.scalars(
        select(Service)
        .where(Service.business_id == biz.id, Service.is_active.is_(True))
        .order_by(Service.created_at, Service.name)
    )
    return BusinessPublic(
        name=biz.name,
        is_open=queue.is_open and is_within_hours(biz.opening_hours, biz.timezone, clock.now()),
        services=[
            ServiceInfo(
                id=s.id,
                name=s.name,
                waiting=counts.get(s.id, 0),
                typical_wait=waits.get(s.id),
            )
            for s in services
        ],
        demo=demo_clock(biz, clock),
    )


@router.post(
    "/businesses/{slug}/tickets", status_code=201, dependencies=[Depends(rate_limit("join"))]
)
async def join(
    slug: str,
    body: JoinIn,
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> JoinOut:
    biz = await _biz_by_slug(session, slug)
    clock = business_clock(clock, biz)
    ticket = await join_queue(session, biz, body.service_id, body.customer_name, body.phone, clock)
    out = JoinOut(token=ticket.token, display_code=ticket.display_code, demo=demo_clock(biz, clock))
    queue_id = ticket.queue_id
    await session.commit()
    await publisher.queue_changed(queue_id, "joined")
    return out


@router.get("/tickets/{token}")
async def get_ticket(
    token: str,
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> TicketView:
    clock = await clock_for_ticket_token(session, clock, token)
    view = await ticket_view(session, token, clock)
    ticket = (await session.scalars(select(Ticket).where(Ticket.token == token))).one()
    ticket.last_seen_at = clock.now()
    await session.commit()
    return view


@router.post("/tickets/{token}/cancel")
async def cancel(
    token: str,
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> TicketView:
    clock = await clock_for_ticket_token(session, clock, token)
    ticket = await cancel_by_token(session, token, clock)
    queue_id = ticket.queue_id
    await session.commit()
    await publisher.queue_changed(queue_id, "cancelled")
    return await ticket_view(session, token, clock)


@router.post("/tickets/{token}/still-coming")
async def still_coming(
    token: str,
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> TicketView:
    clock = await clock_for_ticket_token(session, clock, token)
    ticket = await confirm_still_coming(session, token, clock)
    queue_id = ticket.queue_id
    await session.commit()
    await publisher.queue_changed(queue_id, "still_coming_confirmed")
    return await ticket_view(session, token, clock)


@router.post("/tickets/{token}/travel")
async def set_travel(
    token: str,
    body: TravelIn,
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> TicketView:
    ticket = (
        await session.scalars(select(Ticket).where(Ticket.token == token).with_for_update())
    ).first()
    if ticket is None:
        raise NotFound()
    if ticket.status != TicketStatus.WAITING:
        raise InvalidTransition()
    ticket.travel_time_min = body.travel_time_min
    queue_id = ticket.queue_id
    clock = await clock_for_ticket_token(session, clock, token)
    await session.commit()
    await publisher.queue_changed(queue_id, "travel_set")
    return await ticket_view(session, token, clock)
