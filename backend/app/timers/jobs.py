import logging
import random
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select

from app.business.hours import local_date
from app.business.schemas import setting
from app.clock import business_clock
from app.demo.sandbox import delete_expired_sandboxes, sandbox_expires_at
from app.demo.simulator import TICK_REAL_S, run_tick
from app.models import (
    Business,
    Counter,
    Notification,
    NotificationKind,
    NotificationStatus,
    Queue,
    Ticket,
    TicketStatus,
)
from app.notifications.deliver import deliver_notification
from app.notifications.messages import message
from app.notifications.notify import notify
from app.queueing.clocks import clock_for_notification, clock_for_queue
from app.queueing.events import record_event
from app.queueing.operations import (
    _lock_counter,
    expire_stale,
    get_or_create_today_queue,
    mark_no_show,
    move_back,
)
from app.timers.triggers import evaluate_queue

log = logging.getLogger(__name__)

JobContext = dict[str, Any]


async def process_queue(ctx: JobContext, queue_id: str) -> None:
    """Runs after every queue change and on the 30 s tick.

    Evaluates triggers (almost / leave-now / grace timers), publishes only if that changed
    something (a publish re-enqueues process_queue), then enqueues pending deliveries.

    If evaluation raises, its work is rolled back and logged, the already-pending deliveries are
    still enqueued (a trigger bug must not block other notifications), then the error is
    re-raised so arq records the failure.
    """
    qid = uuid.UUID(queue_id)
    error: Exception | None = None
    changed = False
    async with ctx["sessionmaker"]() as session:
        try:
            clock = await clock_for_queue(session, ctx["clock"], qid)
            changed = await evaluate_queue(
                session, qid, clock, ctx["scheduler"], ctx["settings"].public_base_url
            )
            await session.commit()
        except Exception as exc:
            await session.rollback()
            log.exception("evaluate_queue failed for queue %s", qid)
            error = exc
        ids = (
            (
                await session.execute(
                    select(Notification.id)
                    .join(Ticket, Ticket.id == Notification.ticket_id)
                    .where(
                        Ticket.queue_id == qid,
                        Notification.status == NotificationStatus.PENDING,
                    )
                )
            )
            .scalars()
            .all()
        )
    for nid in ids:
        await ctx["scheduler"].enqueue("deliver", str(nid), job_id=f"deliver:{nid}")
    if error is not None:
        raise error
    if changed:
        await ctx["publisher"].queue_changed(qid, "timers")
