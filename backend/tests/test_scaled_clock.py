"""Sandbox businesses run on a ScaledClock (10x) resolved at every entry point."""

from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.security import hash_password
from app.business.schemas import DEFAULT_SETTINGS
from app.clock import FixedClock, ScaledClock, business_clock, get_clock, real_seconds, sim_settings
from app.models import (
    Business,
    Counter,
    CounterService,
    CounterStatus,
    Membership,
    Queue,
    Role,
    Service,
    Ticket,
    TicketStatus,
    User,
)
from app.queueing.operations import call_next, expire_stale, join_queue
from app.timers.jobs import grace_expiry, process_queue, tick_active
from app.timers.scheduler import RecordingScheduler
from tests.conftest import FakePublisher
from tests.test_triggers import _HOURS, _ctx, _fresh

REAL_ANCHOR = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)  # a Saturday: closed in real time
SIM_ANCHOR = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)  # a Friday, 10:00
SIM_DATE = SIM_ANCHOR.date()


@dataclass
class Sandbox:
    biz: Business
    svc: Service
    counter: Counter
    email: str
    password: str


@pytest.fixture
def base(app: FastAPI) -> Iterator[FixedClock]:
    fixed = FixedClock(REAL_ANCHOR)
    app.dependency_overrides[get_clock] = lambda: fixed
    yield fixed
    app.dependency_overrides.pop(get_clock, None)


@pytest_asyncio.fixture
async def sandbox(session: AsyncSession) -> Sandbox:
    biz = Business(
        slug="sandbox-1",
        name="Demo City Service Center",
        timezone="UTC",
        opening_hours=_HOURS,
        settings={**DEFAULT_SETTINGS, "sim": sim_settings(10, REAL_ANCHOR, SIM_ANCHOR)},
        is_demo=True,
    )
    user = User(email="sandbox@demo.test", password_hash=hash_password("sandboxpass1"))
    session.add_all([biz, user])
    await session.flush()
    session.add(Membership(user_id=user.id, business_id=biz.id, role=Role.OWNER))
    svc = Service(business_id=biz.id, name="General", prefix="G", default_duration_s=300)
    counter = Counter(business_id=biz.id, name="Counter 1", status=CounterStatus.OPEN)
    session.add_all([svc, counter])
    await session.flush()
    session.add(CounterService(counter_id=counter.id, service_id=svc.id))
    await session.commit()
    return Sandbox(biz, svc, counter, "sandbox@demo.test", "sandboxpass1")


@pytest_asyncio.fixture
async def sandbox_client(
    client: httpx.AsyncClient, sandbox: Sandbox, base: FixedClock
) -> AsyncIterator[httpx.AsyncClient]:
    r = await client.post(
        "/api/auth/login", json={"email": sandbox.email, "password": sandbox.password}
    )
    assert r.status_code == 200, r.text
    yield client


# ---- pure clock ----


def test_scaled_now() -> None:
    fixed = FixedClock(REAL_ANCHOR)
    scaled = ScaledClock(fixed, REAL_ANCHOR, SIM_ANCHOR, 10)
    assert scaled.now() == SIM_ANCHOR
    fixed.advance(60)
    assert scaled.now() == datetime(2026, 11, 20, 10, 10, tzinfo=UTC)
    assert scaled.scale == 10


def test_business_clock_resolution() -> None:
    fixed = FixedClock(REAL_ANCHOR)
    plain = Business(settings=dict(DEFAULT_SETTINGS))
    assert business_clock(fixed, plain) is fixed
    sb = Business(settings={**DEFAULT_SETTINGS, "sim": sim_settings(10, REAL_ANCHOR, SIM_ANCHOR)})
    clock = business_clock(fixed, sb)
    assert isinstance(clock, ScaledClock) and clock.now() == SIM_ANCHOR
    fixed.advance(6)
    assert clock.now() == SIM_ANCHOR + timedelta(seconds=60)


def test_sim_settings_shape() -> None:
    assert sim_settings(10, REAL_ANCHOR, SIM_ANCHOR) == {
        "scale": 10,
        "real_anchor": REAL_ANCHOR.isoformat(),
        "sim_anchor": SIM_ANCHOR.isoformat(),
        "running": False,
        "generation": 0,
        "taken_over": [],
    }


def test_real_seconds() -> None:
    fixed = FixedClock(REAL_ANCHOR)
    scaled = ScaledClock(fixed, REAL_ANCHOR, SIM_ANCHOR, 10)
    assert real_seconds(scaled, 180) == 18.0
    assert real_seconds(FixedClock(REAL_ANCHOR), 180) == 180


# ---- routes ----


