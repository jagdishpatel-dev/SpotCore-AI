"""User registration, login, and refresh-token rotation."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import security
from app.config import settings
from app.db.models import RefreshToken, User
from app.models.auth_schemas import TokenResponse, UserOut
from app.observability.pipeline_events import log_event


class AuthError(Exception):
    """Maps to HTTP 401 with a deliberately generic message."""


class EmailTakenError(Exception):
    """Maps to HTTP 409."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id, email=user.email, display_name=user.display_name, role=user.role, created_at=user.created_at
    )


async def register_user(session: AsyncSession, email: str, password: str, display_name: str | None) -> User:
    email = normalize_email(email)
    existing = await session.scalar(select(User.id).where(User.email == email))
    if existing:
        raise EmailTakenError
    user = User(
        email=email,
        password_hash=security.hash_password(password),
        display_name=display_name,
        role="admin" if email in settings.admin_email_set else "user",
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:  # lost a race with a concurrent registration
        raise EmailTakenError from exc
    log_event("auth.register", user_id=str(user.id), role=user.role)
    return user


async def authenticate(session: AsyncSession, email: str, password: str) -> User:
    user = await session.scalar(select(User).where(User.email == normalize_email(email)))
    # Always run a hash verification, even for unknown emails (constant-ish time).
    ok = security.verify_password(password, user.password_hash if user else None)
    if not user or not ok or not user.is_active:
        log_event("auth.login_failed")
        raise AuthError
    if security.password_needs_rehash(user.password_hash):
        user.password_hash = security.hash_password(password)
    user.last_login_at = _utcnow()
    return user


async def _issue(
    session: AsyncSession, user: User, *, family_id: uuid.UUID | None, user_agent: str | None
) -> TokenResponse:
    access, expires_in = security.create_access_token(user.id, user.role)
    refresh = security.new_opaque_token()
    session.add(
        RefreshToken(
            user_id=user.id,
            family_id=family_id or uuid.uuid4(),
            token_hash=security.hash_token(refresh),
            expires_at=_utcnow() + timedelta(days=settings.refresh_token_ttl_days),
            user_agent=(user_agent or "")[:255] or None,
        )
    )
    await session.flush()
    return TokenResponse(access_token=access, refresh_token=refresh, expires_in=expires_in, user=user_out(user))


async def start_session(session: AsyncSession, user: User, user_agent: str | None) -> TokenResponse:
    return await _issue(session, user, family_id=None, user_agent=user_agent)


async def rotate_refresh_token(session: AsyncSession, presented: str, user_agent: str | None) -> TokenResponse:
    """Exchange a refresh token for a new pair. Each token is single-use: presenting one
    that was already rotated means it was stolen or replayed, so the whole family is revoked."""
    row = await session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == security.hash_token(presented)).with_for_update()
    )
    if row is None:
        raise AuthError
    now = _utcnow()
    if row.revoked_at is not None:
        await _revoke_family(session, row.family_id, now)
        await session.commit()  # persist the revocation; the request still fails
        log_event("auth.refresh_reuse_detected", user_id=str(row.user_id))
        raise AuthError
    if _aware(row.expires_at) <= now:
        raise AuthError
    user = await session.get(User, row.user_id)
    if user is None or not user.is_active:
        raise AuthError
    row.revoked_at = now
    return await _issue(session, user, family_id=row.family_id, user_agent=user_agent)


async def _revoke_family(session: AsyncSession, family_id: uuid.UUID, now: datetime) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


async def logout(session: AsyncSession, presented: str) -> None:
    row = await session.scalar(select(RefreshToken).where(RefreshToken.token_hash == security.hash_token(presented)))
    if row is not None:
        await _revoke_family(session, row.family_id, _utcnow())


async def logout_everywhere(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_utcnow())
    )


async def get_user(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await session.get(User, user_id)
