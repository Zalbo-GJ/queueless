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
