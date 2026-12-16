"""Password hashing, JWT access tokens, and opaque refresh tokens."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.config import settings

# Argon2id with the library defaults (RFC 9106 low-memory profile).
_hasher = PasswordHasher()
# Verified against when the email is unknown, so "no such user" and "wrong
# password" cost the same time and cannot be told apart by timing.
_DUMMY_HASH = _hasher.hash("spotcore-dummy-password")

_JWT_ALG = "HS256"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def create_access_token(user_id: uuid.UUID, role: str, *, now: datetime | None = None) -> tuple[str, int]:
    """Returns (token, expires_in_seconds)."""
    now = now or datetime.now(timezone.utc)
    ttl = timedelta(minutes=settings.access_token_ttl_min)
    payload = {
        "sub": str(user_id),
        "role": role,
        "iss": settings.jwt_issuer,
        "iat": int(now.timestamp()),
        "exp": int((now + ttl).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=_JWT_ALG), int(ttl.total_seconds())


def decode_access_token(token: str) -> dict:
    """Raises jwt.PyJWTError on any problem. The algorithm is pinned, never read from the token."""
    return jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[_JWT_ALG],
        issuer=settings.jwt_issuer,
        options={"require": ["sub", "exp", "iat", "iss"]},
    )


def new_opaque_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
