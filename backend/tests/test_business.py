import uuid
from datetime import date

from sqlalchemy import select

from app.business.schemas import DEFAULT_SETTINGS, setting
from app.models import Business, Queue

B = "/api/business"


async def _service(c, name="Passport", prefix="A", dur=600):
    r = await c.post(
        f"{B}/services", json={"name": name, "prefix": prefix, "default_duration_s": dur}
    )
    assert r.status_code == 201, r.text
    return r.json()


async def test_owner_creates_service_and_counter(owner_client):
    svc = await _service(owner_client)
    assert svc["prefix"] == "A" and svc["is_active"] is True
    r = await owner_client.post(
        f"{B}/counters", json={"name": "Desk 1", "service_ids": [svc["id"]]}
    )
    assert r.status_code == 201, r.text
    assert r.json()["service_ids"] == [svc["id"]]
    r = await owner_client.get(f"{B}/counters")
    assert r.json()[0]["service_ids"] == [svc["id"]]
    r = await owner_client.get(f"{B}/services")
    assert [s["id"] for s in r.json()] == [svc["id"]]


async def test_duplicate_prefix_409(owner_client):
    await _service(owner_client)
    r = await owner_client.post(
        f"{B}/services", json={"name": "Other", "prefix": "A", "default_duration_s": 300}
    )
    assert r.status_code == 409 and r.json()["detail"] == "prefix_taken"


async def test_service_validation(owner_client):
    for body in (
        {"name": "x", "prefix": "a", "default_duration_s": 600},
        {"name": "x", "prefix": "ABC", "default_duration_s": 600},
        {"name": "x", "prefix": "", "default_duration_s": 600},
        {"name": "x", "prefix": "A", "default_duration_s": 29},
        {"name": "x", "prefix": "A", "default_duration_s": 7201},
    ):
        assert (await owner_client.post(f"{B}/services", json=body)).status_code == 422, body


async def test_patch_and_delete_service(owner_client):
    svc = await _service(owner_client)
    r = await owner_client.patch(
        f"{B}/services/{svc['id']}", json={"name": "Visa", "default_duration_s": 900}
    )
    assert r.status_code == 200 and r.json()["name"] == "Visa"
    other = await _service(owner_client, "Two", "B")
    r = await owner_client.patch(f"{B}/services/{other['id']}", json={"prefix": "A"})
    assert r.status_code == 409
    r = await owner_client.delete(f"{B}/services/{svc['id']}")
    assert r.status_code == 200 and r.json()["is_active"] is False
    r = await owner_client.get(f"{B}/services")
    assert {s["id"]: s["is_active"] for s in r.json()}[svc["id"]] is False


async def test_counter_patch_delete_and_foreign_services(owner_client, make_owner, app):
    svc = await _service(owner_client)
    svc2 = await _service(owner_client, "Two", "B")
    c = (
        await owner_client.post(f"{B}/counters", json={"name": "D", "service_ids": [svc["id"]]})
    ).json()
    r = await owner_client.patch(
        f"{B}/counters/{c['id']}", json={"name": "D2", "service_ids": [svc2["id"]]}
    )
    assert r.json()["name"] == "D2" and r.json()["service_ids"] == [svc2["id"]]
    r = await owner_client.post(
        f"{B}/counters", json={"name": "X", "service_ids": [str(uuid.uuid4())]}
    )
    assert r.status_code == 422
    r = await owner_client.delete(f"{B}/counters/{c['id']}")
    assert r.status_code == 200
    assert (await owner_client.get(f"{B}/counters")).json() == []