async def test_grace_defer_scaled(
    sandbox_client: httpx.AsyncClient,
    sandbox: Sandbox,
    base: FixedClock,
    sessionmaker: async_sessionmaker[AsyncSession],
    fake_publisher: FakePublisher,
) -> None:
    r = await sandbox_client.post(
        f"/api/public/businesses/{sandbox.biz.slug}/tickets",
        json={"service_id": str(sandbox.svc.id), "customer_name": "Ann"},
    )
    assert r.status_code == 201, r.text
    r = await sandbox_client.post(f"/api/console/counters/{sandbox.counter.id}/call-next")
    assert r.status_code == 200, r.text
    queue_id = r.json()["queue_id"]

    sched = RecordingScheduler()
    await process_queue(_ctx(sessionmaker, base, sched, fake_publisher), queue_id)
    grace = [c for c in sched.calls if c[0] == "grace_expiry"]
    assert len(grace) == 1
    assert grace[0][2] == 18
    assert grace[0][1][1] == SIM_ANCHOR.isoformat()  # called_at is simulated time


async def test_sandbox_joined_at_is_sim_time(
    sandbox_client: httpx.AsyncClient,
    sandbox: Sandbox,
    base: FixedClock,
    session: AsyncSession,
    fake_publisher: FakePublisher,
) -> None:
    slug = sandbox.biz.slug
    url = f"/api/public/businesses/{slug}/tickets"
    body = {"service_id": str(sandbox.svc.id), "customer_name": "Ann"}
    assert (await sandbox_client.get(f"/api/public/businesses/{slug}")).json()["is_open"] is True
    assert (await sandbox_client.post(url, json=body)).status_code == 201
    r = await sandbox_client.post(f"/api/console/counters/{sandbox.counter.id}/call-next")
    assert r.status_code == 200, r.text
    r = await sandbox_client.post(f"/api/console/counters/{sandbox.counter.id}/start")
    assert r.status_code == 200, r.text

    base.advance(6)  # 60 simulated seconds
    r = await sandbox_client.post(url, json={**body, "customer_name": "Ben"})
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    ben = (await session.scalars(select(Ticket).where(Ticket.token == token))).one()
    assert ben.joined_at == SIM_ANCHOR + timedelta(seconds=60)

    r = await sandbox_client.post(
        f"/api/public/tickets/{token}/travel", json={"travel_time_min": 10}
    )
    assert r.status_code == 200, r.text
    view = r.json()
    # Ann started at sim 10:00 with a 5-minute service: Ben is called ~10:05 sim time.
    assert view["eta"]["position"] == 1
    assert view["eta"]["p50_min"] == 4
    leave = datetime.fromisoformat(view["leave_at"])
    assert leave == SIM_ANCHOR + timedelta(minutes=5) - timedelta(minutes=15)

    r = await sandbox_client.get(f"/api/public/tickets/{token}")
    assert r.status_code == 200
    ben = await _fresh(session, Ticket, ben.id)
    assert ben.last_seen_at == SIM_ANCHOR + timedelta(seconds=60)


# ---- jobs ----


async def test_expire_stale_skips_sandbox_on_other_real_date(
    session: AsyncSession, sandbox: Sandbox, biz: Business, svc_a: Service
) -> None:
    base = FixedClock(REAL_ANCHOR)
    sb_ticket = await join_queue(
        session, sandbox.biz, sandbox.svc.id, "Ann", None, business_clock(base, sandbox.biz)
    )
    yesterday = FixedClock(datetime(2026, 11, 20, 10, 0, tzinfo=UTC))
    normal_ticket = await join_queue(session, biz, svc_a.id, "Bob", None, yesterday)
    await session.commit()

    affected = await expire_stale(session, base)
    await session.commit()
    assert affected == [normal_ticket.queue_id]
    assert (await _fresh(session, Ticket, sb_ticket.id)).status == TicketStatus.WAITING
    normal = await _fresh(session, Ticket, normal_ticket.id)
    assert normal.status == TicketStatus.EXPIRED
    assert normal.finished_at == REAL_ANCHOR


async def test_tick_active_includes_sandbox_queue(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    sandbox: Sandbox,
    fake_publisher: FakePublisher,
) -> None:
    base = FixedClock(REAL_ANCHOR)
    t = await join_queue(
        session, sandbox.biz, sandbox.svc.id, "Ann", None, business_clock(base, sandbox.biz)
    )
    await session.commit()
    queue = await session.get(Queue, t.queue_id)
    assert queue is not None and queue.date == SIM_DATE

    sched = RecordingScheduler()
    await tick_active(_ctx(sessionmaker, base, sched, fake_publisher))
    assert ("process_queue", (str(t.queue_id),), 0.0, None) in sched.calls


async def test_grace_job_uses_sandbox_clock(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    sandbox: Sandbox,
    fake_publisher: FakePublisher,
) -> None:
    base = FixedClock(REAL_ANCHOR)
    sim = business_clock(base, sandbox.biz)
    t = await join_queue(session, sandbox.biz, sandbox.svc.id, "Ann", None, sim)
    await call_next(session, sandbox.counter, "user:x", sim)
    await session.commit()
    t = await _fresh(session, Ticket, t.id)
    assert t.called_at == SIM_ANCHOR

    base.advance(18)  # 180 simulated seconds: the grace period
    await grace_expiry(
        _ctx(sessionmaker, base, RecordingScheduler(), fake_publisher),
        str(t.id),
        SIM_ANCHOR.isoformat(),
    )
    t = await _fresh(session, Ticket, t.id)
    assert t.status == TicketStatus.NO_SHOW
    assert t.finished_at == SIM_ANCHOR + timedelta(seconds=180)


