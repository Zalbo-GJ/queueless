import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Notification,
    NotificationChannel,
    NotificationKind,
    NotificationStatus,
    PushSubscription,
    Ticket,
)


def ticket_url(base_url: str, token: str) -> str:
    return f"{base_url.rstrip('/')}/t/{token}"


async def notify(
    session: AsyncSession,
    ticket: Ticket,
    kind: NotificationKind,
    dedupe_key: str,
    text: str,
    now: datetime,
) -> int:
    """Insert the notification rows for every channel; returns how many were newly inserted."""
    base = {"ticket_id": ticket.id, "kind": kind, "dedupe_key": dedupe_key, "text": text}
    rows: list[dict[str, object]] = [
        {
            **base,
            "id": uuid.uuid4(),
            "channel": NotificationChannel.IN_APP,
            "status": NotificationStatus.SENT,
            "sent_at": now,
            "created_at": now,
        }
    ]
    sub_ids = await session.scalars(
        select(PushSubscription.id).where(PushSubscription.ticket_id == ticket.id)
    )
    for sub_id in sub_ids:
        rows.append(
            {
                **base,
                "id": uuid.uuid4(),
                "channel": NotificationChannel.PUSH,
                "status": NotificationStatus.PENDING,
                "push_subscription_id": sub_id,
                "created_at": now,
            }
        )
    if ticket.phone:
        rows.append(
            {
                **base,
                "id": uuid.uuid4(),
                "channel": NotificationChannel.SMS,
                "status": NotificationStatus.PENDING,
                "created_at": now,
            }
        )
    # Rows must share the same key set for a multi-row insert.
    for r in rows:
        r.setdefault("push_subscription_id", None)
        r.setdefault("sent_at", None)
    inserted = await session.execute(
        insert(Notification).values(rows).on_conflict_do_nothing().returning(Notification.id)
    )
    return len(inserted.all())
