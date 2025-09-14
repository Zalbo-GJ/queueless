import httpx

from app.auth.routes import slugify
from app.auth.security import decode_session, encode_session, hash_password, verify_password
from app.config import Settings

SIGNUP = {
    "email": "Ann@Clinic.test",
    "password": "longpass1",
    "business_name": "City Clinic",
    "timezone": "Europe/Kyiv",
}


def test_password_hash_roundtrip() -> None:
    h = hash_password("secret123")
    assert h != "secret123" and verify_password("secret123", h)
    assert not verify_password("nope", h)


def test_session_token_roundtrip() -> None:
    import uuid

    s = Settings(database_url="x", redis_url="y", jwt_secret="k" * 32)
    uid = uuid.uuid4()
    assert decode_session(encode_session(uid, s), s) == uid


def test_slugify() -> None:
    assert slugify("  City  Clinic!! ") == "city-clinic"


async def test_signup_creates_owner_and_business(client: httpx.AsyncClient) -> None:
    r = await client.post("/api/auth/signup", json=SIGNUP)
    assert r.status_code == 201
    assert "ql_session" in r.cookies
    me = (await client.get("/api/auth/me")).json()
    assert me["role"] == "owner" and me["business"]["slug"] == "city-clinic"
    assert me["user"]["email"] == "ann@clinic.test"
    assert me["must_change_password"] is False


async def test_signup_duplicate_email_409(client: httpx.AsyncClient) -> None:
    await client.post("/api/auth/signup", json=SIGNUP)
    r = await client.post("/api/auth/signup", json=SIGNUP | {"business_name": "Other"})
    assert r.status_code == 409


async def test_signup_unknown_timezone_422(client: httpx.AsyncClient) -> None:
    r = await client.post("/api/auth/signup", json={**SIGNUP, "timezone": "Mars/Olympus_Mons"})
    assert r.status_code == 422
    assert (await client.post("/api/auth/login", json=SIGNUP)).status_code == 401


async def test_signup_short_password_422(client: httpx.AsyncClient) -> None:
    r = await client.post("/api/auth/signup", json=SIGNUP | {"password": "short"})
    assert r.status_code == 422


async def test_duplicate_business_name_gets_suffixed_slug(
    client: httpx.AsyncClient, make_owner
) -> None:
    await make_owner()  # slug city-clinic
    r = await client.post("/api/auth/signup", json=SIGNUP)
    assert r.status_code == 201
    assert r.json()["business"]["slug"] == "city-clinic-2"
    client.cookies.clear()
    r = await client.post("/api/auth/signup", json=SIGNUP | {"email": "b@x.test"})
    assert r.json()["business"]["slug"] == "city-clinic-3"


async def test_login_ok_and_email_normalised(client: httpx.AsyncClient, make_owner) -> None:
    acct = await make_owner(email="owner@test.dev")
    r = await client.post(
        "/api/auth/login", json={"email": "  Owner@Test.dev ", "password": acct.password}
    )
    assert r.status_code == 200
    assert r.json()["must_change_password"] is False
    assert (await client.get("/api/auth/me")).status_code == 200


async def test_login_wrong_password_401(client: httpx.AsyncClient, make_owner) -> None:
    acct = await make_owner()
    r = await client.post("/api/auth/login", json={"email": acct.email, "password": "wrongwrong"})
    assert r.status_code == 401 and r.json()["detail"] == "invalid_credentials"
    r = await client.post("/api/auth/login", json={"email": "no@one.test", "password": "x" * 9})
    assert r.status_code == 401 and r.json()["detail"] == "invalid_credentials"


async def test_me_requires_cookie(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/auth/me")).status_code == 401
    client.cookies.set("ql_session", "garbage")
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_logout_clears_cookie(owner_client: httpx.AsyncClient) -> None:
    assert (await owner_client.get("/api/auth/me")).status_code == 200
    assert (await owner_client.post("/api/auth/logout")).status_code == 200
    assert (await owner_client.get("/api/auth/me")).status_code == 401


async def test_staff_must_change_password_before_console(
    client: httpx.AsyncClient, make_staff
) -> None:
    acct = await make_staff()
    r = await client.post("/api/auth/login", json={"email": acct.email, "password": acct.password})
    assert r.json()["must_change_password"] is True
    r = await client.get("/api/console/snapshot")
    assert r.status_code == 403 and r.json()["detail"] == "password_change_required"
    me = await client.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["must_change_password"] is True


async def test_change_password_unlocks_console(client: httpx.AsyncClient, make_staff) -> None:
    acct = await make_staff()
    await client.post("/api/auth/login", json={"email": acct.email, "password": acct.password})
    bad = await client.post(
        "/api/auth/change-password",
        json={"current_password": "wrong", "new_password": "newpass123"},
    )
    assert bad.status_code == 400 and bad.json()["detail"] == "invalid_credentials"
    short = await client.post(
        "/api/auth/change-password",
        json={"current_password": acct.password, "new_password": "short"},
    )
    assert short.status_code == 422
    ok = await client.post(
        "/api/auth/change-password",
        json={"current_password": acct.password, "new_password": "newpass123"},
    )
    assert ok.status_code == 200
    assert (await client.get("/api/console/snapshot")).status_code == 200
    client.cookies.clear()
    r = await client.post("/api/auth/login", json={"email": acct.email, "password": "newpass123"})
    assert r.status_code == 200 and r.json()["must_change_password"] is False


async def test_snapshot_requires_login(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/console/snapshot")).status_code == 401
