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


@pytest.fixture
def clock(app: FastAPI) -> Iterator[FixedClock]:
    fixed = FixedClock(datetime(2026, 11, 23, 10, 0, tzinfo=UTC))
    app.dependency_overrides[get_clock] = lambda: fixed
    yield fixed
    app.dependency_overrides.pop(get_clock, None)


@pytest_asyncio.fixture
async def client(app: FastAPI, clean_db: None) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def session(app: FastAPI, clean_db: None) -> AsyncIterator[AsyncSession]:
    async with app.state.sessionmaker() as s:
        yield s


@dataclass
class Account:
    email: str
    password: str
    user_id: uuid.UUID
    business_id: uuid.UUID
    membership_id: uuid.UUID


async def _login(client: httpx.AsyncClient, acct: Account) -> None:
    r = await client.post("/api/auth/login", json={"email": acct.email, "password": acct.password})
    assert r.status_code == 200, r.text


_DEFAULT_HOURS = {d: [["09:00", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri")} | {
    "sat": [],
    "sun": [],
}


@pytest_asyncio.fixture
async def make_owner(session: AsyncSession) -> MakeAccount:
    async def factory(
        email: str = "owner@test.dev",
        password: str = "ownerpass1",
        business_name: str = "City Clinic",
        slug: str | None = None,
        timezone: str = "UTC",
    ) -> Account:
        biz = Business(
            slug=slug or slugify(business_name),
            name=business_name,
            timezone=timezone,
            opening_hours=_DEFAULT_HOURS,
            settings={"grace_period_s": 180, "skip_places": 3},
        )
        user = User(email=email, password_hash=hash_password(password))
        session.add_all([biz, user])
        await session.flush()
        m = Membership(user_id=user.id, business_id=biz.id, role=Role.OWNER)
        session.add(m)
        await session.commit()
        return Account(email, password, user.id, biz.id, m.id)

    return factory


@pytest_asyncio.fixture
async def make_staff(session: AsyncSession, make_owner: MakeAccount) -> MakeAccount:
    async def factory(
        business_id: uuid.UUID | None = None,
        email: str = "staff@test.dev",
        password: str = "staffpass1",
        must_change_password: bool = True,
    ) -> Account:
        if business_id is None:
            business_id = (await make_owner()).business_id
        user = User(
            email=email,
            password_hash=hash_password(password),
            must_change_password=must_change_password,
        )
        session.add(user)
        await session.flush()
        m = Membership(user_id=user.id, business_id=business_id, role=Role.STAFF)
        session.add(m)
        await session.commit()
        return Account(email, password, user.id, business_id, m.id)

    return factory


@pytest_asyncio.fixture
async def owner_client(app: FastAPI, make_owner: MakeAccount) -> AsyncIterator[httpx.AsyncClient]:
    acct = await make_owner()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        await _login(c, acct)
        c.account = acct  # type: ignore[attr-defined]
        yield c


@pytest_asyncio.fixture
async def staff_client(
    app: FastAPI, make_owner: MakeAccount, make_staff: MakeAccount
) -> AsyncIterator[httpx.AsyncClient]:
    owner = await make_owner()
    acct = await make_staff(business_id=owner.business_id, must_change_password=False)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        await _login(c, acct)
        c.account = acct  # type: ignore[attr-defined]
        yield c


@pytest_asyncio.fixture
async def sessionmaker(app: FastAPI, clean_db: None) -> async_sessionmaker[AsyncSession]:
    sm: async_sessionmaker[AsyncSession] = app.state.sessionmaker
    return sm


@pytest_asyncio.fixture
async def biz(session: AsyncSession) -> Business:
    b = Business(
        slug="ops-biz",
        name="Ops Biz",
        timezone="UTC",
        opening_hours=_DEFAULT_HOURS,
        settings={"grace_period_s": 180, "skip_places": 3},
    )
    session.add(b)
    await session.commit()
    return b


@pytest_asyncio.fixture
async def svc_a(session: AsyncSession, biz: Business) -> Service:
    s = Service(business_id=biz.id, name="General", prefix="A", default_duration_s=300)
    session.add(s)
    await session.commit()
    return s


async def _make_counter(session: AsyncSession, biz: Business, svc: Service, name: str) -> Counter:
    c = Counter(business_id=biz.id, name=name, status=CounterStatus.OPEN)
    session.add(c)
    await session.flush()
    session.add(CounterService(counter_id=c.id, service_id=svc.id))
    await session.commit()
    return c


@pytest_asyncio.fixture
async def counter1(session: AsyncSession, biz: Business, svc_a: Service) -> Counter:
    return await _make_counter(session, biz, svc_a, "Counter 1")


@pytest_asyncio.fixture
async def counter2(session: AsyncSession, biz: Business, svc_a: Service) -> Counter:
    return await _make_counter(session, biz, svc_a, "Counter 2")


@dataclass
class Seeded:
    slug: str
    business_id: uuid.UUID
    svc_a: uuid.UUID
    counter_id: uuid.UUID


@pytest_asyncio.fixture
async def seeded_biz(
    session: AsyncSession, staff_client: httpx.AsyncClient, clock: FixedClock
) -> Seeded:
    """The staff_client's business (Mon-Fri 09:00-17:00 UTC) + service A + one open counter."""
    biz_id: uuid.UUID = staff_client.account.business_id  # type: ignore[attr-defined]
    biz = await session.get(Business, biz_id)
    assert biz is not None
    svc = Service(business_id=biz_id, name="General", prefix="A", default_duration_s=300)
    session.add(svc)
    await session.commit()
    counter = await _make_counter(session, biz, svc, "Counter 1")
    return Seeded(biz.slug, biz_id, svc.id, counter.id)


@pytest.fixture
def staff_client_biz_a(staff_client: httpx.AsyncClient) -> httpx.AsyncClient:
    return staff_client


@pytest_asyncio.fixture
async def counter_of_biz_b(session: AsyncSession, make_owner: MakeAccount) -> Counter:
    owner_b = await make_owner(email="b@test.dev", business_name="Other Biz")
    biz_b = await session.get(Business, owner_b.business_id)
    assert biz_b is not None
    svc = Service(business_id=biz_b.id, name="Other", prefix="B", default_duration_s=300)
    session.add(svc)
    await session.commit()
    return await _make_counter(session, biz_b, svc, "B Counter")


class FakePublisher:
    def __init__(self) -> None:
        self.calls: list[tuple[uuid.UUID, str]] = []

    async def queue_changed(self, queue_id: uuid.UUID, event_type: str) -> None:
        self.calls.append((queue_id, event_type))


@pytest.fixture
def fake_publisher(app: FastAPI) -> Iterator[FakePublisher]:
    fake = FakePublisher()
    app.dependency_overrides[get_publisher] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_publisher, None)
