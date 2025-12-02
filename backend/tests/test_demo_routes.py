import asyncio
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clock import FixedClock
from app.models import Business, Counter, Queue, Ticket
from app.queueing.snapshot import build_public_snapshot
from app.timers.scheduler import RecordingScheduler, get_scheduler
from tests.conftest import Seeded
from tests.test_demo import demo_on  # noqa: F401


@pytest.fixture
def sched(app: FastAPI) -> Iterator[RecordingScheduler]:
    rec = RecordingScheduler()
    app.dependency_overrides[get_scheduler] = lambda: rec
    yield rec
    app.dependency_overrides.pop(get_scheduler, None)


async def _open_demo(client: httpx.AsyncClient) -> dict[str, Any]:
    r = await client.post("/api/auth/demo")
    assert r.status_code == 201, r.text
    biz: dict[str, Any] = r.json()["business"]
    return biz


async def _biz(session: AsyncSession, biz_id: str) -> Business:
    biz = await session.get(Business, uuid.UUID(biz_id), populate_existing=True)
    assert biz is not None
    return biz


async def _counter_ids(client: httpx.AsyncClient) -> list[str]:
    state = (await client.get("/api/demo/state")).json()
    return [c["id"] for c in state["counters"]]


@pytest.mark.usefixtures("demo_on")
async def test_state(client: httpx.AsyncClient, clock: FixedClock, session: AsyncSession) -> None:
    b = await _open_demo(client)
    r = await client.get("/api/demo/state")
    assert r.status_code == 200, r.text
    state = r.json()
    biz = await _biz(session, b["id"])
    assert state["scale"] == 10
    assert state["running"] is False
    assert state["taken_over"] == []
    assert [c["name"] for c in state["counters"]] == ["Counter 1", "Counter 2", "Counter 3"]
    counters = (await session.scalars(select(Counter).where(Counter.business_id == biz.id))).all()
    assert {c["id"] for c in state["counters"]} == {str(c.id) for c in counters}
    expires = datetime.fromisoformat(state["expires_at"])
    assert expires == biz.created_at + timedelta(minutes=60)
    # real anchor = the (fixed) clock at creation, so the sim clock sits on its anchor
    assert datetime.fromisoformat(state["sim_now"]) == datetime.fromisoformat(
        biz.settings["sim"]["sim_anchor"]
    )
    clock.advance(6)  # 6 real seconds = 1 simulated minute
    later = (await client.get("/api/demo/state")).json()
    assert datetime.fromisoformat(later["sim_now"]) - datetime.fromisoformat(
        state["sim_now"]
    ) == timedelta(minutes=1)


@pytest.mark.usefixtures("demo_on")
async def test_start_enqueues_tick_and_bumps_generation(
    client: httpx.AsyncClient,
    clock: FixedClock,
    session: AsyncSession,
    sched: RecordingScheduler,
) -> None:
    b = await _open_demo(client)
    r = await client.post("/api/demo/simulation", json={"running": True})
    assert r.status_code == 200, r.text
    assert r.json()["running"] is True
    sim = (await _biz(session, b["id"])).settings["sim"]
    assert sim["running"] is True and sim["generation"] == 1
    assert sched.calls == [("sim_tick", (b["id"], "1"), 0.0, f"sim:{b['id']}:1:0")]

    # starting again while running: no second chain, same generation
    again = await client.post("/api/demo/simulation", json={"running": True})
    assert again.status_code == 200 and again.json()["running"] is True
    assert (await _biz(session, b["id"])).settings["sim"]["generation"] == 1
    assert len(sched.calls) == 1

    # pause then restart: a new generation and a fresh chain
    await client.post("/api/demo/simulation", json={"running": False})
    await client.post("/api/demo/simulation", json={"running": True})
    assert (await _biz(session, b["id"])).settings["sim"]["generation"] == 2
    assert sched.calls[-1] == ("sim_tick", (b["id"], "2"), 0.0, f"sim:{b['id']}:2:0")


@pytest.mark.usefixtures("demo_on")
async def test_pause_sets_running_false(
    client: httpx.AsyncClient,
    clock: FixedClock,
    session: AsyncSession,
    sched: RecordingScheduler,
) -> None:
    b = await _open_demo(client)
    await client.post("/api/demo/simulation", json={"running": True})
    r = await client.post("/api/demo/simulation", json={"running": False})
    assert r.status_code == 200 and r.json()["running"] is False
    sim = (await _biz(session, b["id"])).settings["sim"]
    assert sim["running"] is False and sim["generation"] == 1
    # pausing a paused simulation is a no-op
    r = await client.post("/api/demo/simulation", json={"running": False})
    assert r.status_code == 200 and r.json()["running"] is False
    assert len(sched.calls) == 1


