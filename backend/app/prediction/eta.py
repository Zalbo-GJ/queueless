from dataclasses import dataclass
from datetime import datetime, timedelta
from math import sqrt
from uuid import UUID

from app.prediction.estimator import ServiceStats

Z_80 = 1.28
BUSY_FLOOR = timedelta(seconds=60)


@dataclass
class CounterState:
    id: UUID
    service_ids: frozenset[UUID]
    is_open: bool
    busy_service_id: UUID | None
    busy_since: datetime | None  # started_at (serving) or called_at (called)


@dataclass
class WaitingTicket:
    id: UUID
    service_id: UUID
    position_key: float


@dataclass
class TicketEta:
    ticket_id: UUID
    position: int
    p10_s: float
    p50_s: float
    p90_s: float
    predicted_call_at: datetime


@dataclass
class _Slot:
    id: UUID
    service_ids: frozenset[UUID]
    free_at: datetime
    var: float


def predict_queue(
    now: datetime,
    counters: list[CounterState],
    waiting: list[WaitingTicket],
    stats: dict[UUID, ServiceStats],
) -> dict[UUID, TicketEta | None]:
    slots: list[_Slot] = []
    for c in counters:
        if not c.is_open:
            continue
        if c.busy_service_id is not None:
            s = stats[c.busy_service_id]
            since = c.busy_since if c.busy_since is not None else now
            free_at = max(since + timedelta(seconds=s.mean_s), now + BUSY_FLOOR)
            var = s.std_s**2
        else:
            free_at, var = now, 0.0
        slots.append(_Slot(c.id, c.service_ids, free_at, var))

    raw: dict[UUID, tuple[float, float, float, datetime, float]] = {}
    result: dict[UUID, TicketEta | None] = {}
    for t in sorted(waiting, key=lambda w: w.position_key):
        eligible = [s for s in slots if t.service_id in s.service_ids]
        if not eligible:
            result[t.id] = None
            continue
        st = stats[t.service_id]
        slot = min(eligible, key=lambda s: (s.free_at, s.id))
        p50 = (slot.free_at - now).total_seconds()
        sd = sqrt(slot.var)
        raw[t.id] = (
            max(0.0, p50 - Z_80 * sd),
            p50,
            p50 + Z_80 * sd,
            slot.free_at,
            t.position_key,
        )
        slot.free_at += timedelta(seconds=st.mean_s)
        slot.var += st.std_s**2

    order = sorted(raw, key=lambda tid: (raw[tid][3], raw[tid][4]))
    for pos, tid in enumerate(order, start=1):
        p10, p50, p90, at, _ = raw[tid]
        result[tid] = TicketEta(tid, pos, p10, p50, p90, at)
    return result


def leave_at(eta: TicketEta, travel_time_min: int, buffer_min: int) -> datetime:
    """When a customer `travel_time_min` away should leave to arrive `buffer_min` early."""
    return eta.predicted_call_at - timedelta(minutes=travel_time_min + buffer_min)
