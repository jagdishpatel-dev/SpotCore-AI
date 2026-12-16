/**
 * HTTP client with transparent auth.
 *
 * - The access token (15 min) lives only in memory; the refresh token is in localStorage.
 * - On a 401 the client refreshes once (single-flight, cross-tab locked) and retries.
 * - If refresh fails, the stale token is dropped and the call is retried anonymously, so
 *   analysis keeps working for signed-out users.
 *
 * Trade-off: a refresh token in localStorage is readable by any XSS. The stricter option is
 * an httpOnly SameSite cookie, which needs the API and SPA on one site; noted as the next step.
 */

export type SessionUser = {
  id: string;
  email: string;
  display_name: string | null;
  role: 'user' | 'admin';
  created_at: string;
};

export type TokenResponse = {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: SessionUser;
};

const REFRESH_KEY = 'spotcore:refresh:v1';

export function baseUrl(): string {
  const env = import.meta.env.VITE_API_BASE_URL as string | undefined;
  if (env && env.length > 0) return env.replace(/\/$/, '');
  if (import.meta.env.DEV) return '/api';
  return 'http://127.0.0.1:8000';
}

let accessToken: string | null = null;
let user: SessionUser | null = null;
let refreshInFlight: Promise<boolean> | null = null;
const listeners = new Set<() => void>();

function emit() {
  listeners.forEach((l) => l());
}

export function subscribeSession(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function currentUser(): SessionUser | null {
  return user;
}

export function hasStoredSession(): boolean {
  try {
    return Boolean(localStorage.getItem(REFRESH_KEY));
  } catch {
    return false;
  }
}

export function setSession(t: TokenResponse | null): void {
  accessToken = t?.access_token ?? null;
  user = t?.user ?? null;
  try {
    if (t) localStorage.setItem(REFRESH_KEY, t.refresh_token);
    else localStorage.removeItem(REFRESH_KEY);
  } catch {
    /* storage unavailable: session lasts until reload */
  }
  emit();
}

async function doRefresh(): Promise<boolean> {
  let token: string | null = null;
  try {
    token = localStorage.getItem(REFRESH_KEY);
  } catch {
    /* ignore */
  }
  if (!token) return false;
  try {
    const res = await fetch(`${baseUrl()}/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: token }),
    });
    if (!res.ok) {
      if (res.status === 401) setSession(null);
      return false;
    }
    setSession((await res.json()) as TokenResponse);
    return true;
  } catch {
    return false; // network error: keep the stored token for a later retry
  }
}

/** Single-flight in this tab; navigator.locks serializes across tabs, which matters
 *  because refresh tokens are single-use (a racing second tab would look like token theft). */
export function refreshSession(): Promise<boolean> {
  if (!refreshInFlight) {
    const run = () => doRefresh();
    const p = typeof navigator !== 'undefined' && 'locks' in navigator
      ? navigator.locks.request('spotcore-refresh', run)
      : run();
    refreshInFlight = Promise.resolve(p).finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const send = () => {
    const headers = new Headers(init.headers);
    if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`);
    return fetch(`${baseUrl()}${path}`, { ...init, headers });
  };
  let res = await send();
  if (res.status === 401 && !path.startsWith('/auth/') && (accessToken || hasStoredSession())) {
    await refreshSession();
    res = await send(); // after a failed refresh the token is cleared, so this goes out anonymous
  }
  return res;
}

export async function readError(res: Response, fallback: string): Promise<string> {
  try {
    const body = await res.json();
    const d = body?.detail;
    if (typeof d === 'string') return d;
    if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg).replace(/^Value error, /, '');
  } catch {
    /* not JSON */
  }
  return `${fallback} (${res.status})`;
}