async def test_other_business_resources_404(owner_client, make_owner, app):
    import httpx

    svc = await _service(owner_client)
    c = (
        await owner_client.post(f"{B}/counters", json={"name": "D", "service_ids": [svc["id"]]})
    ).json()
    other = await make_owner(email="o2@test.dev", business_name="Other Biz")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c2:
        r = await c2.post(
            "/api/auth/login", json={"email": other.email, "password": other.password}
        )
        assert r.status_code == 200
        assert (await c2.patch(f"{B}/services/{svc['id']}", json={"name": "z"})).status_code == 404
        assert (await c2.delete(f"{B}/services/{svc['id']}")).status_code == 404
        assert (await c2.patch(f"{B}/counters/{c['id']}", json={"name": "z"})).status_code == 404
        assert (await c2.delete(f"{B}/counters/{c['id']}")).status_code == 404
        r = await c2.post(f"{B}/counters", json={"name": "X", "service_ids": [svc["id"]]})
        assert r.status_code == 422
        assert (await c2.get(f"{B}/services")).json() == []


async def test_staff_cannot_manage_business(staff_client):
    r = await staff_client.post(
        f"{B}/services", json={"name": "x", "prefix": "A", "default_duration_s": 600}
    )
    assert r.status_code == 403
    assert (await staff_client.get(B)).status_code == 403
    assert (await staff_client.post(f"{B}/queue/open")).status_code == 403


async def test_unauthenticated_401(client):
    assert (await client.get(B)).status_code == 401


async def test_owner_adds_staff_with_temp_password(owner_client, client):
    r = await owner_client.post(
        f"{B}/staff", json={"email": "New@Test.dev", "temp_password": "temppass123"}
    )
    assert r.status_code == 201, r.text
    assert r.json()["email"] == "new@test.dev"
    assert "temppass123" not in r.text
    r = await client.post(
        "/api/auth/login", json={"email": "new@test.dev", "password": "temppass123"}
    )
    assert r.status_code == 200 and r.json()["must_change_password"] is True
    r = await owner_client.get(f"{B}/staff")
    assert {s["email"] for s in r.json()} == {"owner@test.dev", "new@test.dev"}
    assert {s["role"] for s in r.json()} == {"owner", "staff"}


async def test_staff_email_taken_409(owner_client):
    r = await owner_client.post(
        f"{B}/staff", json={"email": "owner@test.dev", "temp_password": "temppass123"}
    )
    assert r.status_code == 409 and r.json()["detail"] == "email_taken"


async def test_get_and_patch_business(owner_client):
    r = await owner_client.get(B)
    assert r.json()["name"] == "City Clinic" and r.json()["settings"]["skip_places"] == 3
    hours = {"mon": [["08:00", "12:00"], ["13:00", "16:00"]], "sun": []}
    r = await owner_client.patch(
        B,
        json={
            "name": "New",
            "timezone": "Europe/Kyiv",
            "opening_hours": hours,
            "settings": {"grace_period_s": 120, "skip_places": 2},
        },
    )
    assert r.status_code == 200, r.text
    got = (await owner_client.get(B)).json()
    assert got["name"] == "New" and got["timezone"] == "Europe/Kyiv"
    assert got["opening_hours"] == hours and got["settings"]["grace_period_s"] == 120


async def test_patch_business_validation(owner_client):
    bad = [
        {"timezone": "Mars/Base"},
        {"opening_hours": {"funday": [["09:00", "10:00"]]}},
        {"opening_hours": {"mon": [["10:00", "09:00"]]}},
        {"opening_hours": {"mon": [["09:00", "09:00"]]}},
        {"opening_hours": {"mon": [["9am", "10:00"]]}},
        {"opening_hours": {"mon": [["09:00"]]}},
        {"settings": {"grace_period_s": 0}},
        {"settings": {"skip_places": -1}},
        {"settings": {"skip_places": "3"}},
        {"settings": {"skip_places": True}},
        {"settings": {"grace_period_s": 3601}},
        {"settings": {"skip_places": 51}},
        {"settings": {"leave_buffer_min": 241}},
    ]
    for body in bad:
        assert (await owner_client.patch(B, json=body)).status_code == 422, body


