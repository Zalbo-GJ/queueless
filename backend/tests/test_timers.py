import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.business.hours import local_date
from app.clock import FixedClock
from app.config import Settings
from app.models import (
    Business,
    Notification,
    NotificationChannel,
    NotificationStatus,
    Queue,
    Service,
    Ticket,
)
from app.notifications.channels import ConsoleSmsProvider
from app.queueing.operations import get_or_create_today_queue, join_queue
from app.realtime.broker import RedisPublisher
from app.timers.jobs import deliver, process_queue, tick_active
from app.timers.scheduler import RecordingScheduler


class _FakeRedis:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.published: list[tuple[str, str]] = []

    async def publish(self, channel: str, payload: str) -> None:
        if self.fail:
            raise RuntimeError("boom")
        self.published.append((channel, payload))


def _ctx(
    sessionmaker: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    scheduler: RecordingScheduler,
    sms: ConsoleSmsProvider,
) -> dict:  # type: ignore[type-arg]
    return {
        "sessionmaker": sessionmaker,
        "clock": clock,
        "scheduler": scheduler,
        "publisher": None,
        "sms": sms,
        "push": None,
        "settings": Settings(database_url="x", redis_url="x", jwt_secret="x"),
    }


async def test_queue_change_enqueues_process_queue() -> None:
    sched = RecordingScheduler()
    redis = _FakeRedis()
    pub = RedisPublisher(redis, sched)  # type: ignore[arg-type]
    qid = uuid.uuid4()
    await pub.queue_changed(qid, "joined")
    assert sched.calls == [("process_queue", (str(qid),), 0.0, None)]
    assert len(redis.published) == 1


async def test_publish_and_scheduler_failures_are_independent() -> None:
    sched = RecordingScheduler()
    pub = RedisPublisher(_FakeRedis(fail=True), sched)  # type: ignore[arg-type]
    await pub.queue_changed(uuid.uuid4(), "joined")
    assert len(sched.calls) == 1

    class Boom:
        async def enqueue(self, *a: object, **k: object) -> None:
            raise RuntimeError("x")

    redis = _FakeRedis()
    await RedisPublisher(redis, Boom()).queue_changed(uuid.uuid4(), "joined")  # type: ignore[arg-type]
    assert len(redis.published) == 1


async def _make_ticket_with_rows(
    session: AsyncSession,
    biz: Business,
    svc: Service,
    clock: FixedClock,
    n: int,
    phone: str | None = "+15550001",
) -> list[Notification]:
    t = await join_queue(session, biz, svc.id, "Ann", phone, clock)
    rows = [
        Notification(
            ticket_id=t.id,
            kind="joined",
            channel=NotificationChannel.SMS,
            status=NotificationStatus.PENDING,
            dedupe_key=f"k{i}",
            text="hi",
        )
        for i in range(n)
    ]
    session.add_all(rows)
    await session.commit()
    return rows


async def test_process_queue_enqueues_pending_deliveries(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    biz: Business,
    svc_a: Service,
    clock: FixedClock,
) -> None:
    rows = await _make_ticket_with_rows(session, biz, svc_a, clock, 3, None)
    rows[2].status = NotificationStatus.SENT
    await session.commit()
    t = await session.get(Ticket, rows[0].ticket_id)
    assert t is not None
    sched = RecordingScheduler()
    await process_queue(_ctx(sessionmaker, clock, sched, ConsoleSmsProvider()), str(t.queue_id))
    ids = {c[3] for c in sched.calls if c[0] == "deliver"}
    assert ids == {f"deliver:{rows[0].id}", f"deliver:{rows[1].id}"}
    assert all(c[3] == f"deliver:{c[1][0]}" for c in sched.calls)


