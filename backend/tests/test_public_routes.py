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
