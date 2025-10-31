import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Business,
    Notification,
    NotificationChannel,
    NotificationStatus,
    PushSubscription,
    Queue,
    Ticket,
)
from app.notifications.channels import PushGone, PushSender, SmsProvider
from app.notifications.notify import ticket_url


async def deliver_notification(
    session: AsyncSession,
    notification_id: uuid.UUID,
    sms: SmsProvider,
    push: PushSender | None,
    now: datetime,
    base_url: str,
) -> None:
    """Send one pending notification row over its channel. Never raises for provider errors;
    does not commit."""
    n = (
        await session.scalars(
            select(Notification)
            .where(Notification.id == notification_id)
            .with_for_update(skip_locked=True)
        )
    ).first()
    if n is None or n.status != NotificationStatus.PENDING:
        return
    try:
        if n.channel == NotificationChannel.SMS:
            ticket = await session.get(Ticket, n.ticket_id)
            if ticket is None or not ticket.phone:
                raise RuntimeError("no_phone")
            await sms.send(ticket.phone, n.text)
        elif n.channel == NotificationChannel.PUSH:
            if push is None:
                n.status = NotificationStatus.FAILED
                n.error = "push_disabled"
                return
            sub = (
                await session.get(PushSubscription, n.push_subscription_id)
                if n.push_subscription_id
                else None
            )
            if sub is None:
                raise RuntimeError("subscription_gone")
            ticket = await session.get(Ticket, n.ticket_id)
            assert ticket is not None
            name = await session.scalar(
                select(Business.name)
                .join(Queue, Queue.business_id == Business.id)
                .where(Queue.id == ticket.queue_id)
            )
            try:
                await push.send(sub, name or "", n.text, ticket_url(base_url, ticket.token))
            except PushGone:
                await session.delete(sub)
                n.push_subscription_id = None
                n.status = NotificationStatus.FAILED
                n.error = "push_gone"
                return
        else:
            return
    except Exception as exc:
        n.status = NotificationStatus.FAILED
        n.error = (str(exc) or type(exc).__name__)[:500]
        return
    n.status = NotificationStatus.SENT
    n.sent_at = now
