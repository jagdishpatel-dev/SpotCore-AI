"""MongoDB (PyMongo async driver) for document data: saved reports, analysis cache,
share links, and the zoning audit log.

Why Mongo here: a report is one self-contained, versioned document whose shape follows
the analysis response (it already changed several times). It is read whole, never joined,
and expires or archives independently, which suits a document store better than a wide
relational schema. Identity data, which needs constraints and transactions, stays in Postgres."""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import ConnectionFailure

logger = logging.getLogger(__name__)

T = TypeVar("T")

_client: AsyncMongoClient | None = None
_db: AsyncDatabase | None = None

# Circuit breaker: after a failure, skip Mongo for a while so a dead database costs
# one slow request, not one per call. Persistence is best-effort and never blocks analysis.
_CIRCUIT_OPEN_S = 30.0
_down_until = 0.0

REPORTS = "reports"
CACHE = "analysis_cache"
SHARES = "share_links"
ZONING_AUDIT = "zoning_audit"

_REPORT_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["user_id", "schema_version", "request", "result", "total_score", "created_at", "fingerprint"],
        "properties": {
            "user_id": {"bsonType": "string"},
            "schema_version": {"bsonType": "int"},
            "total_score": {"bsonType": ["int", "long"], "minimum": 0, "maximum": 100},
            "request": {"bsonType": "object"},
            "result": {"bsonType": "object"},
            "created_at": {"bsonType": "date"},
            "fingerprint": {"bsonType": "string"},
        },
    }
}


def init_mongo(url: str, db_name: str) -> None:
    global _client, _db
    _client = AsyncMongoClient(url, tz_aware=True, serverSelectionTimeoutMS=2000, appname="spotcore-api")
    _db = _client[db_name]


async def close_mongo() -> None:
    global _client, _db
    if _client is not None:
        await _client.close()
    _client = None
    _db = None


def get_db() -> AsyncDatabase | None:
    if _db is None or time.monotonic() < _down_until:
        return None
    return _db


def mongo_configured() -> bool:
    return _db is not None


async def ping_mongo() -> bool:
    if _client is None:
        return False
    try:
        await _client.admin.command("ping")
        return True
    except Exception:
        return False


async def guarded(op: Callable[[AsyncDatabase], Awaitable[T]], default: T, event: str) -> T:
    """Run a Mongo operation; on any failure log, open the circuit, and return `default`."""
    global _down_until
    db = get_db()
    if db is None:
        return default
    try:
        return await op(db)
    except (ConnectionFailure, ConnectionError, OSError) as exc:
        # Infrastructure failure (includes server-selection timeout): stop trying for a while.
        _down_until = time.monotonic() + _CIRCUIT_OPEN_S
        logger.warning("mongo unavailable (%s): %s: %s", event, type(exc).__name__, str(exc)[:160])
        return default
    except Exception:
        # A bug or a bad document is not an outage; log it loudly but keep the circuit closed.
        logger.exception("mongo op failed (%s)", event)
        return default


def reset_circuit() -> None:
    global _down_until
    _down_until = 0.0


async def ensure_schema() -> None:
    """Idempotent: create collections with validators and indexes. Safe to run on every boot."""
    db = _db
    if db is None:
        return
    existing = set(await db.list_collection_names())
    if REPORTS not in existing:
        await db.create_collection(REPORTS, validator=_REPORT_VALIDATOR, validationAction="error")
    else:
        await db.command("collMod", REPORTS, validator=_REPORT_VALIDATOR, validationAction="error")
    for name in (CACHE, SHARES, ZONING_AUDIT):
        if name not in existing:
            await db.create_collection(name)

    reports = db[REPORTS]
    await reports.create_index([("user_id", ASCENDING), ("_id", DESCENDING)], name="user_recent")
    await reports.create_index(
        [("user_id", ASCENDING), ("location_key", ASCENDING), ("created_at", ASCENDING)], name="user_location_timeline"
    )
    await reports.create_index([("user_id", ASCENDING), ("business_type", ASCENDING)], name="user_business")
    # Makes saves idempotent: the same analysis run is never stored twice for one user.
    await reports.create_index([("user_id", ASCENDING), ("fingerprint", ASCENDING)], unique=True, name="user_fingerprint")

    # expireAfterSeconds=0 + a per-document expires_at lets each entry choose its own lifetime.
    await db[CACHE].create_index("expires_at", expireAfterSeconds=0, name="ttl_expires_at")
    shares = db[SHARES]
    await shares.create_index("token_hash", unique=True, name="token_hash")
    await shares.create_index("expires_at", expireAfterSeconds=0, name="ttl_expires_at")
    await shares.create_index([("report_id", ASCENDING)], name="report")

    audit = db[ZONING_AUDIT]
    await audit.create_index([("ts", DESCENDING)], name="recent")
    await audit.create_index([("status", ASCENDING), ("ts", DESCENDING)], name="status_recent")


def serialize_id(doc: dict[str, Any]) -> dict[str, Any]:
    doc = dict(doc)
    if "_id" in doc:
        doc["id"] = str(doc.pop("_id"))
    return doc
