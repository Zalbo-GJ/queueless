from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pywebpush import WebPushException  # type: ignore[import-untyped]
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import FixedClock
from app.models import (
    Business,
    Notification,
    NotificationChannel,
    NotificationKind,
    NotificationStatus,
    PushSubscription,
    Service,
    Ticket,
)
from app.notifications import channels
from app.notifications.channels import ConsoleSmsProvider, PushGone, WebPushSender
from app.notifications.deliver import deliver_notification
from app.notifications.notify import notify
from app.queueing.operations import join_queue

BASE = "http://app.test"


class FakePush:
    def __init__(self, exc: Exception | None = None) -> None:
        self.exc = exc
        self.sent: list[tuple[str, str, str, str]] = []

    async def send(self, sub: PushSubscription, title: str, body: str, url: str) -> None:
        if self.exc:
            raise self.exc
        self.sent.append((sub.endpoint, title, body, url))


class FailingSms:
    async def send(self, to: str, text: str) -> None:
        raise RuntimeError("down")


async def _setup(
    session: AsyncSession, biz: Business, svc: Service, clock: FixedClock, phone: str | None
) -> tuple[Ticket, list[Notification]]:
    t = await join_queue(session, biz, svc.id, "Ann", phone, clock)
    session.add(PushSubscription(ticket_id=t.id, endpoint="https://p/1", p256dh="k", auth="a"))
    await session.flush()
    await notify(session, t, NotificationKind.ALMOST, "almost", "Get ready", clock.now())
    await session.commit()
    rows = list(
        await session.scalars(
            select(Notification).where(
                Notification.dedupe_key == "almost", Notification.channel != "in_app"
            )
        )
    )
    return t, rows


def _by(rows: list[Notification], ch: NotificationChannel) -> Notification:
    return next(r for r in rows if r.channel == ch)


async def test_sms_row_is_sent(
    session: AsyncSession, biz: Business, svc_a: Service, clock: FixedClock
):
    _, rows = await _setup(session, biz, svc_a, clock, "+1555")
    sms = ConsoleSmsProvider()
    row = _by(rows, NotificationChannel.SMS)
    await deliver_notification(session, row.id, sms, None, clock.now(), BASE)
    await session.commit()
    await session.refresh(row)
    assert sms.sent == [("+1555", "Get ready")]
    assert row.status == NotificationStatus.SENT
    assert row.sent_at == clock.now()


async def test_push_row_is_sent_with_title_and_url(
    session: AsyncSession, biz: Business, svc_a: Service, clock: FixedClock
):
    t, rows = await _setup(session, biz, svc_a, clock, None)
    push = FakePush()
    row = _by(rows, NotificationChannel.PUSH)
    await deliver_notification(session, row.id, ConsoleSmsProvider(), push, clock.now(), BASE)
    assert push.sent == [("https://p/1", "Ops Biz", "Get ready", f"{BASE}/t/{t.token}")]
    assert row.status == NotificationStatus.SENT


async def test_failed_sms_marks_failed_and_keeps_others(
    session: AsyncSession, biz: Business, svc_a: Service, clock: FixedClock
):
    _, rows = await _setup(session, biz, svc_a, clock, "+1555")
    push = FakePush()
    sms_row = _by(rows, NotificationChannel.SMS)
    push_row = _by(rows, NotificationChannel.PUSH)
    await deliver_notification(session, sms_row.id, FailingSms(), push, clock.now(), BASE)
    await deliver_notification(session, push_row.id, FailingSms(), push, clock.now(), BASE)
    await session.commit()
    await session.refresh(sms_row)
    await session.refresh(push_row)
    assert sms_row.status == NotificationStatus.FAILED
    assert sms_row.error is not None and "down" in sms_row.error
    assert push_row.status == NotificationStatus.SENT


async def test_push_gone_deletes_subscription(
    session: AsyncSession, biz: Business, svc_a: Service, clock: FixedClock
):
    _, rows = await _setup(session, biz, svc_a, clock, None)
    row = _by(rows, NotificationChannel.PUSH)
    await deliver_notification(
        session, row.id, ConsoleSmsProvider(), FakePush(PushGone()), clock.now(), BASE
    )
    await session.commit()
    status = await session.scalar(
        select(Notification.status)
        .where(Notification.id == row.id)
        .execution_options(populate_existing=True)
    )
    assert status == NotificationStatus.FAILED
    assert await session.scalar(select(func.count(PushSubscription.id))) == 0


async def test_deliver_is_idempotent(
    session: AsyncSession, biz: Business, svc_a: Service, clock: FixedClock
):
    _, rows = await _setup(session, biz, svc_a, clock, "+1555")
    sms = ConsoleSmsProvider()
    row = _by(rows, NotificationChannel.SMS)
    await deliver_notification(session, row.id, sms, None, clock.now(), BASE)
    await deliver_notification(session, row.id, sms, None, clock.now(), BASE)
    assert len(sms.sent) == 1


