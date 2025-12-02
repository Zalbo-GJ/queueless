import random
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import app.demo.simulator as sim
from app.clock import FixedClock, business_clock
from app.demo.sandbox import create_sandbox
from app.demo.simulator import TICK_REAL_S, Fate, arrivals, fate, run_tick
from app.models import Business, Counter, Queue, QueueEvent, Service, Ticket, TicketStatus
from app.queueing import operations as ops
from app.timers.jobs import sim_tick
from app.timers.scheduler import RecordingScheduler
from tests.conftest import FakePublisher
from tests.test_triggers import _ctx

PLAIN = Fate(duration_s=600.0, start_delay_s=30.0, no_show=False, cancel_after_s=None)


async def _sandbox(
    session: AsyncSession, *, running: bool = True, generation: int = 1
) -> tuple[Business, FixedClock]:
    real = FixedClock(datetime.now(UTC))
    _, biz = await create_sandbox(session, real)
    biz.settings = {
        **biz.settings,
        "sim": {**biz.settings["sim"], "running": running, "generation": generation},
    }
    await session.commit()
    return biz, real


async def _counters(session: AsyncSession, biz: Business) -> list[Counter]:
    return list(
        await session.scalars(
            select(Counter)
            .where(Counter.business_id == biz.id)
            .order_by(Counter.name)
            .execution_options(populate_existing=True)
        )
    )


async def _idle_counter_1(session: AsyncSession, biz: Business, real: FixedClock) -> Counter:
    """Finish Counter 1's sandbox ticket so the counter is idle."""
    c1 = (await _counters(session, biz))[0]
    await ops.finish_service(session, c1, "user:x", business_clock(real, biz))
    await session.commit()
    return c1


async def _current(session: AsyncSession, counter: Counter) -> Ticket | None:
    await session.refresh(counter)
    if counter.current_ticket_id is None:
        return None
    return await session.get(Ticket, counter.current_ticket_id, populate_existing=True)


async def _tick(session: AsyncSession, biz: Business, real: FixedClock) -> list[Any]:
    await session.refresh(biz)
    pairs = await run_tick(session, biz, business_clock(real, biz), random.Random(0))
    await session.commit()
    return pairs


@pytest.fixture
def plain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sim, "fate", lambda _id, _d: PLAIN)
    monkeypatch.setattr(sim, "arrivals", lambda _rng, *a, **k: 0)


def test_fate_deterministic() -> None:
    tid = uuid.uuid4()
    assert fate(tid, 720) == fate(tid, 720)
    assert fate(tid, 720) != fate(uuid.uuid4(), 720)


def test_fate_rates() -> None:
    rng = random.Random(1)
    fates = [fate(uuid.UUID(int=rng.getrandbits(128)), 720) for _ in range(5000)]
    n = len(fates)
    no_show = sum(f.no_show for f in fates) / n
    cancels = sum(f.cancel_after_s is not None for f in fates) / n
    overruns = sum(f.duration_s > 1.4 * 720 for f in fates) / n
    assert abs(no_show - 0.08) <= 0.015
    assert abs(cancels - 0.05) <= 0.015
    assert abs(overruns - 0.07) <= 0.015
    for f in fates:
        d = f.duration_s
        assert 0.6 * 720 <= d <= 1.4 * 720 or 2.5 * 0.6 * 720 <= d <= 2.5 * 1.4 * 720
        assert 20 <= f.start_delay_s <= 90
        assert f.cancel_after_s is None or 300 <= f.cancel_after_s <= 1800


def test_arrivals_mean() -> None:
    rng = random.Random(7)
    mean = sum(arrivals(rng) for _ in range(20000)) / 20000
    assert abs(mean - 0.15) < 0.02
    assert TICK_REAL_S == 3.0


async def test_tick_idle_counter_calls(session: AsyncSession, plain: None) -> None:
    biz, real = await _sandbox(session)
    c1 = await _idle_counter_1(session, biz, real)
    pairs = await _tick(session, biz, real)
    t = await _current(session, c1)
    assert t is not None and t.status == TicketStatus.CALLED
    ev = (
        await session.scalars(
            select(QueueEvent).where(QueueEvent.ticket_id == t.id, QueueEvent.type == "called")
        )
    ).one()
    assert ev.actor == "sim"
    assert pairs == [(t.queue_id, "called")]


