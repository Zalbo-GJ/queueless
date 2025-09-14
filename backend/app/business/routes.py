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


# ---- services ----


async def _get_service(session: AsyncSession, m: Membership, service_id: uuid.UUID) -> Service:
    svc = await session.get(Service, service_id)
    if svc is None or svc.business_id != m.business_id:
        raise HTTPException(404, "not_found")
    return svc


async def _prefix_taken(
    session: AsyncSession, business_id: uuid.UUID, prefix: str, exclude: uuid.UUID | None = None
) -> bool:
    q = select(Service.id).where(Service.business_id == business_id, Service.prefix == prefix)
    if exclude is not None:
        q = q.where(Service.id != exclude)
    return await session.scalar(q.limit(1)) is not None


@router.get("/services", response_model=list[ServiceOut])
async def list_services(
    m: Membership = Depends(require_owner), session: AsyncSession = Depends(get_session)
) -> list[Service]:
    rows = await session.scalars(
        select(Service).where(Service.business_id == m.business_id).order_by(Service.created_at)
    )
    return list(rows)


@router.post("/services", response_model=ServiceOut, status_code=201)
async def create_service(
    body: ServiceIn,
    m: Membership = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> Service:
    if await _prefix_taken(session, m.business_id, body.prefix):
        raise HTTPException(409, "prefix_taken")
    svc = Service(business_id=m.business_id, **body.model_dump())
    session.add(svc)
    queue_id = await _today_queue_id(session, m, clock)
    await session.commit()
    await publisher.queue_changed(queue_id, CONFIG_CHANGED)
    return svc


@router.patch("/services/{service_id}", response_model=ServiceOut)
async def patch_service(
    service_id: uuid.UUID,
    body: ServicePatch,
    m: Membership = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> Service:
    svc = await _get_service(session, m, service_id)
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    if "prefix" in data and await _prefix_taken(session, m.business_id, data["prefix"], svc.id):
        raise HTTPException(409, "prefix_taken")
    for k, v in data.items():
        setattr(svc, k, v)
    queue_id = await _today_queue_id(session, m, clock)
    await session.commit()
    await publisher.queue_changed(queue_id, CONFIG_CHANGED)
    return svc


@router.delete("/services/{service_id}", response_model=ServiceOut)
async def delete_service(
    service_id: uuid.UUID,
    m: Membership = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> Service:
    svc = await _get_service(session, m, service_id)
    svc.is_active = False
    queue_id = await _today_queue_id(session, m, clock)
    await session.commit()
    await publisher.queue_changed(queue_id, CONFIG_CHANGED)
    return svc


# ---- counters ----


async def _check_services(
    session: AsyncSession, m: Membership, service_ids: list[uuid.UUID]
) -> list[uuid.UUID]:
    ids = list(dict.fromkeys(service_ids))
    if ids:
        found = set(
            await session.scalars(
                select(Service.id).where(Service.business_id == m.business_id, Service.id.in_(ids))
            )
        )
        if found != set(ids):
            raise HTTPException(422, "invalid_service_ids")
    return ids


async def _service_ids(
    session: AsyncSession, counter_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    out: dict[uuid.UUID, list[uuid.UUID]] = {cid: [] for cid in counter_ids}
    if counter_ids:
        rows = await session.execute(
            select(CounterService.counter_id, CounterService.service_id)
            .where(CounterService.counter_id.in_(counter_ids))
            .order_by(CounterService.service_id)
        )
        for cid, sid in rows:
            out[cid].append(sid)
    return out


def _counter_out(c: Counter, service_ids: list[uuid.UUID]) -> CounterOut:
    return CounterOut(id=c.id, name=c.name, status=c.status.value, service_ids=service_ids)


async def _get_counter(session: AsyncSession, m: Membership, counter_id: uuid.UUID) -> Counter:
    c = await session.get(Counter, counter_id)
    if c is None or c.business_id != m.business_id:
        raise HTTPException(404, "not_found")
    return c


@router.get("/counters", response_model=list[CounterOut])
async def list_counters(
    m: Membership = Depends(require_owner), session: AsyncSession = Depends(get_session)
) -> list[CounterOut]:
    counters = list(
        await session.scalars(
            select(Counter).where(Counter.business_id == m.business_id).order_by(Counter.created_at)
        )
    )
    sids = await _service_ids(session, [c.id for c in counters])
    return [_counter_out(c, sids[c.id]) for c in counters]


@router.post("/counters", response_model=CounterOut, status_code=201)
async def create_counter(
    body: CounterIn,
    m: Membership = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> CounterOut:
    ids = await _check_services(session, m, body.service_ids)
    c = Counter(business_id=m.business_id, name=body.name)
    session.add(c)
    await session.flush()
    session.add_all(CounterService(counter_id=c.id, service_id=s) for s in ids)
    queue_id = await _today_queue_id(session, m, clock)
    await session.commit()
    await publisher.queue_changed(queue_id, CONFIG_CHANGED)
    return _counter_out(c, sorted(ids))


@router.patch("/counters/{counter_id}", response_model=CounterOut)
async def patch_counter(
    counter_id: uuid.UUID,
    body: CounterPatch,
    m: Membership = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> CounterOut:
    c = await _get_counter(session, m, counter_id)
    if body.name is not None:
        c.name = body.name
    if body.service_ids is not None:
        ids = await _check_services(session, m, body.service_ids)
        existing = list(
            await session.scalars(select(CounterService).where(CounterService.counter_id == c.id))
        )
        for cs in existing:
            if cs.service_id not in ids:
                await session.delete(cs)
        have = {cs.service_id for cs in existing}
        session.add_all(CounterService(counter_id=c.id, service_id=s) for s in ids if s not in have)
    queue_id = await _today_queue_id(session, m, clock)
    await session.commit()
    await publisher.queue_changed(queue_id, CONFIG_CHANGED)
    return _counter_out(c, sorted((await _service_ids(session, [c.id]))[c.id]))


@router.delete("/counters/{counter_id}")
async def delete_counter(
    counter_id: uuid.UUID,
    m: Membership = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> dict[str, bool]:
    c = await _get_counter(session, m, counter_id)
    queue_id = await _today_queue_id(session, m, clock)
    try:
        await session.delete(c)
        await session.commit()
    except IntegrityError:  # counter referenced by tickets
        await session.rollback()
        raise HTTPException(409, "counter_in_use") from None
    await publisher.queue_changed(queue_id, CONFIG_CHANGED)
    return {"ok": True}


# ---- staff ----


@router.get("/staff", response_model=list[StaffOut])
async def list_staff(
    m: Membership = Depends(require_owner), session: AsyncSession = Depends(get_session)
) -> list[StaffOut]:
    rows = await session.execute(
        select(User, Membership)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.business_id == m.business_id)
        .order_by(Membership.created_at)
    )
    return [
        StaffOut(
            user_id=u.id,
            email=u.email,
            role=mem.role.value,
            must_change_password=u.must_change_password,
        )
        for u, mem in rows
    ]


@router.post("/staff", response_model=StaffOut, status_code=201)
async def create_staff(
    body: StaffIn,
    m: Membership = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
) -> StaffOut:
    email = body.email.strip().lower()
    if await session.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "email_taken")
    user = User(
        email=email, password_hash=hash_password(body.temp_password), must_change_password=True
    )
    session.add(user)
    try:
        await session.flush()
        session.add(Membership(user_id=user.id, business_id=m.business_id, role=Role.STAFF))
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "email_taken") from None
    return StaffOut(user_id=user.id, email=email, role="staff", must_change_password=True)


# ---- queue open/close ----


async def _set_open(
    session: AsyncSession, m: Membership, clock: Clock, publisher: Publisher, is_open: bool
) -> dict[str, Any]:
    biz = await _business(session, m)
    q = await get_or_create_today_queue(session, biz, business_clock(clock, biz))
    q.is_open = is_open
    out = {"date": q.date.isoformat(), "is_open": q.is_open}
    queue_id = q.id
    await session.commit()
    await publisher.queue_changed(queue_id, "queue_open" if is_open else "queue_closed")
    return out


@router.post("/queue/open")
async def open_queue(
    m: Membership = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> dict[str, Any]:
    return await _set_open(session, m, clock, publisher, True)


@router.post("/queue/close")
async def close_queue(
    m: Membership = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> dict[str, Any]:
    return await _set_open(session, m, clock, publisher, False)


@router.post("/queue/close-and-cancel")
async def close_and_cancel_queue(
    m: Membership = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> dict[str, Any]:
    biz = await _business(session, m)
    clock = business_clock(clock, biz)
    queue = await get_or_create_today_queue(session, biz, clock)
    queue_id = queue.id
    cancelled = await close_and_cancel(session, biz, f"user:{m.user_id}", clock)
    await session.commit()
    await publisher.queue_changed(queue_id, "queue_closed")
    return {"is_open": False, "cancelled": cancelled}
