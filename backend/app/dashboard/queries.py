"""Load ticket facts for the dashboard from the database."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dashboard.metrics import TicketFacts
from app.models import Queue, QueueEvent, Ticket


def _in_range(business_id: UUID, start: date, end: date) -> tuple[Any, ...]:
    return (Queue.business_id == business_id, Queue.date >= start, Queue.date <= end)


def tickets_statement(business_id: UUID, start: date, end: date) -> Select[Ticket]:
    """The business's tickets whose queue date is in range."""
    return (
        select(Ticket)
        .join(Queue, Queue.id == Ticket.queue_id)
        .where(*_in_range(business_id, start, end))
    )


def first_calls_statement(
    business_id: UUID, start: date, end: date
) -> Select[UUID | None, datetime]:
    """Earliest `called` event per ticket, reached through the event's own queue_id.

    Joining on `queue_events.queue_id` (indexed) reads only this business's in-range queues;
    every event carries its ticket's queue. Run as its own query rather than a joined
    subquery, so a low row estimate can never turn it into a re-executed nested-loop inner.
    """
    return (
        select(QueueEvent.ticket_id, func.min(QueueEvent.created_at))
        .join(Queue, Queue.id == QueueEvent.queue_id)
        .where(
            QueueEvent.type == "called",
            QueueEvent.ticket_id.is_not(None),
            *_in_range(business_id, start, end),
        )
        .group_by(QueueEvent.ticket_id)
    )


async def load_ticket_facts(
    session: AsyncSession, business_id: UUID, start: date, end: date
) -> list[TicketFacts]:
    first_calls: dict[UUID | None, datetime] = dict(
        (await session.execute(first_calls_statement(business_id, start, end))).all()
    )
    tickets = (await session.execute(tickets_statement(business_id, start, end))).scalars().all()
    return [
        TicketFacts(
            id=t.id,
            service_id=t.service_id,
            status=t.status,
            joined_at=t.joined_at,
            first_called_at=first_calls.get(t.id) or t.called_at,
            started_at=t.started_at,
            finished_at=t.finished_at,
            cancelled_at=t.cancelled_at,
            served_by_user_id=t.served_by_user_id,
            predicted_p10_s=t.predicted_p10_s,
            predicted_wait_s=t.predicted_wait_s,
            predicted_p90_s=t.predicted_p90_s,
        )
        for t in tickets
    ]
