import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.models import CounterStatus, TicketStatus


class EtaOut(BaseModel):
    position: int
    p10_min: int
    p50_min: int
    p90_min: int


class DemoClock(BaseModel):
    """A sandbox's simulated clock, so the client can tick it: sim_now advances scale x."""

    sim_now: datetime
    scale: int


class NotificationOut(BaseModel):
    kind: str
    text: str
    at: datetime


class TicketView(BaseModel):
    display_code: str
    service_name: str
    status: TicketStatus
    position: int | None
    eta: EtaOut | None
    counter_name: str | None
    queue_open: bool
    notifications: list[NotificationOut] = []
    travel_time_min: int | None = None
    leave_at: datetime | None = None  # only while waiting, with a known ETA and travel time
    still_coming_pending: bool = False  # a "Still coming?" check awaits the customer's reply
    demo: DemoClock | None = None  # set only for a sandbox business


class NowServing(BaseModel):
    counter_name: str
    display_code: str


class PublicSnapshot(BaseModel):
    queue_id: uuid.UUID
    is_open: bool
    now_serving: list[NowServing]
    waiting_count_by_service: dict[str, int]
    generated_at: datetime
    demo: DemoClock | None = None


class TicketRow(BaseModel):
    id: uuid.UUID
    display_code: str
    service_id: uuid.UUID
    customer_name: str
    status: TicketStatus
    position: int | None
    eta: EtaOut | None
    joined_at: datetime
    called_at: datetime | None
    skip_count: int


class CounterRow(BaseModel):
    id: uuid.UUID
    name: str
    status: CounterStatus
    service_ids: list[uuid.UUID]
    current: TicketRow | None


class StaffSnapshot(BaseModel):
    queue_id: uuid.UUID
    is_open: bool
    counters: list[CounterRow]
    waiting: list[TicketRow]
    grace_period_s: int
    generated_at: datetime


class ServiceInfo(BaseModel):
    id: uuid.UUID
    name: str
    waiting: int
    typical_wait: EtaOut | None  # range a ticket joining this service now would get


class BusinessPublic(BaseModel):
    name: str
    is_open: bool
    services: list[ServiceInfo]
    demo: DemoClock | None = None


class JoinIn(BaseModel):
    service_id: uuid.UUID
    customer_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)
    ]
    phone: str | None = Field(default=None, max_length=32)


class JoinOut(BaseModel):
    token: str
    display_code: str
    demo: DemoClock | None = None


class TravelIn(BaseModel):
    travel_time_min: int = Field(ge=0, le=240, strict=True)
