from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.schemas import AnalyzeSiteResponse, ScoreBreakdown


class ReportSummary(BaseModel):
    id: str
    created_at: datetime
    analyzed_at: datetime | None = Field(default=None, description="When the underlying data was fetched (may precede created_at on a cache hit).")
    label: str
    address: str
    business_type: str
    total_score: int
    recommendation: str
    scores: ScoreBreakdown
    shared: bool = False


class ReportList(BaseModel):
    items: list[ReportSummary]
    next_cursor: str | None = None


class ReportDetail(BaseModel):
    summary: ReportSummary
    result: AnalyzeSiteResponse


class TimelinePoint(BaseModel):
    report_id: str
    created_at: datetime
    total_score: int
    scores: ScoreBreakdown
    delta_vs_previous: int | None = None


class Timeline(BaseModel):
    label: str
    business_type: str
    points: list[TimelinePoint]
    net_change: int | None = Field(default=None, description="Last score minus first score; None with fewer than 2 points.")


class BusinessTypeStat(BaseModel):
    business_type: str
    count: int
    avg_score: float


class ScoreBucket(BaseModel):
    range: str
    count: int


class TopLocation(BaseModel):
    report_id: str
    label: str
    business_type: str
    total_score: int


class Insights(BaseModel):
    total_reports: int
    avg_score: float | None
    best_score: int | None
    by_business_type: list[BusinessTypeStat]
    score_distribution: list[ScoreBucket]
    top_locations: list[TopLocation]


class ShareRequest(BaseModel):
    expires_in_days: int | None = Field(default=None, ge=1, le=30)


class ShareOut(BaseModel):
    token: str
    path: str
    expires_at: datetime


class SharedReport(BaseModel):
    label: str
    business_type: str
    shared_at: datetime
    expires_at: datetime
    result: AnalyzeSiteResponse
    notice: str = (
        "Read-only snapshot shared by a SpotCore user. Preliminary decision support, not legal or financial advice."
    )


class ZoningAuditEntry(BaseModel):
    id: str
    ts: datetime
    user_id: str | None
    jurisdiction: str
    question: str
    address: str | None
    status: str
    status_reason: str
    zoning_code: str | None
    matched_use: str | None
    table_value: str | None
    citations: list[str]
    district_source: str
    latency_ms: int


class ZoningAuditList(BaseModel):
    items: list[ZoningAuditEntry]
    next_cursor: str | None = None
