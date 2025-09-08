import asyncio
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from alembic import command
from app.models import (
    Business,
    Notification,
    NotificationChannel,
    NotificationKind,
    NotificationStatus,
    PushSubscription,
    Queue,
    Service,
    Ticket,
)

BACKEND = Path(__file__).resolve().parent.parent


async def _recreate_database(admin_url: str, name: str) -> None:
    engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    async with engine.connect() as conn:
        await conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        await conn.execute(text(f'CREATE DATABASE "{name}"'))
    await engine.dispose()


def test_migration_matches_models(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    asyncio.run(_recreate_database(postgres_url, "migration_check"))
    url = postgres_url.rsplit("/", 1)[0] + "/migration_check"
    monkeypatch.setenv("QL_DATABASE_URL", url)
    monkeypatch.setenv("QL_REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("QL_JWT_SECRET", "x")
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(cfg, "head")
    command.check(cfg)  # raises if models and migration differ
