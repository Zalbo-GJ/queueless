import asyncio
import threading
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient, WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from app.clock import FixedClock, get_clock
from app.config import Settings
from app.main import create_app
from app.realtime.hub import QueueHub
from tests.conftest import TEST_JWT_SECRET, Seeded

TIMEOUT = 5.0


def _make_worker(
    postgres_url: str, redis_url: str, clock: FixedClock, **extra: Any
) -> Iterator[TestClient]:
    settings = Settings(
        database_url=postgres_url, redis_url=redis_url, jwt_secret=TEST_JWT_SECRET, **extra
    )
    application = create_app(settings)
    application.dependency_overrides[get_clock] = lambda: clock
    with TestClient(application) as c:
        yield c


@pytest.fixture
def worker_a(
    postgres_url: str, redis_url: str, app: FastAPI, clock: FixedClock
) -> Iterator[TestClient]:
    yield from _make_worker(postgres_url, redis_url, clock)


@pytest.fixture
def worker_b(
    postgres_url: str, redis_url: str, app: FastAPI, clock: FixedClock
) -> Iterator[TestClient]:
    yield from _make_worker(postgres_url, redis_url, clock)


@pytest.fixture
def ticking_worker(
    postgres_url: str, redis_url: str, app: FastAPI, clock: FixedClock
) -> Iterator[TestClient]:
    yield from _make_worker(postgres_url, redis_url, clock, ws_tick_seconds=0.2)


def recv(ws: WebSocketTestSession, timeout: float = TIMEOUT) -> dict[str, Any]:
    """receive_json with a timeout so a missing message fails instead of hanging."""
    box: dict[str, Any] = {}

    def run() -> None:
        try:
            box["msg"] = ws.receive_json()
        except BaseException as exc:  # noqa: BLE001
            box["err"] = exc

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        pytest.fail(f"no websocket message within {timeout}s")
    if "err" in box:
        raise box["err"]
    msg: dict[str, Any] = box["msg"]
    return msg


@pytest.fixture
def staff_cookie(staff_client: httpx.AsyncClient) -> dict[str, str]:
    return {"ql_session": staff_client.cookies["ql_session"]}


@pytest.fixture
def ticket_token(worker_a: TestClient, seeded_biz: Seeded) -> str:
    r = worker_a.post(
        f"/api/public/businesses/{seeded_biz.slug}/tickets",
        json={"service_id": str(seeded_biz.svc_a), "customer_name": "Ann"},
    )
    assert r.status_code == 201, r.text
    token: str = r.json()["token"]
    return token


def test_ticket_socket_gets_snapshot_on_connect(worker_a: TestClient, ticket_token: str) -> None:
    with worker_a.websocket_connect(f"/ws/tickets/{ticket_token}") as ws:
        msg = recv(ws)
        assert msg["type"] == "snapshot" and msg["event"] == "connected"
        assert msg["data"]["status"] == "waiting"


def test_change_on_worker_a_reaches_socket_on_worker_b(
    worker_a: TestClient,
    worker_b: TestClient,
    staff_cookie: dict[str, str],
    ticket_token: str,
    seeded_biz: Seeded,
) -> None:
    worker_a.cookies.set("ql_session", staff_cookie["ql_session"])
    with worker_b.websocket_connect(f"/ws/tickets/{ticket_token}") as ws:
        assert recv(ws)["event"] == "connected"
        r = worker_a.post(f"/api/console/counters/{seeded_biz.counter_id}/call-next")
        assert r.status_code == 200, r.text
        msg = recv(ws)
        assert msg["event"] == "called" and msg["data"]["status"] == "called"


def test_console_socket_gets_snapshot_and_updates(
    worker_a: TestClient,
    worker_b: TestClient,
    staff_cookie: dict[str, str],
    ticket_token: str,
    seeded_biz: Seeded,
) -> None:
    worker_a.cookies.set("ql_session", staff_cookie["ql_session"])
    worker_b.cookies.set("ql_session", staff_cookie["ql_session"])
    with worker_b.websocket_connect("/ws/console") as ws:
        first = recv(ws)
        assert first["event"] == "connected" and len(first["data"]["waiting"]) == 1
        worker_a.post(f"/api/console/counters/{seeded_biz.counter_id}/call-next")
        msg = recv(ws)
        assert msg["event"] == "called" and msg["data"]["waiting"] == []


def test_console_socket_rejects_anonymous(worker_a: TestClient) -> None:
    with worker_a.websocket_connect("/ws/console") as ws, pytest.raises(WebSocketDisconnect) as e:
        recv(ws)
    assert e.value.code == 4401


