from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.deps import Principal, require_admin, require_auth_enabled
from app.db.mongo import mongo_configured
from app.models.report_schemas import ZoningAuditList
from app.services import audit_log

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_auth_enabled)])


@router.get("/zoning-audit", response_model=ZoningAuditList)
async def zoning_audit(
    status: str | None = Query(None, pattern="^(permitted|conditional|not_permitted|unclear)$"),
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = Query(None, max_length=40),
    _: Principal = Depends(require_admin),
) -> ZoningAuditList:
    if not mongo_configured():
        raise HTTPException(status_code=503, detail="Audit storage is not configured (set MONGODB_URL).")
    out = await audit_log.list_zoning_audit(status=status, limit=limit, cursor=cursor)
    if out is None:
        raise HTTPException(status_code=503, detail="Audit storage is temporarily unavailable.")
    return out
