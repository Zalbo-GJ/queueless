import time
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.testclient import TestClient

from app.clock import FixedClock
from app.models import Business, QueueEvent, Service, Ticket, TicketStatus
from app.queueing.operations import call_next, join_queue, move_back, skip
from app.queueing.snapshot import ticket_view
from app.realtime import routes as realtime_routes
from app.timers.jobs import still_coming_timeout
from app.timers.scheduler import RecordingScheduler
from app.timers.triggers import evaluate_queue
from tests.conftest import FakePublisher, Seeded
from tests.test_realtime import _make_worker, recv
from tests.test_triggers import _HOURS, BASE, _counter, _ctx, _fresh, _rows, _service

MOVED_BACK = "We didn't hear from you, so we moved you back 3 places."


@pytest_asyncio.fixture
async def city(session: AsyncSession) -> Business:
    b = Business(
        slug="city-clinic",
        name="City Clinic",
        timezone="UTC",
        opening_hours=_HOURS,
        settings={"grace_period_s": 180, "skip_places": 3},
    )
    session.add(b)
    await session.commit()
    return b


async def _line(
    session: AsyncSession, city: Business, clock: FixedClock, names: list[str]
) -> tuple[Service, list[Ticket]]:
    svc = await _service(session, city)
    await _counter(session, city, svc)
    tickets = []
    for n in names:  # distinct join times: position keys are join timestamps
        tickets.append(await join_queue(session, city, svc.id, n, None, clock))
        clock.advance(1)
    await session.commit()
    return svc, tickets


async def _ask(
    session: AsyncSession, clock: FixedClock, ticket: Ticket, sched: RecordingScheduler
) -> str:
    """Run evaluate_queue and return the iso of the ticket's still-coming request."""
    await evaluate_queue(session, ticket.queue_id, clock, sched, BASE)
    await session.commit()
    t = await _fresh(session, Ticket, ticket.id)
    assert t.still_coming_requested_at is not None
    iso: str = t.still_coming_requested_at.isoformat()
    return iso


async def _order(session: AsyncSession, queue_id: uuid.UUID) -> list[str]:
    rows = await session.scalars(
        select(Ticket.customer_name)
        .where(Ticket.queue_id == queue_id, Ticket.status == TicketStatus.WAITING)
        .order_by(Ticket.position_key)
        .execution_options(populate_existing=True)
    )
    return list(rows)


async def test_still_coming_asked_when_unseen(
    session: AsyncSession, city: Business, clock: FixedClock
) -> None:
    _, (a, b) = await _line(session, city, clock, ["A", "B"])
    a.last_seen_at = clock.now() + timedelta(minutes=31)  # A has been looking: not asked
    await session.commit()
    clock.advance(31 * 60)
    sched = RecordingScheduler()
    assert await evaluate_queue(session, b.queue_id, clock, sched, BASE) is True
    await session.commit()

    t = await _fresh(session, Ticket, b.id)
    assert t.still_coming_requested_at == clock.now()
    rows = await _rows(session, b.id, "still_coming")
    assert [r.dedupe_key for r in rows] == [f"still:{clock.now().isoformat()}"]
    url = f"{BASE}/t/{b.token}"
    assert rows[0].text == f"Are you still coming to City Clinic? Tap to confirm: {url}"
    assert rows[0].text.endswith(f"/t/{b.token}")
    iso = clock.now().isoformat()
    timeouts = [c for c in sched.calls if c[0] == "still_coming_timeout"]
    assert timeouts == [("still_coming_timeout", (str(b.id), iso), 300.0, f"still:{b.id}:{iso}")]
    assert (await _fresh(session, Ticket, a.id)).still_coming_requested_at is None

    view = await ticket_view(session, b.token, clock)
    assert view.still_coming_pending is True

    # Re-evaluating while pending: no new notification, no state change.
    clock.advance(60)
    sched2 = RecordingScheduler()
    assert await evaluate_queue(session, b.queue_id, clock, sched2, BASE) is False
    assert len(await _rows(session, b.id, "still_coming")) == 1


async def test_not_asked_when_recently_seen(
    session: AsyncSession, city: Business, clock: FixedClock
) -> None:
    _, tickets = await _line(session, city, clock, ["A", "B"])
    clock.advance(31 * 60)
    for t in tickets:
        t.last_seen_at = clock.now() - timedelta(minutes=10)
    await session.commit()
    sched = RecordingScheduler()
    await evaluate_queue(session, tickets[0].queue_id, clock, sched, BASE)
    await session.commit()
    for t in tickets:
        assert (await _fresh(session, Ticket, t.id)).still_coming_requested_at is None
        assert await _rows(session, t.id, "still_coming") == []
    assert [c for c in sched.calls if c[0] == "still_coming_timeout"] == []


