import { useState, type FormEvent } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '$lib/auth/AuthContext';

const inputCls =
  'w-full rounded-xl border border-spotcore-border bg-spotcore-surface px-3.5 py-2.5 text-[15px] text-spotcore-text outline-none transition placeholder:text-spotcore-text-muted placeholder:opacity-70 focus:border-spotcore-accent focus:ring-2 focus:ring-[rgba(var(--gs-accent-rgb),0.16)]';

export default function LoginPage() {
  const { user, ready, available, login, register } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? '/history';
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (ready && user) return <Navigate to={from} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === 'login') await login(email, password);
      else await register(email, password, name);
      navigate(from, { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center px-4 py-16">
      <p className="geo-label">{mode === 'login' ? 'Welcome back' : 'Create your workspace'}</p>
      <h1 className="geo-section-title !text-[2rem] md:!text-[2.25rem]">
        {mode === 'login' ? 'Sign in to SpotCore' : 'Save every analysis'}
      </h1>
      <p className="mt-3 text-[15px] leading-relaxed text-spotcore-text-lead">
        Signed-in analyses are saved to your history, so you can reopen a report, share a read-only link,
        and see how a location&rsquo;s score changes over time.
      </p>

      {!available && ready ? (
        <p className="mt-6 rounded-xl border border-spotcore-border bg-spotcore-surface-soft p-4 text-sm text-spotcore-text-lead" role="status">
          Accounts aren&rsquo;t enabled on this server. You can still{' '}
          <Link to="/analyze" className="font-semibold underline underline-offset-2">run an analysis</Link> without signing in.
        </p>
      ) : (
        <form onSubmit={submit} className="mt-8 flex flex-col gap-4 rounded-[20px] border border-spotcore-border bg-spotcore-surface p-6 shadow-card">
          {mode === 'register' && (
            <label className="flex flex-col gap-1.5 text-sm font-medium text-spotcore-text">
              Name <span className="font-normal text-spotcore-text-muted">(optional)</span>
              <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" maxLength={120} />
            </label>
          )}
          <label className="flex flex-col gap-1.5 text-sm font-medium text-spotcore-text">
            Email
            <input className={inputCls} type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
          </label>
          <label className="flex flex-col gap-1.5 text-sm font-medium text-spotcore-text">
            Password
            <input
              className={inputCls}
              type="password"
              required
              minLength={mode === 'register' ? 10 : 1}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
            />
            {mode === 'register' && <span className="text-xs font-normal text-spotcore-text-muted">At least 10 characters.</span>}
          </label>

          {error && (
            <p role="alert" className="rounded-lg border border-[rgba(180,65,47,0.24)] bg-[rgba(180,65,47,0.07)] px-3 py-2 text-sm text-danger">
              {error}
            </p>
          )}

          <button type="submit" disabled={busy} className="geo-btn-primary justify-center">
            {busy ? 'One moment…' : mode === 'login' ? 'Sign in' : 'Create account'}
          </button>
          <button
            type="button"
            className="text-sm text-spotcore-text-muted underline-offset-2 hover:text-spotcore-text hover:underline"
            onClick={() => {
              setMode(mode === 'login' ? 'register' : 'login');
              setError(null);
            }}
          >
            {mode === 'login' ? 'New here? Create an account' : 'Already have an account? Sign in'}
          </button>
        </form>
      )}
    </div>
  );
}
