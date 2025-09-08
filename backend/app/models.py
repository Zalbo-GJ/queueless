import enum
import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy import (
    text as sa_text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class TicketStatus(enum.StrEnum):
    WAITING = "waiting"
    CALLED = "called"
    SERVING = "serving"
    DONE = "done"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"
    EXPIRED = "expired"


class CounterStatus(enum.StrEnum):
    OPEN = "open"
    PAUSED = "paused"
    CLOSED = "closed"


class Role(enum.StrEnum):
    OWNER = "owner"
    STAFF = "staff"


class NotificationKind(enum.StrEnum):
    JOINED = "joined"
    ALMOST = "almost"
    LEAVE_NOW = "leave_now"
    YOUR_TURN = "your_turn"
    STILL_COMING = "still_coming"
    MOVED_BACK = "moved_back"
    NO_SHOW = "no_show"
    CANCELLED_BY_BUSINESS = "cancelled_by_business"


class NotificationChannel(enum.StrEnum):
    IN_APP = "in_app"
    PUSH = "push"
    SMS = "sms"


class NotificationStatus(enum.StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


def _enum(cls: type[enum.StrEnum], name: str, length: int = 16) -> SAEnum:
    return SAEnum(
        cls,
        name=name,
        native_enum=False,
        length=length,
        values_callable=lambda e: [m.value for m in e],
    )
