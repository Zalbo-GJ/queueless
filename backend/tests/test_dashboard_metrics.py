from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

from app.dashboard.metrics import TicketFacts, compute_dashboard
from app.models import TicketStatus

SVC = uuid4()
SVC2 = uuid4()
USER = uuid4()
NOW = datetime(2026, 11, 23, 23, 0, tzinfo=UTC)
DAY = date(2026, 11, 23)


def at(h: int, m: int = 0, s: int = 0, day: int = 23) -> datetime:
    return datetime(2026, 11, day, h, m, s, tzinfo=UTC)


def fact(
    status: TicketStatus = TicketStatus.DONE,
    joined_at: datetime | None = None,
    wait_s: float | None = None,
    service_id: UUID = SVC,
    service_s: float | None = None,
    user: UUID | None = None,
    pred: tuple[float, float, float] | None = None,
    **kw,
) -> TicketFacts:
    joined = joined_at or at(10)
    first_called = joined + timedelta(seconds=wait_s) if wait_s is not None else None
    started = first_called
    finished = (
        started + timedelta(seconds=service_s)
        if started is not None and service_s is not None
        else None
    )
    base = dict(
        id=uuid4(),
        service_id=service_id,
        status=status,
        joined_at=joined,
        first_called_at=first_called,
        started_at=started if service_s is not None else None,
        finished_at=finished,
        cancelled_at=None,
        served_by_user_id=user,
        predicted_p10_s=pred[0] if pred else None,
        predicted_wait_s=pred[1] if pred else None,
        predicted_p90_s=pred[2] if pred else None,
    )
    base.update(kw)
    return TicketFacts(**base)  # type: ignore[arg-type]


def test_empty_is_all_null():
    d = compute_dashboard([], "UTC", [DAY], NOW)
    k = d.kpis
    assert k.tickets == 0 and k.served == 0
    assert k.avg_wait_s is None and k.p90_wait_s is None
    assert k.no_show_rate is None and k.cancel_rate is None
    assert d.queue_length == []
    assert d.served_per_hour == [0] * 24
    assert d.accuracy.mae_s is None and d.accuracy.within_range_pct is None
    assert d.accuracy.points == []
    assert d.services == [] and d.staff == []


def test_waits_and_p90():
    facts = [fact(wait_s=w) for w in (300, 600, 900, 1200)]
    k = compute_dashboard(facts, "UTC", [DAY], NOW).kpis
    assert k.avg_wait_s == 750
    assert k.p90_wait_s == 1200


def test_wait_uses_first_call():
    f = fact(wait_s=300, joined_at=at(10))
    k = compute_dashboard([f], "UTC", [DAY], NOW).kpis
    assert k.avg_wait_s == 300


def test_rates():
    facts = (
        [fact(wait_s=60) for _ in range(6)]
        + [fact(TicketStatus.NO_SHOW, wait_s=60) for _ in range(2)]
        + [fact(TicketStatus.CANCELLED, cancelled_at=at(10, 30)) for _ in range(2)]
    )
    k = compute_dashboard(facts, "UTC", [DAY], NOW).kpis
    assert k.no_show_rate == 0.25
    assert k.cancel_rate == 0.2
    assert k.avg_wait_s == 60  # cancelled have no wait


def test_rates_null_denominators():
    k = compute_dashboard([fact(TicketStatus.WAITING)], "UTC", [DAY], NOW).kpis
    assert k.no_show_rate is None
    assert k.cancel_rate == 0


def test_accuracy():
    preds = [(200, 400, 600), (400, 600, 800), (500, 800, 1000), (1300, 1500, 2000)]
    facts = [fact(wait_s=w, pred=p) for w, p in zip((300, 600, 900, 1200), preds, strict=True)]
    facts.append(fact(wait_s=500))  # no prediction
    a = compute_dashboard(facts, "UTC", [DAY], NOW).accuracy
    assert a.mae_s == 125
    assert a.within_range_pct == 75
    assert len(a.points) == 4
    assert sorted(p[2] for p in a.points) == [False, True, True, True]
    assert {(p[0], p[1]) for p in a.points} == {(400, 300), (600, 600), (800, 900), (1500, 1200)}


