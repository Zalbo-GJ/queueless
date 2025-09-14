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
