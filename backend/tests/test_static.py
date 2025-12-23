from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.main import create_app


@pytest.fixture
def built(tmp_path: Path) -> Path:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>QueueLess</title>")
    (tmp_path / "assets" / "app-abc123.js").write_text("console.log(1)")
    (tmp_path / "sw.js").write_text("// sw")
    (tmp_path.parent / "secret.txt").write_text("nope")
    return tmp_path


def _client(static_dir: Path | None) -> httpx.AsyncClient:
    settings = Settings(
        database_url="postgresql+asyncpg://x:x@localhost/x",
        redis_url="redis://localhost",
        jwt_secret="k" * 32,
        static_dir=str(static_dir) if static_dir else None,
    )
    app = create_app(settings)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def test_spa_routes_get_index(built: Path) -> None:
    async with _client(built) as c:
        for path in ("/", "/app/console", "/t/some-token", "/b/demo-city"):
            r = await c.get(path)
            assert r.status_code == 200
            assert "<title>QueueLess</title>" in r.text
            assert r.headers["cache-control"] == "no-cache"


async def test_real_files_are_served(built: Path) -> None:
    async with _client(built) as c:
        js = await c.get("/assets/app-abc123.js")
        assert js.text == "console.log(1)"
        assert "immutable" in js.headers["cache-control"]
        sw = await c.get("/sw.js")
        assert sw.text == "// sw"
        assert sw.headers["cache-control"] == "no-cache"


async def test_api_and_ws_paths_are_not_swallowed(built: Path) -> None:
    async with _client(built) as c:
        assert (await c.get("/api/health")).json() == {"status": "ok"}
        r = await c.get("/api/does-not-exist")
        assert r.status_code == 404
        assert r.json() == {"detail": "not_found"}
        assert (await c.get("/ws/nope")).status_code == 404


async def test_no_escape_from_the_static_dir(built: Path) -> None:
    async with _client(built) as c:
        r = await c.get("/%2e%2e/secret.txt")
        assert "nope" not in r.text


async def test_off_without_static_dir() -> None:
    async with _client(None) as c:
        assert (await c.get("/app/console")).status_code == 404
