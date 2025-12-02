"""The demo sandbox: "Demo City Service Center" on a 10x simulated clock, mid-morning and busy."""

import asyncio
import hashlib
import hmac
import logging
import secrets
import uuid
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.routes import _unique_slug
from app.auth.security import hash_password
from app.business.schemas import DEFAULT_SETTINGS
from app.clock import Clock, FixedClock, business_clock, sim_settings
from app.demo.history import seed_history
from app.models import (
    Business,
    Counter,
    CounterService,
    CounterStatus,
    Membership,
    Notification,
    NotificationChannel,
    NotificationKind,
    NotificationStatus,
    Queue,
    QueueEvent,
    Role,
    Service,
    Ticket,
    TicketCounter,
    TicketStatus,
    User,
)
from app.notifications.messages import message
from app.prediction.estimator import ServiceStats
from app.prediction.eta import CounterState, predict_queue
from app.queueing import operations as ops
from app.queueing.ordering import display_code, key_for_join
from app.queueing.snapshot import _load_inputs as load_inputs

log = logging.getLogger(__name__)

DEMO_EMAIL_DOMAIN = "@demo.queueless.invalid"
SANDBOX_NAME = "Demo City Service Center"
SANDBOX_TIMEZONE = "UTC"
SANDBOX_SCALE = 10
SANDBOX_TTL = timedelta(minutes=60)
SIM_START = time(10, 0)
HOURS: dict[str, Any] = {
    d: [["08:00", "22:00"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
}
# (name, prefix, minutes)
SERVICES = [("Driving licence", "D", 12), ("Passports", "P", 18), ("General enquiries", "G", 6)]
# counter name -> indexes into SERVICES
COUNTERS = [("Counter 1", (0, 1, 2)), ("Counter 2", (0, 2)), ("Counter 3", (1, 2))]
# 15 joins (service index per customer); 3 get called, 12 stay waiting. Every service has
# several tickets, so each counter always finds an eligible one.
JOINS = [0, 1, 2, 2, 0, 1, 2, 0, 2, 1, 2, 0, 1, 2, 2]
CUSTOMERS = [
    "Ana", "Ben", "Cleo", "Dev", "Ema", "Finn", "Gia", "Hugo",
    "Ivy", "Jon", "Kai", "Lena", "Mira", "Noah", "Omar",
]  # fmt: skip
JOIN_SPAN = timedelta(minutes=30)  # joins are spread over the 30 sim minutes before 10:00


def sim_anchor_for(real_now: datetime) -> datetime:
    """10:00 UTC on the most recent weekday on or before the real UTC date."""
    day = real_now.astimezone(UTC).date()
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return datetime.combine(day, SIM_START, tzinfo=UTC)


def sandbox_expires_at(biz: Business) -> datetime:
    return biz.created_at + SANDBOX_TTL


async def create_sandbox(
    session: AsyncSession, clock: Clock, owner: str | None = None
) -> tuple[User, Business]:
    """Build a sandbox: history, 12 waiting tickets and 3 busy counters. Does not commit.

    `owner` (an opaque per-visitor key, see `owner_key`) lets a repeat click find it again.
    """
    real_now = clock.now()
    sim_anchor = sim_anchor_for(real_now)
    # random, never-shown password: the session cookie is the only way in. Hashing is slow,
    # so it runs in a thread while the slug query does (the demo click must stay fast).
    hashing = asyncio.create_task(asyncio.to_thread(hash_password, secrets.token_urlsafe(24)))
    try:
        slug = await _unique_slug(session, f"demo-city-{secrets.token_hex(3)}")
        password_hash = await hashing
    except BaseException:
        hashing.cancel()
        raise
    # ids are pre-assigned so related rows go into the same flush (the models have no
    # relationships, so flush order is by call: parents first)
    user = User(
        id=uuid.uuid4(),
        email=f"demo-{secrets.token_hex(6)}{DEMO_EMAIL_DOMAIN}",
        password_hash=password_hash,
    )
    biz = Business(
        id=uuid.uuid4(),
        slug=slug,
        name=SANDBOX_NAME,
        timezone=SANDBOX_TIMEZONE,
        opening_hours=HOURS,
        settings={
            **DEFAULT_SETTINGS,
            "sim": {**sim_settings(SANDBOX_SCALE, real_now, sim_anchor), "owner": owner},
        },
        is_demo=True,
        # stamped from the injected clock so the 60-minute lifetime and the per-visitor
        # lookup measure age on the same clock
        created_at=real_now,
    )
    session.add_all([user, biz])
    await session.flush()
    biz_clock = business_clock(clock, biz)

    services = [
        Service(id=uuid.uuid4(), business_id=biz.id, name=n, prefix=p, default_duration_s=m * 60)
        for n, p, m in SERVICES
    ]
    counters = [
        Counter(id=uuid.uuid4(), business_id=biz.id, name=n, status=CounterStatus.OPEN)
        for n, _ in COUNTERS
    ]
    session.add_all([Membership(user_id=user.id, business_id=biz.id, role=Role.OWNER)])
    session.add_all([*services, *counters])
    await session.flush()
    for counter, (_, idxs) in zip(counters, COUNTERS, strict=True):
        session.add_all(
            CounterService(counter_id=counter.id, service_id=services[i].id) for i in idxs
        )
    await session.flush()
    await seed_history(session, biz, services, counters, user.id, biz_clock)

    # Joins are stamped over the 30 sim minutes before 10:00; the calls happen at 10:00.
    await _join_all(session, biz, services, sim_anchor - JOIN_SPAN)
    now_clock = FixedClock(sim_anchor)
    for counter in counters:
        await ops.call_next(session, counter, "sim", now_clock)
        await ops.start_service(session, counter, "sim", now_clock)
    return user, biz


async def _join_all(
    session: AsyncSession, biz: Business, services: list[Service], start: datetime
) -> list[Ticket]:
    """The 15 initial joins in bulk: what `ops.join_queue` stores, minus its per-join queries.

    Same numbering (per service, from 1), display codes, position keys, JOINED event and
    in-app notification; predictions are computed once, after all tickets exist.
    """
    join_clock = FixedClock(start)
    queue = await ops.get_or_create_today_queue(session, biz, join_clock)
    step = JOIN_SPAN.total_seconds() / len(JOINS)
    numbers: dict[uuid.UUID, int] = defaultdict(int)
    tickets: list[Ticket] = []
    events: list[QueueEvent] = []
    notes: list[Notification] = []
    for svc_idx, name in zip(JOINS, CUSTOMERS, strict=True):
        svc = services[svc_idx]
        now = join_clock.now()
        numbers[svc.id] += 1
        t = Ticket(
            id=uuid.uuid4(),
            queue_id=queue.id,
            service_id=svc.id,
            number=numbers[svc.id],
            display_code=display_code(svc.prefix, numbers[svc.id]),
            token=secrets.token_urlsafe(16),
            customer_name=name,
            phone=None,
            status=TicketStatus.WAITING,
            position_key=key_for_join(now),
            joined_at=now,
            skip_count=0,
        )
        tickets.append(t)
        events.append(
            QueueEvent(
                queue_id=queue.id,
                ticket_id=t.id,
                type="joined",
                payload={},
                actor="sim",
                created_at=now,
            )
        )
        notes.append(
            Notification(
                id=uuid.uuid4(),
                ticket_id=t.id,
                kind=NotificationKind.JOINED,
                dedupe_key="joined",
                text=message(NotificationKind.JOINED, service=svc.name, code=t.display_code),
                channel=NotificationChannel.IN_APP,
                status=NotificationStatus.SENT,
                sent_at=now,
                created_at=now,
            )
        )
        join_clock.advance(step)
    session.add_all(
        [
            *tickets,
            *(
                TicketCounter(queue_id=queue.id, service_id=sid, last_number=n)
                for sid, n in numbers.items()
            ),
        ]
    )
    await session.flush()
    # Each ticket gets the prediction it would have had when it joined (only the earlier
    # tickets ahead of it), computed in memory from one load of the queue inputs.
    states, waiting, stats = await load_inputs(session, queue.id)
    # The story: every counter was busy with earlier customers until 10:00, which is when the
    # first three of these are called. Predict with that, so the stored predictions agree with
    # the waits that follow (idle counters would predict ~0 min and wreck the accuracy chart).
    states = [_busy_until(c, start + JOIN_SPAN, stats) for c in states]
    for i, t in enumerate(tickets):
        eta = predict_queue(t.joined_at, states, waiting[: i + 1], stats).get(t.id)
        if eta is not None:
            t.predicted_wait_s = eta.p50_s
            t.predicted_p10_s = eta.p10_s
            t.predicted_p90_s = eta.p90_s
    session.add_all([*events, *notes])
    await session.flush()
    return tickets


async def delete_expired_sandboxes(session: AsyncSession, real_now: datetime) -> int:
    """Delete every sandbox older than SANDBOX_TTL (real time) with all its rows.

    Its members (collected before the business goes) are deleted too unless they still
    belong to another business.

    Each sandbox is its own transaction (committed or rolled back here), so one failure is
    logged and the rest still go. A sandbox whose row is locked (a sim tick is running) is
    skipped and retried by the next run. Returns how many were deleted.
    """
    ids = list(
        await session.scalars(
            select(Business.id).where(
                Business.is_demo.is_(True), Business.created_at <= real_now - SANDBOX_TTL
            )
        )
    )
    await session.commit()  # end the read; each sandbox below is its own transaction
    deleted = 0
    for bid in ids:
        try:
            if await _delete_sandbox(session, bid):
                await session.commit()
                deleted += 1
            else:
                await session.rollback()
        except Exception:
            await session.rollback()
            log.exception("delete_expired_sandboxes: failed for business %s", bid)
    return deleted


async def _delete_sandbox(session: AsyncSession, bid: uuid.UUID) -> bool:
    """Delete one sandbox (no commit). False if its row is locked or already gone."""
    # The business row first, like every sandbox writer; SKIP LOCKED so a running tick
    # (FOR NO KEY UPDATE) is not waited on.
    locked = (
        await session.scalars(
            select(Business.id)
            .where(Business.id == bid, Business.is_demo.is_(True))
            .with_for_update(skip_locked=True)
        )
    ).first()
    if locked is None:
        return False
    user_ids = list(
        await session.scalars(select(Membership.user_id).where(Membership.business_id == bid))
    )
    queue_ids = select(Queue.id).where(Queue.business_id == bid).scalar_subquery()
    await session.execute(
        update(Counter).where(Counter.business_id == bid).values(current_ticket_id=None)
    )
    await session.execute(delete(QueueEvent).where(QueueEvent.queue_id.in_(queue_ids)))
    # notifications and push subscriptions cascade with their tickets
    await session.execute(delete(Ticket).where(Ticket.queue_id.in_(queue_ids)))
    # cascades services, counters (+ counter_services), queues (+ ticket_counters), memberships
    await session.execute(delete(Business).where(Business.id == bid))
    if user_ids:
        # every former member (the demo owner and any staff the visitor added) left without
        # a membership; users who still belong to another business survive
        await session.execute(
            delete(User).where(
                User.id.in_(user_ids),
                ~exists().where(Membership.user_id == User.id),
            )
        )
    return True


def _busy_until(
    c: CounterState, free_at: datetime, stats: dict[uuid.UUID, ServiceStats]
) -> CounterState:
    """`c` busy with one of its services, freeing up at `free_at` by the estimator's mean."""
    sid = min((s for s in c.service_ids if s in stats), default=None)
    if sid is None or not c.is_open:
        return c
    return replace(
        c, busy_service_id=sid, busy_since=free_at - timedelta(seconds=stats[sid].mean_s)
    )


def owner_key(secret: str, ip: str) -> str:
    """Opaque per-visitor key for the 1-sandbox-per-IP cap; the IP itself is never stored."""
    return hmac.new(secret.encode(), f"sandbox:{ip}".encode(), hashlib.sha256).hexdigest()


def _live(real_now: datetime) -> Any:
    return (Business.is_demo.is_(True), Business.created_at > real_now - SANDBOX_TTL)


async def find_live_sandbox(
    session: AsyncSession, owner: str, real_now: datetime
) -> tuple[User, Business] | None:
    """The unexpired sandbox this visitor already owns, with its owner user, if any."""
    row = (
        await session.execute(
            select(User, Business)
            .join(Membership, Membership.user_id == User.id)
            .join(Business, Business.id == Membership.business_id)
            .where(
                *_live(real_now),
                Membership.role == Role.OWNER,
                Business.settings["sim"]["owner"].as_string() == owner,
            )
            .order_by(Business.created_at.desc())
            .limit(1)
        )
    ).first()
    return (row[0], row[1]) if row else None


async def make_room(session: AsyncSession, real_now: datetime, cap: int) -> int:
    """Delete the oldest live sandboxes until fewer than `cap` remain. Commits each delete."""
    ids = list(
        await session.scalars(
            select(Business.id).where(*_live(real_now)).order_by(Business.created_at)
        )
    )
    deleted = 0
    for bid in ids[: max(0, len(ids) - cap + 1)]:
        if await _delete_sandbox(session, bid):
            await session.commit()
            deleted += 1
        else:
            await session.rollback()
    return deleted