async def test_not_asked_beyond_position(
    session: AsyncSession, city: Business, clock: FixedClock
) -> None:
    _, tickets = await _line(session, city, clock, ["A", "B", "C"])
    clock.advance(31 * 60)
    await evaluate_queue(session, tickets[0].queue_id, clock, RecordingScheduler(), BASE)
    await session.commit()
    asked = [
        (await _fresh(session, Ticket, t.id)).still_coming_requested_at is not None for t in tickets
    ]
    assert asked == [True, True, False]  # positions 1, 2 (<= still_coming_position), 3


async def test_first_miss_moves_back_three(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
) -> None:
    _, tickets = await _line(session, city, clock, ["A", "B", "C", "D", "E"])
    a = tickets[0]
    clock.advance(31 * 60)
    for t in tickets[1:]:
        t.last_seen_at = clock.now()
    await session.commit()
    sched = RecordingScheduler()
    iso = await _ask(session, clock, a, sched)

    clock.advance(300)
    pub = FakePublisher()
    await still_coming_timeout(_ctx(sessionmaker, clock, sched, pub), str(a.id), iso)

    assert await _order(session, a.queue_id) == ["B", "C", "D", "A", "E"]
    t = await _fresh(session, Ticket, a.id)
    assert t.status == TicketStatus.WAITING
    assert t.still_coming_misses == 1
    assert t.still_coming_requested_at is None
    assert t.skip_count == 0
    rows = await _rows(session, a.id, "moved_back")
    assert {r.text for r in rows} == {MOVED_BACK}
    assert {r.dedupe_key for r in rows} == {"moved_back:1"}
    assert pub.calls == [(a.queue_id, "moved_back")]
    events = list(
        await session.scalars(select(QueueEvent.type).where(QueueEvent.ticket_id == a.id))
    )
    assert "moved_back" in events

    # Running the same job again is a no-op (request already cleared).
    await still_coming_timeout(_ctx(sessionmaker, clock, sched, pub), str(a.id), iso)
    assert (await _fresh(session, Ticket, a.id)).still_coming_misses == 1
    assert pub.calls == [(a.queue_id, "moved_back")]


async def test_second_miss_is_no_show(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
) -> None:
    _, (a,) = await _line(session, city, clock, ["A"])
    a.still_coming_misses = 1
    await session.commit()
    clock.advance(31 * 60)
    sched = RecordingScheduler()
    iso = await _ask(session, clock, a, sched)
    assert [r.dedupe_key for r in await _rows(session, a.id, "still_coming")] == [f"still:{iso}"]

    clock.advance(300)
    pub = FakePublisher()
    await still_coming_timeout(_ctx(sessionmaker, clock, sched, pub), str(a.id), iso)

    t = await _fresh(session, Ticket, a.id)
    assert t.status == TicketStatus.NO_SHOW
    assert t.finished_at == clock.now()
    assert t.still_coming_misses == 2
    rows = await _rows(session, a.id, "no_show")
    assert {r.text for r in rows} == {"You were removed from the queue as a no-show."}
    assert {r.dedupe_key for r in rows} == {"no_show"}
    ev = (
        await session.execute(
            select(QueueEvent.actor).where(
                QueueEvent.ticket_id == a.id, QueueEvent.type == "no_show"
            )
        )
    ).scalar_one()
    assert ev == "system"
    assert pub.calls == [(a.queue_id, "no_show")]


async def test_confirm_cancels_pending_check(
    client: httpx.AsyncClient,
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
    fake_publisher: FakePublisher,
) -> None:
    _, (a,) = await _line(session, city, clock, ["A"])
    clock.advance(31 * 60)
    sched = RecordingScheduler()
    iso = await _ask(session, clock, a, sched)

    clock.advance(60)
    r = await client.post(f"/api/public/tickets/{a.token}/still-coming")
    assert r.status_code == 200, r.text
    assert r.json()["still_coming_pending"] is False
    assert r.json()["status"] == "waiting"
    assert fake_publisher.calls == [(a.queue_id, "still_coming_confirmed")]
    t = await _fresh(session, Ticket, a.id)
    assert t.last_seen_at == clock.now()
    assert t.still_coming_requested_at is None

    clock.advance(240)
    pub = FakePublisher()
    await still_coming_timeout(_ctx(sessionmaker, clock, sched, pub), str(a.id), iso)
    t = await _fresh(session, Ticket, a.id)
    assert t.still_coming_misses == 0
    assert t.status == TicketStatus.WAITING
    assert pub.calls == []
    assert await _rows(session, a.id, "moved_back") == []


