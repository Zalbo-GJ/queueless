import asyncio
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_owner
from app.business.hours import local_date
from app.clock import Clock, business_clock, get_clock
from app.dashboard.metrics import compute_dashboard
from app.dashboard.queries import load_ticket_facts
from app.dashboard.schemas import (
    AccuracyOut,
    AccuracyPointOut,
    DashboardOut,
    KpisOut,
    QueueSlotOut,
    ServiceRowOut,
    StaffRowOut,
)
from app.db import get_session
from app.models import Business, Membership, Service, User

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

MAX_DAYS = 31


@router.get("", response_model=DashboardOut, response_model_by_alias=True)
async def get_dashboard(
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: Annotated[date | None, Query()] = None,
    m: Membership = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> DashboardOut:
    biz = await session.get(Business, m.business_id)
    assert biz is not None
    now = business_clock(clock, biz).now()
    today = local_date(biz.timezone, now)
    start, end = from_ or today, to or today
    if end < start:
        raise HTTPException(422, "invalid_range")
    n_days = (end - start).days + 1
    if n_days > MAX_DAYS:
        raise HTTPException(422, "range_too_long")
    days = [start + timedelta(days=i) for i in range(n_days)]

    facts = await load_ticket_facts(session, biz.id, start, end)
    # Pure CPU work over plain frozen dataclasses (no session, no ORM objects): run it off the
    # event loop so a large range never stalls other tenants' requests and sockets.
    data = await asyncio.to_thread(compute_dashboard, facts, biz.timezone, days, now)

    service_ids = {r.service_id for r in data.services}
    names = (
        dict(
            (
                await session.execute(
                    select(Service.id, Service.name).where(
                        Service.business_id == biz.id, Service.id.in_(service_ids)
                    )
                )
            ).all()
        )
        if service_ids
        else {}
    )
    user_ids = {r.user_id for r in data.staff}
    emails = (
        dict(
            (
                await session.execute(
                    select(User.id, User.email)
                    .join(Membership, Membership.user_id == User.id)
                    .where(Membership.business_id == biz.id, User.id.in_(user_ids))
                )
            ).all()
        )
        if user_ids
        else {}
    )

    k, a = data.kpis, data.accuracy
    return DashboardOut(
        from_=start,
        to=end,
        timezone=biz.timezone,
        kpis=KpisOut(
            tickets=k.tickets,
            served=k.served,
            avg_wait_s=k.avg_wait_s,
            p90_wait_s=k.p90_wait_s,
            no_show_rate=k.no_show_rate,
            cancel_rate=k.cancel_rate,
            mae_s=a.mae_s,
            within_range_pct=a.within_range_pct,
        ),
        services=[
            ServiceRowOut(
                service_id=r.service_id,
                name=names.get(r.service_id, ""),
                tickets=r.tickets,
                served=r.served,
                avg_wait_s=r.avg_wait_s,
                avg_service_s=r.avg_service_s,
            )
            for r in data.services
        ],
        staff=[
            StaffRowOut(
                user_id=r.user_id,
                email=emails.get(r.user_id, ""),
                served=r.served,
                avg_service_s=r.avg_service_s,
            )
            for r in data.staff
        ],
        queue_length=[QueueSlotOut(time=s.time, waiting=s.waiting) for s in data.queue_length],
        served_per_hour=data.served_per_hour,
        accuracy=AccuracyOut(
            points=[
                AccuracyPointOut(predicted_s=p, actual_s=act, within=w) for p, act, w in a.points
            ],
            mae_s=a.mae_s,
            within_range_pct=a.within_range_pct,
        ),
    )
