"""In-process sliding-window rate limiter.

Good enough for a single API process. To scale horizontally the same interface
would be backed by Redis (INCR + EXPIRE or a sorted set) instead of a dict."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

from fastapi import Depends, HTTPException, Request

from app.config import settings
from app.deps import Principal, optional_principal

_hits: dict[str, deque[float]] = {}


def client_ip(request: Request) -> str:
    if settings.trust_proxy_headers:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def check(key: str, limit: int, window_s: float, *, now: float | None = None) -> float | None:
    """Record a hit. Returns None if allowed, else seconds until a slot frees up."""
    now = time.monotonic() if now is None else now
    q = _hits.setdefault(key, deque())
    cutoff = now - window_s
    while q and q[0] <= cutoff:
        q.popleft()
    if len(q) >= limit:
        return max(q[0] + window_s - now, 0.0)
    q.append(now)
    return None


def reset() -> None:
    _hits.clear()


def rate_limit(name: str, limit: Callable[[], int], window_s: float, *, by_user: bool = False):
    """FastAPI dependency factory. `limit` is a callable so settings changes apply live.
    With by_user, signed-in callers are limited per account, everyone else per client IP."""

    async def _anonymous(request: Request) -> None:
        return None

    async def dep(request: Request, principal: Principal | None = Depends(optional_principal if by_user else _anonymous)) -> None:
        who = f"u:{principal.user_id}" if principal else f"ip:{client_ip(request)}"
        retry = check(f"{name}:{who}", limit(), window_s)
        if retry is not None:
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please slow down.",
                headers={"Retry-After": str(int(retry) + 1)},
            )

    return dep
