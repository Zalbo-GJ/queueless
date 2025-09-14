"""Resolve the clock of the business behind a queue / ticket / notification.

Entry points that only know an id use these; ones that already hold the Business call
`business_clock` directly. Unknown ids fall back to `base` (the domain call then 404s).
"""

import uuid

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import Clock, business_clock
from app.models import Business, Notification, Queue, Ticket


async def _resolve(session: AsyncSession, base: Clock, stmt: Select[Business]) -> Clock:
    biz = (await session.scalars(stmt)).first()
    return base if biz is None else business_clock(base, biz)


async def clock_for_queue(session: AsyncSession, base: Clock, queue_id: uuid.UUID) -> Clock:
    stmt = (
        select(Business).join(Queue, Queue.business_id == Business.id).where(Queue.id == queue_id)
    )
    return await _resolve(session, base, stmt)


async def clock_for_ticket_token(session: AsyncSession, base: Clock, token: str) -> Clock:
    stmt = (
        select(Business)
        .join(Queue, Queue.business_id == Business.id)
        .join(Ticket, Ticket.queue_id == Queue.id)
        .where(Ticket.token == token)
    )
    return await _resolve(session, base, stmt)


async def clock_for_notification(
    session: AsyncSession, base: Clock, notification_id: uuid.UUID
) -> Clock:
    stmt = (
        select(Business)
        .join(Queue, Queue.business_id == Business.id)
        .join(Ticket, Ticket.queue_id == Queue.id)
        .join(Notification, Notification.ticket_id == Ticket.id)
        .where(Notification.id == notification_id)
    )
    return await _resolve(session, base, stmt)
