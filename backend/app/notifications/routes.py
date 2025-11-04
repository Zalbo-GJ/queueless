from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import PushSubscription, Ticket
from app.queueing.errors import Conflict, NotFound

router = APIRouter(prefix="/api/public", tags=["public"])

MAX_SUBSCRIPTIONS = 5

# Known browser push services. The worker POSTs to the stored endpoint, so anything else
# (internal hosts, arbitrary URLs) is rejected to prevent SSRF.
PUSH_SERVICE_HOSTS = (
    "fcm.googleapis.com",
    "push.services.mozilla.com",
    "notify.windows.com",
    "push.apple.com",
    "web.push.apple.com",
)


def validate_push_endpoint(endpoint: str) -> str:
    try:
        parts = urlsplit(endpoint)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        raise ValueError("invalid push endpoint") from None
    if parts.scheme != "https" or parts.username or parts.password or port not in (None, 443):
        raise ValueError("push endpoint must be an https URL")
    if not any(host == h or host.endswith("." + h) for h in PUSH_SERVICE_HOSTS):
        raise ValueError("unsupported push service")
    return endpoint


class Keys(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class SubscribeIn(BaseModel):
    endpoint: str = Field(max_length=1000)
    keys: Keys

    @field_validator("endpoint")
    @classmethod
    def _endpoint(cls, v: str) -> str:
        return validate_push_endpoint(v)


@router.get("/push/key")
async def push_key(request: Request) -> dict[str, str | None]:
    return {"public_key": request.app.state.settings.vapid_public_key}


@router.post("/tickets/{token}/push-subscriptions", status_code=201)
async def subscribe(
    token: str, body: SubscribeIn, session: AsyncSession = Depends(get_session)
) -> JSONResponse:
    ticket = (await session.scalars(select(Ticket).where(Ticket.token == token))).first()
    if ticket is None:
        raise NotFound()
    sub = (
        await session.scalars(
            select(PushSubscription).where(
                PushSubscription.ticket_id == ticket.id,
                PushSubscription.endpoint == body.endpoint,
            )
        )
    ).first()
    if sub is not None:
        sub.p256dh = body.keys.p256dh
        sub.auth = body.keys.auth
    else:
        count = await session.scalar(
            select(func.count(PushSubscription.id)).where(PushSubscription.ticket_id == ticket.id)
        )
        if (count or 0) >= MAX_SUBSCRIPTIONS:
            raise Conflict("too_many_subscriptions")
        session.add(
            PushSubscription(
                ticket_id=ticket.id,
                endpoint=body.endpoint,
                p256dh=body.keys.p256dh,
                auth=body.keys.auth,
            )
        )
    await session.commit()
    return JSONResponse({"ok": True}, status_code=201)