async def test_deliver_job_sends(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    biz: Business,
    svc_a: Service,
    clock: FixedClock,
) -> None:
    rows = await _make_ticket_with_rows(session, biz, svc_a, clock, 1)
    await deliver(
        _ctx(sessionmaker, clock, RecordingScheduler(), ConsoleSmsProvider()), str(rows[0].id)
    )
    async with sessionmaker() as s:
        n = await s.get(Notification, rows[0].id)
    assert n is not None
    assert n.status == NotificationStatus.SENT


async def test_tick_active_only_busy_queues(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    biz: Business,
    svc_a: Service,
    clock: FixedClock,
) -> None:
    t = await join_queue(session, biz, svc_a.id, "Ann", None, clock)
    await session.commit()
    busy = t.queue_id
    # yesterday's queue with a waiting ticket
    yq = Queue(
        business_id=biz.id,
        date=local_date(biz.timezone, clock.now()) - timedelta(days=1),
        is_open=True,
        created_at=clock.now(),
    )
    session.add(yq)
    await session.flush()
    session.add(
        Ticket(
            queue_id=yq.id,
            service_id=svc_a.id,
            number=1,
            display_code="A-001",
            token="y" * 22,
            customer_name="Old",
            status="waiting",
            position_key=1.0,
            joined_at=clock.now(),
        )
    )
    await session.commit()
    # empty today queue for another business
    other = Business(slug="o2", name="O2", timezone="UTC", opening_hours={}, settings={})
    session.add(other)
    await session.flush()
    await get_or_create_today_queue(session, other, clock)
    await session.commit()

    sched = RecordingScheduler()
    await tick_active(_ctx(sessionmaker, clock, sched, ConsoleSmsProvider()))
    assert [c[:2] for c in sched.calls] == [("process_queue", (str(busy),))]


async def test_worker_end_to_end(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    biz: Business,
    svc_a: Service,
    clock: FixedClock,
    redis_url: str,
) -> None:
    """process_queue -> deliver through a real arq pool and Worker on the test Redis."""
    from arq import create_pool
    from arq.connections import RedisSettings
    from arq.worker import Worker
    from redis.asyncio import Redis

    from app.timers.jobs import grace_expiry, still_coming_timeout
    from app.timers.scheduler import ArqScheduler

    ticket = await join_queue(session, biz, svc_a.id, "Ann", "+15550001", clock)
    await session.commit()
    sms_row = (
        await session.execute(
            select(Notification).where(
                Notification.ticket_id == ticket.id,
                Notification.channel == NotificationChannel.SMS,
            )
        )
    ).scalar_one()
    assert sms_row.status == NotificationStatus.PENDING
    queue_id, sms_id = str(ticket.queue_id), sms_row.id

    pool = await create_pool(RedisSettings.from_dsn(redis_url))
    redis = Redis.from_url(redis_url)
    try:
        await pool.flushdb()
        scheduler = ArqScheduler(pool)
        sms = ConsoleSmsProvider()
        ctx = {
            "sessionmaker": sessionmaker,
            "clock": clock,
            "scheduler": scheduler,
            "publisher": RedisPublisher(redis, scheduler),
            "sms": sms,
            "push": None,
            "settings": Settings(database_url="x", redis_url=redis_url, jwt_secret="x"),
        }
        await pool.enqueue_job("process_queue", queue_id)
        # A burst worker exits once the queue is empty, which can be before a job it ran has
        # enqueued follow-ups (process_queue -> deliver), so drain in rounds. Worker.main()
        # closes the pool it was given, so each round gets its own.
        for _ in range(3):
            worker_pool = await create_pool(RedisSettings.from_dsn(redis_url))
            worker = Worker(
                functions=[process_queue, deliver, grace_expiry, still_coming_timeout],
                redis_pool=worker_pool,
                burst=True,
                ctx=dict(ctx),
                keep_result=0,
                handle_signals=False,
            )
            await worker.main()
    finally:
        await redis.aclose()
        await pool.aclose()

    session.expire_all()
    row = await session.get(Notification, sms_id)
    assert row is not None
    assert row.status == NotificationStatus.SENT
