import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from redis.asyncio import Redis

from app import ratelimit

HDR = "X-Test-Client-IP"


@pytest.fixture
def limited(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Rate limits on, client IP taken from a test header (each test uses fresh IPs)."""
    monkeypatch.setattr(app.state.settings, "rate_limits_enabled", True)
    monkeypatch.setattr(app.state.settings, "client_ip_header", HDR)
    yield


@pytest_asyncio.fixture
async def redis(app: FastAPI, redis_url: str) -> AsyncIterator[Redis]:
    r = Redis.from_url(redis_url)
    app.state.redis = r
    yield r
    del app.state.redis
    await r.aclose()


def ip() -> dict[str, str]:
    return {HDR: f"10.0.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}"}


async def _login(client: httpx.AsyncClient, headers: dict[str, str]) -> httpx.Response:
    return await client.post(
        "/api/auth/login", json={"email": "nobody@x.co", "password": "wrongpass1"}, headers=headers
    )


async def test_login_limited_after_ten_per_minute(
    client: httpx.AsyncClient, limited: None, redis: Redis
) -> None:
    h = ip()
    for _ in range(10):
        assert (await _login(client, h)).status_code == 401
    r = await _login(client, h)
    assert r.status_code == 429
    assert r.json() == {"detail": "rate_limited"}
    assert 0 < int(r.headers["Retry-After"]) <= 60


async def test_limits_are_per_ip(client: httpx.AsyncClient, limited: None, redis: Redis) -> None:
    a, b = ip(), ip()
    for _ in range(10):
        await _login(client, a)
    assert (await _login(client, a)).status_code == 429
    assert (await _login(client, b)).status_code == 401


async def test_join_limited(
    client: httpx.AsyncClient, limited: None, redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(ratelimit.RULES, "join", (2, 60))
    h = ip()
    for _ in range(2):
        r = await client.post("/api/public/businesses/nope/tickets", json={}, headers=h)
        assert r.status_code != 429
    r = await client.post("/api/public/businesses/nope/tickets", json={}, headers=h)
    assert r.status_code == 429


async def test_signup_and_demo_have_rules(
    client: httpx.AsyncClient, limited: None, redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(ratelimit.RULES, "signup", (1, 3600))
    monkeypatch.setitem(ratelimit.RULES, "demo", (1, 3600))
    h = ip()
    await client.post("/api/auth/signup", json={}, headers=h)
    assert (await client.post("/api/auth/signup", json={}, headers=h)).status_code == 429
    await client.post("/api/auth/demo", headers=h)
    assert (await client.post("/api/auth/demo", headers=h)).status_code == 429


async def test_fails_open_when_redis_is_down(
    app: FastAPI, client: httpx.AsyncClient, limited: None
) -> None:
    class Down:
        async def incr(self, *_: Any) -> int:
            raise ConnectionError("redis down")

    app.state.redis = Down()
    try:
        h = ip()
        for _ in range(12):
            assert (await _login(client, h)).status_code == 401
    finally:
        del app.state.redis


async def test_proxy_header_ignored_unless_configured(
    app: FastAPI, client: httpx.AsyncClient, redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app.state.settings, "rate_limits_enabled", True)
    monkeypatch.setitem(ratelimit.RULES, "login", (1, 60))
    await redis.delete(*[k async for k in redis.scan_iter("rl:login:127.0.0.1:*")] or ["_"])
    # a spoofed header does not buy a fresh budget when no header is trusted
    await _login(client, ip())
    assert (await _login(client, ip())).status_code == 429