def test_points_capped_at_500():
    base = at(0)
    facts = []
    for i in range(600):
        # first 100 have error 1000, remaining 500 have error 0
        err = 1000 if i < 100 else 0
        facts.append(
            fact(
                wait_s=100,
                joined_at=base + timedelta(seconds=i),
                pred=(0, 100 + err, 5000),
            )
        )
    a = compute_dashboard(facts, "UTC", [DAY], NOW).accuracy
    assert len(a.points) == 500
    assert all(p[0] == 100 for p in a.points)  # the latest 500
    assert a.mae_s == 1000 * 100 / 600


def test_service_and_staff_rows():
    facts = [
        fact(service_id=SVC, wait_s=60, service_s=600, user=USER),
        fact(service_id=SVC, wait_s=120, service_s=1200, user=USER),
    ]
    d = compute_dashboard(facts, "UTC", [DAY], NOW)
    assert len(d.services) == 1
    s = d.services[0]
    assert (s.service_id, s.tickets, s.served) == (SVC, 2, 2)
    assert s.avg_service_s == 900 and s.avg_wait_s == 90
    assert len(d.staff) == 1
    assert (d.staff[0].user_id, d.staff[0].served, d.staff[0].avg_service_s) == (
        USER,
        2,
        900,
    )


def test_staff_sorted_by_served():
    u2 = uuid4()
    facts = [
        fact(wait_s=1, service_s=60, user=USER),
        fact(wait_s=1, service_s=60, user=u2),
        fact(wait_s=1, service_s=60, user=u2),
    ]
    d = compute_dashboard(facts, "UTC", [DAY], NOW)
    assert [r.user_id for r in d.staff] == [u2, USER]


def test_queue_length_kyiv():
    a = fact(TicketStatus.DONE, joined_at=at(7, 5), wait_s=35 * 60)  # called 07:40Z
    b = fact(TicketStatus.DONE, joined_at=at(7, 20), wait_s=30 * 60)  # 07:50Z
    d = compute_dashboard([a, b], "Europe/Kyiv", [DAY], NOW)
    assert [(s.time, s.waiting) for s in d.queue_length] == [
        ("09:15", 1),
        ("09:30", 2),
        ("09:45", 1),
    ]


def test_served_per_hour_local():
    facts = [
        fact(joined_at=at(8, 0), wait_s=0, service_s=10 * 60 + 0),  # 08:10Z
        fact(joined_at=at(8, 40), wait_s=0, service_s=10 * 60),  # 08:50Z
        fact(joined_at=at(11, 50), wait_s=0, service_s=10 * 60),  # 12:00Z
    ]
    h = compute_dashboard(facts, "Europe/Kyiv", [DAY], NOW).served_per_hour
    assert len(h) == 24
    assert h[10] == 2 and h[14] == 1 and sum(h) == 3


def test_today_counts_waiting_until_now():
    f = fact(TicketStatus.WAITING, joined_at=at(10, 20))
    d = compute_dashboard([f], "UTC", [DAY], at(11, 0))
    assert [(s.time, s.waiting) for s in d.queue_length] == [
        ("10:30", 1),
        ("10:45", 1),
        ("11:00", 1),
    ]


def test_queue_length_averages_days():
    a = fact(TicketStatus.DONE, joined_at=at(7, 5), wait_s=35 * 60)
    b = fact(TicketStatus.DONE, joined_at=at(7, 20), wait_s=30 * 60)
    d = compute_dashboard([a, b], "Europe/Kyiv", [DAY, date(2026, 11, 24)], at(23, 0, day=24))
    assert [(s.time, s.waiting) for s in d.queue_length] == [
        ("09:15", 0.5),
        ("09:30", 1.0),
        ("09:45", 0.5),
    ]


def test_queue_length_dst_day():
    # Kyiv DST ends 2026-10-25 (04:00 -> 03:00 local); day has 25 hours
    day = date(2026, 10, 25)
    f = fact(
        TicketStatus.DONE,
        joined_at=datetime(2026, 10, 25, 6, 50, tzinfo=UTC),  # 08:50 local (UTC+2)
        wait_s=30 * 60,
    )
    d = compute_dashboard([f], "Europe/Kyiv", [day], datetime(2026, 10, 26, tzinfo=UTC))
    assert [(s.time, s.waiting) for s in d.queue_length] == [("09:00", 1.0), ("09:15", 1.0)]


