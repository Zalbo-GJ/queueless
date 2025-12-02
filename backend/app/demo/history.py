"""Deterministic synthetic history for the demo business, so the dashboard is never empty."""

import random
import secrets
import uuid
from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.hours import local_date
from app.clock import Clock
from app.models import (
    Business,
    Counter,
    CounterService,
    Queue,
    QueueEvent,
    Service,
    Ticket,
    TicketCounter,
    TicketStatus,
)
from app.prediction.estimator import update_ewma
from app.queueing.ordering import display_code, key_for_join

GRACE_S = 180
OPEN_H, CLOSE_H = 9, 17
NAMES = ["Ana", "Ben", "Cleo", "Dev", "Ema", "Finn", "Gia", "Hugo", "Ivy", "Jon", "Kai", "Lena"]
NO_SHOW_RATE = 0.06
CANCEL_RATE = 0.04
# The median prediction is the actual wait times U(0.7, 1.5) and the range is p50 x [0.7, 1.3],
# so actual is inside it when p50/actual is in [0.77, 1.43]: about 82% of the time. A demo
# that is always 100% accurate looks fabricated.
PRED_NOISE = (0.7, 1.5)
RANGE_LO, RANGE_HI = 0.7, 1.3


async def seed_history(
    session: AsyncSession,
    biz: Business,
    services: list[Service],
    counters: list[Counter],
    user_id: uuid.UUID,
    clock: Clock,
    days: int = 14,
    seed: int = 7,
) -> int:
    """Add `days` closed past queues with tickets and events (bulk, no per-row flushes)."""
    rng = random.Random(seed)
    tz = ZoneInfo(biz.timezone)
    today = local_date(biz.timezone, clock.now())
    actor = f"user:{user_id}"

    links = (
        await session.execute(
            select(CounterService.counter_id, CounterService.service_id).where(
                CounterService.counter_id.in_([c.id for c in counters])
            )
        )
    ).all()
    serves: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)  # service -> counters
    order = {c.id: i for i, c in enumerate(counters)}
    for counter_id, service_id in sorted(links, key=lambda link: order[link[0]]):
        serves[service_id].append(counter_id)  # stable: index in `counters`, never DB order
    svc_by_id = {s.id: s for s in services if serves.get(s.id)}
    svc_ids = list(svc_by_id)
    if not svc_ids:
        return 0

    def at(day: Any, seconds: float) -> datetime:
        base = datetime.combine(day, time(OPEN_H), tzinfo=tz)
        return (base + timedelta(seconds=seconds)).astimezone(UTC)

    rows: list[Any] = []
    all_events: list[QueueEvent] = []
    all_counters: list[TicketCounter] = []
    done: list[tuple[datetime, uuid.UUID, float]] = []  # (finished_at, service_id, duration)
    n_tickets = 0

    for offset in range(days, 0, -1):
        day = today - timedelta(days=offset)
        queue = Queue(id=uuid.uuid4(), business_id=biz.id, date=day, is_open=False)
        rows.append(queue)
        events: list[QueueEvent] = []

        def ev(
            t: Ticket,
            type_: str,
            when: datetime,
            who: str,
            payload: dict[str, Any] | None = None,
            q: Queue = queue,
            out: list[QueueEvent] = events,
        ) -> None:
            out.append(
                QueueEvent(
                    queue_id=q.id,
                    ticket_id=t.id,
                    type=type_,
                    payload=payload or {},
                    actor=who,
                    created_at=when,
                )
            )

        arrivals = sorted(
            rng.uniform(0, (CLOSE_H - OPEN_H) * 3600) for _ in range(rng.randint(30, 50))
        )
        free_at = {c.id: 0.0 for c in counters}
        numbers: dict[uuid.UUID, int] = defaultdict(int)

        for i, arr in enumerate(arrivals):
            sid = rng.choice(svc_ids)
            svc = svc_by_id[sid]
            numbers[sid] += 1
            number = numbers[sid]
            joined = at(day, arr)
            t = Ticket(
                id=uuid.uuid4(),
                queue_id=queue.id,
                service_id=sid,
                number=number,
                display_code=display_code(svc.prefix, number),
                token=secrets.token_urlsafe(16),
                customer_name=NAMES[i % len(NAMES)],
                status=TicketStatus.CANCELLED,
                position_key=key_for_join(joined),
                joined_at=joined,
            )
            ev(t, "joined", joined, "customer")
            roll = rng.random()
            if roll < CANCEL_RATE:
                t.cancelled_at = joined + timedelta(seconds=rng.uniform(60, 600))
                ev(t, "cancelled", t.cancelled_at, "customer")
                rows.append(t)
                n_tickets += 1
                continue

            cid = min(serves[sid], key=lambda c: free_at[c])
            called_s = max(arr + 5, free_at[cid])
            wait = called_s - arr
            t.called_at = at(day, called_s)
            t.counter_id = cid
            p50 = wait * rng.uniform(*PRED_NOISE)
            t.predicted_wait_s, t.predicted_p10_s, t.predicted_p90_s = (
                p50,
                RANGE_LO * p50,
                RANGE_HI * p50,
            )
            ev(t, "called", t.called_at, actor, {"counter_id": str(cid)})

            if roll < CANCEL_RATE + NO_SHOW_RATE:
                t.status = TicketStatus.NO_SHOW
                ev(t, "no_show", at(day, called_s + GRACE_S), actor)
                free_at[cid] = called_s + GRACE_S
            else:
                started_s = called_s + rng.uniform(5, 45)
                duration = svc.default_duration_s * rng.uniform(0.7, 1.3)
                finished_s = started_s + duration
                t.status = TicketStatus.DONE
                t.started_at = at(day, started_s)
                t.finished_at = at(day, finished_s)
                t.served_by_user_id = user_id
                ev(t, "started", t.started_at, actor)
                ev(t, "finished", t.finished_at, actor, {"duration_s": duration})
                free_at[cid] = finished_s
                done.append((t.finished_at, sid, duration))
            rows.append(t)
            n_tickets += 1
        all_events.extend(events)
        all_counters.extend(
            TicketCounter(queue_id=queue.id, service_id=sid, last_number=n)
            for sid, n in numbers.items()
        )

    for _, sid, duration in sorted(done, key=lambda d: d[0]):
        s = svc_by_id[sid]
        s.ewma_mean_s, s.ewma_var_s, s.completions_count = update_ewma(
            s.ewma_mean_s, s.ewma_var_s, s.completions_count, duration
        )

    # The models have no relationships, so the unit of work does not order tables by FK:
    # flush parents, then the events that reference tickets. Each flush is one batched insert
    # per table, never per row.
    session.add_all([*rows, *all_counters])
    await session.flush()
    session.add_all(all_events)
    await session.flush()
    return n_tickets
