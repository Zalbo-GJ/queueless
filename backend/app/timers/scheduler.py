from datetime import timedelta
from typing import Protocol

from arq.connections import ArqRedis
from starlette.requests import HTTPConnection


class Scheduler(Protocol):
    async def enqueue(
        self, job: str, *args: str, defer_by: float = 0.0, job_id: str | None = None
    ) -> None: ...


class ArqScheduler:
    def __init__(self, pool: ArqRedis) -> None:
        self._pool = pool

    async def enqueue(
        self, job: str, *args: str, defer_by: float = 0.0, job_id: str | None = None
    ) -> None:
        await self._pool.enqueue_job(
            job, *args, _defer_by=timedelta(seconds=defer_by), _job_id=job_id
        )


class NoopScheduler:
    async def enqueue(
        self, job: str, *args: str, defer_by: float = 0.0, job_id: str | None = None
    ) -> None:
        return None


class RecordingScheduler:
    """Test double: records calls, deduping by job_id like arq."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[str, ...], float, str | None]] = []

    async def enqueue(
        self, job: str, *args: str, defer_by: float = 0.0, job_id: str | None = None
    ) -> None:
        if job_id is not None and any(c[3] == job_id for c in self.calls):
            return
        self.calls.append((job, args, defer_by, job_id))


_noop_scheduler = NoopScheduler()


def get_scheduler(conn: HTTPConnection) -> Scheduler:
    """The app's job scheduler (set in the lifespan); a no-op outside it."""
    scheduler: Scheduler | None = getattr(conn.app.state, "scheduler", None)
    return scheduler if scheduler is not None else _noop_scheduler
