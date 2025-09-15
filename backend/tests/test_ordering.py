from datetime import UTC, datetime

from app.queueing.ordering import display_code, key_between, key_for_join


def test_key_between_midpoint() -> None:
    assert key_between(10.0, 12.0) == 11.0