@pytest.mark.usefixtures("demo_on")
async def test_simulation_body_validated(client: httpx.AsyncClient, clock: FixedClock) -> None:
    await _open_demo(client)
    assert (await client.post("/api/demo/simulation", json={})).status_code == 422


@pytest.mark.usefixtures("demo_on")
async def test_takeover_handback(
    client: httpx.AsyncClient, clock: FixedClock, session: AsyncSession
) -> None:
    b = await _open_demo(client)
    c1, c2, _ = await _counter_ids(client)
    r = await client.post(f"/api/demo/counters/{c1}/takeover")
    assert r.status_code == 200, r.text
    assert r.json()["taken_over"] == [c1]
    r = await client.post(f"/api/demo/counters/{c1}/takeover")  # idempotent
    assert r.json()["taken_over"] == [c1]
    r = await client.post(f"/api/demo/counters/{c2}/takeover")
    assert sorted(r.json()["taken_over"]) == sorted([c1, c2])
    assert sorted((await _biz(session, b["id"])).settings["sim"]["taken_over"]) == sorted([c1, c2])

    r = await client.post(f"/api/demo/counters/{c1}/handback")
    assert r.status_code == 200 and r.json()["taken_over"] == [c2]
    r = await client.post(f"/api/demo/counters/{c1}/handback")  # not taken over: no-op
    assert r.status_code == 200 and r.json()["taken_over"] == [c2]
    assert (await _biz(session, b["id"])).settings["sim"]["taken_over"] == [c2]


@pytest.mark.usefixtures("demo_on")
async def test_takeover_other_business_404(
    client: httpx.AsyncClient,
    clock: FixedClock,
    counter_of_biz_b: Counter,
) -> None:
    await _open_demo(client)
    for action in ("takeover", "handback"):
        r = await client.post(f"/api/demo/counters/{counter_of_biz_b.id}/{action}")
        assert r.status_code == 404 and r.json() == {"detail": "not_found"}
        r = await client.post(f"/api/demo/counters/{uuid.uuid4()}/{action}")
        assert r.status_code == 404 and r.json() == {"detail": "not_found"}


async def test_non_sandbox_404(owner_client: httpx.AsyncClient, clock: FixedClock) -> None:
    calls = [
        owner_client.get("/api/demo/state"),
        owner_client.post("/api/demo/simulation", json={"running": True}),
        owner_client.post(f"/api/demo/counters/{uuid.uuid4()}/takeover"),
        owner_client.post(f"/api/demo/counters/{uuid.uuid4()}/handback"),
    ]
    for call in calls:
        r = await call
        assert r.status_code == 404 and r.json() == {"detail": "not_found"}


