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


def _now() -> datetime:
    return datetime.now(UTC)


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=_now)


def _tz() -> Any:
    return DateTime(timezone=True)


class Business(Base):
    __tablename__ = "businesses"

    id: Mapped[uuid.UUID] = _uuid_pk()
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    timezone: Mapped[str] = mapped_column(String(64))
    opening_hours: Mapped[dict[str, Any]] = mapped_column(JSON)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _created_at()


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _uuid_pk()
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _created_at()


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "business_id"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    role: Mapped[Role] = mapped_column(_enum(Role, "role"))
    created_at: Mapped[datetime] = _created_at()


class Service(Base):
    __tablename__ = "services"

    id: Mapped[uuid.UUID] = _uuid_pk()
    business_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("businesses.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    prefix: Mapped[str] = mapped_column(String(2))
    default_duration_s: Mapped[int] = mapped_column(Integer)
    ewma_mean_s: Mapped[float | None] = mapped_column(Float, default=None)
    ewma_var_s: Mapped[float | None] = mapped_column(Float, default=None)
    completions_count: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = _created_at()


class Counter(Base):
    __tablename__ = "counters"

    id: Mapped[uuid.UUID] = _uuid_pk()
    business_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("businesses.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[CounterStatus] = mapped_column(
        _enum(CounterStatus, "counter_status"), default=CounterStatus.CLOSED
    )
    current_ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tickets.id", use_alter=True, name="fk_counters_current_ticket_id"),
        default=None,
    )
    created_at: Mapped[datetime] = _created_at()


class CounterService(Base):
    __tablename__ = "counter_services"

    counter_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("counters.id", ondelete="CASCADE"), primary_key=True
    )
    service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), primary_key=True
    )


class Queue(Base):
    __tablename__ = "queues"
    __table_args__ = (UniqueConstraint("business_id", "date"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    date: Mapped[date] = mapped_column(Date)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = _created_at()


class TicketCounter(Base):
    __tablename__ = "ticket_counters"

    queue_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("queues.id", ondelete="CASCADE"), primary_key=True
    )
    service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), primary_key=True
    )
    last_number: Mapped[int] = mapped_column(Integer, default=0)


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (
        Index("ix_tickets_queue_status_position", "queue_id", "status", "position_key"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    queue_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("queues.id", ondelete="CASCADE"))
    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id"))
    number: Mapped[int] = mapped_column(Integer)
    display_code: Mapped[str] = mapped_column(String(16))
    token: Mapped[str] = mapped_column(String(64), unique=True)
    customer_name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(32), default=None)
    travel_time_min: Mapped[int | None] = mapped_column(Integer, default=None)
    status: Mapped[TicketStatus] = mapped_column(
        _enum(TicketStatus, "ticket_status"), default=TicketStatus.WAITING
    )
    position_key: Mapped[float] = mapped_column(Float)
    joined_at: Mapped[datetime] = mapped_column(_tz())
    called_at: Mapped[datetime | None] = mapped_column(_tz(), default=None)
    started_at: Mapped[datetime | None] = mapped_column(_tz(), default=None)
    finished_at: Mapped[datetime | None] = mapped_column(_tz(), default=None)
    cancelled_at: Mapped[datetime | None] = mapped_column(_tz(), default=None)
    counter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("counters.id"), default=None)
    served_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), default=None
    )
    predicted_wait_s: Mapped[float | None] = mapped_column(Float, default=None)
    predicted_p10_s: Mapped[float | None] = mapped_column(Float, default=None)
    predicted_p90_s: Mapped[float | None] = mapped_column(Float, default=None)
    last_seen_at: Mapped[datetime | None] = mapped_column(_tz(), default=None)
    skip_count: Mapped[int] = mapped_column(Integer, default=0)
    still_coming_requested_at: Mapped[datetime | None] = mapped_column(_tz(), default=None)
    still_coming_misses: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class QueueEvent(Base):
    __tablename__ = "queue_events"

    id: Mapped[uuid.UUID] = _uuid_pk()
    queue_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("queues.id", ondelete="CASCADE"), index=True
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tickets.id"), default=None)
    type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    actor: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _created_at()


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"
    __table_args__ = (UniqueConstraint("ticket_id", "endpoint"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), index=True
    )
    endpoint: Mapped[str] = mapped_column(String(1000))
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = _created_at()


class Notification(Base):
    __tablename__ = "notifications"
    # At most one notification per (ticket, dedupe_key, channel); push is per subscription.
    # Two partial indexes: with ON DELETE SET NULL on push_subscription_id, a single
    # constraint would collapse several push rows onto (ticket, key, push, NULL).
    __table_args__ = (
        Index(
            "uq_notifications_dedupe",
            "ticket_id",
            "dedupe_key",
            "channel",
            unique=True,
            postgresql_where=sa_text("channel <> 'push'"),
        ),
        Index(
            "uq_notifications_dedupe_push",
            "ticket_id",
            "dedupe_key",
            "push_subscription_id",
            unique=True,
            postgresql_where=sa_text("channel = 'push'"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[NotificationKind] = mapped_column(_enum(NotificationKind, "notification_kind", 32))
    channel: Mapped[NotificationChannel] = mapped_column(
        _enum(NotificationChannel, "notification_channel")
    )
    status: Mapped[NotificationStatus] = mapped_column(
        _enum(NotificationStatus, "notification_status"), default=NotificationStatus.PENDING
    )
    dedupe_key: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(String(500))
    push_subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("push_subscriptions.id", ondelete="SET NULL"), default=None
    )
    error: Mapped[str | None] = mapped_column(String(500), default=None)
    created_at: Mapped[datetime] = _created_at()
    sent_at: Mapped[datetime | None] = mapped_column(_tz(), default=None)
