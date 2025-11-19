import asyncio
import contextlib
import logging
import uuid

from fastapi import APIRouter, HTTPException, WebSocket
from sqlalchemy import select, update
from starlette.websockets import WebSocketDisconnect

from app.auth.deps import active_membership, authenticate
from app.clock import business_clock
from app.models import Business, Ticket
from app.queueing.clocks import clock_for_ticket_token
from app.queueing.errors import NotFound
from app.queueing.operations import get_or_create_today_queue
from app.queueing.snapshot import build_staff_snapshot, ticket_view
from app.realtime.hub import QueueHub, Render

log = logging.getLogger(__name__)

router = APIRouter()

SEEN_HEARTBEAT_S: float = 60  # while a ticket page socket is open, it keeps the ticket "seen"


async def _touch_seen(hub: QueueHub, token: str) -> None:
    """Set last_seen_at = now in its own short session (never held for the socket lifetime)."""
    async with hub.sessionmaker() as s:
        clock = await clock_for_ticket_token(s, hub.clock_provider(), token)
        await s.execute(
            update(Ticket).where(Ticket.token == token).values(last_seen_at=clock.now())
        )
        await s.commit()


async def _seen_heartbeat(hub: QueueHub, token: str) -> None:
    while True:
        await asyncio.sleep(SEEN_HEARTBEAT_S)
        try:
            await _touch_seen(hub, token)
        except Exception:  # a failed touch must never kill the socket
            log.exception("seen heartbeat failed for a ticket socket")


async def _serve(ws: WebSocket, hub: QueueHub, queue_id: uuid.UUID, render: Render) -> None:
    try:
        await hub.connect(queue_id, ws, render)
        while True:  # we only listen to notice the client going away
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.unregister(ws)


@router.websocket("/ws/tickets/{token}")
async def ticket_socket(ws: WebSocket, token: str) -> None:
    hub: QueueHub = ws.app.state.hub
    await ws.accept()
    async with hub.sessionmaker() as session:
        queue_id = (
            await session.scalars(select(Ticket.queue_id).where(Ticket.token == token))
        ).first()
    if queue_id is None:
        await ws.close(code=4404)
        return

    async def render() -> dict[str, object]:
        async with hub.sessionmaker() as s:
            clock = await clock_for_ticket_token(s, hub.clock_provider(), token)
            return (await ticket_view(s, token, clock)).model_dump(mode="json")

    await _touch_seen(hub, token)
    heartbeat = asyncio.create_task(_seen_heartbeat(hub, token))
    try:
        await _serve(ws, hub, queue_id, render)
    except NotFound:
        await ws.close(code=4404)
    finally:
        heartbeat.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await heartbeat


@router.websocket("/ws/console")
async def console_socket(ws: WebSocket) -> None:
    hub: QueueHub = ws.app.state.hub
    await ws.accept()
    try:
        async with hub.sessionmaker() as session:
            user = await authenticate(ws, session)
            m = await active_membership(session, user)
            business_id = m.business_id
            biz = await session.get(Business, business_id)
            assert biz is not None
            clock = business_clock(hub.clock_provider(), biz)
            queue = await get_or_create_today_queue(session, biz, clock)
            queue_id = queue.id
            await session.commit()
    except HTTPException:
        await ws.close(code=4401)
        return

    async def render() -> dict[str, object]:
        async with hub.sessionmaker() as s:
            # re-resolved per render: the sandbox's sim anchors can change while connected
            biz = await s.get(Business, business_id)
            if biz is None:
                raise NotFound()
            clock = business_clock(hub.clock_provider(), biz)
            snap = await build_staff_snapshot(s, business_id, clock)
            await s.commit()  # the queue row may have been created lazily
            return snap.model_dump(mode="json")

    await _serve(ws, hub, queue_id, render)