async def test_demo_routes_require_login(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/demo/state")).status_code == 401


@pytest.mark.usefixtures("demo_on")
async def test_console_rejects_simulated_counter(
    client: httpx.AsyncClient,
    clock: FixedClock,
    sched: RecordingScheduler,
) -> None:
    await _open_demo(client)
    c1, c2, _ = await _counter_ids(client)
    # paused: the visitor may drive every counter
    assert (await client.post(f"/api/console/counters/{c2}/finish")).status_code == 200

    await client.post("/api/demo/simulation", json={"running": True})
    r = await client.post(f"/api/console/counters/{c1}/finish")
    assert r.status_code == 409 and r.json() == {"detail": "simulated_counter"}

    await client.post(f"/api/demo/counters/{c1}/takeover")
    r = await client.post(f"/api/console/counters/{c1}/finish")
    assert r.status_code == 200, r.text

    await client.post(f"/api/demo/counters/{c1}/handback")
    r = await client.post(f"/api/console/counters/{c1}/call-next")
    assert r.status_code == 409 and r.json() == {"detail": "simulated_counter"}


async def test_console_normal_business_unaffected(
    staff_client: httpx.AsyncClient, seeded_biz: Seeded
) -> None:
    r = await staff_client.post(f"/api/console/counters/{seeded_biz.counter_id}/pause")
    assert r.status_code == 200, r.text


@pytest.mark.usefixtures("demo_on")
async def test_public_views_have_demo(
    client: httpx.AsyncClient,
    clock: FixedClock,
    session: AsyncSession,
    seeded_biz: Seeded,
) -> None:
    b = await _open_demo(client)
    biz = await _biz(session, b["id"])
    sim_anchor = datetime.fromisoformat(biz.settings["sim"]["sim_anchor"])

    page = (await client.get(f"/api/public/businesses/{b['slug']}")).json()
    assert page["demo"]["scale"] == 10
    assert datetime.fromisoformat(page["demo"]["sim_now"]) == sim_anchor
    svc_id = page["services"][0]["id"]
    joined = await client.post(
        f"/api/public/businesses/{b['slug']}/tickets",
        json={"service_id": svc_id, "customer_name": "Visitor"},
    )
    assert joined.status_code == 201, joined.text
    assert joined.json()["demo"]["scale"] == 10
    view = (await client.get(f"/api/public/tickets/{joined.json()['token']}")).json()
    assert view["demo"]["scale"] == 10
    assert datetime.fromisoformat(view["demo"]["sim_now"]) == sim_anchor

    token = joined.json()["token"]
    queue_id = (await session.scalars(select(Ticket.queue_id).where(Ticket.token == token))).one()
    snap = await build_public_snapshot(session, queue_id, FixedClock(sim_anchor))
    assert snap.demo is not None and snap.demo.scale == 10

    # a normal business: demo is null everywhere
    normal = (await client.get(f"/api/public/businesses/{seeded_biz.slug}")).json()
    assert normal["demo"] is None
    j = await client.post(
        f"/api/public/businesses/{seeded_biz.slug}/tickets",
        json={"service_id": str(seeded_biz.svc_a), "customer_name": "Ira"},
    )
    assert j.json()["demo"] is None
    assert (await client.get(f"/api/public/tickets/{j.json()['token']}")).json()["demo"] is None
    nq = (
        await session.scalars(select(Queue.id).where(Queue.business_id == seeded_biz.business_id))
    ).one()
    assert (await build_public_snapshot(session, nq, clock)).demo is None


@pytest.mark.usefixtures("demo_on")
async def test_state_exact_keys(client: httpx.AsyncClient, clock: FixedClock) -> None:
    await _open_demo(client)
    r = await client.get("/api/demo/state")
    assert '"scale":10,' in r.text  # an int, not 10.0
    state = r.json()
    assert set(state) == {"sim_now", "scale", "running", "taken_over", "expires_at", "counters"}
    assert type(state["scale"]) is int
    assert all(set(c) == {"id", "name"} for c in state["counters"])
    slug = (await client.get("/api/auth/me")).json()["business"]["slug"]
    b = await client.get(f"/api/public/businesses/{slug}")
    assert set(b.json()["demo"]) == {"sim_now", "scale"} and '"scale":10}' in b.text


class _BrokenScheduler:
    async def enqueue(self, job: str, *args: str, **kw: Any) -> None:
        raise ConnectionError("redis down")


@pytest.mark.usefixtures("demo_on")
async def test_start_with_failing_scheduler_stays_paused(
    app: FastAPI, client: httpx.AsyncClient, clock: FixedClock, session: AsyncSession
) -> None:
    b = await _open_demo(client)
    app.dependency_overrides[get_scheduler] = lambda: _BrokenScheduler()
    try:
        with pytest.raises(ConnectionError):
            await client.post("/api/demo/simulation", json={"running": True})
    finally:
        app.dependency_overrides.pop(get_scheduler, None)
    sim = (await _biz(session, b["id"])).settings["sim"]
    assert sim["running"] is False and sim["generation"] == 0
    assert (await client.get("/api/demo/state")).json()["running"] is False

    rec = RecordingScheduler()
    app.dependency_overrides[get_scheduler] = lambda: rec
    try:
        r = await client.post("/api/demo/simulation", json={"running": True})
    finally:
        app.dependency_overrides.pop(get_scheduler, None)
    assert r.status_code == 200 and r.json()["running"] is True
    assert (await _biz(session, b["id"])).settings["sim"]["generation"] == 1
    assert rec.calls == [("sim_tick", (b["id"], "1"), 0.0, f"sim:{b['id']}:1:0")]


@pytest.mark.usefixtures("demo_on")
async def test_patch_business_keeps_concurrent_sim_change(
    client: httpx.AsyncClient,
    clock: FixedClock,
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    b = await _open_demo(client)
    bid = uuid.UUID(b["id"])
    async with sessionmaker() as other:
        # a concurrent Run holds the row FOR UPDATE and flips running...
        held = (
            await other.scalars(select(Business).where(Business.id == bid).with_for_update())
        ).one()
        held.settings = {**held.settings, "sim": {**held.settings["sim"], "running": True}}
        await other.flush()
        patch = asyncio.create_task(
            client.patch("/api/business", json={"settings": {"skip_places": 4}})
        )
        await asyncio.sleep(0.5)
        assert not patch.done()  # ...so the PATCH waits for the lock
        await other.commit()
    r = await patch
    assert r.status_code == 200, r.text
    settings = (await _biz(session, b["id"])).settings
    assert settings["sim"]["running"] is True  # not overwritten by a stale read
    assert settings["skip_places"] == 4
