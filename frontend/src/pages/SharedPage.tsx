import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { getSharedReport, type SharedReport } from '$lib/api';
import ReportView from '$lib/components/report/ReportView';

export default function SharedPage() {
  const { token = '' } = useParams();
  const [data, setData] = useState<SharedReport | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    getSharedReport(token)
      .then((d) => alive && setData(d))
      .catch((e) => alive && setError(e instanceof Error ? e.message : 'This link is invalid or has expired'));
    return () => {
      alive = false;
    };
  }, [token]);

  if (error) {
    return (
      <div className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center px-4 py-20 text-center">
        <p className="font-display text-2xl font-semibold text-spotcore-text">Link unavailable</p>
        <p className="mt-2 text-sm text-spotcore-text-lead">{error}. Ask the sender for a fresh link.</p>
        <Link to="/analyze" className="geo-btn-primary mx-auto mt-6 inline-flex">Run your own analysis</Link>
      </div>
    );
  }
  if (!data) return <div className="mx-auto w-full max-w-6xl flex-1 px-4 pt-10" role="status" aria-label="Loading report"><div className="geo-skeleton h-64 !rounded-[20px]" /></div>;

  return (
    <>
      <div className="mx-auto max-w-6xl px-4 pt-6 md:px-6">
        <div className="flex flex-col gap-1 rounded-xl border border-[rgba(15,111,104,0.2)] bg-spotcore-accent-soft px-4 py-3 text-sm text-ink md:px-5">
          <p>
            <span className="mr-1.5 rounded bg-spotcore-accent px-1.5 py-0.5 font-mono text-[11px] text-white">Shared</span>
            {data.notice}
          </p>
          <p className="text-xs text-spotcore-text-muted">
            Snapshot from {new Date(data.shared_at).toLocaleDateString()} · link expires {new Date(data.expires_at).toLocaleDateString()}
          </p>
        </div>
      </div>
      <ReportView result={data.result} businessType={data.business_type} onAnalyzeAnother={() => (window.location.href = '/analyze')} secondaryLabel={null} onSecondary={null} />
    </>
  );
}
