"""Time/position triggers evaluated by process_queue: almost, leave-now, still-coming, grace."""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.schemas import setting
from app.clock import Clock, real_seconds
from app.models import Business, NotificationKind, Queue, Ticket, TicketStatus
from app.notifications.messages import message
from app.notifications.notify import notify, ticket_url
from app.prediction.eta import leave_at
from app.queueing.snapshot import load_prediction, minutes
from app.timers.scheduler import Scheduler

__all__ = ["evaluate_queue", "grace_job_id", "leave_at", "still_job_id"]


def grace_job_id(ticket_id: uuid.UUID, called_at_iso: str) -> str:
    return f"grace:{ticket_id}:{called_at_iso}"


def still_job_id(ticket_id: uuid.UUID, requested_iso: str) -> str:
    return f"still:{ticket_id}:{requested_iso}"


async def evaluate_queue(
    session: AsyncSession,
    queue_id: uuid.UUID,
    clock: Clock,
    scheduler: Scheduler,
    base_url: str,
) -> bool:
    """Fire due notifications and (re)schedule timer jobs for one queue.

    Returns True only if notification rows were inserted or ticket state changed — scheduling
    a timer job is not a change (process_queue publishes on change, which re-runs process_queue).
    The caller commits.
    """
    queue = await session.get(Queue, queue_id)
    if queue is None:
        return False
    biz = await session.get(Business, queue.business_id)
    assert biz is not None
    now = clock.now()
    changed = False

    prediction = await load_prediction(session, queue_id, clock)
    buffer_min = setting(biz, "leave_buffer_min")
    still_position = setting(biz, "still_coming_position")
    unseen_cutoff = now - timedelta(seconds=setting(biz, "still_coming_unseen_s"))
    reply = timedelta(seconds=setting(biz, "still_coming_reply_s"))
    waiting = await session.scalars(
        select(Ticket)
        .where(Ticket.queue_id == queue_id, Ticket.status == TicketStatus.WAITING)
        .order_by(Ticket.position_key)
        .execution_options(populate_existing=True)  # never decide on stale identity-map state
    )
    for t in waiting:
        if t.still_coming_requested_at is not None:
            # Pending check: (re)schedule every pass, like grace — idempotent by job id, and it
            # recovers a lost job. Done before the ETA check so it can't get stuck unscheduled.
            await _schedule_still_timeout(scheduler, t, reply, now, clock)
        eta = prediction.get(t.id)
        if eta is None:
            continue
        if 2 <= eta.position <= 3:
            text = message(NotificationKind.ALMOST, position=eta.position, business=biz.name)
            if await notify(session, t, NotificationKind.ALMOST, "almost", text, now):
                changed = True
        if t.travel_time_min is not None and leave_at(eta, t.travel_time_min, buffer_min) <= now:
            text = message(NotificationKind.LEAVE_NOW, business=biz.name, p50=minutes(eta.p50_s))
            if await notify(session, t, NotificationKind.LEAVE_NOW, "leave_now", text, now):
                changed = True
        if (
            eta.position <= still_position
            and t.still_coming_requested_at is None
            and await _ask_still_coming(session, t, unseen_cutoff, now, biz.name, base_url)
        ):
            changed = True
            await _schedule_still_timeout(scheduler, t, reply, now, clock)

    grace = timedelta(seconds=setting(biz, "grace_period_s"))
    called = await session.scalars(
        select(Ticket).where(Ticket.queue_id == queue_id, Ticket.status == TicketStatus.CALLED)
    )
    for t in called:
        if t.called_at is None:
            continue
        iso = t.called_at.isoformat()
        defer_by = real_seconds(clock, max(0.0, (t.called_at + grace - now).total_seconds()))
        await scheduler.enqueue(
            "grace_expiry", str(t.id), iso, defer_by=defer_by, job_id=grace_job_id(t.id, iso)
        )
    return changed
