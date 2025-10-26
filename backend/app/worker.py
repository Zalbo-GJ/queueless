import os
from typing import Any

from arq import cron
from arq.connections import RedisSettings

from app.clock import SystemClock
from app.config import Settings
from app.db import make_engine, make_sessionmaker
from app.notifications.channels import channels_from_settings
from app.realtime.broker import RedisPublisher
from app.timers.jobs import (
    JobContext,
    deliver,
    expire_sandboxes_job,
    expire_stale_job,
    grace_expiry,
    process_queue,
    sim_tick,
    still_coming_timeout,
    tick_active,
)
from app.timers.scheduler import ArqScheduler


async def build_context(settings: Settings, pool: Any = None) -> JobContext:
    """Shared by worker startup and tests.

    `pool` is an ArqRedis — in the worker, arq's own `ctx["redis"]`, which arq closes itself.
    Only a pool created here is ours to close. The plain pub/sub client lives under
    `pubsub_redis` so it never shadows arq's `ctx["redis"]`.
    """
    from arq import create_pool
    from redis.asyncio import Redis

    engine = make_engine(settings.database_url)
    owns_pool = pool is None
    if pool is None:
        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    scheduler = ArqScheduler(pool)
    redis = Redis.from_url(settings.redis_url)
    sms, push = channels_from_settings(settings)
    return {
        "engine": engine,
        "pubsub_redis": redis,
        "pool": pool,
        "owns_pool": owns_pool,
        "sessionmaker": make_sessionmaker(engine),
        "clock": SystemClock(),
        "scheduler": scheduler,
        "publisher": RedisPublisher(redis, scheduler),
        "sms": sms,
        "push": push,
        "settings": settings,
    }


async def on_startup(ctx: JobContext) -> None:
    # Reuse arq's own ArqRedis as the scheduler pool instead of opening a second one.
    ctx.update(await build_context(Settings(), pool=ctx["redis"]))  # type: ignore[call-arg]


async def on_shutdown(ctx: JobContext) -> None:
    await ctx["pubsub_redis"].aclose()
    if ctx.get("owns_pool"):
        await ctx["pool"].aclose()
    await ctx["engine"].dispose()


class WorkerSettings:
    functions = [
        process_queue,
        deliver,
        tick_active,
        grace_expiry,
        still_coming_timeout,
        expire_stale_job,
        sim_tick,
        expire_sandboxes_job,
    ]
    cron_jobs = [
        cron(tick_active, second={0, 30}),
        cron(expire_stale_job, second=0),
        # every minute, offset from the others to spread load
        cron(expire_sandboxes_job, second=10),
    ]
    on_startup = on_startup
    on_shutdown = on_shutdown
    # Don't keep results: a deliver job skipped because its row was locked must be
    # re-enqueueable under the same job id (dedupe of *queued* jobs by id still holds).
    keep_result = 0
    redis_settings = RedisSettings.from_dsn(
        os.environ.get("QL_REDIS_URL", "redis://localhost:6379/0")
    )
