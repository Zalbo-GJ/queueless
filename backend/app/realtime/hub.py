import asyncio
import contextlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.websockets import WebSocket

from app.clock import Clock
from app.realtime.broker import RedisPublisher
from app.timers.scheduler import NoopScheduler, Scheduler

log = logging.getLogger(__name__)

Render = Callable[[], Awaitable[dict[str, Any]]]


@dataclass(eq=False)
class _Conn:
    """Per-socket sender state: at most one render+send in flight; later events coalesce."""

    render: Render
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    dirty: bool = False
    event: str = ""


class QueueHub:
    """Per-worker: one Redis psubscribe task fans queue events out to local websockets."""

    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        redis_url: str,
        clock_provider: Callable[[], Clock],
        tick_seconds: float = 30.0,
        send_timeout: float = 5.0,
        reconnect_delay: float = 0.5,
        scheduler: Scheduler | None = None,
    ) -> None:
        self._scheduler: Scheduler = scheduler or NoopScheduler()
        self.sessionmaker = sessionmaker
        self.clock_provider = clock_provider
        self._redis_url = redis_url
        self._tick_seconds = tick_seconds
        self._send_timeout = send_timeout
        self._reconnect_delay = reconnect_delay
        self._dispatched: set[asyncio.Task[None]] = set()
        self._redis: Redis | None = None
        self._tasks: list[asyncio.Task[None]] = []
        self._conns: dict[uuid.UUID, dict[WebSocket, _Conn]] = {}
        self._queue_of: dict[WebSocket, uuid.UUID] = {}
        self.publisher: RedisPublisher

    async def _subscribe(self) -> Any:
        assert self._redis is not None
        pubsub = self._redis.pubsub()
        await pubsub.psubscribe("queue:*")
        return pubsub

    async def start(self) -> None:
        self._redis = Redis.from_url(self._redis_url)
        self.publisher = RedisPublisher(self._redis, self._scheduler)
        pubsub = await self._subscribe()  # subscribed before start() returns
        self._tasks = [
            asyncio.create_task(self._listen(pubsub), name="queue-hub-subscriber"),
            asyncio.create_task(self._tick_loop(), name="queue-hub-tick"),
        ]

    async def stop(self) -> None:
        tasks = [*self._tasks, *self._dispatched]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks = []
        self._dispatched.clear()
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None

    def _dispatch(self, queue_id: uuid.UUID, event: str) -> None:
        """Fan out in its own task so slow clients never block the subscriber or tick loop."""
        task = asyncio.create_task(self.broadcast(queue_id, event))
        self._dispatched.add(task)
        task.add_done_callback(self._dispatched.discard)

    # -- registry -------------------------------------------------------------------------

    def register(self, queue_id: uuid.UUID, ws: WebSocket, render: Render) -> None:
        self._conns.setdefault(queue_id, {})[ws] = _Conn(render)
        self._queue_of[ws] = queue_id

    async def connect(self, queue_id: uuid.UUID, ws: WebSocket, render: Render) -> None:
        """Register and send the "connected" snapshot; it is always the socket's first message."""
        self.register(queue_id, ws, render)
        # No await between register and send_snapshot taking the socket's sender lock, so any
        # event dispatched from now on coalesces behind "connected" instead of overtaking it.
        await self.send_snapshot(ws, "connected")

    def _conn(self, ws: WebSocket) -> _Conn | None:
        queue_id = self._queue_of.get(ws)
        if queue_id is None:
            return None
        return self._conns.get(queue_id, {}).get(ws)

    def unregister(self, ws: WebSocket) -> None:
        queue_id = self._queue_of.pop(ws, None)
        if queue_id is None:
            return
        conns = self._conns.get(queue_id)
        if conns is not None:
            conns.pop(ws, None)
            if not conns:
                del self._conns[queue_id]

    def connection_count(self, queue_id: uuid.UUID) -> int:
        return len(self._conns.get(queue_id, {}))

    # -- fan-out --------------------------------------------------------------------------

    async def send_snapshot(self, ws: WebSocket, event: str) -> None:
        """Render the latest state and send it, coalescing with any send already in flight.

        If a render+send is running for this socket we only mark it dirty; the running sender
        re-renders once more when it finishes, so the last message always reflects the newest
        state and sends on one socket never interleave.
        """
        conn = self._conn(ws)
        if conn is None:
            return
        conn.event = event
        conn.dirty = True
        if conn.lock.locked():
            return
        async with conn.lock:
            while conn.dirty and self._conn(ws) is conn:
                conn.dirty = False
                current = conn.event
                try:
                    # The timeout covers render+send only, never waiting for the lock.
                    await asyncio.wait_for(
                        self._render_and_send(ws, conn, current), self._send_timeout
                    )
                except Exception:  # includes TimeoutError: render/send failed or client too slow
                    log.warning("dropping websocket after failed or slow snapshot", exc_info=True)
                    self.unregister(ws)
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(ws.close(), 1.0)
                    return

    @staticmethod
    async def _render_and_send(ws: WebSocket, conn: _Conn, event: str) -> None:
        data = await conn.render()
        await ws.send_json({"type": "snapshot", "event": event, "data": data})

    async def broadcast(self, queue_id: uuid.UUID, event: str) -> None:
        targets = list(self._conns.get(queue_id, {}))
        await asyncio.gather(*(self.send_snapshot(ws, event) for ws in targets))

    def _resync_all(self) -> None:
        """After a (re)subscribe, events published during the outage were lost: refresh all."""
        for queue_id in list(self._conns):
            self._dispatch(queue_id, "resync")

    async def _listen(self, pubsub: Any) -> None:
        delay = self._reconnect_delay
        while True:
            try:
                if pubsub is None:
                    pubsub = await self._subscribe()
                    delay = self._reconnect_delay
                    self._resync_all()
                async for message in pubsub.listen():
                    if message["type"] != "pmessage":
                        continue
                    try:
                        body = json.loads(message["data"])
                        self._dispatch(uuid.UUID(body["queue_id"]), body["event"])
                    except Exception:
                        log.exception("bad queue message")
                raise ConnectionError("pubsub stream ended")
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("queue subscriber failed; reconnecting in %.1fs", delay)
            finally:
                if pubsub is not None:
                    with contextlib.suppress(Exception):
                        await pubsub.aclose()
                    pubsub = None
            await asyncio.sleep(delay)
            delay = min(delay * 2, 10.0)

    async def _tick_loop(self) -> None:
        while True:
            await asyncio.sleep(self._tick_seconds)
            for queue_id in list(self._conns):
                self._dispatch(queue_id, "tick")
