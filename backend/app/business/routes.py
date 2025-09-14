import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_owner
from app.auth.security import hash_password
from app.business.schemas import (
    BusinessPatch,
    CounterIn,
    CounterOut,
    CounterPatch,
    ServiceIn,
    ServiceOut,
    ServicePatch,
    StaffIn,
    StaffOut,
)
from app.clock import Clock, business_clock, get_clock
from app.db import get_session
from app.models import (
    Business,
    Counter,
    CounterService,
    Membership,
    Role,
    Service,
    User,
)
from app.queueing.operations import close_and_cancel, get_or_create_today_queue
from app.realtime.broker import Publisher, get_publisher

router = APIRouter(prefix="/api/business", tags=["business"])


async def _business(session: AsyncSession, m: Membership) -> Business:
    biz = await session.get(Business, m.business_id)
    assert biz is not None
    return biz


async def _today_queue_id(session: AsyncSession, m: Membership, clock: Clock) -> uuid.UUID:
    """Today's (business-local) queue, created if missing; call before commit."""
    biz = await _business(session, m)
    return (await get_or_create_today_queue(session, biz, business_clock(clock, biz))).id


CONFIG_CHANGED = "config_changed"


def _biz_out(b: Business) -> dict[str, Any]:
    return {
        "id": str(b.id),
        "slug": b.slug,
        "name": b.name,
        "timezone": b.timezone,
        "opening_hours": b.opening_hours,
        "settings": b.settings,
    }


@router.get("")
async def get_business(
    m: Membership = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> dict[str, Any]:
    biz = await _business(session, m)
    queue = await get_or_create_today_queue(session, biz, business_clock(clock, biz))
    out = {**_biz_out(biz), "queue_is_open": queue.is_open}
    await session.commit()
    return out


@router.patch("")
async def patch_business(
    body: BusinessPatch,
    m: Membership = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> dict[str, Any]:
    # Locked (and re-read) before merging: the whole settings JSON is rewritten, so an
    # unlocked read could undo a concurrent demo Run / Pause / take-over of settings["sim"].
    biz = await session.get(Business, m.business_id, with_for_update=True, populate_existing=True)
    assert biz is not None
    if body.name is not None:
        biz.name = body.name
    if body.timezone is not None:
        biz.timezone = body.timezone
    if body.opening_hours is not None:
        biz.opening_hours = body.opening_hours
    if body.settings is not None:
        # "sim" belongs to the sandbox machinery: never writable through the API
        incoming = {k: v for k, v in body.settings.items() if k != "sim"}
        biz.settings = {**biz.settings, **incoming}
    queue_id = await _today_queue_id(session, m, clock)  # after a timezone change, too
    await session.commit()
    await publisher.queue_changed(queue_id, CONFIG_CHANGED)
    return _biz_out(biz)
