import { useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';

/** Calls get() now and every ms while the app is on screen. The last good answer stays; `failed` says the last
 *  call didn't work. One call at a time: a slow NUI.os is never asked twice at once. */
export function usePoll<D>(get: () => Promise<D>, ms: number, onError?: (e: unknown) => void, deps: unknown[] = []) {
  const [data, setData] = useState<D | null>(null);
  const [failed, setFailed] = useState(false);
  const fns = useRef({ get, onError });
  fns.current = { get, onError };
  const again = useRef<() => void>(() => {});
  useEffect(() => {
    let on = true, busy = false, missed = false;
    let timer: ReturnType<typeof setInterval> | undefined;
    const ask = async () => {
      if (busy) { missed = true; return; }
      busy = true;
      try {
        const d = await fns.current.get();
        if (on) { setData(d); setFailed(false); }
      } catch (e) {
        if (on) { setFailed(true); fns.current.onError?.(e); }
      } finally {
        busy = false;
        if (missed && on) { missed = false; ask(); }
      }
    };
    const start = () => { ask(); clearInterval(timer); timer = setInterval(ask, ms); };
    again.current = ask;
    start();
    const sub = AppState.addEventListener('change', s => (s === 'active' ? start() : clearInterval(timer)));
    return () => { on = false; clearInterval(timer); sub.remove(); };
  }, [ms, ...deps]);      // eslint-disable-line react-hooks/exhaustive-deps
  return { data, failed, refresh: () => again.current() };
}

/** The time now, again every ms (aligned to it: a clock's minute changes on time). */
export function useNow(ms: number) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const next = () => { timer = setTimeout(() => { setNow(Date.now()); next(); }, ms - (Date.now() % ms)); };
    next();
    return () => clearTimeout(timer);
  }, [ms]);
  return now;
}
