from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import FixedClock
from app.models import (
    Business,
    Counter,
    Notification,
    NotificationChannel,
    NotificationKind,
    NotificationStatus,
    PushSubscription,
    Service,
)
from app.notifications.notify import notify
from app.queueing.operations import call_next, join_queue, recall, skip
from app.queueing.snapshot import ticket_view

ACTOR = "user:x"


async def _setup(session: AsyncSession, biz: Business) -> tuple[Service, Counter]:
    from app.models import CounterService, CounterStatus

    svc = Service(business_id=biz.id, name="Haircut", prefix="A", default_duration_s=300)
    session.add(svc)
    await session.flush()
    counter = Counter(business_id=biz.id, name="Counter 1", status=CounterStatus.OPEN)
    session.add(counter)
    await session.flush()
    session.add(CounterService(counter_id=counter.id, service_id=svc.id))
    await session.commit()
    return svc, counter


async def test_join_notifies_joined(session: AsyncSession, biz: Business, clock: FixedClock):
    svc, _ = await _setup(session, biz)
    t = await join_queue(session, biz, svc.id, "Ann", None, clock)
    await session.commit()
    view = await ticket_view(session, t.token, clock)
    assert view.notifications[0].kind == "joined"
    assert view.notifications[0].text == (
        "You're in line for Haircut — ticket A-001. We'll tell you when to head over."
    )
    assert view.notifications[0].at == clock.now()


async def test_call_next_notifies_your_turn(
    session: AsyncSession, biz: Business, clock: FixedClock
):
    svc, counter = await _setup(session, biz)
    t = await join_queue(session, biz, svc.id, "Ann", None, clock)
    clock.advance(30)
    await call_next(session, counter, ACTOR, clock)
    await session.commit()
    view = await ticket_view(session, t.token, clock)
    assert view.notifications[0].text == "It's your turn — go to Counter 1."


async def test_notify_is_idempotent(session: AsyncSession, biz: Business, clock: FixedClock):
    svc, _ = await _setup(session, biz)
    t = await join_queue(session, biz, svc.id, "Ann", None, clock)
    n1 = await notify(session, t, NotificationKind.ALMOST, "almost", "hi", clock.now())
    n2 = await notify(session, t, NotificationKind.ALMOST, "almost", "hi", clock.now())
    await session.commit()
    assert (n1, n2) == (1, 0)
    view = await ticket_view(session, t.token, clock)
    assert [n.kind for n in view.notifications].count("almost") == 1


async def test_recall_after_skip_notifies_again(
    session: AsyncSession, biz: Business, clock: FixedClock
):
    svc, counter = await _setup(session, biz)
    t = await join_queue(session, biz, svc.id, "Ann", None, clock)
    await call_next(session, counter, ACTOR, clock)
    clock.advance(30)
    await skip(session, counter, ACTOR, clock)
    clock.advance(30)
    await call_next(session, counter, ACTOR, clock)
    await session.commit()
    rows = list(
        await session.scalars(
            select(Notification).where(
                Notification.ticket_id == t.id, Notification.kind == NotificationKind.YOUR_TURN
            )
        )
    )
    assert len(rows) == 2


async def test_recall_renotifies_without_restarting_grace(
    session: AsyncSession, biz: Business, clock: FixedClock
):
    svc, counter = await _setup(session, biz)
    t = await join_queue(session, biz, svc.id, "Ann", None, clock)
    await call_next(session, counter, ACTOR, clock)
    called_at = t.called_at
    clock.advance(60)
    await recall(session, counter, ACTOR, clock)
    await session.commit()
    assert t.called_at == called_at
    rows = list(
        await session.scalars(
            select(Notification).where(
                Notification.ticket_id == t.id, Notification.kind == NotificationKind.YOUR_TURN
            )
        )
    )
    assert {r.dedupe_key for r in rows} == {
        f"turn:{called_at.isoformat()}",
        f"recall:{clock.now().isoformat()}",
    }
    assert {r.text for r in rows} == {"It's your turn — go to Counter 1."}


async def test_channels_follow_contact_details(
    session: AsyncSession, biz: Business, clock: FixedClock
):
    svc, _ = await _setup(session, biz)
    plain = await join_queue(session, biz, svc.id, "Ann", None, clock)
    rich = await join_queue(session, biz, svc.id, "Bob", "+15550001", clock)
    session.add(PushSubscription(ticket_id=rich.id, endpoint="https://e/1", p256dh="p", auth="a"))
    await session.flush()
    await notify(session, rich, NotificationKind.ALMOST, "almost", "hi", clock.now())
    await notify(session, plain, NotificationKind.ALMOST, "almost", "hi", clock.now())
    await session.commit()

    async def rows(tid):
        return list(
            await session.scalars(
                select(Notification).where(
                    Notification.ticket_id == tid, Notification.dedupe_key == "almost"
                )
            )
        )

    assert {r.channel for r in await rows(plain.id)} == {NotificationChannel.IN_APP}
    rich_rows = {r.channel: r for r in await rows(rich.id)}
    assert set(rich_rows) == {
        NotificationChannel.IN_APP,
        NotificationChannel.PUSH,
        NotificationChannel.SMS,
    }
    assert rich_rows[NotificationChannel.IN_APP].status == NotificationStatus.SENT
    assert rich_rows[NotificationChannel.IN_APP].sent_at == clock.now()
    assert rich_rows[NotificationChannel.PUSH].status == NotificationStatus.PENDING
    assert rich_rows[NotificationChannel.SMS].status == NotificationStatus.PENDING
