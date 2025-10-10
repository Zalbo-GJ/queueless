import math
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.prediction.estimator import ServiceStats
from app.prediction.eta import CounterState, WaitingTicket, predict_queue

NOW = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
A, B = uuid4(), uuid4()


def counter(services, *, cid=None, is_open=True, busy=None, since=None):
    return CounterState(
        id=cid or uuid4(),
        service_ids=frozenset(services),
        is_open=is_open,
        busy_service_id=busy,
        busy_since=since,
    )


def tickets(service, n, start=1.0):
    return [WaitingTicket(uuid4(), service, start + i) for i in range(n)]


def test_single_idle_counter_two_waiting():
    t = tickets(A, 2)
    r = predict_queue(NOW, [counter([A])], t, {A: ServiceStats(600, 0)})
    e1, e2 = r[t[0].id], r[t[1].id]
    assert (e1.position, e1.p50_s, e1.p10_s, e1.p90_s) == (1, 0, 0, 0)
    assert e1.predicted_call_at == NOW
    assert (e2.position, e2.p50_s) == (2, 600)
    assert e2.predicted_call_at == NOW + timedelta(seconds=600)


def test_busy_counter_overrun_floors_at_60s():
    t = tickets(A, 1)
    c = counter([A], busy=A, since=NOW - timedelta(minutes=20))
    r = predict_queue(NOW, [c], t, {A: ServiceStats(600, 0)})
    assert r[t[0].id].p50_s == 60


def test_busy_counter_partial_progress():
    t = tickets(A, 1)
    c = counter([A], busy=A, since=NOW - timedelta(minutes=4))
    r = predict_queue(NOW, [c], t, {A: ServiceStats(600, 0)})
    assert r[t[0].id].p50_s == 360


def test_busy_since_none_treated_as_now():
    t = tickets(A, 1)
    c = counter([A], busy=A, since=None)
    r = predict_queue(NOW, [c], t, {A: ServiceStats(600, 0)})
    assert r[t[0].id].p50_s == 600


def test_two_counters_split_work():
    t = tickets(A, 3)
    r = predict_queue(NOW, [counter([A]), counter([A])], t, {A: ServiceStats(600, 0)})
    assert [r[x.id].p50_s for x in t] == [0, 0, 600]
    assert [r[x.id].position for x in t] == [1, 2, 3]


def test_ticket_with_no_open_eligible_counter_is_none():
    ta, tb = tickets(A, 1), tickets(B, 1, start=2.0)
    stats = {A: ServiceStats(600, 0), B: ServiceStats(600, 0)}
    r = predict_queue(NOW, [counter([A])], ta + tb, stats)
    assert r[ta[0].id].position == 1
    assert r[tb[0].id] is None


def test_all_counters_paused_all_none():
    t = tickets(A, 2)
    r = predict_queue(NOW, [counter([A], is_open=False)], t, {A: ServiceStats(600, 0)})
    assert r == {t[0].id: None, t[1].id: None}


def test_paused_counter_busy_ignored_entirely():
    t = tickets(A, 1)
    paused = counter([A], is_open=False, busy=A, since=NOW)
    r = predict_queue(NOW, [paused, counter([A])], t, {A: ServiceStats(600, 0)})
    assert r[t[0].id].p50_s == 0


def test_range_widens_with_queue_depth():
    t = tickets(A, 3)
    r = predict_queue(NOW, [counter([A])], t, {A: ServiceStats(600, 120)})
    w = [r[x.id].p90_s - r[x.id].p10_s for x in t]
    assert w[0] == 0
    assert w[1] == pytest.approx(2 * 1.28 * 120)
    assert w[2] == pytest.approx(2 * 1.28 * math.sqrt(2) * 120)
    assert w[2] > w[1]
    assert r[t[1].id].p10_s == pytest.approx(600 - 1.28 * 120)
    assert r[t[2].id].p90_s == pytest.approx(1200 + 1.28 * math.sqrt(2) * 120)


def test_p10_floored_at_zero():
    t = tickets(A, 2)
    r = predict_queue(NOW, [counter([A])], t, {A: ServiceStats(100, 500)})
    assert r[t[1].id].p10_s == 0


def test_position_follows_predicted_call_order_across_services():
    # Counter 1 serves A only (slow, 600s); counter 2 serves B only (fast, 60s).
    # Queue order by key: a1, a2, b1, b2. b2 is called before a2.
    a, b = tickets(A, 2, 1.0), tickets(B, 2, 3.0)
    stats = {A: ServiceStats(600, 0), B: ServiceStats(60, 0)}
    r = predict_queue(NOW, [counter([A]), counter([B])], a + b, stats)
    assert [r[x.id].p50_s for x in a + b] == [0, 600, 0, 60]
    # order: a1(0,k1), b1(0,k3), b2(60), a2(600)
    assert [r[x.id].position for x in a + b] == [1, 4, 2, 3]


def test_tie_broken_by_position_key():
    t = tickets(A, 2)
    r = predict_queue(NOW, [counter([A]), counter([A])], t, {A: ServiceStats(600, 0)})
    assert (r[t[0].id].position, r[t[1].id].position) == (1, 2)


def test_missing_stats_raises_keyerror():
    with pytest.raises(KeyError):
        predict_queue(NOW, [counter([A])], tickets(A, 1), {})


def test_inputs_not_mutated():
    c = counter([A], busy=A, since=NOW)
    before = (c.is_open, c.busy_service_id, c.busy_since, c.service_ids)
    predict_queue(NOW, [c], tickets(A, 2), {A: ServiceStats(600, 0)})
    assert (c.is_open, c.busy_service_id, c.busy_since, c.service_ids) == before


def test_waiting_order_independent_of_input_order():
    t = tickets(A, 2)
    r = predict_queue(NOW, [counter([A])], list(reversed(t)), {A: ServiceStats(600, 0)})
    assert r[t[0].id].p50_s == 0 and r[t[1].id].p50_s == 600


def test_empty():
    assert predict_queue(NOW, [], [], {}) == {}
