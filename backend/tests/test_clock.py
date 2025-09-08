from datetime import UTC, datetime

from app.clock import FixedClock


def test_fixed_clock_advances():
    c = FixedClock(datetime(2026, 11, 23, 10, 0, tzinfo=UTC))
    c.advance(90)
    assert c.now() == datetime(2026, 11, 23, 10, 1, 30, tzinfo=UTC)
