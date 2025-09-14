import re
import uuid
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.business.hours import WEEKDAYS
from app.models import Business

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def validate_timezone(tz: str) -> str:
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError("unknown timezone") from None
    return tz


def validate_opening_hours(hours: dict[str, Any]) -> dict[str, Any]:
    for day, intervals in hours.items():
        if day not in WEEKDAYS:
            raise ValueError(f"invalid weekday key: {day}")
        if not isinstance(intervals, list):
            raise ValueError("intervals must be a list")
        for iv in intervals:
            if (
                not isinstance(iv, list)
                or len(iv) != 2
                or not all(isinstance(x, str) and _HHMM.match(x) for x in iv)
            ):
                raise ValueError("interval must be [HH:MM, HH:MM]")
            if iv[0] >= iv[1]:
                raise ValueError("interval start must be before end")
    return hours


DEFAULT_SETTINGS: dict[str, int] = {
    "grace_period_s": 180,
    "skip_places": 3,
    "still_coming_position": 2,
    "still_coming_unseen_s": 1800,
    "still_coming_reply_s": 300,
    "leave_buffer_min": 5,
}


SETTINGS_MAX: dict[str, int] = {
    "grace_period_s": 3600,
    "skip_places": 50,
    "still_coming_position": 50,
    "still_coming_unseen_s": 86400,
    "still_coming_reply_s": 3600,
    "leave_buffer_min": 240,
}


def setting(biz: Business, key: str) -> int:
    return int(biz.settings.get(key, DEFAULT_SETTINGS[key]))


def validate_settings(settings: dict[str, Any]) -> dict[str, Any]:
    for key in DEFAULT_SETTINGS:
        if key in settings:
            v = settings[key]
            if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
                raise ValueError(f"{key} must be a positive integer")
            if v > SETTINGS_MAX[key]:
                raise ValueError(f"{key} must be at most {SETTINGS_MAX[key]}")
    return settings
