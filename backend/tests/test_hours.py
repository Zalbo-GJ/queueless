from datetime import UTC, date, datetime

from app.business.hours import is_within_hours, local_date

HOURS = {"mon": [["09:00", "17:00"]], "tue": []}


def test_hours_uses_business_timezone():
    # 06:30 UTC Monday = 08:30 Kyiv (UTC+2 in November) -> closed; 07:30 UTC = 09:30 -> open
    assert not is_within_hours(HOURS, "Europe/Kyiv", datetime(2026, 11, 23, 6, 30, tzinfo=UTC))
    assert is_within_hours(HOURS, "Europe/Kyiv", datetime(2026, 11, 23, 7, 30, tzinfo=UTC))


def test_interval_is_half_open():
    assert is_within_hours(HOURS, "UTC", datetime(2026, 11, 23, 9, 0, tzinfo=UTC))
    assert not is_within_hours(HOURS, "UTC", datetime(2026, 11, 23, 17, 0, tzinfo=UTC))


def test_missing_or_empty_day_is_closed():
    assert not is_within_hours(HOURS, "UTC", datetime(2026, 11, 24, 12, 0, tzinfo=UTC))  # tue []
    assert not is_within_hours(
        HOURS, "UTC", datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
    )  # wed missing


def test_multiple_intervals():
    h = {"mon": [["09:00", "12:00"], ["13:00", "17:00"]]}
    assert not is_within_hours(h, "UTC", datetime(2026, 11, 23, 12, 30, tzinfo=UTC))
    assert is_within_hours(h, "UTC", datetime(2026, 11, 23, 13, 30, tzinfo=UTC))


def test_local_date_uses_timezone():
    at = datetime(2026, 11, 23, 23, 30, tzinfo=UTC)
    assert local_date("UTC", at) == date(2026, 11, 23)
    assert local_date("Europe/Kyiv", at) == date(2026, 11, 24)
