// NUI.os's API for this app: sign-in with a token (server/deck/app_tokens.py), then the remote's calls
// (server/deck/remote.py, remote_deck.py, /api/nowplaying/). The phone talks to NUI.os on the PC, never to the deck.

export type Key = { id: number; label: string; action: string; img: string } | null;
export type Page = { index: number; name: string; keys: Key[] };
export type Bar = { bt: boolean; rssi: number | null; sd: boolean; apps: '' | 'D' | 'P' | 'B'; music: boolean };
export type State = {
  device: {
    id: number; name: string; theme: number; optimize: boolean; firmware?: string | null;
    // NUI.os 10.2 and later (an older one answers without them)
    icons_only?: boolean; wallpaper?: string; idle_minutes?: number; player_minutes?: number;
  } | null;
  lock: { locked: boolean; user: string | null; deck_online: boolean };
  bar?: Bar;
  you: string;
  pages: Page[];
};
// the deck's other screens (server/deck/remote_deck.py)
export type DeckInfo = {
  online: boolean; firmware: string | null;
  system?: string | null;                      // what NUI.os runs on: "Windows 11" (an older NUI.os doesn't say)
  cpu: { model: string | null; revision: number | null; mhz: number | null; cores: number | null; uptime_s: number | null };
  memory: { heap_total: number | null; heap_free: number | null };
  storage: { flash_size: number | null; app_used: number | null; app_total: number | null; fs_used: number | null; fs_total: number | null };
  sd: { present: boolean | null; formatted: boolean | null; ndeck: boolean | null; type: string | null; fs: string | null;
        size: number | null; total: number | null; used: number | null; job: string | null };
  wifi: { connected: boolean | null; rssi: number | null; ip: string | null; hostname: string | null; setup_ap_active: boolean | null };
  bluetooth: { connected: boolean | null; paired: number | null };
  deck: { brightness: number | null; rotation: number | null; pages: number | null };
};
export type Stock = { s: string; p: number; c: number; b: number; cur: string; pts: number[] };
export type Clock = {
  city: string; located: boolean; fahrenheit: boolean;
  weather: { temp: number; feels: number; hum: number; wind: number; code: number; day: boolean;
             days: { t: number; code: number; hi: number; lo: number }[] } | null;
  stocks_on: boolean; stocks: Stock[]; music_on: boolean; claude_on: boolean; matrix_s: number;
  position: { lat: number; lon: number; map: number } | null; wallpaper: string;
  photos?: { mode: 0 | 1 | 2; seconds: number; effect?: number; ids: string[] };       // 1: in turn with the clock, 2: photos only
};
export type Claude = {
  ok: number; act: number; bt: number; bl: number; br: string; td: number; to: number; tn: number; ts: number; m: string;
  dt: number; dc: number | null; wt: number; wc: number | null; mt: number; mc: number | null;
  gb: number; gbt: number; gbk: number; gbr: string; gbl: number;
  gd: number; gdt: number; gdk: number; gdr: string; gdl: number;
  gw: number; gwt: number; gwk: number; gwr: string; gwl: number;
  cm: string; cf: string; pl: string; pa: number; pu: string;
};
export type Monitor = {
  ok: number; n: string; os?: string; c?: number; r?: number; d?: number; b?: number; bc?: number; pu?: number; pr?: number;
  h?: number[]; m?: number[]; nd?: number[]; nu?: number[]; dh: number[]; dr?: number[]; online: boolean;   // series: -1 is a gap
  deck: { heap: number | null; wifi: number | null; rssi: number | null; temp: number | null; flash: number | null;
          uptime: number | null; ble: boolean; firmware: string } | null;
};
export type Track = {
  ok: boolean; error?: string; title?: string; artist?: string; album?: string; app?: string; src?: string; playing?: boolean;
  art?: string; position?: number; duration?: number; tint?: string | null;
};
export type Screen = 'clock' | 'player' | 'claude' | 'monitor';
export type Setting = { theme: number } | { icons_only: boolean } | { optimize: boolean };
export type Command = 'play_pause' | 'next' | 'previous' | 'volume_up' | 'volume_down';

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
  if (r.status === 404 && !data.error) throw new Error('This NUI.os is older than the app: update it on the PC');
  if (!r.ok) throw new Error(data.error || data.detail || `NUI.os answered ${r.status}`);
  return data as T;
}

export async function signIn(server: string, username: string, password: string, device: string) {
  return call<{ token: string; user: string; version: string }>(server, '/api/app/login/', null,
    { username, password, device });
}

export class Api {
  constructor(readonly server: string, readonly token: string) {}

  /** An <Image> source of NUI.os (key pictures, the cover, wallpapers, the map). */
  image(path: string) {
    return { uri: this.server + path, headers: this.imageHeaders };
  }
  /** Headers for <Image> sources. */
  get imageHeaders() {
    return { Authorization: `Token ${this.token}` };
  }

  me() { return call<{ user: string; version: string }>(this.server, '/api/app/', this.token); }
  state() { return call<State>(this.server, '/api/remote/', this.token); }
  press(page: number, index: number) { return call(this.server, '/api/remote/press/', this.token, { page, index }); }
  showPage(page: number) { return call(this.server, '/api/remote/page/', this.token, { page }); }
  brightness(value: number) { return call(this.server, '/api/remote/brightness/', this.token, { value }); }
  deck() { return call<DeckInfo>(this.server, '/api/remote/deck/', this.token); }
  clock() { return call<Clock>(this.server, '/api/remote/clock/', this.token); }
  claude() { return call<Claude>(this.server, '/api/remote/claude/', this.token); }
  monitor(seconds: number) { return call<Monitor>(this.server, `/api/remote/monitor/?w=${seconds}`, this.token); }
  track() { return call<Track>(this.server, '/api/remote/player/', this.token); }
  show(screen: Screen) { return call(this.server, '/api/remote/show/', this.token, { screen }); }
  rotate(value: 0 | 180) { return call(this.server, '/api/remote/rotate/', this.token, { value }); }
  set(setting: Setting) { return call(this.server, '/api/remote/settings/', this.token, setting); }
  control(command: Command) { return call(this.server, '/api/nowplaying/control/', this.token, { command }); }
  signOut() { return call(this.server, '/api/app/logout/', this.token, {}).catch(() => undefined); }
}
