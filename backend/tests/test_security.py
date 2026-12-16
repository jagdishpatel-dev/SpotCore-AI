"""Pure unit tests: password hashing, JWT handling, and the rate limiter. No databases."""

import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app import security
from app.config import settings
from app.services import rate_limit

SECRET = "x" * 40


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", SECRET)


def test_password_roundtrip_and_wrong_password():
    h = security.hash_password("correct horse battery")
    assert h.startswith("$argon2id$")
    assert security.verify_password("correct horse battery", h)
    assert not security.verify_password("wrong", h)


def test_unknown_user_hash_never_verifies():
    # Verification against the dummy hash still runs (timing) but can never succeed.
    assert not security.verify_password("spotcore-dummy-password", None)


def test_access_token_roundtrip():
    uid = uuid.uuid4()
    token, ttl = security.create_access_token(uid, "admin")
    claims = security.decode_access_token(token)
    assert claims["sub"] == str(uid) and claims["role"] == "admin"
    assert ttl == settings.access_token_ttl_min * 60


def test_expired_token_rejected():
    old = datetime.now(timezone.utc) - timedelta(hours=1)
    token, _ = security.create_access_token(uuid.uuid4(), "user", now=old)
    with pytest.raises(jwt.ExpiredSignatureError):
        security.decode_access_token(token)


def test_tampered_and_foreign_tokens_rejected(monkeypatch):
    token, _ = security.create_access_token(uuid.uuid4(), "user")
    with pytest.raises(jwt.PyJWTError):
        security.decode_access_token(token[:-2] + ("AA" if token[-2:] != "AA" else "BB"))
    # alg=none must never be accepted
    none_token = jwt.encode({"sub": "x", "iss": settings.jwt_issuer, "exp": 9999999999, "iat": 1}, key="", algorithm="none")
    with pytest.raises(jwt.PyJWTError):
        security.decode_access_token(none_token)
    # wrong issuer
    monkeypatch.setattr(settings, "jwt_issuer", "someone-else")
    foreign, _ = security.create_access_token(uuid.uuid4(), "user")
    monkeypatch.setattr(settings, "jwt_issuer", "spotcore-ai")
    with pytest.raises(jwt.PyJWTError):
        security.decode_access_token(foreign)


def test_refresh_tokens_are_unique_and_only_hashes_are_comparable():
    a, b = security.new_opaque_token(), security.new_opaque_token()
    assert a != b and len(a) >= 60
    assert security.hash_token(a) == security.hash_token(a) != security.hash_token(b)
    assert len(security.hash_token(a)) == 64


def test_sliding_window_limit_and_recovery():
    rate_limit.reset()
    assert all(rate_limit.check("k", 3, 10, now=t) is None for t in (0, 1, 2))
    retry = rate_limit.check("k", 3, 10, now=3)
    assert retry == pytest.approx(7)
    assert rate_limit.check("other", 3, 10, now=3) is None  # keys are independent
    assert rate_limit.check("k", 3, 10, now=10.5) is None  # oldest hit aged out
    rate_limit.reset()
