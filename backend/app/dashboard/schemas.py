from __future__ import annotations

import uuid
from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class KpisOut(BaseModel):
    tickets: int
    served: int
    avg_wait_s: float | None
    p90_wait_s: float | None
    no_show_rate: float | None
    cancel_rate: float | None
    mae_s: float | None
    within_range_pct: float | None


class ServiceRowOut(BaseModel):
    service_id: uuid.UUID
    name: str
    tickets: int
    served: int
    avg_wait_s: float | None
    avg_service_s: float | None


class StaffRowOut(BaseModel):
    user_id: uuid.UUID
    email: str
    served: int
    avg_service_s: float | None


class QueueSlotOut(BaseModel):
    time: str
    waiting: float


class AccuracyPointOut(BaseModel):
    predicted_s: float
    actual_s: float
    within: bool


class AccuracyOut(BaseModel):
    points: list[AccuracyPointOut]
    mae_s: float | None
    within_range_pct: float | None


class DashboardOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: date = Field(serialization_alias="from")
    to: date
    timezone: str
    kpis: KpisOut
    services: list[ServiceRowOut]
    staff: list[StaffRowOut]
    queue_length: list[QueueSlotOut]
    served_per_hour: list[int]
    accuracy: AccuracyOut