async def test_tick_starts_after_delay_and_finishes_after_duration(
    session: AsyncSession, plain: None
) -> None:
    biz, real = await _sandbox(session)
    c1 = await _idle_counter_1(session, biz, real)
    await _tick(session, biz, real)
    t = await _current(session, c1)
    assert t is not None and t.status == TicketStatus.CALLED
    tid = t.id

    real.advance(2)  # 20 sim s < 30 s start delay
    await _tick(session, biz, real)
    t = await _current(session, c1)
    assert t is not None and t.id == tid and t.status == TicketStatus.CALLED

    real.advance(2)  # 40 sim s
    pairs = await _tick(session, biz, real)
    t = await _current(session, c1)
    assert t is not None and t.id == tid and t.status == TicketStatus.SERVING
    assert (t.queue_id, "started") in pairs

    real.advance(50)  # 500 sim s of a 600 s service
    await _tick(session, biz, real)
    t = await _current(session, c1)
    assert t is not None and t.id == tid and t.status == TicketStatus.SERVING

    real.advance(11)  # 610 sim s
    pairs = await _tick(session, biz, real)
    done = await session.get(Ticket, tid, populate_existing=True)
    assert done is not None and done.status == TicketStatus.DONE
    assert (done.queue_id, "finished") in pairs


async def test_no_show_never_started(
    session: AsyncSession, plain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        sim, "fate", lambda _id, _d: Fate(600.0, 20.0, no_show=True, cancel_after_s=None)
    )
    biz, real = await _sandbox(session)
    c1 = await _idle_counter_1(session, biz, real)
    await _tick(session, biz, real)
    t = await _current(session, c1)
    assert t is not None and t.status == TicketStatus.CALLED
    tid = t.id
    for _ in range(5):
        real.advance(10)
        await _tick(session, biz, real)
        t = await _current(session, c1)
        assert t is not None and t.id == tid and t.status == TicketStatus.CALLED


async def test_taken_over_counter_untouched(session: AsyncSession, plain: None) -> None:
    biz, real = await _sandbox(session)
    c1 = await _idle_counter_1(session, biz, real)
    biz.settings = {**biz.settings, "sim": {**biz.settings["sim"], "taken_over": [str(c1.id)]}}
    await session.commit()
    pairs = await _tick(session, biz, real)
    assert await _current(session, c1) is None
    assert pairs == []
    # an idle counter that is not taken over is driven as usual
    biz.settings = {**biz.settings, "sim": {**biz.settings["sim"], "taken_over": []}}
    await session.commit()
    await _tick(session, biz, real)
    assert await _current(session, c1) is not None


async def test_cancel_after_join(
    session: AsyncSession, plain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sim, "fate", lambda _id, _d: Fate(600.0, 30.0, False, 600.0))
    biz, real = await _sandbox(session)
    waiting = list(
        await session.scalars(
            select(Ticket)
            .join(Queue, Queue.id == Ticket.queue_id)
            .where(Queue.business_id == biz.id, Ticket.status == TicketStatus.WAITING)
        )
    )
    assert len(waiting) == 12
    sim_now = business_clock(real, biz).now()
    due = {t.id for t in waiting if t.joined_at + timedelta(seconds=600) <= sim_now}
    assert 0 < len(due) < 12  # joins span 09:30-10:00, so only the earlier ones are due
    pairs = await _tick(session, biz, real)
    for t in waiting:
        await session.refresh(t)
        assert (t.status == TicketStatus.CANCELLED) == (t.id in due)
    assert sum(1 for _, e in pairs if e == "cancelled") == len(due)
    actors = set(
        await session.scalars(
            select(QueueEvent.actor).where(
                QueueEvent.type == "cancelled", QueueEvent.ticket_id.in_(due)
            )
        )
    )
    assert actors == {"sim"}


async def test_arrivals_join(
    session: AsyncSession, plain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sim, "arrivals", lambda _rng, *a, **k: 2)
    biz, real = await _sandbox(session)
    pairs = await _tick(session, biz, real)
    assert [e for _, e in pairs] == ["joined", "joined"]
    new = list(
        await session.scalars(
            select(Ticket).where(Ticket.queue_id == pairs[0][0], Ticket.number > 0)
        )
    )
    assert len(new) == 17
    assert all(t.phone is None for t in new)


