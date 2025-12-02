"""The sandbox simulator: drives a demo business's counters through the staff operations.

One tick (every TICK_REAL_S real seconds, 30 simulated seconds) cancels due waiting tickets,
lets new customers arrive and moves each open, not-taken-over counter one step:
idle -> call next; called and start delay over (and not a no-show) -> start;
serving and duration over -> finish. No-shows are never started; the grace timer marks them.
"""

import logging
import math
import random
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import Clock
from app.models import (
    Business,
    Counter,
    CounterStatus,
    QueueEvent,
    Service,
    Ticket,
    TicketStatus,
)
from app.queueing import operations as ops
from app.queueing.errors import Conflict, QueueClosed, QueueError

log = logging.getLogger(__name__)

TICK_REAL_S = 3.0
ACTOR = "sim"

DURATION_RANGE = (0.6, 1.4)
OVERRUN_RATE = 0.07
OVERRUN_FACTOR = 2.5
START_DELAY_RANGE_S = (20.0, 90.0)
NO_SHOW_RATE = 0.08
CANCEL_RATE = 0.05
CANCEL_AFTER_RANGE_S = (5 * 60.0, 30 * 60.0)
# Fallback / floor for a service default: a deactivated or 0 s service must not finish
# instantly or cancel at once.
MIN_DEFAULT_S = 60

NAMES = [
    "Alex", "Bea", "Carlos", "Dana", "Eli", "Fatima", "George", "Hana", "Igor", "Julia",
    "Kofi", "Liam", "Maya", "Nico", "Olga", "Priya", "Quinn", "Rosa", "Sam", "Tara",
    "Umar", "Vera", "Wes", "Xenia", "Yusuf", "Zoe",
]  # fmt: skip


@dataclass(frozen=True)
class Fate:
    duration_s: float
    start_delay_s: float
    no_show: bool
    cancel_after_s: float | None


def fate(ticket_id: uuid.UUID, default_duration_s: int) -> Fate:
    """The deterministic fate of a ticket (same id, same fate). Draws in a fixed order."""
    rng = random.Random(ticket_id.int)
    duration = default_duration_s * rng.uniform(*DURATION_RANGE)
    if rng.random() < OVERRUN_RATE:
        duration *= OVERRUN_FACTOR
    start_delay = rng.uniform(*START_DELAY_RANGE_S)
    no_show = rng.random() < NO_SHOW_RATE
    cancel = rng.random() < CANCEL_RATE
    cancel_after = rng.uniform(*CANCEL_AFTER_RANGE_S)  # always drawn: keeps the stream stable
    return Fate(duration, start_delay, no_show, cancel_after if cancel else None)


def arrivals(rng: random.Random, tick_s: float = 30.0, rate_per_min: float = 0.3) -> int:
    """Poisson-distributed number of arrivals in one tick of `tick_s` simulated seconds."""
    limit = math.exp(-rate_per_min * tick_s / 60.0)
    k, p = 0, rng.random()
    while p > limit:
        k += 1
        p *= rng.random()
    return k
