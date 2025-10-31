import asyncio
import json
import logging
from typing import Protocol

import httpx
from pywebpush import WebPushException, webpush  # type: ignore[import-untyped]

from app.config import Settings
from app.models import PushSubscription

log = logging.getLogger(__name__)


class PushGone(Exception):
    """The push endpoint answered 404/410: the subscription is no longer valid."""


class SmsProvider(Protocol):
    async def send(self, to: str, text: str) -> None: ...


class PushSender(Protocol):
    async def send(self, sub: PushSubscription, title: str, body: str, url: str) -> None: ...


class ConsoleSmsProvider:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send(self, to: str, text: str) -> None:
        log.info("SMS to %s: %s", to, text)
        self.sent.append((to, text))


class TwilioSmsProvider:
    def __init__(self, sid: str, token: str, from_: str) -> None:
        self.sid = sid
        self.token = token
        self.from_ = from_

    async def send(self, to: str, text: str) -> None:
        url = f"https://api.twilio.com/2010-04-01/Accounts/{self.sid}/Messages.json"
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(
                url,
                data={"To": to, "From": self.from_, "Body": text},
                auth=(self.sid, self.token),
            )
        r.raise_for_status()


PUSH_TIMEOUT_S = 10
PUSH_TTL_S = 600  # a "your turn" push older than 10 minutes is useless


class WebPushSender:
    def __init__(self, private_key: str, subject: str) -> None:
        self.private_key = private_key
        self.subject = subject

    async def send(self, sub: PushSubscription, title: str, body: str, url: str) -> None:
        try:
            await asyncio.to_thread(
                webpush,
                subscription_info={
                    "endpoint": sub.endpoint,
                    "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
                },
                data=json.dumps({"title": title, "body": body, "url": url}),
                vapid_private_key=self.private_key,
                vapid_claims={"sub": self.subject},
                timeout=PUSH_TIMEOUT_S,
                ttl=PUSH_TTL_S,
            )
        except WebPushException as exc:
            status = getattr(exc.response, "status_code", None)
            if status in (404, 410):
                raise PushGone() from exc
            raise


def channels_from_settings(s: Settings) -> tuple[SmsProvider, PushSender | None]:
    sms: SmsProvider = ConsoleSmsProvider()
    if s.twilio_account_sid and s.twilio_auth_token and s.twilio_from:
        sms = TwilioSmsProvider(s.twilio_account_sid, s.twilio_auth_token, s.twilio_from)
    push: PushSender | None = None
    if s.vapid_public_key and s.vapid_private_key and s.vapid_subject:
        push = WebPushSender(s.vapid_private_key, s.vapid_subject)
    return sms, push
