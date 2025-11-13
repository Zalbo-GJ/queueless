import json
import logging
import uuid
from typing import Protocol

from redis.asyncio import Redis
from starlette.requests import HTTPConnection

from app.timers.scheduler import Scheduler

log = logging.getLogger(__name__)


def channel(queue_id: uuid.UUID) -> str:
    return f"queue:{queue_id}"


class Publisher(Protocol):
    async def queue_changed(self, queue_id: uuid.UUID, event_type: str) -> None: ...


class NoopPublisher:
    async def queue_changed(self, queue_id: uuid.UUID, event_type: str) -> None:
        return None


class RedisPublisher:
    def __init__(self, redis: Redis, scheduler: Scheduler) -> None:
        self._redis = redis
        self._scheduler = scheduler

    async def queue_changed(self, queue_id: uuid.UUID, event_type: str) -> None:
        # The DB change is already committed; a failed publish must not become a 500.
        try:
            payload = json.dumps({"queue_id": str(queue_id), "event": event_type})
            await self._redis.publish(channel(queue_id), payload)
        except Exception:
            log.exception("failed to publish queue change for %s", queue_id)
        # Independent of the publish above: either failing must not skip the other.
        try:
            await self._scheduler.enqueue("process_queue", str(queue_id))
        except Exception:
            log.exception("failed to enqueue process_queue for %s", queue_id)


_noop = NoopPublisher()


def get_publisher(conn: HTTPConnection) -> Publisher:
    hub = getattr(conn.app.state, "hub", None)
    if hub is not None:
        publisher: Publisher = hub.publisher
        return publisher
    return _noop
