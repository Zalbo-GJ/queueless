import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import current_membership
from app.clock import Clock, business_clock, get_clock
from app.db import get_session
from app.models import Business, Counter, CounterStatus, Membership
from app.queueing import operations as ops
from app.queueing.errors import NotFound, SimulatedCounter
from app.queueing.schemas import StaffSnapshot
from app.queueing.snapshot import build_staff_snapshot
from app.realtime.broker import Publisher, get_publisher

router = APIRouter(prefix="/api/console", tags=["console"])

Action = Callable[[AsyncSession, Counter, str, Clock], Awaitable[Any]]


def _status(status: CounterStatus) -> Action:
    async def run(session: AsyncSession, counter: Counter, actor: str, clock: Clock) -> Any:
        return await ops.set_counter_status(session, counter, status, actor, clock)

    return run


async def _skip(session: AsyncSession, counter: Counter, actor: str, clock: Clock) -> Any:
    return await ops.skip(session, counter, actor, clock)


# action -> (handler, event type published afterwards)
ACTIONS: dict[str, tuple[Action, str]] = {
    "call-next": (ops.call_next, "called"),
    "start": (ops.start_service, "started"),
    "finish": (ops.finish_service, "finished"),
    "no-show": (ops.mark_no_show, "no_show"),
    "recall": (ops.recall, "recalled"),
    "skip": (_skip, "skipped"),
    "open": (_status(CounterStatus.OPEN), "counter_open"),
    "pause": (_status(CounterStatus.PAUSED), "counter_paused"),
    "close": (_status(CounterStatus.CLOSED), "counter_closed"),
}


def _simulated(biz: Business, counter: Counter) -> bool:
    """A sandbox counter the running simulator drives (not taken over by the visitor)."""
    sim = (biz.settings or {}).get("sim")
    if not biz.is_demo or not isinstance(sim, dict) or not sim.get("running"):
        return False
    return str(counter.id) not in (sim.get("taken_over") or [])


@router.get("/snapshot")
async def snapshot(
    m: Membership = Depends(current_membership),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> StaffSnapshot:
    biz = await session.get(Business, m.business_id)
    assert biz is not None
    snap = await build_staff_snapshot(session, m.business_id, business_clock(clock, biz))
    await session.commit()  # the queue row may have been created lazily
    return snap


@router.post("/counters/{counter_id}/{action}")
async def counter_action(
    counter_id: uuid.UUID,
    action: str,
    m: Membership = Depends(current_membership),
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
    publisher: Publisher = Depends(get_publisher),
) -> StaffSnapshot:
    if action not in ACTIONS:
        raise NotFound()
    counter = await session.get(Counter, counter_id)
    if counter is None or counter.business_id != m.business_id:
        raise NotFound()
    # FOR KEY SHARE before any counter lock: a demo take-over / hand-back / Run (FOR UPDATE)
    # waits for this action, a running sim tick (FOR NO KEY UPDATE) does not.
    biz = (
        await session.scalars(
            select(Business)
            .where(Business.id == counter.business_id)
            .with_for_update(read=True, key_share=True)
            .execution_options(populate_existing=True)
        )
    ).one()
    if _simulated(biz, counter):
        raise SimulatedCounter()
    clock = business_clock(clock, biz)
    handler, event_type = ACTIONS[action]
    await handler(session, counter, f"user:{m.user_id}", clock)
    snap = await build_staff_snapshot(session, m.business_id, clock)
    await session.commit()
    await publisher.queue_changed(snap.queue_id, event_type)
    return snap
