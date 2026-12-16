"""Saved reports, the analysis cache, and share links (MongoDB)."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError

from app.config import settings
from app.db import mongo
from app.db.mongo import guarded, serialize_id
from app.models.report_schemas import (
    BusinessTypeStat,
    Insights,
    ReportDetail,
    ReportList,
    ReportSummary,
    ScoreBucket,
    SharedReport,
    Timeline,
    TimelinePoint,
    TopLocation,
)
from app.models.schemas import AnalyzeSiteRequest, AnalyzeSiteResponse, ScoreBreakdown

SCHEMA_VERSION = 1
_PROFILES_PATH = Path(__file__).resolve().parent.parent / "data" / "scoring_profiles.json"
# Short cache life when the AI layer failed, so the narrative fills in on a retry soon.
_DEGRADED_CACHE_TTL_S = 15 * 60
_SCORE_BUCKETS = [(0, 40), (40, 55), (55, 70), (70, 85), (85, 101)]


def _now() -> datetime:
    return datetime.now(timezone.utc)


@lru_cache(maxsize=1)
def scoring_version() -> str:
    """Fingerprint of the scoring profiles. Part of the cache key, so editing a weight
    or threshold invalidates cached results instead of serving scores from old rules."""
    return hashlib.sha256(_PROFILES_PATH.read_bytes()).hexdigest()[:12]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def cache_key(address: str, business_type: str, budget: float | None, radius_m: int) -> str:
    raw = json.dumps(
        [_norm(address), _norm(business_type), budget, radius_m, scoring_version()], separators=(",", ":")
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def location_key(lat: float, lon: float, business_type: str) -> str:
    """~110 m grid cell plus business type: reports sharing it are the same question over time."""
    return f"{lat:.3f},{lon:.3f}|{_norm(business_type)}"


def is_cacheable(result: AnalyzeSiteResponse) -> bool:
    """Only complete live results are cached. A mock fallback or a run missing POI or census
    data would otherwise be served as if it were the real answer for hours."""
    ds = result.data_sources
    return ds.get("mode") != "mock" and ds.get("pois") == "overpass" and bool(ds.get("demographics"))


# --------------------------------------------------------------------------- cache


async def cache_get(key: str) -> AnalyzeSiteResponse | None:
    async def op(db):
        doc = await db[mongo.CACHE].find_one({"_id": key, "expires_at": {"$gt": _now()}})
        if not doc:
            return None
        result = AnalyzeSiteResponse.model_validate(doc["result"])
        result.data_sources["cache"] = {"hit": True, "analyzed_at": doc["result"]["data_sources"].get("analyzed_at")}
        return result

    return await guarded(op, None, "cache_get")


async def cache_put(key: str, result: AnalyzeSiteResponse) -> None:
    ttl = settings.analysis_cache_ttl_s if result.ai_insights is not None else _DEGRADED_CACHE_TTL_S

    async def op(db):
        await db[mongo.CACHE].replace_one(
            {"_id": key},
            {"result": result.model_dump(mode="json"), "created_at": _now(), "expires_at": _now() + timedelta(seconds=ttl)},
            upsert=True,
        )

    await guarded(op, None, "cache_put")


# --------------------------------------------------------------------------- reports


def _summary(doc: dict[str, Any]) -> ReportSummary:
    return ReportSummary(
        id=str(doc["_id"]),
        created_at=doc["created_at"],
        analyzed_at=doc.get("analyzed_at"),
        label=doc["label"],
        address=doc["request"]["address"],
        business_type=doc["request"]["business_type"],
        total_score=doc["total_score"],
        recommendation=doc["result"]["recommendation"],
        scores=ScoreBreakdown.model_validate(doc["result"]["scores"]),
        shared=bool(doc.get("shared")),
    )


async def save_report(user_id: str, request: AnalyzeSiteRequest, result: AnalyzeSiteResponse) -> str | None:
    """Idempotent per (user, analysis run): re-saving the same run returns the existing id."""
    analyzed_at = result.data_sources.get("analyzed_at") or _now().isoformat()
    fingerprint = f"{location_key(result.location.lat, result.location.lon, request.business_type)}@{analyzed_at}"
    parsed = datetime.fromisoformat(analyzed_at)
    doc = {
        "user_id": user_id,
        "schema_version": SCHEMA_VERSION,
        "fingerprint": fingerprint,
        "request": request.model_dump(),
        "label": result.location.label,
        "business_type": _norm(request.business_type),
        "location_key": location_key(result.location.lat, result.location.lon, request.business_type),
        "total_score": result.total_score,
        "analyzed_at": parsed,
        "scoring_version": scoring_version(),
        "result": result.model_copy(update={"report_id": None}).model_dump(mode="json"),
        "created_at": _now(),
    }

    async def op(db):
        res = await db[mongo.REPORTS].update_one(
            {"user_id": user_id, "fingerprint": fingerprint}, {"$setOnInsert": doc}, upsert=True
        )
        if res.upserted_id is not None:
            return str(res.upserted_id)
        existing = await db[mongo.REPORTS].find_one({"user_id": user_id, "fingerprint": fingerprint}, {"_id": 1})
        return str(existing["_id"]) if existing else None

    return await guarded(op, None, "save_report")


def _oid(value: str) -> ObjectId | None:
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        return None


async def list_reports(
    user_id: str, *, limit: int, cursor: str | None, business_type: str | None
) -> ReportList | None:
    """Keyset pagination on _id (time-ordered), so deep pages cost the same as the first."""

    async def op(db):
        q: dict[str, Any] = {"user_id": user_id}
        if business_type:
            q["business_type"] = _norm(business_type)
        if cursor and (oid := _oid(cursor)):
            q["_id"] = {"$lt": oid}
        projection = {"request": 1, "label": 1, "total_score": 1, "analyzed_at": 1, "created_at": 1, "shared": 1,
                      "result.recommendation": 1, "result.scores": 1}
        docs = await db[mongo.REPORTS].find(q, projection).sort("_id", DESCENDING).limit(limit + 1).to_list(limit + 1)
        page = docs[:limit]
        return ReportList(
            items=[_summary(d) for d in page], next_cursor=str(page[-1]["_id"]) if len(docs) > limit else None
        )

    return await guarded(op, None, "list_reports")


async def get_report(user_id: str, report_id: str) -> ReportDetail | None:
    oid = _oid(report_id)
    if oid is None:
        return None

    async def op(db):
        doc = await db[mongo.REPORTS].find_one({"_id": oid, "user_id": user_id})  # owner-scoped
        if not doc:
            return None
        result = AnalyzeSiteResponse.model_validate(doc["result"])
        result.report_id = str(doc["_id"])
        return ReportDetail(summary=_summary(doc), result=result)

    return await guarded(op, None, "get_report")


async def delete_report(user_id: str, report_id: str) -> bool:
    oid = _oid(report_id)
    if oid is None:
        return False

    async def op(db):
        res = await db[mongo.REPORTS].delete_one({"_id": oid, "user_id": user_id})
        if res.deleted_count:
            await db[mongo.SHARES].delete_many({"report_id": report_id})
        return bool(res.deleted_count)

    return await guarded(op, False, "delete_report")


async def timeline(user_id: str, report_id: str) -> Timeline | None:
    """Score history for the same location and business type, oldest first."""
    oid = _oid(report_id)
    if oid is None:
        return None

    async def op(db):
        anchor = await db[mongo.REPORTS].find_one({"_id": oid, "user_id": user_id}, {"location_key": 1, "label": 1, "request": 1})
        if not anchor:
            return None
        docs = await (
            db[mongo.REPORTS]
            .find({"user_id": user_id, "location_key": anchor["location_key"]},
                  {"total_score": 1, "created_at": 1, "result.scores": 1})
            .sort("created_at", ASCENDING)
            .limit(100)
            .to_list(100)
        )
        points: list[TimelinePoint] = []
        for i, d in enumerate(docs):
            points.append(
                TimelinePoint(
                    report_id=str(d["_id"]),
                    created_at=d["created_at"],
                    total_score=d["total_score"],
                    scores=ScoreBreakdown.model_validate(d["result"]["scores"]),
                    delta_vs_previous=d["total_score"] - docs[i - 1]["total_score"] if i else None,
                )
            )
        return Timeline(
            label=anchor["label"],
            business_type=anchor["request"]["business_type"],
            points=points,
            net_change=points[-1].total_score - points[0].total_score if len(points) > 1 else None,
        )

    return await guarded(op, None, "timeline")


async def insights(user_id: str) -> Insights | None:
    """One aggregation, four facets, computed in the database."""
    bounds = [lo for lo, _ in _SCORE_BUCKETS] + [_SCORE_BUCKETS[-1][1]]
    pipeline = [
        {"$match": {"user_id": user_id}},
        {
            "$facet": {
                "totals": [{"$group": {"_id": None, "n": {"$sum": 1}, "avg": {"$avg": "$total_score"}, "best": {"$max": "$total_score"}}}],
                "by_business": [
                    {"$group": {"_id": "$business_type", "n": {"$sum": 1}, "avg": {"$avg": "$total_score"}}},
                    {"$sort": {"n": -1, "_id": 1}},
                    {"$limit": 8},
                ],
                "distribution": [
                    {"$bucket": {"groupBy": "$total_score", "boundaries": bounds, "default": "other", "output": {"n": {"$sum": 1}}}}
                ],
                "top": [
                    {"$sort": {"total_score": -1, "_id": -1}},
                    {"$limit": 5},
                    {"$project": {"label": 1, "total_score": 1, "business_type": "$request.business_type"}},
                ],
            }
        },
    ]

    async def op(db):
        rows = await (await db[mongo.REPORTS].aggregate(pipeline)).to_list(1)
        facets = rows[0] if rows else {}
        totals = (facets.get("totals") or [{}])[0]
        counts = {b["_id"]: b["n"] for b in facets.get("distribution", [])}
        return Insights(
            total_reports=totals.get("n", 0),
            avg_score=round(totals["avg"], 1) if totals.get("avg") is not None else None,
            best_score=totals.get("best"),
            by_business_type=[BusinessTypeStat(business_type=b["_id"], count=b["n"], avg_score=round(b["avg"], 1)) for b in facets.get("by_business", [])],
            score_distribution=[ScoreBucket(range=f"{lo}-{min(hi, 100)}", count=counts.get(lo, 0)) for lo, hi in _SCORE_BUCKETS],
            top_locations=[TopLocation(report_id=str(t["_id"]), label=t["label"], business_type=t["business_type"], total_score=t["total_score"]) for t in facets.get("top", [])],
        )

    return await guarded(op, None, "insights")


# --------------------------------------------------------------------------- share links


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_share(user_id: str, report_id: str, days: int | None) -> tuple[str, datetime] | None:
    """Capability link: a random token, stored only as a hash, expiring and revocable.
    One live link per report; creating again rotates it."""
    oid = _oid(report_id)
    if oid is None:
        return None
    expires_at = _now() + timedelta(days=days or settings.share_link_ttl_days)
    token = secrets.token_urlsafe(32)

    async def op(db):
        if not await db[mongo.REPORTS].find_one({"_id": oid, "user_id": user_id}, {"_id": 1}):
            return None
        await db[mongo.SHARES].delete_many({"report_id": report_id})
        await db[mongo.SHARES].insert_one(
            {"token_hash": _hash(token), "report_id": report_id, "user_id": user_id, "created_at": _now(), "expires_at": expires_at}
        )
        await db[mongo.REPORTS].update_one({"_id": oid}, {"$set": {"shared": True}})
        return token, expires_at

    return await guarded(op, None, "create_share")


async def revoke_share(user_id: str, report_id: str) -> bool:
    oid = _oid(report_id)
    if oid is None:
        return False

    async def op(db):
        res = await db[mongo.SHARES].delete_many({"report_id": report_id, "user_id": user_id})
        await db[mongo.REPORTS].update_one({"_id": oid, "user_id": user_id}, {"$set": {"shared": False}})
        return bool(res.deleted_count)

    return await guarded(op, False, "revoke_share")


async def get_shared(token: str) -> SharedReport | None:
    async def op(db):
        link = await db[mongo.SHARES].find_one({"token_hash": _hash(token), "expires_at": {"$gt": _now()}})
        if not link:
            return None
        oid = _oid(link["report_id"])
        doc = await db[mongo.REPORTS].find_one({"_id": oid}) if oid else None
        if not doc:
            return None
        result = AnalyzeSiteResponse.model_validate(doc["result"])
        result.report_id = None  # never expose internal ids on the public view
        return SharedReport(
            label=doc["label"], business_type=doc["request"]["business_type"],
            shared_at=link["created_at"], expires_at=link["expires_at"], result=result,
        )

    return await guarded(op, None, "get_shared")
