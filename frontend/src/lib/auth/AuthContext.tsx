import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import {
  baseUrl,
  currentUser,
  hasStoredSession,
  readError,
  refreshSession,
  setSession,
  subscribeSession,
  type SessionUser,
  type TokenResponse,
} from '$lib/http';

type AuthState = {
  user: SessionUser | null;
  /** False until the stored session (if any) has been restored. */
  ready: boolean;
  /** Whether the API has accounts enabled; the UI hides sign-in when it does not. */
  available: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, displayName: string) => Promise<void>;
  logout: () => Promise<void>;
};

const Ctx = createContext<AuthState | null>(null);

async function postAuth(path: string, body: unknown, fallback: string): Promise<TokenResponse> {
  const res = await fetch(`${baseUrl()}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    if (res.status === 429) throw new Error('Too many attempts. Please wait a few minutes and try again.');
    throw new Error(await readError(res, fallback));
  }
  return res.json() as Promise<TokenResponse>;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<SessionUser | null>(currentUser());
  const [ready, setReady] = useState(!hasStoredSession());
  const [available, setAvailable] = useState(false);

  useEffect(() => subscribeSession(() => setUser(currentUser())), []);

  useEffect(() => {
    let alive = true;
    fetch(`${baseUrl()}/health/ready`)
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => alive && setAvailable(Boolean(j?.auth)))
      .catch(() => alive && setAvailable(false));
    if (hasStoredSession()) {
      refreshSession().finally(() => alive && setReady(true));
    }
    return () => {
      alive = false;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    setSession(await postAuth('/auth/login', { email, password }, 'Sign in failed'));
  }, []);

  const register = useCallback(async (email: string, password: string, displayName: string) => {
    setSession(
      await postAuth('/auth/register', { email, password, display_name: displayName || null }, 'Could not create account'),
    );
  }, []);

  const logout = useCallback(async () => {
    const token = localStorage.getItem('spotcore:refresh:v1');
    setSession(null);
    if (token) {
      // Revoke server-side too; failure here must not block signing out locally.
      await fetch(`${baseUrl()}/auth/logout`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: token }),
      }).catch(() => undefined);
    }
  }, []);

  const value = useMemo(
    () => ({ user, ready, available, login, register, logout }),
    [user, ready, available, login, register, logout],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error('useAuth must be used inside <AuthProvider>');
  return v;
}