def test_unknown_ticket_socket_closes_4404(worker_a: TestClient) -> None:
    with (
        worker_a.websocket_connect("/ws/tickets/nope") as ws,
        pytest.raises(WebSocketDisconnect) as e,
    ):
        recv(ws)
    assert e.value.code == 4404


def test_tick_resends_snapshot(ticking_worker: TestClient, ticket_token_ticking: str) -> None:
    with ticking_worker.websocket_connect(f"/ws/tickets/{ticket_token_ticking}") as ws:
        assert recv(ws)["event"] == "connected"
        assert recv(ws)["event"] == "tick"


@pytest.fixture
def ticket_token_ticking(ticking_worker: TestClient, seeded_biz: Seeded) -> str:
    r = ticking_worker.post(
        f"/api/public/businesses/{seeded_biz.slug}/tickets",
        json={"service_id": str(seeded_biz.svc_a), "customer_name": "Tick"},
    )
    token: str = r.json()["token"]
    return token


class _BadSocket:
    async def send_json(self, data: Any) -> None:
        raise RuntimeError("closed")


class _GoodSocket:
    def __init__(self) -> None:
        self.sent: list[Any] = []

    async def send_json(self, data: Any) -> None:
        self.sent.append(data)


async def test_failed_send_unregisters_socket() -> None:
    hub = QueueHub(None, "redis://unused", lambda: None, 30.0)  # type: ignore[arg-type]
    qid = uuid.uuid4()
    bad, good = _BadSocket(), _GoodSocket()

    async def render() -> dict[str, Any]:
        return {"x": 1}

    hub.register(qid, bad, render)  # type: ignore[arg-type]
    hub.register(qid, good, render)  # type: ignore[arg-type]
    await hub.broadcast(qid, "called")
    assert good.sent == [{"type": "snapshot", "event": "called", "data": {"x": 1}}]
    assert hub.connection_count(qid) == 1


class _HangingSocket:
    def __init__(self) -> None:
        self.closed = False

    async def send_json(self, data: Any) -> None:
        await asyncio.sleep(3600)

    async def close(self, code: int = 1000) -> None:
        self.closed = True


async def _wait_for(pred: Callable[[], bool], timeout: float = 3.0) -> None:
    async with asyncio.timeout(timeout):
        while not pred():
            await asyncio.sleep(0.02)


async def test_hung_socket_does_not_block_other_sockets(redis_url: str) -> None:
    hub = QueueHub(None, redis_url, lambda: None, 30.0, send_timeout=0.3)  # type: ignore[arg-type]
    await hub.start()
    try:
        q1, q2 = uuid.uuid4(), uuid.uuid4()
        hung, same_q, other_q = _HangingSocket(), _GoodSocket(), _GoodSocket()

        async def render() -> dict[str, Any]:
            return {"x": 1}

        hub.register(q1, hung, render)  # type: ignore[arg-type]
        hub.register(q1, same_q, render)  # type: ignore[arg-type]
        hub.register(q2, other_q, render)  # type: ignore[arg-type]
        await hub.publisher.queue_changed(q1, "called")
        await hub.publisher.queue_changed(q2, "called")
        await _wait_for(lambda: bool(same_q.sent) and bool(other_q.sent))
        await _wait_for(lambda: hub.connection_count(q1) == 1)
        assert hung.closed
    finally:
        await hub.stop()


class _FlakyHub(QueueHub):
    """First subscription's stream raises; later ones are real."""

    calls = 0

    async def _subscribe(self) -> Any:
        _FlakyHub.calls += 1
        if _FlakyHub.calls == 1:

            class Boom:
                def listen(self) -> Any:
                    raise ConnectionError("redis went away")

                async def aclose(self) -> None:
                    return None

            return Boom()
        return await super()._subscribe()


