"""/api/demo: the sandbox visitor's controls (Run / Pause, take over / hand back a counter).

Only these routes change settings["sim"] (PATCH /api/business strips it). Every mutation
locks the business row FOR UPDATE first, without holding any counter lock, so it serializes
with a running sim_tick (which holds the row FOR NO KEY UPDATE) and with console actions
(FOR KEY SHARE) without lock-order inversions.
"""

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import current_membership
from app.clock import Clock, business_clock, get_clock
from app.db import get_session
from app.demo.sandbox import sandbox_expires_at
from app.models import Business, Counter, Membership
from app.queueing.errors import NotFound
from app.timers.scheduler import Scheduler, get_scheduler

router = APIRouter(prefix="/api/demo", tags=["demo"])


class DemoCounter(BaseModel):
    id: uuid.UUID
    name: str


class DemoState(BaseModel):
    sim_now: datetime
    scale: int
    running: bool
    taken_over: list[uuid.UUID]
    expires_at: datetime  # real time
    counters: list[DemoCounter]


class SimulationIn(BaseModel):
    running: bool


def _sim(biz: Business | None) -> dict[str, Any]:
    sim = None if biz is None else (biz.settings or {}).get("sim")
    if biz is None or not biz.is_demo or not isinstance(sim, dict):
        raise NotFound()
    return sim


async def _sandbox(session: AsyncSession, m: Membership, *, lock: bool = False) -> Business:
    """The member's business, which must be a sandbox (else 404); locked FOR UPDATE if asked."""
    stmt = select(Business).where(Business.id == m.business_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    biz = (await session.scalars(stmt)).first()
    _sim(biz)
    assert biz is not None
    return biz


def _set_sim(biz: Business, **changes: Any) -> None:
    # a reassigned dict, so SQLAlchemy sees the JSON column change
    biz.settings = {**biz.settings, "sim": {**biz.settings["sim"], **changes}}


async def _state(session: AsyncSession, biz: Business, base: Clock) -> DemoState:
    sim = _sim(biz)
    counters = await session.scalars(
        select(Counter).where(Counter.business_id == biz.id).order_by(Counter.name, Counter.id)
    )
    return DemoState(
        sim_now=business_clock(base, biz).now(),
        scale=sim["scale"],
        running=bool(sim.get("running")),
        taken_over=[uuid.UUID(c) for c in sim.get("taken_over") or []],
        expires_at=sandbox_expires_at(biz),
        counters=[DemoCounter(id=c.id, name=c.name) for c in counters],
    )


async def _own_counter(session: AsyncSession, biz: Business, counter_id: uuid.UUID) -> Counter:
    counter = await session.get(Counter, counter_id)
    if counter is None or counter.business_id != biz.id:
        raise NotFound()
    return counter


@router.get("/state")
async def state(
    m: Membership = Depends(current_membership),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> DemoState:
    biz = await _sandbox(session, m)
    return await _state(session, biz, clock)


@router.post("/simulation")
async def set_simulation(
    body: SimulationIn,
    m: Membership = Depends(current_membership),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    scheduler: Scheduler = Depends(get_scheduler),
) -> DemoState:
    biz = await _sandbox(session, m, lock=True)
    sim = _sim(biz)
    start: int | None = None
    if body.running and not sim.get("running"):
        start = int(sim.get("generation") or 0) + 1
        _set_sim(biz, running=True, generation=start)
    elif not body.running and sim.get("running"):
        _set_sim(biz, running=False)
    # starting while running (or pausing while paused) changes nothing: no second chain
    out = await _state(session, biz, clock)
    if start is not None:
        # Enqueue before the commit, still holding the row FOR UPDATE: the first tick blocks
        # on its FOR NO KEY UPDATE until we commit (and ends if the commit fails, seeing the
        # old generation). If the enqueue raises, nothing is stored: running stays false and
        # the visitor can simply press Run again.
        bid = str(biz.id)
        try:
            await scheduler.enqueue("sim_tick", bid, str(start), job_id=f"sim:{bid}:{start}:0")
        except Exception:
            await session.rollback()
            raise
    await session.commit()
    return out


@router.post("/counters/{counter_id}/takeover")
async def takeover(
    counter_id: uuid.UUID,
    m: Membership = Depends(current_membership),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> DemoState:
    biz = await _sandbox(session, m, lock=True)
    counter = await _own_counter(session, biz, counter_id)
    taken = list(_sim(biz).get("taken_over") or [])
    if str(counter.id) not in taken:
        _set_sim(biz, taken_over=[*taken, str(counter.id)])
    out = await _state(session, biz, clock)
    await session.commit()
    return out


@router.post("/counters/{counter_id}/handback")
async def handback(
    counter_id: uuid.UUID,
    m: Membership = Depends(current_membership),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> DemoState:
    biz = await _sandbox(session, m, lock=True)
    counter = await _own_counter(session, biz, counter_id)
    taken = list(_sim(biz).get("taken_over") or [])
    if str(counter.id) in taken:  # a counter that isn't taken over: no-op
        _set_sim(biz, taken_over=[c for c in taken if c != str(counter.id)])
    out = await _state(session, biz, clock)
    await session.commit()
    return out
