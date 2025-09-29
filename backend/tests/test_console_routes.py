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


async def test_full_flow_and_counter_actions(staff_client, client, seeded_biz, clock):
    cid = seeded_biz.counter_id
    await _join(client, seeded_biz, "Ira")
    post = lambda a: staff_client.post(f"/api/console/counters/{cid}/{a}")  # noqa: E731
    await post("call-next")
    assert (await post("recall")).status_code == 200
    s = (await post("start")).json()
    assert s["counters"][0]["current"]["status"] == "serving"
    clock.advance(120)
    s = (await post("finish")).json()
    assert s["counters"][0]["current"] is None
    assert (await post("pause")).json()["counters"][0]["status"] == "paused"
    assert (await post("close")).json()["counters"][0]["status"] == "closed"
    assert (await post("open")).json()["counters"][0]["status"] == "open"
    await _join(client, seeded_biz, "Zed")
    await post("call-next")
    assert (await post("no-show")).json()["counters"][0]["current"] is None
    await _join(client, seeded_biz, "Yan")
    await post("call-next")
    await _join(client, seeded_biz, "Wes")
    s = (await post("skip")).json()
    assert s["counters"][0]["current"] is None and [w["customer_name"] for w in s["waiting"]] == [
        "Wes",
        "Yan",
    ]


async def test_unknown_action_404(staff_client, seeded_biz):
    r = await staff_client.post(f"/api/console/counters/{seeded_biz.counter_id}/explode")
    assert r.status_code == 404


async def test_cross_tenant_counter_404(staff_client_biz_a, counter_of_biz_b):
    r = await staff_client_biz_a.post(f"/api/console/counters/{counter_of_biz_b.id}/call-next")
    assert r.status_code == 404
    r = await staff_client_biz_a.post(f"/api/console/counters/{counter_of_biz_b.id}/close")
    assert r.status_code == 404


async def test_queue_error_maps_to_409(staff_client, client, seeded_biz, clock):
    await _join(client, seeded_biz, "Ira")
    await _join(client, seeded_biz, "Zed")
    url = f"/api/console/counters/{seeded_biz.counter_id}/call-next"
    assert (await staff_client.post(url)).status_code == 200
    r = await staff_client.post(url)
    assert r.status_code == 409 and r.json() == {"detail": "counter_busy"}


async def test_mutation_publishes_after_commit(
    staff_client, client, seeded_biz, clock, fake_publisher: FakePublisher
):
    await _join(client, seeded_biz, "Ira")
    fake_publisher.calls.clear()
    r = await staff_client.post(f"/api/console/counters/{seeded_biz.counter_id}/call-next")
    queue_id = r.json()["queue_id"]
    assert [(str(q), e) for q, e in fake_publisher.calls] == [(queue_id, "called")]
    # a failed mutation must not publish
    fake_publisher.calls.clear()
    await staff_client.post(f"/api/console/counters/{seeded_biz.counter_id}/call-next")
    assert fake_publisher.calls == []
