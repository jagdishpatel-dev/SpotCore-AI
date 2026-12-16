from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.config import settings
from app.db.mongo import mongo_configured
from app.deps import Principal, require_auth_enabled, require_principal
from app.models.report_schemas import (
    Insights,
    ReportDetail,
    ReportList,
    ShareOut,
    ShareRequest,
    SharedReport,
    Timeline,
)
from app.services import report_store
from app.services.rate_limit import rate_limit


def _require_mongo() -> None:
    if not mongo_configured():
        raise HTTPException(status_code=503, detail="Report storage is not configured (set MONGODB_URL).")


_UNAVAILABLE = HTTPException(status_code=503, detail="Report storage is temporarily unavailable.")
_NOT_FOUND = HTTPException(status_code=404, detail="Report not found")

router = APIRouter(
    prefix="/reports", tags=["reports"], dependencies=[Depends(require_auth_enabled), Depends(_require_mongo)]
)


@router.get("", response_model=ReportList)
async def list_reports(
    limit: int = Query(20, ge=1, le=50),
    cursor: str | None = Query(None, max_length=40),
    business_type: str | None = Query(None, max_length=120),
    principal: Principal = Depends(require_principal),
) -> ReportList:
    page = await report_store.list_reports(principal.user_id, limit=limit, cursor=cursor, business_type=business_type)
    if page is None:
        raise _UNAVAILABLE
    return page


# Declared before "/{report_id}" so "insights" is not parsed as an id.
@router.get("/insights", response_model=Insights)
async def get_insights(principal: Principal = Depends(require_principal)) -> Insights:
    out = await report_store.insights(principal.user_id)
    if out is None:
        raise _UNAVAILABLE
    return out


@router.get("/{report_id}", response_model=ReportDetail)
async def get_report(report_id: str, principal: Principal = Depends(require_principal)) -> ReportDetail:
    out = await report_store.get_report(principal.user_id, report_id)
    if out is None:
        raise _NOT_FOUND  # also returned for someone else's report: no existence leak
    return out


@router.delete("/{report_id}", status_code=204)
async def delete_report(report_id: str, principal: Principal = Depends(require_principal)) -> Response:
    if not await report_store.delete_report(principal.user_id, report_id):
        raise _NOT_FOUND
    return Response(status_code=204)


@router.get("/{report_id}/timeline", response_model=Timeline)
async def get_timeline(report_id: str, principal: Principal = Depends(require_principal)) -> Timeline:
    out = await report_store.timeline(principal.user_id, report_id)
    if out is None:
        raise _NOT_FOUND
    return out


@router.post("/{report_id}/share", response_model=ShareOut, status_code=201)
async def share_report(
    report_id: str, body: ShareRequest | None = None, principal: Principal = Depends(require_principal)
) -> ShareOut:
    made = await report_store.create_share(principal.user_id, report_id, body.expires_in_days if body else None)
    if made is None:
        raise _NOT_FOUND
    token, expires_at = made
    return ShareOut(token=token, path=f"/shared/{token}", expires_at=expires_at)


@router.delete("/{report_id}/share", status_code=204)
async def unshare_report(report_id: str, principal: Principal = Depends(require_principal)) -> Response:
    await report_store.revoke_share(principal.user_id, report_id)
    return Response(status_code=204)


public_router = APIRouter(tags=["reports"], dependencies=[Depends(_require_mongo)])


@public_router.get(
    "/shared/{token}",
    response_model=SharedReport,
    dependencies=[Depends(rate_limit("shared", lambda: 60, 60))],
)
async def get_shared(token: str) -> SharedReport:
    if len(token) > 100:
        raise _NOT_FOUND
    out = await report_store.get_shared(token)
    if out is None:
        raise HTTPException(status_code=404, detail="This link is invalid or has expired")
    return out
