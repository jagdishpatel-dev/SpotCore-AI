"""End-to-end tests against real PostgreSQL and MongoDB (`docker compose up -d`).

They use throwaway databases named *_test and skip automatically when the services
are unreachable, so the offline suite stays green. Override with TEST_DATABASE_URL /
TEST_MONGODB_URL."""

import asyncio
import os

import asyncpg
import pymongo
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.config import settings
from app.db import mongo
from app.models.schemas import AnalyzeSiteResponse
from app.services import ai_consultant, analysis_service, rate_limit, zoning_rag
from app.services.mock_data import mock_response

PG_URL = os.getenv("TEST_DATABASE_URL", "postgresql+asyncpg://spotcore:spotcore@localhost:5432/spotcore_test")
MONGO_URL = os.getenv("TEST_MONGODB_URL", "mongodb://localhost:27017")
MONGO_DB = "spotcore_test"
PASSWORD = "a-long-test-password"


def _reset_postgres() -> bool:
    dsn = PG_URL.replace("+asyncpg", "")
    admin_dsn = dsn.rsplit("/", 1)[0] + "/postgres"
    name = dsn.rsplit("/", 1)[1]

    async def go():
        admin = await asyncpg.connect(admin_dsn, timeout=2)
        try:
            if not await admin.fetchval("select 1 from pg_database where datname=$1", name):
                await admin.execute(f'create database "{name}"')
        finally:
            await admin.close()
        conn = await asyncpg.connect(dsn, timeout=2)
        try:
            await conn.execute("drop schema public cascade; create schema public;")
        finally:
            await conn.close()

    try:
        asyncio.run(go())
        return True
    except Exception:
        return False


def _reset_mongo() -> bool:
    try:
        c = pymongo.MongoClient(MONGO_URL, serverSelectionTimeoutMS=1500)
        c.admin.command("ping")
        c.drop_database(MONGO_DB)
        c.close()
        return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def client():
    if not (_reset_postgres() and _reset_mongo()):
        pytest.skip("PostgreSQL/MongoDB not reachable (run `docker compose up -d`)")
    mp = pytest.MonkeyPatch()
    mp.setattr(settings, "database_url", PG_URL)
    mp.setattr(settings, "mongodb_url", MONGO_URL)
    mp.setattr(settings, "mongodb_db", MONGO_DB)
    mp.setattr(settings, "jwt_secret", "t" * 48)
    mp.setattr(settings, "admin_emails", "admin@example.com")
    mp.setattr(settings, "rate_limit_login_per_5min", 1000)
    mp.setattr(settings, "rate_limit_register_per_hour", 1000)
    mp.setattr(settings, "rate_limit_analyze_per_hour", 1000)
    # Exercise the real migration rather than create_all.
    command.upgrade(Config("alembic.ini"), "head")

    from app.main import app

    with TestClient(app) as c:
        yield c
    mp.undo()


@pytest.fixture(autouse=True)
def _clean_limiter():
    rate_limit.reset()
    mongo.reset_circuit()


def _signup(client, email, password=PASSWORD):
    r = client.post("/auth/register", json={"email": email, "password": password, "display_name": email.split("@")[0]})
    assert r.status_code == 201, r.text
    return r.json()


def _auth(tok):
    return {"Authorization": f"Bearer {tok['access_token']}"}


class FakeAnalysis:
    """Stands in for the live pipeline (no network); counts calls to prove caching."""

    def __init__(self):
        self.calls = 0
        self.score = 70

    async def __call__(self, address, business_type, budget, radius_m=None):
        self.calls += 1
        r: AnalyzeSiteResponse = mock_response(address, business_type, budget, radius_m or 500)
        r.data_sources = {"pois": "overpass", "demographics": "census_acs5", "geocoder": "fake"}
        r.total_score = self.score
        return r


@pytest.fixture
def fake(monkeypatch):
    f = FakeAnalysis()
    monkeypatch.setattr(analysis_service, "analyze_site", f)
    return f


# ----------------------------------------------------------------------------- auth


def test_health_ready_reports_both_stores(client):
    body = client.get("/health/ready").json()
    assert body == {"status": "ok", "postgres": "ok", "mongo": "ok", "auth": True}


def test_register_login_me_and_duplicate_email(client):
    tok = _signup(client, "alice@example.com")
    assert tok["user"]["role"] == "user" and "password" not in str(tok)
    assert client.get("/auth/me", headers=_auth(tok)).json()["email"] == "alice@example.com"
    assert client.post("/auth/register", json={"email": "ALICE@example.com", "password": PASSWORD}).status_code == 409

    ok = client.post("/auth/login", json={"email": "Alice@Example.com", "password": PASSWORD})
    assert ok.status_code == 200
    bad = client.post("/auth/login", json={"email": "alice@example.com", "password": "nope-nope-nope"})
    unknown = client.post("/auth/login", json={"email": "ghost@example.com", "password": "nope-nope-nope"})
    assert bad.status_code == unknown.status_code == 401
    assert bad.json() == unknown.json()  # no user enumeration


