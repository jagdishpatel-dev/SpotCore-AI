import type {
  AddressSuggestResponse,
  AnalyzeSiteResponse,
  CompareSitesResponse,
  TrendsKeywordsResponse,
  TrendsTimeframe,
  ZoningAnswerResponse,
  ZoningMapResponse,
} from './types';

import { apiFetch, baseUrl, readError } from './http';

export async function suggestAddress(
  q: string,
  limit = 8,
  signal?: AbortSignal,
): Promise<AddressSuggestResponse> {
  const params = new URLSearchParams({ q, limit: String(limit) });
  const res = await fetch(`${baseUrl()}/suggest-address?${params.toString()}`, {
    method: 'GET',
    signal,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `Suggest failed (${res.status})`);
  }
  return res.json() as Promise<AddressSuggestResponse>;
}

export async function analyzeSite(payload: {
  address: string;
  business_type: string;
  budget?: number | null;
  radius_m?: number | null;
}): Promise<AnalyzeSiteResponse> {
  const res = await apiFetch('/analyze-site', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      address: payload.address,
      business_type: payload.business_type,
      budget: payload.budget ?? null,
      radius_m: payload.radius_m ?? null,
    }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `Request failed (${res.status})`);
  }
  return res.json() as Promise<AnalyzeSiteResponse>;
}

export async function analyzeCompare(payload: {
  address_a: string;
  address_b: string;
  business_type: string;
  budget?: number | null;
  radius_m?: number | null;
}): Promise<CompareSitesResponse> {
  const res = await apiFetch('/compare-sites', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      address_a: payload.address_a,
      address_b: payload.address_b,
      business_type: payload.business_type,
      budget: payload.budget ?? null,
      radius_m: payload.radius_m ?? null,
    }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `Comparison failed (${res.status})`);
  }
  return res.json() as Promise<CompareSitesResponse>;
}

export async function trendsAreaDemand(payload: {
  address: string;
  keywords: string[];
  timeframe?: TrendsTimeframe;
}): Promise<TrendsKeywordsResponse> {
  const res = await fetch(`${baseUrl()}/trends-area-demand`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      address: payload.address,
      keywords: payload.keywords,
      timeframe: payload.timeframe ?? 'today 3-m',
    }),
  });
  if (!res.ok) {
    let msg = await res.text();
    try {
      const j = JSON.parse(msg) as { detail?: unknown };
      if (typeof j.detail === 'string') msg = j.detail;
      else if (Array.isArray(j.detail)) msg = JSON.stringify(j.detail);
    } catch {
      /* keep text */
    }
    throw new Error(msg || `Trends request failed (${res.status})`);
  }
  return res.json() as Promise<TrendsKeywordsResponse>;
}

async function parseErrorDetail(res: Response, fallback: string): Promise<string> {
  let msg = await res.text();
  try {
    const j = JSON.parse(msg) as { detail?: unknown };
    if (typeof j.detail === 'string') msg = j.detail;
    else if (Array.isArray(j.detail)) msg = JSON.stringify(j.detail);
  } catch {
    /* keep text */
  }
  return msg || fallback;
}

export async function zoningAsk(payload: {
  question: string;
  jurisdiction?: string;
  zoning_district?: string | null;
  address?: string | null;
  lat?: number | null;
  lon?: number | null;
}): Promise<ZoningAnswerResponse> {
  const res = await apiFetch('/zoning-ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      question: payload.question,
      jurisdiction: payload.jurisdiction ?? 'austin_tx',
      zoning_district: payload.zoning_district ?? null,
      address: payload.address ?? null,
      lat: payload.lat ?? null,
      lon: payload.lon ?? null,
    }),
  });
  if (!res.ok) {
    throw new Error(await parseErrorDetail(res, `Zoning question failed (${res.status})`));
  }
  return res.json() as Promise<ZoningAnswerResponse>;
}

export async function zoningMap(payload: {
  lat: number;
  lon: number;
  radius_m?: number;
  business_type?: string | null;
  jurisdiction?: string;
}): Promise<ZoningMapResponse> {
  const res = await fetch(`${baseUrl()}/zoning-map`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      lat: payload.lat,
      lon: payload.lon,
      radius_m: payload.radius_m ?? 500,
      business_type: payload.business_type ?? null,
      jurisdiction: payload.jurisdiction ?? 'austin_tx',
    }),
  });
  if (!res.ok) {
    throw new Error(await parseErrorDetail(res, `Zoning map request failed (${res.status})`));
  }
  return res.json() as Promise<ZoningMapResponse>;
}

// ---------------------------------------------------------------- saved reports

export interface ReportSummary {
  id: string;
  created_at: string;
  analyzed_at: string | null;
  label: string;
  address: string;
  business_type: string;
  total_score: number;
  recommendation: string;
  scores: { demand: number; competition: number; accessibility: number; demographic_fit: number; cost_fit: number | null };
  shared: boolean;
}

export interface ReportList {
  items: ReportSummary[];
  next_cursor: string | null;
}

export interface TimelinePoint {
  report_id: string;
  created_at: string;
  total_score: number;
  delta_vs_previous: number | null;
}

export interface Timeline {
  label: string;
  business_type: string;
  points: TimelinePoint[];
  net_change: number | null;
}

export interface Insights {
  total_reports: number;
  avg_score: number | null;
  best_score: number | null;
  by_business_type: { business_type: string; count: number; avg_score: number }[];
  score_distribution: { range: string; count: number }[];
  top_locations: { report_id: string; label: string; business_type: string; total_score: number }[];
}

export interface SharedReport {
  label: string;
  business_type: string;
  shared_at: string;
  expires_at: string;
  result: AnalyzeSiteResponse;
  notice: string;
}

async function getJson<T>(path: string, fallback: string, init?: RequestInit): Promise<T> {
  const res = await apiFetch(path, init);
  if (!res.ok) throw new Error(await readError(res, fallback));
  return res.json() as Promise<T>;
}

export const listReports = (cursor?: string | null) =>
  getJson<ReportList>(`/reports?limit=10${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`, 'Could not load reports');

export const getInsights = () => getJson<Insights>('/reports/insights', 'Could not load insights');

export const getReport = (id: string) =>
  getJson<{ summary: ReportSummary; result: AnalyzeSiteResponse }>(`/reports/${id}`, 'Could not open report');

export const getTimeline = (id: string) => getJson<Timeline>(`/reports/${id}/timeline`, 'Could not load history');

export async function deleteReport(id: string): Promise<void> {
  const res = await apiFetch(`/reports/${id}`, { method: 'DELETE' });
  if (!res.ok) throw new Error(await readError(res, 'Could not delete report'));
}

export const createShareLink = (id: string) =>
  getJson<{ token: string; path: string; expires_at: string }>(`/reports/${id}/share`, 'Could not create link', {
    method: 'POST',
  });

export async function revokeShareLink(id: string): Promise<void> {
  const res = await apiFetch(`/reports/${id}/share`, { method: 'DELETE' });
  if (!res.ok) throw new Error(await readError(res, 'Could not revoke link'));
}

export const getSharedReport = (token: string) =>
  getJson<SharedReport>(`/shared/${encodeURIComponent(token)}`, 'This link is invalid or has expired');