async def test_push_disabled(
    session: AsyncSession, biz: Business, svc_a: Service, clock: FixedClock
):
    _, rows = await _setup(session, biz, svc_a, clock, None)
    row = _by(rows, NotificationChannel.PUSH)
    await deliver_notification(session, row.id, ConsoleSmsProvider(), None, clock.now(), BASE)
    assert row.status == NotificationStatus.FAILED
    assert row.error == "push_disabled"


async def test_subscribe_endpoint(
    client: httpx.AsyncClient,
    session: AsyncSession,
    biz: Business,
    svc_a: Service,
    clock: FixedClock,
):
    t = await join_queue(session, biz, svc_a.id, "Ann", None, clock)
    await session.commit()

    def body(n: int, auth: str = "a") -> dict[str, object]:
        return {
            "endpoint": f"https://fcm.googleapis.com/fcm/send/{n}",
            "keys": {"p256dh": "k", "auth": auth},
        }

    url = f"/api/public/tickets/{t.token}/push-subscriptions"
    r = await client.post(url, json=body(1))
    assert r.status_code == 201 and r.json() == {"ok": True}
    assert (await client.post(url, json=body(1, "new"))).status_code == 201
    subs = list(await session.scalars(select(PushSubscription)))
    assert len(subs) == 1 and subs[0].auth == "new"
    for n in range(2, 6):
        assert (await client.post(url, json=body(n))).status_code == 201
    r = await client.post(url, json=body(6))
    assert r.status_code == 409 and r.json() == {"detail": "too_many_subscriptions"}
    assert (await client.post(url, json=body(2))).status_code == 201
    r = await client.post("/api/public/tickets/nope/push-subscriptions", json=body(1))
    assert r.status_code == 404


async def test_push_key_null_when_unconfigured(client: httpx.AsyncClient):
    r = await client.get("/api/public/push/key")
    assert r.status_code == 200 and r.json() == {"public_key": None}


async def test_subscribe_rejects_non_push_service_endpoints(
    client: httpx.AsyncClient,
    session: AsyncSession,
    biz: Business,
    svc_a: Service,
    clock: FixedClock,
):
    t = await join_queue(session, biz, svc_a.id, "Ann", None, clock)
    await session.commit()
    url = f"/api/public/tickets/{t.token}/push-subscriptions"
    keys = {"p256dh": "k", "auth": "a"}
    bad = [
        "http://fcm.googleapis.com/fcm/send/abc",
        "https://localhost/hook",
        "https://169.254.169.254/latest/meta-data",
        "https://redis:6379/x",
        "https://evilfcm.googleapis.com.attacker.com/x",
        "https://fcm.googleapis.com.attacker.com/x",
        "https://evilfcm.googleapis.com/x",
        "https://fcm.googleapis.com:8443/x",
        "https://user@fcm.googleapis.com/x",
        "not a url",
    ]
    for endpoint in bad:
        r = await client.post(url, json={"endpoint": endpoint, "keys": keys})
        assert r.status_code == 422, endpoint
    good = [
        "https://fcm.googleapis.com/fcm/send/abc",
        "https://updates.push.services.mozilla.com/wpush/v2/abc",
        "https://wns2-par02p.notify.windows.com/w/?token=abc",
        "https://web.push.apple.com/abc",
    ]
    for endpoint in good:
        r = await client.post(url, json={"endpoint": endpoint, "keys": keys})
        assert r.status_code == 201, (endpoint, r.text)
    assert await session.scalar(select(func.count(PushSubscription.id))) == len(good)


def _sub() -> PushSubscription:
    return PushSubscription(endpoint="https://fcm.googleapis.com/fcm/send/x", p256dh="k", auth="a")


async def test_web_push_sender_passes_timeout_and_ttl(monkeypatch: pytest.MonkeyPatch):
    calls: list[dict[str, Any]] = []

    def fake_webpush(**kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(channels, "webpush", fake_webpush)
    await WebPushSender("priv", "mailto:ops@example.com").send(_sub(), "T", "B", "http://u")
    assert len(calls) == 1
    assert calls[0]["timeout"] == 10
    assert calls[0]["ttl"] == 600
    assert calls[0]["subscription_info"]["endpoint"] == "https://fcm.googleapis.com/fcm/send/x"


@pytest.mark.parametrize("status", [404, 410])
async def test_web_push_sender_gone(monkeypatch: pytest.MonkeyPatch, status: int):
    def fake_webpush(**kwargs: Any) -> None:
        raise WebPushException("gone", response=SimpleNamespace(status_code=status))

    monkeypatch.setattr(channels, "webpush", fake_webpush)
    with pytest.raises(PushGone):
        await WebPushSender("priv", "mailto:ops@example.com").send(_sub(), "T", "B", "http://u")


async def test_web_push_sender_other_error_reraises(monkeypatch: pytest.MonkeyPatch):
    def fake_webpush(**kwargs: Any) -> None:
        raise WebPushException("boom", response=SimpleNamespace(status_code=500))

    monkeypatch.setattr(channels, "webpush", fake_webpush)
    with pytest.raises(WebPushException):
        await WebPushSender("priv", "mailto:ops@example.com").send(_sub(), "T", "B", "http://u")
