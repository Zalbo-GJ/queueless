import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import COOKIE_NAME, current_user, membership_for
from app.auth.security import encode_session, hash_password, verify_password
from app.business.schemas import DEFAULT_SETTINGS, validate_timezone
from app.config import Settings
from app.db import get_session
from app.models import Business, Membership, Role, User
from app.ratelimit import rate_limit

router = APIRouter(prefix="/api/auth", tags=["auth"])

DEFAULT_HOURS: dict[str, Any] = {
    **{d: [["09:00", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri")},
    "sat": [],
    "sun": [],
}


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "business"


def _norm_email(email: str) -> str:
    return email.strip().lower()


class SignupIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8)
    business_name: str = Field(min_length=1, max_length=200)
    timezone: str = Field(min_length=1, max_length=64)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        return validate_timezone(v)


class LoginIn(BaseModel):
    email: str
    password: str


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)


def _user_out(user: User) -> dict[str, Any]:
    return {"id": str(user.id), "email": user.email}


def _business_out(biz: Business) -> dict[str, Any]:
    return {"id": str(biz.id), "slug": biz.slug, "name": biz.name, "timezone": biz.timezone}


def _set_cookie(response: Response, user: User, settings: Settings) -> None:
    response.set_cookie(
        COOKIE_NAME,
        encode_session(user.id, settings),
        max_age=settings.jwt_ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


async def _unique_slug(session: AsyncSession, name: str) -> str:
    base = slugify(name)
    slug, n = base, 1
    while await session.scalar(select(Business.id).where(Business.slug == slug)):
        n += 1
        slug = f"{base}-{n}"
    return slug
