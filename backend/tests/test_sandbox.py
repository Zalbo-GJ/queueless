import uuid
from collections import Counter as Counter_
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import app.demo.sandbox as sb
from app.clock import FixedClock
from app.demo.sandbox import (
    CUSTOMERS,
    JOIN_SPAN,
    JOINS,
    SANDBOX_TTL,
    create_sandbox,
    delete_expired_sandboxes,
    sandbox_expires_at,
    sim_anchor_for,
)
from app.models import (
    Business,
    Counter,
    CounterService,
    Membership,
    Notification,
    NotificationChannel,
    NotificationKind,
    PushSubscription,
    Queue,
    QueueEvent,
    Role,
    Service,
    Ticket,
    TicketStatus,
    User,
)
from app.queueing import operations as ops
from tests.test_demo import demo_on  # noqa: F401


def test_sim_anchor_weekday() -> None:
    sat = datetime(2026, 11, 21, 15, 30, tzinfo=UTC)
    assert sim_anchor_for(sat) == datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    sun = datetime(2026, 11, 22, 1, 0, tzinfo=UTC)
    assert sim_anchor_for(sun) == datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    mon = datetime(2026, 11, 23, 23, 59, tzinfo=UTC)
    assert sim_anchor_for(mon) == datetime(2026, 11, 23, 10, 0, tzinfo=UTC)
