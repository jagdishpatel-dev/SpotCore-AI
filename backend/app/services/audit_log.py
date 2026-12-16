"""Append-only audit log of zoning answers (MongoDB).

AGENTS.md: "always preserve citations and traceability". Every zoning status the
product gives out is recorded with the inputs, the deterministic decision, and the
sources behind it, so any answer can be reconstructed later. The application only
ever inserts here; there is no update or delete path."""

from __future__ import annotations

from datetime import datetime, timezone

from bson import ObjectId
from pymongo import DESCENDING

from app.db import mongo
from app.db.mongo import guarded
from app.models.report_schemas import ZoningAuditEntry, ZoningAuditList
from app.models.schemas import ZoningAnswerResponse


async def record_zoning_answer(
    *, user_id: str | None, question: str, address: str | None, answer: ZoningAnswerResponse, latency_ms: int
) -> None:
    doc = {
        "ts": datetime.now(timezone.utc),
        "user_id": user_id,
        "jurisdiction": answer.jurisdiction,
        "question": question,
        "address": address,
        "status": answer.status,
        "status_reason": answer.status_reason,
        "zoning_code": answer.zoning_code,
        "matched_use": answer.matched_use,
        "table_value": answer.table_value,
        "citations": answer.status_citations or [c.citation for c in answer.citations],
        "district_source": answer.district_source,
        "zoning_data_retrieved_at": answer.zoning_data_retrieved_at,
        "latency_ms": latency_ms,
    }

    async def op(db):
        await db[mongo.ZONING_AUDIT].insert_one(doc)

    await guarded(op, None, "audit_insert")


async def list_zoning_audit(*, status: str | None, limit: int, cursor: str | None) -> ZoningAuditList | None:
    async def op(db):
        q: dict = {}
        if status:
            q["status"] = status
        if cursor and ObjectId.is_valid(cursor):
            q["_id"] = {"$lt": ObjectId(cursor)}
        docs = await db[mongo.ZONING_AUDIT].find(q).sort("_id", DESCENDING).limit(limit + 1).to_list(limit + 1)
        page = docs[:limit]
        return ZoningAuditList(
            items=[
                ZoningAuditEntry(
                    id=str(d["_id"]), ts=d["ts"], user_id=d.get("user_id"), jurisdiction=d["jurisdiction"],
                    question=d["question"], address=d.get("address"), status=d["status"],
                    status_reason=d.get("status_reason", ""), zoning_code=d.get("zoning_code"),
                    matched_use=d.get("matched_use"), table_value=d.get("table_value"),
                    citations=d.get("citations", []), district_source=d.get("district_source", "none"),
                    latency_ms=d.get("latency_ms", 0),
                )
                for d in page
            ],
            next_cursor=str(page[-1]["_id"]) if len(docs) > limit else None,
        )

    return await guarded(op, None, "audit_list")
