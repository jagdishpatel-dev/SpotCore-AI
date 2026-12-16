import { useCallback, useEffect, useState } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { useAuth } from '$lib/auth/AuthContext';
import {
  deleteReport,
  getInsights,
  getReport,
  getTimeline,
  listReports,
  type Insights,
  type ReportSummary,
  type Timeline,
} from '$lib/api';
import Sparkline from '$lib/components/report/Sparkline';
import { saveReportSession } from '$lib/reportSession';
import { cn } from '$lib/utils/cn';

const scoreTone = (s: number) => (s >= 70 ? 'bg-positive' : s >= 50 ? 'bg-warning' : 'bg-danger');
const fmtDate = (iso: string) =>
  new Date(iso).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-[20px] border border-spotcore-border bg-spotcore-surface p-5">
      <p className="font-mono text-xs text-spotcore-text-muted">{label}</p>
      <p className="mt-2 font-display text-4xl font-semibold tracking-tight text-spotcore-text">{value}</p>
      {hint && <p className="mt-1 text-xs text-spotcore-text-muted">{hint}</p>}
    </div>
  );
}

export default function HistoryPage() {
  const { user, ready, logout } = useAuth();
  const navigate = useNavigate();
  const [items, setItems] = useState<ReportSummary[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [insights, setInsights] = useState<Insights | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [openTimeline, setOpenTimeline] = useState<{ id: string; data: Timeline | null } | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async (after?: string | null) => {
    try {
      const page = await listReports(after);
      setItems((prev) => (after ? [...prev, ...page.items] : page.items));
      setCursor(page.next_cursor);
      if (!after) setInsights(await getInsights());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load your reports');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  if (ready && !user) return <Navigate to="/login" state={{ from: '/history' }} replace />;

  async function open(r: ReportSummary) {
    setBusyId(r.id);
    try {
      const full = await getReport(r.id);
      saveReportSession({ result: full.result, businessType: r.business_type, viewingSample: false });
      navigate('/report');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not open report');
    } finally {
      setBusyId(null);
    }
  }

  async function toggleTimeline(id: string) {
    if (openTimeline?.id === id) return setOpenTimeline(null);
    setOpenTimeline({ id, data: null });
    try {
      setOpenTimeline({ id, data: await getTimeline(id) });
    } catch (e) {
      setOpenTimeline(null);
      setError(e instanceof Error ? e.message : 'Could not load history');
    }
  }

  async function remove(r: ReportSummary) {
    if (!window.confirm(`Delete the ${r.business_type} report for ${r.label}? Any share link stops working.`)) return;
    setBusyId(r.id);
    try {
      await deleteReport(r.id);
      setItems((prev) => prev.filter((x) => x.id !== r.id));
      setInsights(await getInsights());
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not delete report');
    } finally {
      setBusyId(null);
    }
  }

  const maxCount = Math.max(1, ...(insights?.score_distribution.map((b) => b.count) ?? [1]));

  return (
    <div className="mx-auto w-full max-w-6xl flex-1 px-4 pb-20 pt-10 md:px-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="geo-label">Your workspace</p>
          <h1 className="geo-section-title !text-[2rem] md:!text-[2.5rem]">Report history</h1>
          <p className="mt-2 text-sm text-spotcore-text-muted">{user?.display_name || user?.email}</p>
        </div>
        <div className="flex gap-2">
          <Link to="/analyze" className="geo-btn-primary !h-10 !py-0">New analysis</Link>
          <button type="button" className="geo-btn-ghost !h-10 !py-0" onClick={() => void logout().then(() => navigate('/'))}>
            Sign out
          </button>
        </div>
      </div>

      {error && (
        <p role="alert" className="mt-6 rounded-xl border border-[rgba(180,65,47,0.24)] bg-[rgba(180,65,47,0.07)] px-4 py-3 text-sm text-danger">
          {error}
        </p>
      )}

      {insights && insights.total_reports > 0 && (
        <section className="mt-8 grid gap-4 md:grid-cols-4" aria-label="Summary">
          <Stat label="Reports saved" value={String(insights.total_reports)} />
          <Stat label="Average score" value={insights.avg_score?.toFixed(0) ?? '–'} />
          <Stat label="Best score" value={String(insights.best_score ?? '–')} hint={insights.top_locations[0]?.label} />
          <div className="rounded-[20px] border border-spotcore-border bg-spotcore-surface p-5">
            <p className="font-mono text-xs text-spotcore-text-muted">Score distribution</p>
            <div className="mt-3 flex h-14 items-end gap-1.5" role="img" aria-label={insights.score_distribution.map((b) => `${b.range}: ${b.count}`).join(', ')}>
              {insights.score_distribution.map((b) => (
                <div key={b.range} className="flex flex-1 flex-col items-center gap-1">
                  <div className="w-full rounded-sm bg-spotcore-accent opacity-80" style={{ height: `${Math.max(4, (b.count / maxCount) * 40)}px` }} />
                  <span className="font-mono text-[10px] text-spotcore-text-muted">{b.range.split('-')[0]}</span>
                </div>
              ))}
            </div>
          </div>
        </section>
      )}

      {insights && insights.by_business_type.length > 1 && (
        <section className="mt-4 rounded-[20px] border border-spotcore-border bg-spotcore-surface p-5" aria-label="By business type">
          <p className="font-mono text-xs text-spotcore-text-muted">Average score by business type</p>
          <ul className="mt-3 grid gap-x-8 gap-y-2 md:grid-cols-2">
            {insights.by_business_type.map((b) => (
              <li key={b.business_type} className="flex items-center gap-3 text-sm">
                <span className="w-32 shrink-0 truncate capitalize text-spotcore-text">{b.business_type}</span>
                <span className="h-1.5 flex-1 rounded-full bg-spotcore-surface-soft">
                  <span className={cn('block h-full rounded-full', scoreTone(b.avg_score))} style={{ width: `${b.avg_score}%` }} />
                </span>
                <span className="w-16 text-right font-mono text-xs text-spotcore-text-muted">{b.avg_score.toFixed(0)} · {b.count}×</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="mt-8" aria-label="Saved reports">
        {loading ? (
          <div className="space-y-3" role="status" aria-label="Loading reports">
            {[0, 1, 2].map((i) => <div key={i} className="geo-skeleton h-24 !rounded-[20px]" />)}
          </div>
        ) : items.length === 0 && !error ? (
          <div className="rounded-[20px] border border-dashed border-spotcore-border bg-spotcore-surface-soft p-10 text-center">
            <p className="font-display text-xl font-semibold text-spotcore-text">No saved reports yet</p>
            <p className="mx-auto mt-2 max-w-md text-sm text-spotcore-text-lead">
              Run an analysis while signed in and it will appear here, ready to reopen, share, or re-run later to see how the score moves.
            </p>
            <Link to="/analyze" className="geo-btn-primary mt-5 inline-flex">Analyze an address</Link>
          </div>
        ) : (
          <ul className="space-y-3">
            {items.map((r) => (
              <li key={r.id} className="rounded-[20px] border border-spotcore-border bg-spotcore-surface p-4 md:p-5">
                <div className="flex flex-wrap items-center gap-4">
                  <div className={cn('flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl font-display text-2xl font-semibold text-white', scoreTone(r.total_score))} aria-label={`Score ${r.total_score}`}>
                    {r.total_score}
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium text-spotcore-text">{r.label}</p>
                    <p className="truncate text-sm text-spotcore-text-muted">
                      <span className="capitalize">{r.business_type}</span> · {fmtDate(r.created_at)}
                      {r.shared && <span className="ml-2 rounded bg-spotcore-accent-soft px-1.5 py-0.5 font-mono text-[10px] text-spotcore-accent">shared</span>}
                    </p>
                    <p className="mt-0.5 truncate text-xs text-spotcore-text-muted">{r.address}</p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button type="button" className="geo-btn-primary !h-9 !py-0 !text-[13px]" disabled={busyId === r.id} onClick={() => void open(r)}>Open</button>
                    <button type="button" className="geo-btn-ghost !h-9 !py-0 !text-[13px]" aria-expanded={openTimeline?.id === r.id} onClick={() => void toggleTimeline(r.id)}>Score history</button>
                    <button type="button" className="geo-btn-ghost !h-9 !py-0 !text-[13px]" disabled={busyId === r.id} onClick={() => void remove(r)}>Delete</button>
                  </div>
                </div>

                {openTimeline?.id === r.id && (
                  <div className="mt-4 border-t border-spotcore-border pt-4">
                    {!openTimeline.data ? (
                      <div className="geo-skeleton h-14 w-64" />
                    ) : openTimeline.data.points.length < 2 ? (
                      <p className="text-sm text-spotcore-text-lead">
                        Only one analysis of this location so far. Run it again later (or with a different budget) and the score trend will appear here.
                      </p>
                    ) : (
                      <div className="flex flex-wrap items-center gap-6">
                        <Sparkline values={openTimeline.data.points.map((p) => p.total_score)} />
                        <div className="text-sm">
                          <p className="text-spotcore-text">
                            {openTimeline.data.points.length} analyses ·{' '}
                            <span className={cn('font-semibold', (openTimeline.data.net_change ?? 0) >= 0 ? 'text-positive' : 'text-danger')}>
                              {(openTimeline.data.net_change ?? 0) > 0 ? '+' : ''}{openTimeline.data.net_change} overall
                            </span>
                          </p>
                          <p className="mt-1 font-mono text-xs text-spotcore-text-muted">
                            {openTimeline.data.points.map((p) => p.total_score).join(' → ')}
                          </p>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        {cursor && (
          <div className="mt-6 text-center">
            <button type="button" className="geo-btn-ghost" onClick={() => void load(cursor)}>Load more</button>
          </div>
        )}
      </section>
    </div>
  );
}