def test_weak_password_rejected(client):
    r = client.post("/auth/register", json={"email": "weak@example.com", "password": "aaaaaaaaaaaa"})
    assert r.status_code == 422


def test_bad_token_is_401_not_anonymous(client):
    assert client.get("/auth/me").status_code == 401
    assert client.get("/reports", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_refresh_rotation_and_reuse_detection(client):
    t1 = _signup(client, "rot@example.com")
    t2 = client.post("/auth/refresh", json={"refresh_token": t1["refresh_token"]})
    assert t2.status_code == 200
    t2 = t2.json()
    assert t2["refresh_token"] != t1["refresh_token"]

    # Replaying the already-rotated token is treated as theft: it fails AND kills the family.
    replay = client.post("/auth/refresh", json={"refresh_token": t1["refresh_token"]})
    assert replay.status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": t2["refresh_token"]}).status_code == 401


def test_logout_revokes_session(client):
    t = _signup(client, "bye@example.com")
    assert client.post("/auth/logout", json={"refresh_token": t["refresh_token"]}).status_code == 204
    assert client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401


def test_login_rate_limited(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_login_per_5min", 2)
    codes = [client.post("/auth/login", json={"email": "x@example.com", "password": "whatever-1"}).status_code for _ in range(3)]
    assert codes == [401, 401, 429]


# ------------------------------------------------------------------------ reports


def test_anonymous_analysis_works_and_is_not_saved(client, fake):
    r = client.post("/analyze-site", json={"address": "1 Main St, Austin", "business_type": "cafe"})
    assert r.status_code == 200 and r.json()["report_id"] is None
    assert "analyzed_at" in r.json()["data_sources"]


def test_signed_in_analysis_is_saved_cached_and_idempotent(client, fake):
    tok = _signup(client, "saver@example.com")
    body = {"address": "100 Congress Ave, Austin", "business_type": "Coffee Shop"}

    first = client.post("/analyze-site", json=body, headers=_auth(tok)).json()
    assert first["report_id"] and fake.calls == 1
    assert "cache" not in first["data_sources"]

    second = client.post("/analyze-site", json=body, headers=_auth(tok)).json()
    assert fake.calls == 1  # served from the Mongo cache
    assert second["data_sources"]["cache"]["hit"] is True
    assert second["report_id"] == first["report_id"]  # same analysis run, saved once

    page = client.get("/reports", headers=_auth(tok)).json()
    assert len(page["items"]) == 1 and page["items"][0]["business_type"] == "Coffee Shop"

    detail = client.get(f"/reports/{first['report_id']}", headers=_auth(tok)).json()
    assert detail["result"]["total_score"] == 70 and detail["result"]["report_id"] == first["report_id"]


def test_incomplete_results_are_not_cached(client, monkeypatch):
    calls = {"n": 0}

    async def degraded(address, business_type, budget, radius_m=None):
        calls["n"] += 1
        r = mock_response(address, business_type, budget, 500)  # mode == mock
        return r

    monkeypatch.setattr(analysis_service, "analyze_site", degraded)
    body = {"address": "9 Nowhere Rd", "business_type": "cafe"}
    client.post("/analyze-site", json=body)
    client.post("/analyze-site", json=body)
    assert calls["n"] == 2


def test_reports_are_private_per_user(client, fake):
    owner, other = _signup(client, "owner@example.com"), _signup(client, "other@example.com")
    rid = client.post("/analyze-site", json={"address": "5 Private Ln", "business_type": "gym"}, headers=_auth(owner)).json()["report_id"]
    assert client.get(f"/reports/{rid}", headers=_auth(other)).status_code == 404
    assert client.delete(f"/reports/{rid}", headers=_auth(other)).status_code == 404
    assert client.post(f"/reports/{rid}/share", headers=_auth(other)).status_code == 404
    assert client.get("/reports", headers=_auth(other)).json()["items"] == []
    assert client.get("/reports/not-an-object-id", headers=_auth(other)).status_code == 404


def test_timeline_tracks_score_drift_for_the_same_location(client, fake):
    tok = _signup(client, "drift@example.com")
    base = {"address": "7 Drift St, Austin", "business_type": "bakery"}
    fake.score = 60
    a = client.post("/analyze-site", json=base, headers=_auth(tok)).json()["report_id"]
    fake.score = 72
    b = client.post("/analyze-site", json={**base, "budget": 5000}, headers=_auth(tok)).json()["report_id"]  # new cache key, same place
    assert a != b
    tl = client.get(f"/reports/{b}/timeline", headers=_auth(tok)).json()
    assert [p["total_score"] for p in tl["points"]] == [60, 72]
    assert tl["points"][1]["delta_vs_previous"] == 12 and tl["net_change"] == 12


def test_insights_aggregation_and_pagination(client, fake):
    tok = _signup(client, "stats@example.com")
    for i, (bt, score) in enumerate([("cafe", 50), ("cafe", 80), ("gym", 90)]):
        fake.score = score
        client.post("/analyze-site", json={"address": f"{i} Stat St", "business_type": bt}, headers=_auth(tok))
    ins = client.get("/reports/insights", headers=_auth(tok)).json()
    assert ins["total_reports"] == 3 and ins["best_score"] == 90 and ins["avg_score"] == pytest.approx(73.3, abs=0.1)
    by = {b["business_type"]: b for b in ins["by_business_type"]}
    assert by["cafe"]["count"] == 2 and by["cafe"]["avg_score"] == 65.0
    assert sum(b["count"] for b in ins["score_distribution"]) == 3
    assert ins["top_locations"][0]["total_score"] == 90

    p1 = client.get("/reports?limit=2", headers=_auth(tok)).json()
    assert len(p1["items"]) == 2 and p1["next_cursor"]
    p2 = client.get(f"/reports?limit=2&cursor={p1['next_cursor']}", headers=_auth(tok)).json()
    assert len(p2["items"]) == 1 and p2["next_cursor"] is None
    only_gym = client.get("/reports?business_type=gym", headers=_auth(tok)).json()["items"]
    assert [i["business_type"] for i in only_gym] == ["gym"]


def test_share_link_lifecycle(client, fake):
    tok = _signup(client, "sharer@example.com")
    rid = client.post("/analyze-site", json={"address": "3 Share Way", "business_type": "salon"}, headers=_auth(tok)).json()["report_id"]
    link = client.post(f"/reports/{rid}/share", json={"expires_in_days": 3}, headers=_auth(tok)).json()

    public = client.get(link["path"])  # no auth header
    assert public.status_code == 200
    body = public.json()
    assert body["result"]["report_id"] is None
    assert "user_id" not in str(body) and "sharer@example.com" not in str(body)  # nothing identifying leaks
    assert client.get("/reports", headers=_auth(tok)).json()["items"][0]["shared"] is True

    client.delete(f"/reports/{rid}/share", headers=_auth(tok))
    assert client.get(link["path"]).status_code == 404
    assert client.get("/shared/" + "A" * 40).status_code == 404

    # deleting a report also kills its link
    link2 = client.post(f"/reports/{rid}/share", headers=_auth(tok)).json()
    client.delete(f"/reports/{rid}", headers=_auth(tok))
    assert client.get(link2["path"]).status_code == 404


def test_persistence_fails_open_when_mongo_is_down(client, fake, monkeypatch):
    tok = _signup(client, "resilient@example.com")

    monkeypatch.setattr(mongo, "get_db", lambda: _BrokenDb())
    r = client.post("/analyze-site", json={"address": "1 Outage Ave", "business_type": "cafe"}, headers=_auth(tok))
    assert r.status_code == 200  # analysis still returned
    assert r.json()["report_id"] is None  # but could not be saved
    assert client.get("/reports", headers=_auth(tok)).status_code == 503  # history says so honestly


class _BrokenDb:
    def __getitem__(self, _name):
        raise ConnectionError("mongo down")


# ------------------------------------------------------------------------- audit


def test_zoning_audit_log_is_admin_only(client, monkeypatch):
    from app.models.schemas import ZoningAnswerResponse

    async def fake_answer(**kw):
        return ZoningAnswerResponse(
            answer="Preliminary.", citations=[], jurisdiction=kw["jurisdiction"], status="unclear",
            status_reason="no_confident_match", status_citations=["§ 25-2-491"],
        )

    monkeypatch.setattr(ai_consultant, "get_zoning_answer", fake_answer)
    monkeypatch.setattr(zoning_rag, "index_exists", lambda _j: True)

    user = _signup(client, "asker@example.com")
    admin = _signup(client, "admin@example.com")
    assert admin["user"]["role"] == "admin"

    r = client.post("/zoning-ask", json={"question": "Can I open a falconry school?", "jurisdiction": "austin_tx"}, headers=_auth(user))
    assert r.status_code == 200

    assert client.get("/admin/zoning-audit", headers=_auth(user)).status_code == 403
    assert client.get("/admin/zoning-audit").status_code == 401
    logs = client.get("/admin/zoning-audit?status=unclear", headers=_auth(admin)).json()["items"]
    assert logs[0]["question"] == "Can I open a falconry school?"
    assert logs[0]["status_reason"] == "no_confident_match" and logs[0]["citations"] == ["§ 25-2-491"]
    assert logs[0]["user_id"] == user["user"]["id"]


# --------------------------------------------------------------- schema safety


def test_mongo_validator_rejects_malformed_reports(client):
    c = pymongo.MongoClient(MONGO_URL)
    try:
        with pytest.raises(pymongo.errors.WriteError):
            c[MONGO_DB]["reports"].insert_one({"user_id": "u", "total_score": 999})
    finally:
        c.close()