async def test_subscriber_logs_and_resubscribes(
    redis_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    _FlakyHub.calls = 0
    hub = _FlakyHub(None, redis_url, lambda: None, 30.0, reconnect_delay=0.05)  # type: ignore[arg-type]
    caplog.set_level("ERROR", logger="app.realtime.hub")
    await hub.start()
    try:
        qid = uuid.uuid4()
        sock = _GoodSocket()

        async def render() -> dict[str, Any]:
            return {"x": 1}

        hub.register(qid, sock, render)  # type: ignore[arg-type]
        await _wait_for(lambda: _FlakyHub.calls >= 2)
        await asyncio.sleep(0.2)  # let the new psubscribe settle
        await hub.publisher.queue_changed(qid, "called")
        await _wait_for(lambda: any(m["event"] == "called" for m in sock.sent))
        assert any("subscriber failed" in r.message for r in caplog.records)
    finally:
        await hub.stop()


# ---- ordering / coalescing ----


class _Db:
    """Stands in for the DB: renders read `version`; the first render is slow."""

    def __init__(self, slow_first: float = 0.3) -> None:
        self.version = 1
        self.renders = 0
        self.slow_first = slow_first

    async def render(self) -> dict[str, Any]:
        self.renders += 1
        seen = self.version
        if self.renders == 1:
            await asyncio.sleep(self.slow_first)
        return {"version": seen}


def _offline_hub(**kw: Any) -> QueueHub:
    return QueueHub(None, "redis://unused", lambda: None, 30.0, **kw)  # type: ignore[arg-type]


async def _drain(hub: QueueHub) -> None:
    await _wait_for(lambda: not hub._dispatched)


async def test_slow_older_render_never_overwrites_newer_snapshot() -> None:
    hub = _offline_hub()
    qid, db, sock = uuid.uuid4(), _Db(), _GoodSocket()
    hub.register(qid, sock, db.render)  # type: ignore[arg-type]
    hub._dispatch(qid, "joined")  # renders version 1, slowly
    await asyncio.sleep(0.05)
    db.version = 2
    hub._dispatch(qid, "called")  # renders version 2, fast
    await _drain(hub)
    assert sock.sent[-1]["data"] == {"version": 2}
    assert sock.sent[-1]["event"] == "called"


async def test_bursts_coalesce_into_one_rerender() -> None:
    hub = _offline_hub()
    qid, db, sock = uuid.uuid4(), _Db(), _GoodSocket()
    hub.register(qid, sock, db.render)  # type: ignore[arg-type]
    hub._dispatch(qid, "joined")
    await asyncio.sleep(0.05)
    db.version = 2
    for _ in range(5):
        hub._dispatch(qid, "joined")
    await _drain(hub)
    assert [m["data"]["version"] for m in sock.sent] == [1, 2]


class _ConcurrencyCheckingSocket(_GoodSocket):
    def __init__(self) -> None:
        super().__init__()
        self.in_flight = 0
        self.max_in_flight = 0

    async def send_json(self, data: Any) -> None:
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        await asyncio.sleep(0.02)
        self.sent.append(data)
        self.in_flight -= 1


async def test_sends_on_one_socket_are_serialized() -> None:
    hub = _offline_hub()
    qid, sock = uuid.uuid4(), _ConcurrencyCheckingSocket()

    async def render() -> dict[str, Any]:
        return {"x": 1}

    hub.register(qid, sock, render)  # type: ignore[arg-type]
    for _ in range(5):
        hub._dispatch(qid, "joined")
    await _drain(hub)
    assert sock.max_in_flight == 1


async def test_connected_is_always_the_first_message() -> None:
    hub = _offline_hub()
    qid, db, sock = uuid.uuid4(), _Db(), _GoodSocket()
    connect = asyncio.create_task(hub.connect(qid, sock, db.render))  # type: ignore[arg-type]
    await asyncio.sleep(0.05)  # "connected" render is in flight (slow)
    db.version = 2
    hub._dispatch(qid, "called")
    await connect
    await _drain(hub)
    assert sock.sent[0]["event"] == "connected"
    assert sock.sent[-1]["data"] == {"version": 2}


async def test_send_timeout_drops_slow_render() -> None:
    hub = _offline_hub(send_timeout=0.1)
    qid, sock = uuid.uuid4(), _HangingSocket()

    async def render() -> dict[str, Any]:
        await asyncio.sleep(3600)
        return {}

    hub.register(qid, sock, render)  # type: ignore[arg-type]
    hub._dispatch(qid, "joined")
    await _drain(hub)
    assert hub.connection_count(qid) == 0 and sock.closed


async def test_resubscribe_dispatches_resync_to_registered_queues(redis_url: str) -> None:
    _FlakyHub.calls = 0
    hub = _FlakyHub(None, redis_url, lambda: None, 30.0, reconnect_delay=0.05)  # type: ignore[arg-type]
    qid, sock = uuid.uuid4(), _GoodSocket()

    async def render() -> dict[str, Any]:
        return {"x": 1}

    hub.register(qid, sock, render)  # type: ignore[arg-type]
    await hub.start()
    try:
        await _wait_for(lambda: bool(sock.sent))  # nothing published: only a resync can send
        assert sock.sent[0]["event"] == "resync"
    finally:
        await hub.stop()
