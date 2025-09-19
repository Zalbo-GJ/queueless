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
