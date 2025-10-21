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


async def grace_expiry(ctx: JobContext, ticket_id: str, called_at_iso: str) -> None:
    """Auto no-show when a called ticket's grace period ends; no-op if the call is stale."""
    tid = uuid.UUID(ticket_id)
    called_at = datetime.fromisoformat(called_at_iso)
    async with ctx["sessionmaker"]() as session:
        ticket = await session.get(Ticket, tid)
        if ticket is None or ticket.counter_id is None:
            return
        counter = await session.get(Counter, ticket.counter_id)
        if counter is None:
            return
        # Lock the counter first (same order as staff operations), then re-check the ticket so
        # a concurrent Start / Skip / Recall-then-Skip can't be overridden.
        counter = await _lock_counter(session, counter)
        ticket = (
            await session.execute(
                select(Ticket)
                .where(Ticket.id == tid)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        if (
            ticket.status != TicketStatus.CALLED
            or ticket.called_at != called_at
            or counter.current_ticket_id != ticket.id
        ):
            if ticket.status == TicketStatus.CALLED and ticket.called_at == called_at:
                log.warning(
                    "grace_expiry: ticket %s is called but counter %s holds %s; skipping",
                    ticket.id,
                    counter.id,
                    counter.current_ticket_id,
                )
            await session.rollback()
            return
        queue_id = ticket.queue_id
        biz = await session.get(Business, counter.business_id)
        assert biz is not None
        await mark_no_show(session, counter, "system", business_clock(ctx["clock"], biz))
        await session.commit()
    await ctx["publisher"].queue_changed(queue_id, "no_show")


async def still_coming_timeout(ctx: JobContext, ticket_id: str, requested_iso: str) -> None:
    """A "Still coming?" check went unanswered: first miss moves back, second is a no-show.

    No-op unless the ticket is still waiting on exactly this request (a confirm clears it).
    """
    tid = uuid.UUID(ticket_id)
    requested_at = datetime.fromisoformat(requested_iso)
    async with ctx["sessionmaker"]() as session:
        # Lock the ticket so a confirm racing this timeout is serialized; then re-check.
        ticket = (
            await session.execute(
                select(Ticket)
                .where(Ticket.id == tid)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if (
            ticket is None
            or ticket.status != TicketStatus.WAITING
            or ticket.still_coming_requested_at != requested_at
        ):
            await session.rollback()
            return
        queue_id = ticket.queue_id
        if ticket.last_seen_at is not None and ticket.last_seen_at >= requested_at:
            # The customer opened the ticket (e.g. tapped the confirm link) after we asked:
            # that counts as a reply.
            ticket.still_coming_requested_at = None
            await session.commit()
            await ctx["publisher"].queue_changed(queue_id, "still_coming_confirmed")
            return
        queue = await session.get(Queue, ticket.queue_id)
        assert queue is not None
        biz = await session.get(Business, queue.business_id)
        assert biz is not None
        clock = business_clock(ctx["clock"], biz)
        now = clock.now()
        ticket.still_coming_misses += 1
        ticket.still_coming_requested_at = None
        if ticket.still_coming_misses == 1:
            places = await move_back(session, ticket, setting(biz, "skip_places"), "system", clock)
            await notify(
                session,
                ticket,
                NotificationKind.MOVED_BACK,
                "moved_back:1",
                message(NotificationKind.MOVED_BACK, places=places),
                now,
            )
            event = "moved_back"
        else:
            ticket.status = TicketStatus.NO_SHOW
            ticket.finished_at = now
            await session.flush()
            await record_event(session, queue_id, ticket.id, "no_show", "system", at=now)
            await notify(
                session,
                ticket,
                NotificationKind.NO_SHOW,
                "no_show",
                message(NotificationKind.NO_SHOW),
                now,
            )
            event = "no_show"
        await session.commit()
    await ctx["publisher"].queue_changed(queue_id, event)


async def deliver(ctx: JobContext, notification_id: str) -> None:
    nid = uuid.UUID(notification_id)
    async with ctx["sessionmaker"]() as session:
        clock = await clock_for_notification(session, ctx["clock"], nid)
        await deliver_notification(
            session,
            nid,
            ctx["sms"],
            ctx["push"],
            clock.now(),
            ctx["settings"].public_base_url,
        )
        await session.commit()


async def tick_active(ctx: JobContext) -> None:
    """Every 30 s: re-run process_queue for each today-queue with waiting or called tickets.

    "Today" is per business: a sandbox's queue is dated by its simulated clock.
    """
    async with ctx["sessionmaker"]() as session:
        rows = (
            await session.execute(
                select(Queue.id, Queue.date, Business)
                .join(Business, Business.id == Queue.business_id)
                .where(
                    select(Ticket.id)
                    .where(
                        Ticket.queue_id == Queue.id,
                        Ticket.status.in_([TicketStatus.WAITING, TicketStatus.CALLED]),
                    )
                    .exists()
                )
            )
        ).all()
    for qid, qdate, biz in rows:
        try:
            today = local_date(biz.timezone, business_clock(ctx["clock"], biz).now())
        except Exception:  # one bad business must not stop the tick for everyone
            log.exception("tick_active: skipping queue %s of business %s", qid, biz.id)
            continue
        if qdate == today:
            await ctx["scheduler"].enqueue("process_queue", str(qid))


async def expire_stale_job(ctx: JobContext) -> None:
    """Every minute: expire tickets left over from a previous business-local day."""
    async with ctx["sessionmaker"]() as session:
        queue_ids = await expire_stale(session, ctx["clock"])
        await session.commit()
    for qid in queue_ids:
        await ctx["publisher"].queue_changed(qid, "expired")


async def expire_sandboxes_job(ctx: JobContext) -> None:
    """Every minute: delete demo sandboxes older than 60 real minutes, with all their rows."""
    async with ctx["sessionmaker"]() as session:
        n = await delete_expired_sandboxes(session, ctx["clock"].now())
    if n:
        log.info("expire_sandboxes_job: deleted %d sandbox(es)", n)


SIM_BACKOFF_CAP_S = 30.0


def sim_retry_delay(failures: int) -> float:
    """Real seconds until the next tick: TICK_REAL_S, doubled per consecutive failure, <= 30."""
    return float(min(SIM_BACKOFF_CAP_S, TICK_REAL_S * 2 ** max(0, failures)))


async def sim_tick(
    ctx: JobContext, business_id: str, generation: str, n: str = "0", failures: str = "0"
) -> None:
    """One simulator tick of a sandbox, then the next one TICK_REAL_S real seconds later.

    Generation guard: a deleted or expired sandbox, a paused simulation or a stale generation
    (the visitor paused and restarted) ends this chain without rescheduling. The business row
    is locked FOR NO KEY UPDATE for the tick, so a Run/Pause toggle waits for it and the next
    tick sees the toggle (joins' foreign-key KEY SHARE locks are not blocked). A malformed
    settings["sim"] (business_clock raises) is deterministic, so it also ends the chain.

    If the tick itself fails it is rolled back and logged and the chain is rescheduled with
    backoff: `failures` (consecutive failed ticks) doubles the delay up to 30 s and resets to
    0 after a success. Backoff rather than stopping, because a transient error (deadlock,
    connection blip) must not end the demo; the sandbox's 60-minute expiry bounds the rest.
    The error is re-raised for arq.
    """
    try:
        bid = uuid.UUID(business_id)
        gen = int(generation)
        step = int(n)
        failed = int(failures)
    except ValueError:
        log.warning("sim_tick: bad args %r %r %r %r", business_id, generation, n, failures)
        return
    base = ctx["clock"]
    error: Exception | None = None
    pairs: list[tuple[uuid.UUID, str]] = []
    queue_id: uuid.UUID | None = None
    async with ctx["sessionmaker"]() as session:
        biz = (
            await session.execute(
                select(Business)
                .where(Business.id == bid)
                .with_for_update(key_share=True)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        sim = None if biz is None else (biz.settings or {}).get("sim")
        if (
            biz is None
            or not biz.is_demo
            or not isinstance(sim, dict)
            or not sim.get("running")
            or sim.get("generation") != gen
            or sandbox_expires_at(biz) <= base.now()
        ):
            await session.rollback()
            return
        try:
            clock = business_clock(base, biz)
        except ValueError:
            log.exception("sim_tick: malformed settings.sim of business %s; stopping", bid)
            await session.rollback()
            return
        try:
            queue_id = (await get_or_create_today_queue(session, biz, clock)).id
            rng = random.Random(f"{business_id}:{generation}:{n}")
            pairs = await run_tick(session, biz, clock, rng, first=step == 0)
            await session.commit()
        except Exception as exc:
            await session.rollback()
            log.exception("sim_tick failed for business %s (tick %s)", bid, step)
            error = exc
            pairs, queue_id = [], None
    for qid, event_type in pairs:
        await ctx["publisher"].queue_changed(qid, event_type)
    if queue_id is not None:
        # Timers (grace, almost / leave-now) run on simulated time: re-evaluate every tick,
        # not just on the 30 real-second tick_active (= 5 simulated minutes).
        await ctx["scheduler"].enqueue("process_queue", str(queue_id))
    failed = failed + 1 if error is not None else 0
    await ctx["scheduler"].enqueue(
        "sim_tick",
        business_id,
        generation,
        str(step + 1),
        str(failed),
        defer_by=sim_retry_delay(failed),
        job_id=f"sim:{business_id}:{generation}:{step + 1}",
    )
    if error is not None:
        raise error
