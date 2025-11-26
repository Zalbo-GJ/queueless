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


@dataclass(frozen=True)
class DashboardData:
    kpis: Kpis
    services: list[ServiceRow]
    staff: list[StaffRow]
    queue_length: list[QueueSlot]
    served_per_hour: list[int]
    accuracy: Accuracy


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _wait(f: TicketFacts) -> float | None:
    if f.first_called_at is None:
        return None
    return max(0.0, (f.first_called_at - f.joined_at).total_seconds())


def _service_time(f: TicketFacts) -> float | None:
    if f.status != TicketStatus.DONE or f.started_at is None or f.finished_at is None:
        return None
    return (f.finished_at - f.started_at).total_seconds()


def _waits(facts: list[TicketFacts]) -> list[float]:
    return [w for f in facts if (w := _wait(f)) is not None]


def _service_times(facts: list[TicketFacts]) -> list[float]:
    return [s for f in facts if (s := _service_time(f)) is not None]


def _p90(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(0.9 * len(ordered)) - 1]


def _kpis(facts: list[TicketFacts]) -> Kpis:
    done = sum(1 for f in facts if f.status == TicketStatus.DONE)
    no_show = sum(1 for f in facts if f.status == TicketStatus.NO_SHOW)
    cancelled = sum(1 for f in facts if f.status == TicketStatus.CANCELLED)
    waits = _waits(facts)
    return Kpis(
        tickets=len(facts),
        served=done,
        avg_wait_s=_mean(waits),
        p90_wait_s=_p90(waits),
        no_show_rate=no_show / (done + no_show) if done + no_show else None,
        cancel_rate=cancelled / len(facts) if facts else None,
    )


def _services(facts: list[TicketFacts]) -> list[ServiceRow]:
    groups: dict[UUID, list[TicketFacts]] = defaultdict(list)
    for f in facts:
        groups[f.service_id].append(f)
    return [
        ServiceRow(
            service_id=sid,
            tickets=len(g),
            served=sum(1 for f in g if f.status == TicketStatus.DONE),
            avg_wait_s=_mean(_waits(g)),
            avg_service_s=_mean(_service_times(g)),
        )
        for sid, g in groups.items()
    ]
