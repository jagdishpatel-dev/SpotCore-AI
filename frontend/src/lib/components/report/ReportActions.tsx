import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '$lib/auth/AuthContext';
import { createShareLink, revokeShareLink } from '$lib/api';

/** Save/share strip above a live report. Says plainly whether this report was saved. */
export default function ReportActions({ reportId }: { reportId: string | null | undefined }) {
  const { user, ready, available } = useAuth();
  const [url, setUrl] = useState<string | null>(null);
  const [expires, setExpires] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  if (!ready || !available) return null;

  const shell = 'mx-auto max-w-6xl px-4 pt-6 md:px-6';
  const box = 'flex flex-col gap-3 rounded-xl border border-spotcore-border bg-spotcore-surface px-4 py-3 text-sm md:flex-row md:items-center md:justify-between md:px-5';

  if (!user) {
    return (
      <div className={shell}>
        <div className={box}>
          <p className="text-spotcore-text-lead">Sign in to save reports, share a read-only link, and track how this location&rsquo;s score changes.</p>
          <Link to="/login" state={{ from: '/history' }} className="geo-btn-ghost shrink-0 !px-3.5 !py-1.5 !text-xs">Sign in</Link>
        </div>
      </div>
    );
  }

  if (!reportId) {
    return (
      <div className={shell}>
        <p className={box} role="status">
          This analysis was not saved because report storage is unavailable right now. Run it again to save it.
        </p>
      </div>
    );
  }

  async function share() {
    setBusy(true);
    setNote(null);
    try {
      const link = await createShareLink(reportId as string);
      setUrl(`${window.location.origin}/shared/${link.token}`);
      setExpires(new Date(link.expires_at).toLocaleDateString());
    } catch (e) {
      setNote(e instanceof Error ? e.message : 'Could not create link');
    } finally {
      setBusy(false);
    }
  }

  async function revoke() {
    setBusy(true);
    try {
      await revokeShareLink(reportId as string);
      setUrl(null);
      setNote('Link revoked.');
    } catch (e) {
      setNote(e instanceof Error ? e.message : 'Could not revoke link');
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    if (!url) return;
    try {
      await navigator.clipboard.writeText(url);
      setNote('Copied to clipboard.');
    } catch {
      setNote('Select the link and copy it manually.');
    }
  }

  return (
    <div className={shell}>
      <div className={box}>
        <p className="text-spotcore-text-lead">
          <span className="mr-1.5 rounded bg-spotcore-accent px-1.5 py-0.5 font-mono text-[11px] text-white">Saved</span>
          Added to your <Link to="/history" className="font-semibold text-spotcore-text underline underline-offset-2">report history</Link>.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          {url ? (
            <>
              <input readOnly value={url} onFocus={(e) => e.currentTarget.select()} aria-label="Share link" className="w-64 rounded-lg border border-spotcore-border bg-spotcore-surface-soft px-2.5 py-1.5 font-mono text-xs" />
              <button type="button" className="geo-btn-primary !px-3.5 !py-1.5 !text-xs" onClick={() => void copy()}>Copy</button>
              <button type="button" className="geo-btn-ghost !px-3.5 !py-1.5 !text-xs" disabled={busy} onClick={() => void revoke()}>Revoke</button>
              {expires && <span className="text-xs text-spotcore-text-muted">expires {expires}</span>}
            </>
          ) : (
            <button type="button" className="geo-btn-ghost !px-3.5 !py-1.5 !text-xs" disabled={busy} onClick={() => void share()}>
              {busy ? 'Creating…' : 'Create share link'}
            </button>
          )}
          {note && <span className="text-xs text-spotcore-text-muted" role="status">{note}</span>}
        </div>
      </div>
    </div>
  );
}