async def test_settings_upper_bounds(owner_client):
    r = await owner_client.patch(B, json={"settings": {"still_coming_unseen_s": 86401}})
    assert r.status_code == 422
    assert "still_coming_unseen_s must be at most 86400" in r.text
    r = await owner_client.patch(
        B, json={"settings": {"still_coming_unseen_s": 86400, "still_coming_reply_s": 3600}}
    )
    assert r.status_code == 200, r.text


async def test_queue_open_close(owner_client, session, clock):
    r = await owner_client.post(f"{B}/queue/close")
    assert r.status_code == 200 and r.json()["is_open"] is False
    q = (await session.scalars(select(Queue))).one()
    assert q.date == date(2026, 11, 23) and q.is_open is False
    r = await owner_client.post(f"{B}/queue/open")
    assert r.json()["is_open"] is True
    session.expire_all()
    assert len((await session.scalars(select(Queue))).all()) == 1
    assert (await session.scalars(select(Queue))).one().is_open is True


async def _today_queue_id(session) -> uuid.UUID:
    session.expire_all()
    return (await session.scalars(select(Queue.id))).one()


async def test_queue_open_close_publish_after_commit(owner_client, session, clock, fake_publisher):
    await owner_client.post(f"{B}/queue/close")
    await owner_client.post(f"{B}/queue/open")
    qid = await _today_queue_id(session)
    assert fake_publisher.calls == [(qid, "queue_closed"), (qid, "queue_open")]


async def test_config_edits_publish_config_changed(owner_client, session, clock, fake_publisher):
    svc = await _service(owner_client)
    await owner_client.patch(f"{B}/services/{svc['id']}", json={"name": "Visa"})
    r = await owner_client.post(f"{B}/counters", json={"name": "D1", "service_ids": [svc["id"]]})
    cid = r.json()["id"]
    await owner_client.patch(f"{B}/counters/{cid}", json={"name": "D2"})
    await owner_client.delete(f"{B}/counters/{cid}")
    await owner_client.delete(f"{B}/services/{svc['id']}")
    await owner_client.patch(B, json={"settings": {"skip_places": 2}})
    qid = await _today_queue_id(session)
    assert fake_publisher.calls == [(qid, "config_changed")] * 7


async def test_failed_config_edit_does_not_publish(owner_client, clock, fake_publisher):
    await _service(owner_client)
    fake_publisher.calls.clear()
    r = await owner_client.post(
        f"{B}/services", json={"name": "Other", "prefix": "A", "default_duration_s": 300}
    )
    assert r.status_code == 409
    assert fake_publisher.calls == []


async def test_get_business_includes_today_queue_state(owner_client, session, clock):
    r = await owner_client.get(B)
    assert r.status_code == 200 and r.json()["queue_is_open"] is True
    assert len((await session.scalars(select(Queue))).all()) == 1  # created on demand
    await owner_client.post(f"{B}/queue/close")
    assert (await owner_client.get(B)).json()["queue_is_open"] is False


async def test_settings_accepts_new_keys(owner_client):
    r = await owner_client.patch(
        B, json={"settings": {"still_coming_reply_s": 120, "leave_buffer_min": 10}}
    )
    assert r.status_code == 200, r.text
    got = (await owner_client.get(B)).json()["settings"]
    assert got["still_coming_reply_s"] == 120 and got["leave_buffer_min"] == 10


async def test_settings_rejects_bad_new_key(owner_client):
    for body in (
        {"leave_buffer_min": 0},
        {"still_coming_position": -1},
        {"still_coming_unseen_s": "5"},
        {"still_coming_reply_s": True},
    ):
        r = await owner_client.patch(B, json={"settings": body})
        assert r.status_code == 422, body


async def test_setting_falls_back_to_default():
    biz = Business(slug="x", name="X", timezone="UTC", opening_hours={}, settings={})
    assert setting(biz, "still_coming_position") == 2
    biz.settings = {"leave_buffer_min": 9}
    assert setting(biz, "leave_buffer_min") == 9
    assert setting(biz, "grace_period_s") == DEFAULT_SETTINGS["grace_period_s"]
