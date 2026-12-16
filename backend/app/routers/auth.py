from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.postgres import get_session
from app.deps import Principal, require_auth_enabled, require_principal
from app.models.auth_schemas import LoginRequest, RefreshRequest, RegisterRequest, TokenResponse, UserOut
from app.services import auth_service
from app.services.rate_limit import rate_limit

router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(require_auth_enabled)])

_401 = HTTPException(status_code=401, detail="Invalid credentials", headers={"WWW-Authenticate": "Bearer"})


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=201,
    dependencies=[Depends(rate_limit("register", lambda: settings.rate_limit_register_per_hour, 3600))],
)
async def register(body: RegisterRequest, request: Request, session: AsyncSession = Depends(get_session)):
    try:
        user = await auth_service.register_user(session, body.email, body.password, body.display_name)
    except auth_service.EmailTakenError:
        raise HTTPException(status_code=409, detail="An account with this email already exists") from None
    return await auth_service.start_session(session, user, request.headers.get("user-agent"))


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit("login", lambda: settings.rate_limit_login_per_5min, 300))],
)
async def login(body: LoginRequest, request: Request, session: AsyncSession = Depends(get_session)):
    try:
        user = await auth_service.authenticate(session, body.email, body.password)
    except auth_service.AuthError:
        raise _401 from None
    return await auth_service.start_session(session, user, request.headers.get("user-agent"))


@router.post("/refresh", response_model=TokenResponse)
async def refresh(body: RefreshRequest, request: Request, session: AsyncSession = Depends(get_session)):
    try:
        return await auth_service.rotate_refresh_token(session, body.refresh_token, request.headers.get("user-agent"))
    except auth_service.AuthError:
        raise HTTPException(status_code=401, detail="Invalid refresh token") from None


@router.post("/logout", status_code=204)
async def logout(body: RefreshRequest, session: AsyncSession = Depends(get_session)) -> Response:
    await auth_service.logout(session, body.refresh_token)
    return Response(status_code=204)


@router.post("/logout-all", status_code=204)
async def logout_all(
    principal: Principal = Depends(require_principal), session: AsyncSession = Depends(get_session)
) -> Response:
    await auth_service.logout_everywhere(session, uuid.UUID(principal.user_id))
    return Response(status_code=204)


@router.get("/me", response_model=UserOut)
async def me(principal: Principal = Depends(require_principal), session: AsyncSession = Depends(get_session)):
    user = await auth_service.get_user(session, uuid.UUID(principal.user_id))
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Account not found")
    return auth_service.user_out(user)
