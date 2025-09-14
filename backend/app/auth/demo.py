"""One-click "Open live demo": a fresh simulated-clock sandbox business per visitor.

Off unless QL_DEMO_ENABLED is set. Each click creates its own owner account and
business, so visitors never step on each other's queue.
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.routes import _business_out, _set_cookie, _user_out
from app.clock import Clock, get_clock
from app.db import get_session
from app.demo.sandbox import create_sandbox, find_live_sandbox, make_room, owner_key
from app.ratelimit import client_ip, rate_limit

router = APIRouter(prefix="/api/auth/demo", tags=["auth"])


def _enabled(request: Request) -> bool:
    return bool(request.app.state.settings.demo_enabled)


@router.get("")
async def demo_status(request: Request) -> dict[str, bool]:
    return {"enabled": _enabled(request)}


@router.post("", status_code=201, dependencies=[Depends(rate_limit("demo"))])
async def start_demo(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> dict[str, Any]:
    if not _enabled(request):
        raise HTTPException(404, "not_found")

    settings = request.app.state.settings
    now = clock.now()
    owner = owner_key(settings.jwt_secret, client_ip(request))
    found = await find_live_sandbox(session, owner, now)
    if found is not None:
        # one sandbox per visitor: a repeat click goes back to the one they have
        user, biz = found
        response.status_code = 200
    else:
        await make_room(session, now, settings.max_sandboxes)
        user, biz = await create_sandbox(session, clock, owner)
        await session.commit()
    _set_cookie(response, user, settings)
    return {"user": _user_out(user), "business": _business_out(biz)}
