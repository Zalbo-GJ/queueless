from collections.abc import Iterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import FixedClock
from app.models import Business


@pytest.fixture
def demo_on(app: FastAPI) -> Iterator[None]:
    settings = app.state.settings
    settings.demo_enabled = True
    yield
    settings.demo_enabled = False


async def test_demo_is_off_by_default(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/auth/demo")).json() == {"enabled": False}
    r = await client.post("/api/auth/demo")
    assert r.status_code == 404
    assert "ql_session" not in r.cookies


async def test_demo_signs_in_to_a_ready_business(
    client: httpx.AsyncClient, demo_on: None, clock: FixedClock
) -> None:
    assert (await client.get("/api/auth/demo")).json() == {"enabled": True}
    r = await client.post("/api/auth/demo")
    assert r.status_code == 201
    assert "ql_session" in r.cookies

    me = (await client.get("/api/auth/me")).json()
    assert me["role"] == "owner"
    assert me["must_change_password"] is False

    snap = (await client.get("/api/console/snapshot")).json()
    assert snap["is_open"] is True
    assert [c["status"] for c in snap["counters"]] == ["open", "open", "open"]
    assert [c["current"]["status"] for c in snap["counters"]] == ["serving"] * 3
    assert len(snap["waiting"]) == 12

    public = (await client.get(f"/api/public/businesses/{me['business']['slug']}")).json()
    assert public["is_open"] is True
    assert {s["name"] for s in public["services"]} == {
        "Driving licence",
        "Passports",
        "General enquiries",
    }


async def test_each_visitor_gets_their_own_business(
    app: FastAPI,
    client: httpx.AsyncClient,
    demo_on: None,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app.state.settings, "client_ip_header", "X-Test-IP")
    first = (await client.post("/api/auth/demo", headers={"X-Test-IP": "10.0.0.1"})).json()
    second = (await client.post("/api/auth/demo", headers={"X-Test-IP": "10.0.0.2"})).json()
    assert first["business"]["slug"] != second["business"]["slug"]
    assert first["user"]["email"] != second["user"]["email"]


async def test_a_repeat_click_returns_to_the_same_sandbox(
    client: httpx.AsyncClient, demo_on: None, clock: FixedClock
) -> None:
    first = await client.post("/api/auth/demo")
    assert first.status_code == 201
    again = await client.post("/api/auth/demo")
    assert again.status_code == 200
    assert again.json() == first.json()
    me = await client.get("/api/auth/me")
    assert me.json()["business"]["slug"] == first.json()["business"]["slug"]


async def test_a_new_sandbox_once_the_old_one_expired(
    client: httpx.AsyncClient, demo_on: None, clock: FixedClock
) -> None:
    first = (await client.post("/api/auth/demo")).json()
    clock.advance(61 * 60)
    second = await client.post("/api/auth/demo")
    assert second.status_code == 201
    assert second.json()["business"]["slug"] != first["business"]["slug"]


async def test_global_cap_deletes_the_oldest(
    app: FastAPI,
    client: httpx.AsyncClient,
    demo_on: None,
    clock: FixedClock,
    session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app.state.settings, "client_ip_header", "X-Test-IP")
    monkeypatch.setattr(app.state.settings, "max_sandboxes", 2)
    slugs = []
    for i in range(3):
        r = await client.post("/api/auth/demo", headers={"X-Test-IP": f"10.0.1.{i}"})
        assert r.status_code == 201
        slugs.append(r.json()["business"]["slug"])
        clock.advance(60)
    left = set(await session.scalars(select(Business.slug).where(Business.is_demo.is_(True))))
    assert left == {slugs[1], slugs[2]}
