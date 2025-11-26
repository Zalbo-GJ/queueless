import uuid
from datetime import UTC, date, datetime, timedelta

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import FixedClock
from app.models import (
    Business,
    Counter,
    CounterService,
    Queue,
    Service,
    Ticket,
    TicketStatus,
)
from app.queueing.operations import call_next, join_queue, skip
from tests.conftest import MakeAccount, _login

_seq = 0


async def _queue(session: AsyncSession, business_id: uuid.UUID, day: date) -> Queue:
    q = Queue(business_id=business_id, date=day)
    session.add(q)
    await session.flush()
    return q


async def _service(
    session: AsyncSession, business_id: uuid.UUID, name: str, prefix: str
) -> Service:
    s = Service(business_id=business_id, name=name, prefix=prefix, default_duration_s=300)
    session.add(s)
    await session.flush()
    return s


def _ticket(q: Queue, svc: Service, joined: datetime, **kw) -> Ticket:
    global _seq
    _seq += 1
    return Ticket(
        queue_id=q.id,
        service_id=svc.id,
        number=_seq,
        display_code=f"X{_seq}",
        token=f"tok-{_seq}-{uuid.uuid4().hex}",
        customer_name="c",
        position_key=float(_seq),
        joined_at=joined,
        **kw,
    )


def _done(q: Queue, svc: Service, joined: datetime, wait_s: int, user: uuid.UUID | None = None):
    called = joined + timedelta(seconds=wait_s)
    return _ticket(
        q,
        svc,
        joined,
        status=TicketStatus.DONE,
        called_at=called,
        started_at=called,
        finished_at=called + timedelta(seconds=600),
        served_by_user_id=user,
    )


async def test_dashboard_defaults_to_today(
    owner_client: httpx.AsyncClient, session: AsyncSession, clock: FixedClock
) -> None:
    bid = owner_client.account.business_id  # type: ignore[attr-defined]
    q = await _queue(session, bid, date(2026, 11, 23))
    svc = await _service(session, bid, "General", "A")
    session.add(_done(q, svc, datetime(2026, 11, 23, 9, 0, tzinfo=UTC), 300))
    await session.commit()

    r = await owner_client.get("/api/dashboard")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["from"] == body["to"] == "2026-11-23"
    assert body["timezone"] == "UTC"
    assert body["kpis"]["served"] == 1 and body["kpis"]["avg_wait_s"] == 300
    assert len(body["served_per_hour"]) == 24


async def test_dashboard_range_validation(
    owner_client: httpx.AsyncClient, clock: FixedClock
) -> None:
    r = await owner_client.get("/api/dashboard?from=2026-11-10&to=2026-11-01")
    assert r.status_code == 422 and r.json()["detail"] == "invalid_range"
    r = await owner_client.get("/api/dashboard?from=2026-10-01&to=2026-11-01")
    assert r.status_code == 422 and r.json()["detail"] == "range_too_long"
    r = await owner_client.get("/api/dashboard?from=2026-10-02&to=2026-11-01")
    assert r.status_code == 200
    r = await owner_client.get("/api/dashboard?from=nope")
    assert r.status_code == 422


async def test_dashboard_is_owner_only(
    staff_client: httpx.AsyncClient, client: httpx.AsyncClient, clock: FixedClock
) -> None:
    r = await staff_client.get("/api/dashboard")
    assert r.status_code == 403 and r.json()["detail"] == "owner_required"
    client.cookies.clear()
    r = await client.get("/api/dashboard")
    assert r.status_code == 401


async def test_dashboard_scoped_to_business(
    owner_client: httpx.AsyncClient,
    session: AsyncSession,
    make_owner: MakeAccount,
    clock: FixedClock,
) -> None:
    other = await make_owner(email="b@test.dev", business_name="Other Biz")
    mine = owner_client.account.business_id  # type: ignore[attr-defined]
    day = date(2026, 11, 23)
    joined = datetime(2026, 11, 23, 9, 0, tzinfo=UTC)
    for bid, prefix, n in ((mine, "A", 1), (other.business_id, "B", 3)):
        q = await _queue(session, bid, day)
        svc = await _service(session, bid, "S" + prefix, prefix)
        for _ in range(n):
            session.add(_done(q, svc, joined, 60))
    await session.commit()

    body = (await owner_client.get("/api/dashboard")).json()
    assert body["kpis"]["tickets"] == 1
    assert [s["name"] for s in body["services"]] == ["SA"]


