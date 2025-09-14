from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def local_date(tz: str, at: datetime) -> date:
    return at.astimezone(ZoneInfo(tz)).date()


def is_within_hours(opening_hours: dict[str, Any], tz: str, at: datetime) -> bool:
    """True if `at` falls in a [start, end) interval of the business-local weekday."""
    local = at.astimezone(ZoneInfo(tz))
    for start, end in opening_hours.get(WEEKDAYS[local.weekday()]) or []:
        if time.fromisoformat(start) <= local.time() < time.fromisoformat(end):
            return True
    return False