async def test_first_tick_always_brings_a_walk_in(
    session: AsyncSession, plain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pressing Run changes the queue at once, even when the Poisson draw is zero."""
    monkeypatch.setattr(sim, "arrivals", lambda _rng, *a, **k: 0)
    biz, real = await _sandbox(session)
    await session.refresh(biz)
    pairs = await run_tick(session, biz, business_clock(real, biz), random.Random(0), first=True)
    await session.commit()
    assert [e for _, e in pairs].count("joined") == 1
    # later ticks follow the draw
    assert [e for _, e in await _tick(session, biz, real)].count("joined") == 0


def _sched_ticks(sched: RecordingScheduler) -> list[Any]:
    return [c for c in sched.calls if c[0] == "sim_tick"]


async def test_generation_guard(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    plain: None,
) -> None:
    biz, real = await _sandbox(session, generation=2)
    sched, pub = RecordingScheduler(), FakePublisher()
    ctx = _ctx(sessionmaker, real, sched, pub)
    await sim_tick(ctx, str(biz.id), "1", "4")
    assert sched.calls == [] and pub.calls == []

    await _idle_counter_1(session, biz, real)
    await sim_tick(ctx, str(biz.id), "2", "4")
    assert _sched_ticks(sched) == [
        ("sim_tick", (str(biz.id), "2", "5", "0"), 3.0, f"sim:{biz.id}:2:5")
    ]
    assert len(pub.calls) == 1 and pub.calls[0][1] == "called"
    assert ("process_queue", (str(pub.calls[0][0]),), 0.0, None) in sched.calls


async def test_not_running_stops(
    session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], plain: None
) -> None:
    biz, real = await _sandbox(session, running=False)
    await _idle_counter_1(session, biz, real)
    sched, pub = RecordingScheduler(), FakePublisher()
    await sim_tick(_ctx(sessionmaker, real, sched, pub), str(biz.id), "1", "0")
    assert sched.calls == [] and pub.calls == []
    c1 = (await _counters(session, biz))[0]
    assert c1.current_ticket_id is None


async def test_deleted_business_stops(
    sessionmaker: async_sessionmaker[AsyncSession], plain: None
) -> None:
    sched, pub = RecordingScheduler(), FakePublisher()
    real = FixedClock(datetime.now(UTC))
    await sim_tick(_ctx(sessionmaker, real, sched, pub), str(uuid.uuid4()), "1", "0")
    assert sched.calls == [] and pub.calls == []


async def test_expired_sandbox_stops(
    session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], plain: None
) -> None:
    biz, real = await _sandbox(session)
    real.advance(60 * 60 + 1)
    sched, pub = RecordingScheduler(), FakePublisher()
    await sim_tick(_ctx(sessionmaker, real, sched, pub), str(biz.id), "1", "0")
    assert sched.calls == [] and pub.calls == []


async def test_queue_error_skips_counter_not_tick(
    session: AsyncSession, plain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.queueing.errors import CounterBusy

    biz, real = await _sandbox(session)
    counters = await _counters(session, biz)
    for c in counters[:2]:
        await ops.finish_service(session, c, "user:x", business_clock(real, biz))
    await session.commit()
    real_call_next = ops.call_next
    first = counters[0].id

    async def flaky(s: AsyncSession, counter: Counter, actor: str, clock: Any) -> Any:
        if counter.id == first:
            await real_call_next(s, counter, actor, clock)
            raise CounterBusy()  # e.g. a visitor's concurrent action; rolls back this step
        return await real_call_next(s, counter, actor, clock)

    monkeypatch.setattr(ops, "call_next", flaky)
    pairs = await _tick(session, biz, real)
    assert await _current(session, counters[0]) is None
    assert await _current(session, counters[1]) is not None
    assert [e for _, e in pairs] == ["called"]


async def _visitor_first(session: AsyncSession, biz: Business, real: FixedClock) -> Ticket:
    """A visitor (actor "customer") joins and is moved to the front of the line."""
    svc = (
        await session.scalars(
            select(Service).where(Service.business_id == biz.id, Service.prefix == "G")
        )
    ).one()
    t = await ops.join_queue(session, biz, svc.id, "Visitor", None, business_clock(real, biz))
    t.position_key = -1.0
    await session.commit()
    return t


async def test_visitor_ticket_never_no_shows(
    session: AsyncSession, plain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sim, "fate", lambda _id, _d: Fate(600.0, 20.0, True, None))
    biz, real = await _sandbox(session)
    c1 = await _idle_counter_1(session, biz, real)
    visitor = await _visitor_first(session, biz, real)
    await _tick(session, biz, real)
    t = await _current(session, c1)
    assert t is not None and t.id == visitor.id and t.status == TicketStatus.CALLED
    real.advance(3)  # 30 sim s > 20 s start delay
    await _tick(session, biz, real)
    t = await _current(session, c1)
    assert t is not None and t.id == visitor.id and t.status == TicketStatus.SERVING


async def test_visitor_ticket_never_cancelled(
    session: AsyncSession, plain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sim, "fate", lambda _id, _d: Fate(600.0, 30.0, False, 300.0))
    biz, real = await _sandbox(session)
    visitor = await _visitor_first(session, biz, real)
    visitor_id = visitor.id
    for _ in range(5):
        real.advance(60)  # 10 sim min per step, past the 5 min cancel window
        await _tick(session, biz, real)
    t = await session.get(Ticket, visitor_id, populate_existing=True)
    assert t is not None and t.status != TicketStatus.CANCELLED
    joined = (
        await session.scalars(
            select(QueueEvent.actor).where(
                QueueEvent.ticket_id == visitor_id, QueueEvent.type == "joined"
            )
        )
    ).one()
    assert joined == "customer"
    # the sim's own waiting tickets with the same fate were cancelled
    cancelled = (
        await session.scalars(
            select(QueueEvent.actor).where(
                QueueEvent.queue_id == t.queue_id, QueueEvent.type == "cancelled"
            )
        )
    ).all()
    assert cancelled and set(cancelled) == {"sim"}


async def test_sim_joins_record_actor_sim(
    session: AsyncSession, plain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sim, "arrivals", lambda _rng, *a, **k: 1)
    biz, real = await _sandbox(session)
    pairs = await _tick(session, biz, real)
    actors = list(
        await session.scalars(
            select(QueueEvent.actor).where(
                QueueEvent.queue_id == pairs[0][0], QueueEvent.type == "joined"
            )
        )
    )
    assert len(actors) == 16 and set(actors) == {"sim"}  # 15 at sandbox start + 1 arrival


def test_missing_default_has_floor() -> None:
    assert sim._default({}, uuid.uuid4()) == sim.MIN_DEFAULT_S == 60
    sid = uuid.uuid4()
    assert sim._default({sid: 0}, sid) == 60
    assert sim._default({sid: 720}, sid) == 720


async def test_failing_tick_backs_off_and_resets(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    plain: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.timers.jobs as jobs

    assert [jobs.sim_retry_delay(f) for f in range(6)] == [3.0, 6.0, 12.0, 24.0, 30.0, 30.0]
    biz, real = await _sandbox(session)
    sched, pub = RecordingScheduler(), FakePublisher()
    ctx = _ctx(sessionmaker, real, sched, pub)
    real_run = jobs.run_tick

    async def boom(*a: Any, **k: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(jobs, "run_tick", boom)
    with pytest.raises(RuntimeError):
        await sim_tick(ctx, str(biz.id), "1", "0", "0")
    with pytest.raises(RuntimeError):
        await sim_tick(ctx, str(biz.id), "1", "1", "3")
    assert _sched_ticks(sched) == [
        ("sim_tick", (str(biz.id), "1", "1", "1"), 6.0, f"sim:{biz.id}:1:1"),
        ("sim_tick", (str(biz.id), "1", "2", "4"), 30.0, f"sim:{biz.id}:1:2"),
    ]
    assert not any(c[0] == "process_queue" for c in sched.calls)

    monkeypatch.setattr(jobs, "run_tick", real_run)
    await sim_tick(ctx, str(biz.id), "1", "2", "4")
    assert _sched_ticks(sched)[-1] == (
        "sim_tick",
        (str(biz.id), "1", "3", "0"),
        3.0,
        f"sim:{biz.id}:1:3",
    )


async def test_malformed_sim_settings_stops(
    session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], plain: None
) -> None:
    biz, real = await _sandbox(session)
    biz.settings = {**biz.settings, "sim": {**biz.settings["sim"], "scale": 0}}
    await session.commit()
    sched, pub = RecordingScheduler(), FakePublisher()
    await sim_tick(_ctx(sessionmaker, real, sched, pub), str(biz.id), "1", "0")
    assert sched.calls == [] and pub.calls == []


async def test_tick_rng_seeded_by_generation(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    plain: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.timers.jobs as jobs

    draws: list[float] = []

    async def spy(_s: Any, _b: Any, _c: Any, rng: random.Random, **_k: Any) -> list[Any]:
        draws.append(rng.random())
        return []

    monkeypatch.setattr(jobs, "run_tick", spy)
    biz, real = await _sandbox(session, generation=1)
    sched, pub = RecordingScheduler(), FakePublisher()
    await sim_tick(_ctx(sessionmaker, real, sched, pub), str(biz.id), "1", "0")
    biz.settings = {**biz.settings, "sim": {**biz.settings["sim"], "generation": 2}}
    await session.commit()
    await sim_tick(_ctx(sessionmaker, real, sched, pub), str(biz.id), "2", "0")
    assert draws == [
        random.Random(f"{biz.id}:1:0").random(),
        random.Random(f"{biz.id}:2:0").random(),
    ]
    assert draws[0] != draws[1]


async def test_start_rechecks_current_ticket(
    session: AsyncSession, plain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the counter's current ticket changed after the fate was evaluated, don't start."""
    biz, real = await _sandbox(session)
    c1 = await _idle_counter_1(session, biz, real)
    await _tick(session, biz, real)
    real.advance(4)  # past the 30 s start delay

    async def swapped(s: AsyncSession, counter: Counter, ticket_id: uuid.UUID) -> None:
        await real_expect(s, counter, uuid.uuid4())  # as if another ticket became current

    real_expect = sim._expect_current
    monkeypatch.setattr(sim, "_expect_current", swapped)
    pairs = await _tick(session, biz, real)
    t = await _current(session, c1)
    assert t is not None and t.status == TicketStatus.CALLED
    assert "started" not in [e for _, e in pairs]
