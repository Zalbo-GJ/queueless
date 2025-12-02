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
