import asyncio
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from alembic import command
from app.models import (
    Business,
    Notification,
    NotificationChannel,
    NotificationKind,
    NotificationStatus,
    PushSubscription,
    Queue,
    Service,
    Ticket,
)

BACKEND = Path(__file__).resolve().parent.parent


async def _recreate_database(admin_url: str, name: str) -> None:
    engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    async with engine.connect() as conn:
        await conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        await conn.execute(text(f'CREATE DATABASE "{name}"'))
    await engine.dispose()


def test_migration_matches_models(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    asyncio.run(_recreate_database(postgres_url, "migration_check"))
    url = postgres_url.rsplit("/", 1)[0] + "/migration_check"
    monkeypatch.setenv("QL_DATABASE_URL", url)
    monkeypatch.setenv("QL_REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("QL_JWT_SECRET", "x")
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(cfg, "head")
    command.check(cfg)  # raises if models and migration differ


async def test_ticket_token_unique(session: AsyncSession) -> None:
    biz = Business(slug="b", name="B", timezone="UTC", opening_hours={}, settings={})
    session.add(biz)
    await session.flush()
    svc = Service(business_id=biz.id, name="S", prefix="A", default_duration_s=300)
    queue = Queue(business_id=biz.id, date=date(2026, 11, 23))
    session.add_all([svc, queue])
    await session.flush()

    def make(number: int) -> Ticket:
        now = datetime(2026, 11, 23, 10, 0, tzinfo=UTC)
        return Ticket(
            id=uuid.uuid4(),
            queue_id=queue.id,
            service_id=svc.id,
            number=number,
            display_code=f"A-{number:03d}",
            token="same-token",
            customer_name="N",
            status="waiting",
            position_key=float(number),
            joined_at=now,
        )

    session.add(make(1))
    await session.flush()
    session.add(make(2))
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def _ticket(session: AsyncSession) -> Ticket:
    biz = Business(slug="nb", name="B", timezone="UTC", opening_hours={}, settings={})
    session.add(biz)
    await session.flush()
    svc = Service(business_id=biz.id, name="S", prefix="A", default_duration_s=300)
    queue = Queue(business_id=biz.id, date=date(2026, 11, 23))
    session.add_all([svc, queue])
    await session.flush()
    t = Ticket(
        queue_id=queue.id,
        service_id=svc.id,
        number=1,
        display_code="A-001",
        token="tok-n",
        customer_name="N",
        position_key=1.0,
        joined_at=datetime(2026, 11, 23, 10, 0, tzinfo=UTC),
    )
    session.add(t)
    await session.flush()
    return t


def _notif(ticket_id, channel, sub_id=None, key="joined") -> Notification:
    return Notification(
        ticket_id=ticket_id,
        kind=NotificationKind.JOINED,
        channel=channel,
        status=NotificationStatus.PENDING,
        dedupe_key=key,
        text="hi",
        push_subscription_id=sub_id,
    )


async def test_notification_dedupe_constraint(session: AsyncSession) -> None:
    t = await _ticket(session)
    session.add(_notif(t.id, NotificationChannel.IN_APP))
    await session.flush()
    session.add(_notif(t.id, NotificationChannel.IN_APP))
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_push_row_same_key_does_not_conflict_with_in_app(session: AsyncSession) -> None:
    t = await _ticket(session)
    session.add(_notif(t.id, NotificationChannel.IN_APP))
    session.add(_notif(t.id, NotificationChannel.PUSH))
    await session.flush()


async def test_push_rows_null_subscription_do_not_conflict(session: AsyncSession) -> None:
    t = await _ticket(session)
    subs = [
        PushSubscription(ticket_id=t.id, endpoint=f"https://e/{i}", p256dh="p", auth="a")
        for i in range(2)
    ]
    session.add_all(subs)
    await session.flush()
    for s in subs:
        session.add(_notif(t.id, NotificationChannel.PUSH, s.id))
    await session.flush()
    # deleting both subscriptions nulls both FKs; must not violate dedupe
    for s in subs:
        await session.delete(s)
    await session.flush()
    rows = (
        await session.execute(
            text("SELECT count(*) FROM notifications WHERE push_subscription_id IS NULL")
        )
    ).scalar_one()
    assert rows == 2


async def test_same_push_subscription_same_key_conflicts(session: AsyncSession) -> None:
    t = await _ticket(session)
    sub = PushSubscription(ticket_id=t.id, endpoint="https://e/1", p256dh="p", auth="a")
    session.add(sub)
    await session.flush()
    session.add(_notif(t.id, NotificationChannel.PUSH, sub.id))
    await session.flush()
    session.add(_notif(t.id, NotificationChannel.PUSH, sub.id))
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()
