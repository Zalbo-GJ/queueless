import uuid
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.clock import SystemClock
from app.config import Settings

_hasher = PasswordHasher()
_ALGORITHM = "HS256"


def hash_password(pw: str) -> str:
    return _hasher.hash(pw)


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return _hasher.verify(hashed, pw)
    except (VerificationError, InvalidHashError):
        return False


def encode_session(user_id: uuid.UUID, settings: Settings) -> str:
    exp = SystemClock().now() + timedelta(hours=settings.jwt_ttl_hours)
    return jwt.encode({"sub": str(user_id), "exp": exp}, settings.jwt_secret, algorithm=_ALGORITHM)


def decode_session(token: str, settings: Settings) -> uuid.UUID:
    """Raises jwt.PyJWTError / ValueError if the token is invalid or expired."""
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[_ALGORITHM])
    return uuid.UUID(payload["sub"])