async def test_reask_after_confirm_notifies_again(
    client: httpx.AsyncClient,
    session: AsyncSession,
    city: Business,
    clock: FixedClock,
    fake_publisher: FakePublisher,
) -> None:
    svc = await _service(session, city)
    await _counter(session, city, svc)
    a = await join_queue(session, city, svc.id, "A", "+15550001", clock)
    await session.commit()
    clock.advance(31 * 60)
    sched = RecordingScheduler()
    iso1 = await _ask(session, clock, a, sched)
    r = await client.post(f"/api/public/tickets/{a.token}/still-coming")
    assert r.status_code == 200, r.text

    clock.advance(31 * 60)  # quiet again past still_coming_unseen_s
    iso2 = await _ask(session, clock, a, sched)
    assert iso2 != iso1
    rows = await _rows(session, a.id, "still_coming")
    by_key: dict[str, list[str]] = {}
    for row in rows:
        by_key.setdefault(row.dedupe_key, []).append(row.channel.value)
    assert {k: sorted(v) for k, v in by_key.items()} == {
        f"still:{iso1}": ["in_app", "sms"],
        f"still:{iso2}": ["in_app", "sms"],
    }
    timeouts = {c[3] for c in sched.calls if c[0] == "still_coming_timeout"}
    assert timeouts == {f"still:{a.id}:{iso1}", f"still:{a.id}:{iso2}"}


async def test_confirm_after_timeout_keeps_new_place(
    client: httpx.AsyncClient,
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
    fake_publisher: FakePublisher,
) -> None:
    _, tickets = await _line(session, city, clock, ["A", "B", "C", "D", "E"])
    a = tickets[0]
    clock.advance(31 * 60)
    for t in tickets[1:]:
        t.last_seen_at = clock.now()
    await session.commit()
    sched = RecordingScheduler()
    iso = await _ask(session, clock, a, sched)
    clock.advance(300)
    await still_coming_timeout(_ctx(sessionmaker, clock, sched, FakePublisher()), str(a.id), iso)
    key = (await _fresh(session, Ticket, a.id)).position_key

    r = await client.post(f"/api/public/tickets/{a.token}/still-coming")
    assert r.status_code == 200, r.text
    t = await _fresh(session, Ticket, a.id)
    assert t.status == TicketStatus.WAITING
    assert t.position_key == key
    assert t.still_coming_misses == 1
    assert t.last_seen_at == clock.now()
    assert await _order(session, a.queue_id) == ["B", "C", "D", "A", "E"]


async def test_call_clears_pending_check_so_skip_cannot_fire_stale_miss(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
) -> None:
    svc = await _service(session, city)
    counter = await _counter(session, city, svc)
    a = await join_queue(session, city, svc.id, "A", None, clock)
    await session.commit()
    clock.advance(31 * 60)
    sched = RecordingScheduler()
    iso = await _ask(session, clock, a, sched)

    clock.advance(30)
    called = await call_next(session, counter, "user:x", clock)
    assert called is not None and called.id == a.id
    assert called.still_coming_requested_at is None
    clock.advance(30)
    await skip(session, counter, "user:x", clock)
    await session.commit()

    clock.advance(240)
    pub = FakePublisher()
    await still_coming_timeout(_ctx(sessionmaker, clock, sched, pub), str(a.id), iso)
    t = await _fresh(session, Ticket, a.id)
    assert t.status == TicketStatus.WAITING
    assert t.still_coming_misses == 0
    assert t.still_coming_requested_at is None
    assert pub.calls == []
    assert await _rows(session, a.id, "moved_back") == []


async def test_viewing_ticket_after_ask_counts_as_reply(
    client: httpx.AsyncClient,
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
    fake_publisher: FakePublisher,
) -> None:
    _, (a, _b) = await _line(session, city, clock, ["A", "B"])
    clock.advance(31 * 60)
    sched = RecordingScheduler()
    iso = await _ask(session, clock, a, sched)

    clock.advance(20)  # customer taps the link: the ticket page loads
    r = await client.get(f"/api/public/tickets/{a.token}")
    assert r.status_code == 200, r.text

    clock.advance(280)
    pub = FakePublisher()
    await still_coming_timeout(_ctx(sessionmaker, clock, sched, pub), str(a.id), iso)
    t = await _fresh(session, Ticket, a.id)
    assert t.status == TicketStatus.WAITING
    assert t.still_coming_misses == 0
    assert t.still_coming_requested_at is None
    assert await _order(session, a.queue_id) == ["A", "B"]
    assert await _rows(session, a.id, "moved_back") == []
    assert pub.calls == [(a.queue_id, "still_coming_confirmed")]