def test_negative_wait_clamped_to_zero():
    bad = fact(joined_at=at(10), wait_s=-30)
    k = compute_dashboard([bad], "UTC", [DAY], NOW).kpis
    assert k.avg_wait_s == 0 and k.p90_wait_s == 0


def _month_of_facts(per_day: int, n_days: int, seed: int) -> tuple[list[TicketFacts], list[date]]:
    import random

    rng = random.Random(seed)
    days = [date(2026, 10, 1) + timedelta(days=i) for i in range(n_days)]
    facts: list[TicketFacts] = []
    for day in days:
        opening = datetime(day.year, day.month, day.day, 7, 0, tzinfo=UTC)
        for _ in range(per_day):
            joined = opening + timedelta(seconds=rng.uniform(0, 9 * 3600))
            roll = rng.random()
            if roll < 0.05:  # still waiting (no end at all)
                facts.append(fact(TicketStatus.WAITING, joined_at=joined))
            elif roll < 0.10:  # cancelled before being called
                facts.append(
                    fact(
                        TicketStatus.CANCELLED,
                        joined_at=joined,
                        cancelled_at=joined + timedelta(seconds=rng.uniform(60, 900)),
                    )
                )
            elif roll < 0.12:  # call stamped before join (clamped wait, empty interval)
                facts.append(fact(joined_at=joined, wait_s=-rng.uniform(1, 60), service_s=300))
            else:
                facts.append(
                    fact(
                        joined_at=joined,
                        wait_s=rng.uniform(0, 3600),
                        service_s=rng.uniform(120, 900),
                        user=USER,
                        pred=(100.0, 600.0, 1200.0),
                    )
                )
    return facts, days


def _reference_queue_length(facts, tz, days, now):
    """The original definition, evaluated literally (slow; only for small inputs)."""
    from zoneinfo import ZoneInfo

    from app.dashboard.metrics import _slot_instants

    zone = ZoneInfo(tz)
    intervals = []
    for f in facts:
        ends = [t for t in (f.first_called_at, f.cancelled_at, f.finished_at) if t]
        intervals.append((f.joined_at, min(ends) if ends else None))
    if not intervals or not days:
        return []
    totals = [0] * 96
    labels = [lbl for lbl, _ in _slot_instants(days[0], zone)]
    for day in days:
        for idx, (_, instant) in enumerate(_slot_instants(day, zone)):
            if instant > now:
                break
            totals[idx] += sum(
                1 for s, e in intervals if s <= instant and (e is None or instant < e)
            )
    avg = [t / len(days) for t in totals]
    nz = [i for i, v in enumerate(avg) if v]
    if not nz:
        return []
    return [(labels[i], float(avg[i])) for i in range(nz[0], nz[-1] + 1)]


def test_queue_length_matches_reference_definition():
    for seed in range(3):
        facts, days = _month_of_facts(per_day=12, n_days=4, seed=seed)
        # `now` mid-way through the last day, so trailing slots are cut and waiting ones count
        now = datetime(2026, 10, 4, 11, 37, tzinfo=UTC)
        for tz in ("UTC", "Europe/Kyiv", "America/New_York"):
            got = compute_dashboard(facts, tz, days, now).queue_length
            assert [(s.time, s.waiting) for s in got] == _reference_queue_length(
                facts, tz, days, now
            )


def test_month_of_busy_days_is_fast():
    import time as _time

    facts, days = _month_of_facts(per_day=200, n_days=31, seed=1)
    now = datetime(2026, 11, 1, tzinfo=UTC)
    t0 = _time.perf_counter()
    d = compute_dashboard(facts, "Europe/Kyiv", days, now)
    elapsed = _time.perf_counter() - t0
    assert d.kpis.tickets == 200 * 31 and d.queue_length
    assert elapsed < 0.5, f"compute_dashboard took {elapsed:.2f}s"
