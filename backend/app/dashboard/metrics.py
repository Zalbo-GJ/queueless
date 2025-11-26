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


def _staff(facts: list[TicketFacts]) -> list[StaffRow]:
    groups: dict[UUID, list[TicketFacts]] = defaultdict(list)
    for f in facts:
        if f.status == TicketStatus.DONE and f.served_by_user_id is not None:
            groups[f.served_by_user_id].append(f)
    rows = [
        StaffRow(user_id=uid, served=len(g), avg_service_s=_mean(_service_times(g)))
        for uid, g in groups.items()
    ]
    rows.sort(key=lambda r: r.served, reverse=True)
    return rows


def _accuracy(facts: list[TicketFacts]) -> Accuracy:
    eligible = sorted(
        (f for f in facts if _wait(f) is not None and f.predicted_wait_s is not None),
        key=lambda f: f.joined_at,
    )
    if not eligible:
        return Accuracy(points=[], mae_s=None, within_range_pct=None)

    def within(f: TicketFacts, actual: float) -> bool | None:
        if f.predicted_p10_s is None or f.predicted_p90_s is None:
            return None
        return f.predicted_p10_s <= actual <= f.predicted_p90_s

    errors: list[float] = []
    ranged: list[bool] = []
    points: list[tuple[float, float, bool]] = []
    for f in eligible:
        actual = _wait(f)
        assert actual is not None and f.predicted_wait_s is not None
        errors.append(abs(actual - f.predicted_wait_s))
        w = within(f, actual)
        if w is not None:
            ranged.append(w)
        points.append((f.predicted_wait_s, actual, bool(w)))
    return Accuracy(
        points=points[-MAX_POINTS:],
        mae_s=sum(errors) / len(errors),
        within_range_pct=100 * sum(ranged) / len(ranged) if ranged else None,
    )


def _served_per_hour(facts: list[TicketFacts], zone: ZoneInfo) -> list[int]:
    buckets = [0] * 24
    for f in facts:
        if f.status == TicketStatus.DONE and f.finished_at is not None:
            buckets[f.finished_at.astimezone(zone).hour] += 1
    return buckets


def _slot_instants(day: date, zone: ZoneInfo) -> list[tuple[str, datetime]]:
    """Every 15-minute mark of a local day, as (label, aware datetime)."""
    out = []
    for i in range(24 * 60 // SLOT_MINUTES):
        h, m = divmod(i * SLOT_MINUTES, 60)
        local = datetime.combine(day, time(h, m), tzinfo=zone)
        out.append((f"{h:02d}:{m:02d}", local))
    return out


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)


def _us(at: datetime) -> int:
    """Exact integer microseconds since the epoch (cheap to compare, no tz math)."""
    return (at - _EPOCH) // _MICROSECOND


def _queue_length(
    facts: list[TicketFacts], zone: ZoneInfo, days: list[date], now: datetime
) -> list[QueueSlot]:
    """Waiting count at each slot instant via a sorted sweep: O((n + slots) log n).

    A ticket waits on [joined_at, end) where end = first of (first call, cancel, finish);
    an open-ended interval waits forever. Intervals with end <= start are empty and dropped,
    so for every kept interval `end <= instant` implies `start <= instant`, and the count at
    an instant is simply #(starts <= instant) - #(ends <= instant).
    """
    if not facts or not days:
        return []
    starts: list[int] = []
    ends: list[int] = []
    for f in facts:
        closers = [t for t in (f.first_called_at, f.cancelled_at, f.finished_at) if t]
        end = min(closers) if closers else None
        if end is not None and end <= f.joined_at:
            continue
        starts.append(_us(f.joined_at))
        if end is not None:
            ends.append(_us(end))
    starts.sort()
    ends.sort()

    totals = [0] * (24 * 60 // SLOT_MINUTES)
    labels = [lbl for lbl, _ in _slot_instants(days[0], zone)]
    now_us = _us(now)
    for day in days:
        for idx, (_, local) in enumerate(_slot_instants(day, zone)):
            instant = _us(local)
            if instant > now_us:
                break
            totals[idx] += bisect_right(starts, instant) - bisect_right(ends, instant)
    avg = [t / len(days) for t in totals]
    first = next((i for i, v in enumerate(avg) if v), None)
    if first is None:
        return []
    last = max(i for i, v in enumerate(avg) if v)
    return [QueueSlot(time=labels[i], waiting=float(avg[i])) for i in range(first, last + 1)]


def compute_dashboard(
    facts: list[TicketFacts], tz: str, days: list[date], now: datetime
) -> DashboardData:
    zone = ZoneInfo(tz)
    return DashboardData(
        kpis=_kpis(facts),
        services=_services(facts),
        staff=_staff(facts),
        queue_length=_queue_length(facts, zone, days, now),
        served_per_hour=_served_per_hour(facts, zone),
        accuracy=_accuracy(facts),
    )


__all__ = [
    "Accuracy",
    "DashboardData",
    "Kpis",
    "QueueSlot",
    "ServiceRow",
    "StaffRow",
    "TicketFacts",
    "compute_dashboard",
]