async def test_miss_in_short_queue_reports_places_moved(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    city: Business,
    clock: FixedClock,
) -> None:
    _, (a, b) = await _line(session, city, clock, ["A", "B"])
    clock.advance(31 * 60)
    b.last_seen_at = clock.now()
    await session.commit()
    sched = RecordingScheduler()
    iso = await _ask(session, clock, a, sched)

    clock.advance(300)
    await still_coming_timeout(_ctx(sessionmaker, clock, sched, FakePublisher()), str(a.id), iso)
    assert await _order(session, a.queue_id) == ["B", "A"]
    rows = await _rows(session, a.id, "moved_back")
    assert {r.text for r in rows} == {"We didn't hear from you, so we moved you back 1 place."}
    ev = (
        await session.execute(
            select(QueueEvent.payload).where(
                QueueEvent.ticket_id == a.id, QueueEvent.type == "moved_back"
            )
        )
    ).scalar_one()
    assert ev == {"places": 1}


async def test_move_back_is_relative_and_returns_places_moved(
    session: AsyncSession, city: Business, clock: FixedClock
) -> None:
    _, tickets = await _line(session, city, clock, ["A", "B", "C", "D", "E", "F"])
    b = await _fresh(session, Ticket, tickets[1].id)
    assert await move_back(session, b, 3, "system", clock) == 3
    await session.commit()
    assert await _order(session, b.queue_id) == ["A", "C", "D", "E", "B", "F"]
    e = await _fresh(session, Ticket, tickets[4].id)
    assert await move_back(session, e, 3, "system", clock) == 2
    await session.commit()
    assert await _order(session, b.queue_id) == ["A", "C", "D", "B", "F", "E"]
    last = await _fresh(session, Ticket, tickets[4].id)
    assert await move_back(session, last, 3, "system", clock) == 0
    await session.commit()
    assert await _order(session, b.queue_id) == ["A", "C", "D", "B", "F", "E"]


async def test_confirm_unknown_and_non_waiting(
    client: httpx.AsyncClient,
    session: AsyncSession,
    city: Business,
    clock: FixedClock,
    fake_publisher: FakePublisher,
) -> None:
    _, (a,) = await _line(session, city, clock, ["A"])
    r = await client.post("/api/public/tickets/nope/still-coming")
    assert r.status_code == 404
    a.status = TicketStatus.CANCELLED
    await session.commit()
    r = await client.post(f"/api/public/tickets/{a.token}/still-coming")
    assert r.status_code == 409
    assert r.json()["detail"] == "invalid_transition"
    assert fake_publisher.calls == []


# ---- ticket socket heartbeat ----


@pytest.fixture
def worker(
    postgres_url: str, redis_url: str, app: FastAPI, clock: FixedClock
) -> Iterator[TestClient]:
    yield from _make_worker(postgres_url, redis_url, clock)


def test_socket_heartbeat_marks_seen(
    worker: TestClient,
    seeded_biz: Seeded,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(realtime_routes, "SEEN_HEARTBEAT_S", 0.05)
    r = worker.post(
        f"/api/public/businesses/{seeded_biz.slug}/tickets",
        json={"service_id": str(seeded_biz.svc_a), "customer_name": "Ann"},
    )
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    sm: async_sessionmaker[AsyncSession] = worker.app.state.sessionmaker  # type: ignore[attr-defined]

    async def query() -> datetime | None:
        async with sm() as s:
            seen: datetime | None = await s.scalar(
                select(Ticket.last_seen_at).where(Ticket.token == token)
            )
            return seen

    def seen() -> datetime | None:
        assert worker.portal is not None
        return worker.portal.call(query)

    assert seen() is None
    clock.advance(120)
    with worker.websocket_connect(f"/ws/tickets/{token}") as ws:
        assert recv(ws)["event"] == "connected"
        assert seen() == clock.now()
        clock.advance(90)
        deadline = time.monotonic() + 5
        while seen() != clock.now() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert seen() == clock.now()
    # After the socket closes the heartbeat stops.
    clock.advance(90)
    time.sleep(0.3)
    assert seen() == clock.now() - timedelta(seconds=90)
