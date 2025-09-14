import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import QueueEvent


async def record_event(
    session: AsyncSession,
    queue_id: uuid.UUID,
    ticket_id: uuid.UUID | None,
    type: str,
    actor: str,
    *,
    at: datetime,
    payload: dict[str, Any] | None = None,
) -> None:
    """actor is 'customer', 'user:<uuid>' or 'system'. Does not commit."""
    session.add(
        QueueEvent(
            queue_id=queue_id,
            ticket_id=ticket_id,
            type=type,
            actor=actor,
            created_at=at,
            payload=payload or {},
        )
    )
    await session.flush()
