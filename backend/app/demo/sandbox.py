"""The demo sandbox: "Demo City Service Center" on a 10x simulated clock, mid-morning and busy."""

import asyncio
import hashlib
import hmac
import logging
import secrets
import uuid
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.routes import _unique_slug
from app.auth.security import hash_password
from app.business.schemas import DEFAULT_SETTINGS
from app.clock import Clock, FixedClock, business_clock, sim_settings
from app.demo.history import seed_history
from app.models import (
    Business,
    Counter,
    CounterService,
    CounterStatus,
    Membership,
    Notification,
    NotificationChannel,
    NotificationKind,
    NotificationStatus,
    Queue,
    QueueEvent,
    Role,
    Service,
    Ticket,
    TicketCounter,
    TicketStatus,
    User,
)
from app.notifications.messages import message
from app.prediction.estimator import ServiceStats
from app.prediction.eta import CounterState, predict_queue
from app.queueing import operations as ops
from app.queueing.ordering import display_code, key_for_join
from app.queueing.snapshot import _load_inputs as load_inputs

log = logging.getLogger(__name__)

DEMO_EMAIL_DOMAIN = "@demo.queueless.invalid"
SANDBOX_NAME = "Demo City Service Center"
SANDBOX_TIMEZONE = "UTC"
SANDBOX_SCALE = 10
SANDBOX_TTL = timedelta(minutes=60)
SIM_START = time(10, 0)
HOURS: dict[str, Any] = {
    d: [["08:00", "22:00"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
}
# (name, prefix, minutes)
SERVICES = [("Driving licence", "D", 12), ("Passports", "P", 18), ("General enquiries", "G", 6)]
# counter name -> indexes into SERVICES
COUNTERS = [("Counter 1", (0, 1, 2)), ("Counter 2", (0, 2)), ("Counter 3", (1, 2))]
# 15 joins (service index per customer); 3 get called, 12 stay waiting. Every service has
# several tickets, so each counter always finds an eligible one.
JOINS = [0, 1, 2, 2, 0, 1, 2, 0, 2, 1, 2, 0, 1, 2, 2]
CUSTOMERS = [
    "Ana", "Ben", "Cleo", "Dev", "Ema", "Finn", "Gia", "Hugo",
    "Ivy", "Jon", "Kai", "Lena", "Mira", "Noah", "Omar",
]  # fmt: skip
JOIN_SPAN = timedelta(minutes=30)  # joins are spread over the 30 sim minutes before 10:00


def sim_anchor_for(real_now: datetime) -> datetime:
    """10:00 UTC on the most recent weekday on or before the real UTC date."""
    day = real_now.astimezone(UTC).date()
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return datetime.combine(day, SIM_START, tzinfo=UTC)
