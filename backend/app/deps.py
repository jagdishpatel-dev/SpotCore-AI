"""Shared FastAPI dependencies: the authenticated principal and role checks."""

from __future__ import annotations

from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app import security
from app.config import settings

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    """The caller, as proven by a verified access token. Role comes from the token, so a
    role change or deactivation takes effect when the (short-lived) token expires."""

    user_id: str
    role: str


def _unauthorized(detail: str = "Invalid or expired token") -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


async def optional_principal(
    request: Request, creds: HTTPAuthorizationCredentials | None = Depends(_bearer)
) -> Principal | None:
    """Anonymous callers pass through as None. A token that is present but bad is a 401,
    never silently downgraded to anonymous."""
    if creds is None or not settings.auth_enabled:
        request.state.principal = None
        return None
    try:
        claims = security.decode_access_token(creds.credentials)
    except jwt.PyJWTError:
        raise _unauthorized() from None
    principal = Principal(user_id=claims["sub"], role=claims.get("role", "user"))
    request.state.principal = principal
    return principal


async def require_principal(principal: Principal | None = Depends(optional_principal)) -> Principal:
    if principal is None:
        raise _unauthorized("Authentication required")
    return principal


async def require_admin(principal: Principal = Depends(require_principal)) -> Principal:
    if principal.role != "admin":
        raise HTTPException(status_code=403, detail="Admin role required")
    return principal


def require_auth_enabled() -> None:
    if not settings.auth_enabled:
        raise HTTPException(
            status_code=503, detail="Authentication is not configured (set DATABASE_URL and JWT_SECRET)."
        )
