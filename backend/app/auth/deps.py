import jwt
from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import HTTPConnection

from app.auth.security import decode_session
from app.db import get_session
from app.models import Membership, Role, User

COOKIE_NAME = "ql_session"


async def authenticate(conn: HTTPConnection, session: AsyncSession) -> User:
    """Resolve the session cookie to a user (works for HTTP requests and websockets)."""
    token = conn.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(401, "not_authenticated")
    try:
        user_id = decode_session(token, conn.app.state.settings)
    except (jwt.PyJWTError, ValueError, KeyError):
        raise HTTPException(401, "not_authenticated") from None
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(401, "not_authenticated")
    return user


async def current_user(conn: HTTPConnection, session: AsyncSession = Depends(get_session)) -> User:
    return await authenticate(conn, session)


async def membership_for(session: AsyncSession, user: User) -> Membership:
    m = (
        await session.scalars(select(Membership).where(Membership.user_id == user.id).limit(1))
    ).first()
    if m is None:
        raise HTTPException(403, "no_membership")
    return m


async def active_membership(session: AsyncSession, user: User) -> Membership:
    if user.must_change_password:
        raise HTTPException(403, "password_change_required")
    return await membership_for(session, user)


async def current_membership(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> Membership:
    return await active_membership(session, user)


async def require_owner(m: Membership = Depends(current_membership)) -> Membership:
    if m.role != Role.OWNER:
        raise HTTPException(403, "owner_required")
    return m
