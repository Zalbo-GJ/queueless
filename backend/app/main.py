from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from app import models as _models  # noqa: F401  (registers tables on Base.metadata)
from app.auth.demo import router as demo_router
from app.auth.routes import router as auth_router
from app.business.routes import router as business_router
from app.clock import Clock, get_clock
from app.config import Settings
from app.dashboard.routes import router as dashboard_router
from app.db import make_engine, make_sessionmaker
from app.demo.routes import router as sandbox_router
from app.notifications.routes import router as notifications_router
from app.queueing.console_routes import router as console_router
from app.queueing.errors import NotFound, QueueError
from app.queueing.public_routes import router as public_router
from app.realtime.hub import QueueHub
from app.realtime.routes import router as realtime_router
from app.timers.scheduler import ArqScheduler


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()  # type: ignore[call-arg]
    engine = make_engine(settings.database_url)

    def clock_provider() -> Clock:
        # resolved per call so test overrides of get_clock apply to background renders too
        return app.dependency_overrides.get(get_clock, get_clock)()  # type: ignore[no-any-return]

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        scheduler = ArqScheduler(pool)
        hub = QueueHub(
            app.state.sessionmaker,
            settings.redis_url,
            clock_provider,
            settings.ws_tick_seconds,
            settings.ws_send_timeout_seconds,
            scheduler=scheduler,
        )
        await hub.start()
        app.state.hub = hub
        app.state.scheduler = scheduler
        app.state.redis = pool  # ArqRedis is a redis client: the rate limiter shares it
        try:
            yield
        finally:
            del app.state.redis
            del app.state.scheduler
            await hub.stop()
            await pool.aclose()
            del app.state.hub
            await engine.dispose()

    app = FastAPI(title="QueueLess", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = make_sessionmaker(engine)

    app.include_router(auth_router)
    app.include_router(demo_router)
    app.include_router(business_router)
    app.include_router(dashboard_router)
    app.include_router(sandbox_router)
    app.include_router(console_router)
    app.include_router(public_router)
    app.include_router(notifications_router)
    app.include_router(realtime_router)

    @app.exception_handler(QueueError)
    async def queue_error_handler(_: Request, exc: QueueError) -> JSONResponse:
        status = 404 if isinstance(exc, NotFound) else 409
        return JSONResponse({"detail": exc.code}, status_code=status)

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    if settings.static_dir:
        _serve_spa(app, Path(settings.static_dir))

    return app


def _serve_spa(app: FastAPI, root: Path) -> None:
    """Serve the built frontend from `root`, registered after every API route.

    Real files are served as they are (hashed assets cached for a year). Any other path that
    is not under /api or /ws gets index.html, so client-side routes survive a reload.
    """
    root = root.resolve()
    index = root / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        if path.split("/", 1)[0] in ("api", "ws"):
            raise HTTPException(404, "not_found")
        if path:
            file = (root / path).resolve()
            if file.is_file() and root in file.parents:
                cache = (
                    "public, max-age=31536000, immutable"
                    if path.startswith("assets/")
                    else "no-cache"
                )
                return FileResponse(file, headers={"Cache-Control": cache})
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