async def test_first_call_from_events(
    owner_client: httpx.AsyncClient,
    session: AsyncSession,
    clock: FixedClock,
) -> None:
    bid = owner_client.account.business_id  # type: ignore[attr-defined]
    biz = await session.get(Business, bid)
    assert biz is not None
    svc = await _service(session, bid, "General", "A")
    counter = Counter(business_id=bid, name="C1", status="open")
    session.add(counter)
    await session.flush()
    session.add(CounterService(counter_id=counter.id, service_id=svc.id))
    await session.commit()

    await join_queue(session, biz, svc.id, "x", None, clock)  # joined at 10:00
    await session.commit()
    clock.advance(300)
    await call_next(session, counter, "system", clock)  # first call 10:05
    await session.commit()
    clock.advance(60)
    await skip(session, counter, "system", clock, places=0)
    await session.commit()
    clock.advance(1200)
    await call_next(session, counter, "system", clock)  # re-call 10:26
    await session.commit()

    body = (await owner_client.get("/api/dashboard")).json()
    assert body["kpis"]["avg_wait_s"] == 300
    assert body["services"][0]["avg_wait_s"] == 300


async def test_range_uses_local_queue_date(
    app, session: AsyncSession, make_owner: MakeAccount, clock: FixedClock
) -> None:
    acct = await make_owner(timezone="Europe/Kyiv")
    q = await _queue(session, acct.business_id, date(2026, 11, 24))
    svc = await _service(session, acct.business_id, "General", "A")
    session.add(_done(q, svc, datetime(2026, 11, 24, 8, 0, tzinfo=UTC), 60))
    await session.commit()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        await _login(c, acct)
        r = await c.get("/api/dashboard?from=2026-11-24&to=2026-11-24")
        assert r.json()["kpis"]["tickets"] == 1 and r.json()["timezone"] == "Europe/Kyiv"
        r = await c.get("/api/dashboard?from=2026-11-23&to=2026-11-23")
        assert r.json()["kpis"]["tickets"] == 0
        # defaults: 10:00 UTC on 23rd is 12:00 Kyiv on the 23rd
        assert (await c.get("/api/dashboard")).json()["from"] == "2026-11-23"


async def test_names_and_emails(
    owner_client: httpx.AsyncClient, session: AsyncSession, clock: FixedClock
) -> None:
    acct = owner_client.account  # type: ignore[attr-defined]
    q = await _queue(session, acct.business_id, date(2026, 11, 23))
    svc = await _service(session, acct.business_id, "Consultation", "C")
    session.add(_done(q, svc, datetime(2026, 11, 23, 9, 0, tzinfo=UTC), 120, acct.user_id))
    await session.commit()

    body = (await owner_client.get("/api/dashboard")).json()
    assert body["services"][0]["name"] == "Consultation"
    assert body["staff"][0]["email"] == acct.email
    assert body["staff"][0]["served"] == 1


async def test_first_call_query_uses_queue_events_index(session: AsyncSession, biz: Business):
    # queue_events is append-only across all tenants: the first-call lookup must reach it
    # through ix_queue_events_queue_id, never a full scan (even when the planner is told
    # seq scans are prohibitively expensive, a missing index path still shows up as one).
    from sqlalchemy import text
    from sqlalchemy.dialects import postgresql

    from app.dashboard.queries import first_calls_statement

    stmt = first_calls_statement(biz.id, date(2026, 11, 1), date(2026, 11, 30))
    sql = str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    await session.execute(text("SET LOCAL enable_seqscan = off"))
    plan = "\n".join(r[0] for r in (await session.execute(text(f"EXPLAIN {sql}"))).all())
    assert "Seq Scan on queue_events" not in plan
    assert "ix_queue_events_queue_id" in plan
