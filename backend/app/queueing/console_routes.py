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
