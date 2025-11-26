"""Pure dashboard metrics computed from plain ticket facts (no DB, no clock)."""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from app.models import TicketStatus

SLOT_MINUTES = 15
MAX_POINTS = 500


@dataclass(frozen=True)
class TicketFacts:
    id: UUID
    service_id: UUID
    status: TicketStatus
    joined_at: datetime
    first_called_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    cancelled_at: datetime | None
    served_by_user_id: UUID | None
    predicted_p10_s: float | None
    predicted_wait_s: float | None
    predicted_p90_s: float | None


@dataclass(frozen=True)
class Kpis:
    tickets: int
    served: int
    avg_wait_s: float | None
    p90_wait_s: float | None
    no_show_rate: float | None  # 0-1
    cancel_rate: float | None  # 0-1


@dataclass(frozen=True)
class ServiceRow:
    service_id: UUID
    tickets: int
    served: int
    avg_wait_s: float | None
    avg_service_s: float | None


@dataclass(frozen=True)
class StaffRow:
    user_id: UUID
    served: int
    avg_service_s: float | None


@dataclass(frozen=True)
class QueueSlot:
    time: str
    waiting: float


@dataclass(frozen=True)
class Accuracy:
    points: list[tuple[float, float, bool]]  # predicted_s, actual_s, within
    mae_s: float | None
    within_range_pct: float | None  # 0-100
