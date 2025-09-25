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
