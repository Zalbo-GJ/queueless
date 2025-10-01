import httpx

from tests.conftest import FakePublisher, Seeded


async def _join(client: httpx.AsyncClient, seeded: Seeded, name: str = "Ira") -> dict[str, str]:
    r = await client.post(
        f"/api/public/businesses/{seeded.slug}/tickets",
        json={"service_id": str(seeded.svc_a), "customer_name": name},
    )
    assert r.status_code == 201, r.text
    body: dict[str, str] = r.json()
    return body


async def test_join_then_view_ticket(client, seeded_biz, clock):
    r = await client.post(
        f"/api/public/businesses/{seeded_biz.slug}/tickets",
        json={"service_id": str(seeded_biz.svc_a), "customer_name": "Ira"},
    )
    assert r.status_code == 201
    view = (await client.get(f"/api/public/tickets/{r.json()['token']}")).json()
    assert view["display_code"] == "A-001" and view["status"] == "waiting" and view["position"] == 1
    assert view["service_name"] == "General" and view["queue_open"] is True
    assert view["eta"]["position"] == 1 and view["eta"]["p50_min"] == 0
    assert view["counter_name"] is None


async def test_public_views_never_contain_names_or_tokens(client, seeded_biz, session, clock):
    from app.queueing.snapshot import build_public_snapshot

    joined = await _join(client, seeded_biz, "Ira")
    token = joined["token"]
    # call the ticket so it shows in now_serving too
    from app.models import Counter
    from app.queueing import operations as ops

    counter = await session.get(Counter, seeded_biz.counter_id)
    await ops.call_next(session, counter, "system", clock)
    await session.commit()
    await _join(client, seeded_biz, "Zed")

    view = await client.get(f"/api/public/tickets/{token}")
    biz = await client.get(f"/api/public/businesses/{seeded_biz.slug}")
    from sqlalchemy import select

    from app.models import Queue

    queue_id = (await session.scalars(select(Queue.id))).one()
    snap = (await build_public_snapshot(session, queue_id, clock)).model_dump_json()
    assert '"now_serving":[{"counter_name":"Counter 1","display_code":"A-001"}]' in snap
    assert '"waiting_count_by_service":{"General":1}' in snap
    for blob in (view.text, biz.text, snap):
        assert "Ira" not in blob and "Zed" not in blob
        assert token not in blob
    assert view.json()["counter_name"] == "Counter 1"
    assert view.json()["position"] is None


async def test_unknown_token_404(client):
    r = await client.get("/api/public/tickets/nope")
    assert r.status_code == 404 and r.json() == {"detail": "not_found"}
    assert (await client.post("/api/public/tickets/nope/cancel")).status_code == 404


async def test_unknown_business_404(client):
    assert (await client.get("/api/public/businesses/zzz")).status_code == 404


async def test_business_info_with_typical_wait(client, seeded_biz, clock):
    await _join(client, seeded_biz)
    r = await client.get(f"/api/public/businesses/{seeded_biz.slug}")
    body = r.json()
    assert body["name"] == "City Clinic" and body["is_open"] is True
    (svc,) = body["services"]
    assert svc["name"] == "General" and svc["waiting"] == 1
    # one open counter, one ticket ahead (300s default) -> p50 5 min, shown as a range
    tw = svc["typical_wait"]
    assert "typical_wait_min" not in svc
    assert tw["position"] == 2 and tw["p50_min"] == 5
    assert tw["p10_min"] < tw["p50_min"] < tw["p90_min"]


async def test_typical_wait_null_without_open_counter(client, staff_client, session, clock):
    from app.models import Service

    svc = Service(
        business_id=staff_client.account.business_id,
        name="Solo",
        prefix="S",
        default_duration_s=300,
    )
    session.add(svc)
    await session.commit()
    from app.models import Business

    biz = await session.get(Business, staff_client.account.business_id)
    r = await client.get(f"/api/public/businesses/{biz.slug}")
    assert r.json()["services"][0]["typical_wait"] is None


async def test_join_validation_and_closed(client, seeded_biz, clock):
    url = f"/api/public/businesses/{seeded_biz.slug}/tickets"
    bad = await client.post(url, json={"service_id": str(seeded_biz.svc_a), "customer_name": ""})
    assert bad.status_code == 422
    long = await client.post(
        url, json={"service_id": str(seeded_biz.svc_a), "customer_name": "x" * 61}
    )
    assert long.status_code == 422
    clock.advance(10 * 3600)  # 20:00, outside hours
    r = await client.post(url, json={"service_id": str(seeded_biz.svc_a), "customer_name": "Ira"})
    assert r.status_code == 409 and r.json() == {"detail": "queue_closed"}


async def test_view_sets_last_seen(client, seeded_biz, session, clock):
    from sqlalchemy import select

    from app.models import Ticket

    token = (await _join(client, seeded_biz))["token"]
    await client.get(f"/api/public/tickets/{token}")
    t = (await session.scalars(select(Ticket).where(Ticket.token == token))).one()
    await session.refresh(t)
    assert t.last_seen_at == clock.now()


async def test_cancel_ticket(client, seeded_biz, clock, fake_publisher: FakePublisher):
    token = (await _join(client, seeded_biz))["token"]
    r = await client.post(f"/api/public/tickets/{token}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert r.json()["position"] is None
    again = await client.post(f"/api/public/tickets/{token}/cancel")
    assert again.status_code == 409
    assert [e for _, e in fake_publisher.calls] == ["joined", "cancelled"]


async def test_join_strips_name_and_rejects_blank(client, seeded_biz, session, clock):
    from sqlalchemy import select

    from app.models import Ticket

    url = f"/api/public/businesses/{seeded_biz.slug}/tickets"
    for blank in ("   ", "\t\n"):
        r = await client.post(
            url, json={"service_id": str(seeded_biz.svc_a), "customer_name": blank}
        )
        assert r.status_code == 422, blank
    padded = "  " + "x" * 60 + "  "  # 60 chars after stripping is allowed
    token = (await _join(client, seeded_biz, padded))["token"]
    t = (await session.scalars(select(Ticket).where(Ticket.token == token))).one()
    assert t.customer_name == "x" * 60
