import httpx

from tests.conftest import FakePublisher, Seeded


async def _join(client: httpx.AsyncClient, seeded: Seeded, name: str) -> str:
    r = await client.post(
        f"/api/public/businesses/{seeded.slug}/tickets",
        json={"service_id": str(seeded.svc_a), "customer_name": name},
    )
    assert r.status_code == 201, r.text
    return str(r.json()["token"])


async def test_snapshot_requires_auth(client):
    assert (await client.get("/api/console/snapshot")).status_code == 401


async def test_snapshot_lists_waiting_and_counters(staff_client, client, seeded_biz, clock):
    await _join(client, seeded_biz, "Ira")
    await _join(client, seeded_biz, "Zed")
    snap = (await staff_client.get("/api/console/snapshot")).json()
    assert [w["customer_name"] for w in snap["waiting"]] == ["Ira", "Zed"]
    assert [w["position"] for w in snap["waiting"]] == [1, 2]
    assert "token" not in snap["waiting"][0]
    (c,) = snap["counters"]
    assert c["name"] == "Counter 1" and c["status"] == "open" and c["current"] is None
    assert c["service_ids"] == [str(seeded_biz.svc_a)]


async def test_console_call_next_returns_snapshot(staff_client, client, seeded_biz, clock):
    await _join(client, seeded_biz, "Ira")
    r = await staff_client.post(f"/api/console/counters/{seeded_biz.counter_id}/call-next")
    assert r.status_code == 200
    snap = r.json()
    assert snap["waiting"] == []
    assert snap["counters"][0]["current"]["display_code"] == "A-001"
    assert snap["counters"][0]["current"]["status"] == "called"
