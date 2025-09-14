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


class BusinessPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    opening_hours: dict[str, Any] | None = None
    settings: dict[str, Any] | None = None

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str | None) -> str | None:
        return None if v is None else validate_timezone(v)

    @field_validator("opening_hours")
    @classmethod
    def _hours(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        return None if v is None else validate_opening_hours(v)

    @field_validator("settings")
    @classmethod
    def _settings(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        return None if v is None else validate_settings(v)


class ServiceIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    prefix: str = Field(pattern=r"^[A-Z]{1,2}$")
    default_duration_s: int = Field(ge=30, le=7200)


class ServicePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    prefix: str | None = Field(default=None, pattern=r"^[A-Z]{1,2}$")
    default_duration_s: int | None = Field(default=None, ge=30, le=7200)
    is_active: bool | None = None


class ServiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    prefix: str
    default_duration_s: int
    is_active: bool


class CounterIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    service_ids: list[uuid.UUID] = []


class CounterPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    service_ids: list[uuid.UUID] | None = None


class CounterOut(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    service_ids: list[uuid.UUID]


class StaffIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    temp_password: str = Field(min_length=8)


class StaffOut(BaseModel):
    user_id: uuid.UUID
    email: str
    role: str
    must_change_password: bool
