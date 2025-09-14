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
