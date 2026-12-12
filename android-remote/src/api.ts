// NUI.os's API for this app: sign-in with a token (server/deck/app_tokens.py), then the remote's calls
// (server/deck/remote.py, /api/nowplaying/). The phone talks to NUI.os on the PC, never to the deck.

export type Key = { id: number; label: string; action: string; img: string } | null;
export type Page = { index: number; name: string; keys: Key[] };
export type State = {
  device: { id: number; name: string; firmware?: string | null } | null;
  lock: { locked: boolean; user: string | null; deck_online: boolean };
  you: string;
  pages: Page[];
};
export type NowPlaying = { title?: string; artist?: string; app?: string; playing?: boolean; art?: string };

export class SignedOut extends Error {}

const TIMEOUT_MS = 8000;

/** "192.168.1.10:8000" -> "http://192.168.1.10:8000" (no slash at the end). */
export function normalizeServer(text: string): string {
  let s = text.trim().replace(/\/+$/, '');
  if (s && !/^https?:\/\//i.test(s)) s = 'http://' + s;
  return s;
}

async function call<T>(server: string, path: string, token: string | null, body?: object): Promise<T> {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (token) headers.Authorization = `Token ${token}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  let r: Response;
  try {
    r = await fetch(server + path, {
      method: body === undefined ? 'GET' : 'POST',
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: ctl.signal,
      credentials: 'omit',                    // the token only: never a cookie
    });
  } catch {
    throw new Error(`Can't reach NUI.os at ${server}: is the PC on, and this phone on its WiFi?`);
  } finally {
    clearTimeout(timer);
  }
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && token) throw new SignedOut(data.error || 'Sign in again');
  if (!r.ok) throw new Error(data.error || data.detail || `NUI.os answered ${r.status}`);
  return data as T;
}

export async function signIn(server: string, username: string, password: string, device: string) {
  return call<{ token: string; user: string; version: string }>(server, '/api/app/login/', null,
    { username, password, device });
}

export class Api {
  constructor(readonly server: string, readonly token: string) {}

  /** Headers for <Image> sources (key pictures, the cover). */
  get imageHeaders() {
    return { Authorization: `Token ${this.token}` };
  }
  url(path: string) {
    return this.server + path;
  }

  me() { return call<{ user: string; version: string }>(this.server, '/api/app/', this.token); }
  state() { return call<State>(this.server, '/api/remote/', this.token); }
  press(page: number, index: number) { return call(this.server, '/api/remote/press/', this.token, { page, index }); }
  showPage(page: number) { return call(this.server, '/api/remote/page/', this.token, { page }); }
  brightness(value: number) { return call(this.server, '/api/remote/brightness/', this.token, { value }); }
  nowPlaying() { return call<NowPlaying>(this.server, '/api/nowplaying/', this.token); }
  control(command: 'play_pause' | 'next' | 'previous') {
    return call(this.server, '/api/nowplaying/control/', this.token, { command });
  }
  signOut() { return call(this.server, '/api/app/logout/', this.token, {}).catch(() => undefined); }
}
