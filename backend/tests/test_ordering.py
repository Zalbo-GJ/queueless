from datetime import UTC, datetime

from app.queueing.ordering import display_code, key_between, key_for_join


def test_key_between_midpoint() -> None:
    assert key_between(10.0, 12.0) == 11.0


def test_key_between_only_before() -> None:
    assert key_between(10.0, None) == 11.0


def test_key_between_only_after() -> None:
    assert key_between(None, 5.0) == 4.0


def test_key_between_none() -> None:
    assert key_between(None, None) == 0.0


def test_key_for_join() -> None:
    t = datetime(2026, 11, 23, 10, 0, tzinfo=UTC)
    assert key_for_join(t) == t.timestamp()