# ---- fix round 1: validation and isolation ----


def test_sim_settings_rejects_naive_anchor_and_bad_scale() -> None:
    naive = datetime(2026, 11, 21, 12, 0)
    with pytest.raises(ValueError):
        sim_settings(10, naive, SIM_ANCHOR)
    with pytest.raises(ValueError):
        sim_settings(10, REAL_ANCHOR, naive)
    for bad in (0, -1):
        with pytest.raises(ValueError):
            sim_settings(bad, REAL_ANCHOR, SIM_ANCHOR)


@pytest.mark.parametrize(
    "sim",
    [
        {**sim_settings(10, REAL_ANCHOR, SIM_ANCHOR), "real_anchor": "x"},
        {**sim_settings(10, REAL_ANCHOR, SIM_ANCHOR), "real_anchor": "2026-11-21T12:00:00"},
        {**sim_settings(10, REAL_ANCHOR, SIM_ANCHOR), "scale": 0},
        {k: v for k, v in sim_settings(10, REAL_ANCHOR, SIM_ANCHOR).items() if k != "scale"},
        "on",
    ],
)
def test_business_clock_rejects_malformed_sim(sim: object) -> None:
    with pytest.raises(ValueError):
        business_clock(FixedClock(REAL_ANCHOR), Business(settings={"sim": sim}))


def test_business_clock_requires_unscaled_base() -> None:
    sb = Business(settings={"sim": sim_settings(10, REAL_ANCHOR, SIM_ANCHOR)})
    scaled = business_clock(FixedClock(REAL_ANCHOR), sb)
    with pytest.raises(TypeError):
        business_clock(scaled, sb)


async def test_patch_business_never_changes_sim(
    sandbox_client: httpx.AsyncClient, sandbox: Sandbox, session: AsyncSession
) -> None:
    stored = sandbox.biz.settings["sim"]
    r = await sandbox_client.patch(
        "/api/business",
        json={"settings": {"sim": {"real_anchor": "x"}, "skip_places": 4, "extra": 1}},
    )
    assert r.status_code == 200, r.text
    biz = await _fresh(session, Business, sandbox.biz.id)
    assert biz.settings["sim"] == stored
    assert biz.settings["skip_places"] == 4 and biz.settings["extra"] == 1


async def test_patch_business_cannot_add_sim(
    owner_client: httpx.AsyncClient, session: AsyncSession, clock: FixedClock
) -> None:
    r = await owner_client.patch(
        "/api/business", json={"settings": {"sim": sim_settings(10, REAL_ANCHOR, SIM_ANCHOR)}}
    )
    assert r.status_code == 200, r.text
    biz = await _fresh(session, Business, owner_client.account.business_id)  # type: ignore[attr-defined]
    assert "sim" not in biz.settings


async def _corrupt_business(session: AsyncSession, svc_clock: FixedClock) -> Ticket:
    """A business whose settings["sim"] is broken, with an open ticket in a queue."""
    bad = Business(
        slug="corrupt",
        name="Corrupt",
        timezone="UTC",
        opening_hours=_HOURS,
        settings=dict(DEFAULT_SETTINGS),
    )
    session.add(bad)
    await session.flush()
    svc = Service(business_id=bad.id, name="X", prefix="X", default_duration_s=300)
    session.add(svc)
    await session.flush()
    t = await join_queue(session, bad, svc.id, "Zed", None, svc_clock)
    bad.settings = {**DEFAULT_SETTINGS, "sim": {"real_anchor": "x"}}
    await session.commit()
    return t


async def test_expire_stale_survives_corrupt_sim(
    session: AsyncSession, biz: Business, svc_a: Service
) -> None:
    yesterday = FixedClock(datetime(2026, 11, 20, 10, 0, tzinfo=UTC))
    await _corrupt_business(session, yesterday)
    healthy = await join_queue(session, biz, svc_a.id, "Bob", None, yesterday)
    await session.commit()

    affected = await expire_stale(session, FixedClock(REAL_ANCHOR))
    await session.commit()
    assert affected == [healthy.queue_id]
    assert (await _fresh(session, Ticket, healthy.id)).status == TicketStatus.EXPIRED


async def test_tick_active_survives_corrupt_sim(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    biz: Business,
    svc_a: Service,
    fake_publisher: FakePublisher,
) -> None:
    today = FixedClock(datetime(2026, 11, 20, 10, 0, tzinfo=UTC))
    await _corrupt_business(session, today)
    healthy = await join_queue(session, biz, svc_a.id, "Bob", None, today)
    await session.commit()

    sched = RecordingScheduler()
    await tick_active(_ctx(sessionmaker, today, sched, fake_publisher))
    assert sched.calls == [("process_queue", (str(healthy.queue_id),), 0.0, None)]
