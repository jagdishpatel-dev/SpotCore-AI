import logging
import asyncio
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.db import mongo, postgres
from app.deps import Principal, optional_principal
from app.services.analysis_service import analyze_cached, analyze_for_user
from app.services.rate_limit import rate_limit

from app.models.schemas import (
    AddressSuggestResponse,
    AddressSuggestion,
    AnalyzeSiteRequest,
    AnalyzeSiteResponse,
    CompareSitesRequest,
    CompareSitesResponse,
)
from app.routers import admin as admin_router
from app.routers import auth as auth_router
from app.routers import reports as reports_router
from app.routers import trends as trends_router
from app.routers import zoning as zoning_router
from app.services import ai_consultant
from app.services.address_suggest import suggest_addresses

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.postgres_enabled:
        postgres.init_postgres(settings.database_url)
    if settings.mongo_enabled:
        mongo.init_mongo(settings.mongodb_url, settings.mongodb_db)
        try:
            await mongo.ensure_schema()
        except Exception as exc:  # the API still serves; persistence fails open
            logger.warning("MongoDB schema setup skipped: %s: %s", type(exc).__name__, str(exc)[:160])
    if settings.database_url and not settings.auth_enabled:
        logger.warning("DATABASE_URL is set but JWT_SECRET is missing or shorter than 32 chars: auth disabled")
    yield
    await mongo.close_mongo()
    await postgres.close_postgres()


app = FastAPI(title="SpotCore AI API", version="0.2.0", lifespan=lifespan)
app.include_router(auth_router.router)
app.include_router(reports_router.router)
app.include_router(reports_router.public_router)
app.include_router(admin_router.router)
app.include_router(trends_router.router)
app.include_router(zoning_router.router)

_origins = settings.cors_origin_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    # Credentials with a wildcard origin is invalid and unsafe; tokens travel in the
    # Authorization header anyway, so only enable it for an explicit allow-list.
    allow_credentials=_origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "Retry-After"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Correlate logs and client errors: honor an inbound X-Request-ID or mint one."""
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    start = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = rid
    logger.info(
        "request",
        extra={"event": "http.request", "request_id": rid, "method": request.method,
               "path": request.url.path, "status": response.status_code,
               "ms": round((time.perf_counter() - start) * 1000)},
    )
    return response


@app.get("/health")
async def health():
    return {"status": "ok", "service": "spotcore-ai"}


@app.get("/health/ready")
async def ready():
    """Dependency status. A disabled store is not a failure; a configured-but-down one is."""
    async def state(configured: bool, ping) -> str:
        if not configured:
            return "disabled"
        return "ok" if await ping() else "down"

    pg = await state(settings.postgres_enabled, postgres.ping_postgres)
    mg = await state(settings.mongo_enabled, mongo.ping_mongo)
    status = "ok" if "down" not in (pg, mg) else "degraded"
    return {"status": status, "postgres": pg, "mongo": mg, "auth": settings.auth_enabled}


@app.get("/suggest-address", response_model=AddressSuggestResponse)
async def get_suggest_address(
    q: str = Query(..., min_length=1, max_length=280),
    limit: int = Query(6, ge=1, le=10),
) -> AddressSuggestResponse:
    rows = await suggest_addresses(q.strip(), limit)
    return AddressSuggestResponse(
        suggestions=[AddressSuggestion(**r) for r in rows],
        source="photon",
    )


@app.post(
    "/analyze-site",
    response_model=AnalyzeSiteResponse,
    dependencies=[Depends(rate_limit("analyze", lambda: settings.rate_limit_analyze_per_hour, 3600, by_user=True))],
)
async def post_analyze_site(
    body: AnalyzeSiteRequest, principal: Principal | None = Depends(optional_principal)
) -> AnalyzeSiteResponse:
    """Anonymous callers get an analysis; signed-in callers also get it saved to their history."""
    return await analyze_for_user(body, principal)


@app.post("/compare-sites", response_model=CompareSitesResponse)
async def post_compare_sites(body: CompareSitesRequest) -> CompareSitesResponse:
    # Run both analyses concurrently for speed
    site_a_task = analyze_cached(body.address_a, body.business_type, body.budget, body.radius_m)
    site_b_task = analyze_cached(body.address_b, body.business_type, body.budget, body.radius_m)
    
    site_a, site_b = await asyncio.gather(site_a_task, site_b_task)
    
    # Determine winner by total score
    winner_address = site_a.location.label if site_a.total_score >= site_b.total_score else site_b.location.label
    
    # Get AI-driven reason for the win
    reason = await ai_consultant.get_comparison_insight(site_a, site_b, body.business_type)
    
    return CompareSitesResponse(
        site_a=site_a,
        site_b=site_b,
        comparison_winner=winner_address,
        winner_reason=reason
    )
