import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from app.auth.routes import slugify
from app.auth.security import hash_password
from app.clock import FixedClock, get_clock
from app.config import Settings
from app.db import Base
from app.main import create_app
from app.models import (
    Business,
    Counter,
    CounterService,
    CounterStatus,
    Membership,
    Role,
    Service,
    User,
)
from app.realtime.broker import get_publisher

TEST_JWT_SECRET = "test-secret-" + "x" * 32

MakeAccount = Callable[..., Awaitable["Account"]]

os.environ.setdefault("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE", "/var/run/docker.sock")


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    with PostgresContainer("postgres:16", driver="asyncpg") as pg:
        yield pg.get_connection_url()


@pytest.fixture(scope="session")
def redis_url() -> Iterator[str]:
    with RedisContainer("redis:7") as r:
        yield f"redis://{r.get_container_host_ip()}:{r.get_exposed_port(6379)}/0"


@pytest_asyncio.fixture(scope="module")
async def app(postgres_url: str, redis_url: str) -> AsyncIterator[FastAPI]:
    # rate limits off: the suite signs up and joins far more than a real visitor would
    settings = Settings(
        database_url=postgres_url,
        redis_url=redis_url,
        jwt_secret=TEST_JWT_SECRET,
        rate_limits_enabled=False,
    )
    application = create_app(settings)
    engine = application.state.engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield application
    await engine.dispose()


@pytest_asyncio.fixture
async def clean_db(app: FastAPI) -> None:
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    if tables:
        async with app.state.engine.begin() as conn:
            await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
