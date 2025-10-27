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
