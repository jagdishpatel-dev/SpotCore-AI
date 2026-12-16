"""Analysis orchestration: cache lookup -> live analysis -> save to the user's history."""

from __future__ import annotations

from datetime import datetime, timezone

from app.config import settings
from app.deps import Principal
from app.models.schemas import AnalyzeSiteRequest, AnalyzeSiteResponse
from app.observability.pipeline_events import log_event
from app.services import report_store
from app.services.analyze_site import analyze_site


async def analyze_cached(address: str, business_type: str, budget: float | None, radius_m: int | None) -> AnalyzeSiteResponse:
    radius = radius_m if radius_m is not None else settings.overpass_radius_m
    key = report_store.cache_key(address, business_type, budget, radius)

    if (hit := await report_store.cache_get(key)) is not None:
        log_event("analyze_site.cache_hit", business_type=business_type)
        return hit

    result = await analyze_site(address, business_type, budget, radius_m)
    # Freshness stamp on every result: when the underlying data was actually fetched.
    result.data_sources.setdefault("analyzed_at", datetime.now(timezone.utc).isoformat())
    if report_store.is_cacheable(result):
        await report_store.cache_put(key, result)
    return result


async def analyze_for_user(body: AnalyzeSiteRequest, principal: Principal | None) -> AnalyzeSiteResponse:
    result = await analyze_cached(body.address, body.business_type, body.budget, body.radius_m)
    if principal is not None:
        result = result.model_copy(deep=True)
        result.report_id = await report_store.save_report(principal.user_id, body, result)
    return result
