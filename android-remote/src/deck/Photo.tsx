// A photo of the library on the standby screen, with the time and the date on a dark plate (phClock), and how
// it takes the place of the one before: the same shapes as fxReveal() in src/photo_fx.h.
import { useEffect, useRef, useState } from 'react';
import { Image, View } from 'react-native';

import { Api } from '../api';
import { BLACK, Box, CARD, SCR_H, SCR_W, T, useK } from './ui';

const FADE = 1, CROSS = 2, SLIDE = 3, WIPE = 4, SPLIT = 5, BOX = 6, BLINDS = 7, CHECKER = 8, DISSOLVE = 9, RANDOM = 10;
const H2 = SCR_H / 2, W2 = SCR_W / 2;
const DAY = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTH = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** Slow at both ends. */
const ease = (t: number) => t * t * (3 - 2 * t);
function dot(cx: number, cy: number) {                           // dissolve: when a dot appears, 0..1
  let h = (Math.imul(cx, 374761393) + Math.imul(cy, 668265263)) >>> 0;
  h = Math.imul((h ^ (h >>> 13)) >>> 0, 1274126177) >>> 0;
  return ((h >>> 16) & 1023) / 1024;
}

/** What shows the new photo at the progress p (0..1): [x, y, width, height] on the deck's 320x240. */
function windows(fx: number, p: number) {
  const out: [number, number, number, number][] = [];
  if (fx === WIPE) out.push([0, 0, SCR_W * p, SCR_H]);
  else if (fx === SPLIT) out.push([W2 - W2 * p, 0, SCR_W * p, SCR_H]);
  else if (fx === BOX) out.push([W2 - W2 * p, H2 - H2 * p, SCR_W * p, SCR_H * p]);
  else if (fx === BLINDS) for (let y = 0; y < SCR_H; y += 24) out.push([0, y, SCR_W, 24 * p]);
  else if (fx === CHECKER) {
    for (let y = 0; y < SCR_H; y += 40) {
      for (let x = (y / 40) & 1 ? -40 : 0; x < SCR_W; x += 80) {
        const a = Math.max(x, 0), b = Math.min(x + 80 * p, SCR_W);
        if (a < b) out.push([a, y, b - a, 40]);
      }
    }
  } else if (fx === DISSOLVE) {                                  // dots of 16 pixels (the deck's have 8): fewer views
    for (let y = 0; y < SCR_H / 16; y++) {
      for (let x = 0, from = -1; x <= SCR_W / 16; x++) {
        const on = x < SCR_W / 16 && dot(x, y) < p;
        if (on && from < 0) from = x;
        if (!on && from >= 0) { out.push([from * 16, y * 16, (x - from) * 16, 16]); from = -1; }
      }
    }
  }
  return out;
}

export function Photo({ api, id, effect, now }: { api: Api; id: string; effect: number; now: number }) {
  const k = useK(), full = { position: 'absolute', width: SCR_W * k, height: SCR_H * k } as const;
  const old = useRef('');                                        // the photo on screen before this one
  const [t, setT] = useState(0), [ready, setReady] = useState('');
  const [fx, setFx] = useState(effect);
  useEffect(() => {
    setT(0);
    setFx(effect === RANDOM ? 1 + Math.floor(Math.random() * (RANDOM - 1)) : effect);
  }, [id, effect]);
  useEffect(() => {
    if (ready !== id) return;                                    // it starts when the picture has arrived
    const start = Date.now();
    const timer = setInterval(() => {
      const v = fx ? Math.min(1, (Date.now() - start) / (fx === FADE ? 560 : fx === CROSS ? 900 : 750)) : 1;
      setT(v);
      if (v === 1) { old.current = id; clearInterval(timer); }
    }, 16);
    return () => clearInterval(timer);
  }, [ready, id, fx]);
  const e = ease(t);

  const src = (p: string) => api.image(`/api/remote/photo/${p}.jpg`), done = old.current === id || t === 1;
  const before = !!old.current && old.current !== id && <Image source={src(old.current)} style={full} />;
  const d = new Date(now), p = (v: number) => String(v).padStart(2, '0');
  let shown;
  if (done) shown = <Image source={src(id)} style={full} />;
  else if (fx === FADE) {
    shown = <>{t < 0.5 ? before : <Image source={src(id)} style={full} />}
      <View style={[full, { backgroundColor: BLACK, opacity: 1 - Math.abs(t - 0.5) * 2 }]} /></>;
  } else if (fx === CROSS) shown = <>{before}<Image source={src(id)} style={[full, { opacity: e }]} /></>;
  else if (fx === SLIDE) {
    shown = <><View style={[full, { left: -e * SCR_W * k }]}>{before}</View><Image source={src(id)} style={[full, { left: (1 - e) * SCR_W * k }]} /></>;
  } else {
    shown = <>{before}{windows(fx, e).map(([x, y, w, h], i) => (   // by number: the piece grows, it isn't made again
      <View key={i} style={{ position: 'absolute', overflow: 'hidden', left: x * k, top: y * k, width: w * k, height: h * k }}>
        <Image source={src(id)} style={[full, { left: -x * k, top: -y * k }]} />
      </View>
    ))}</>;
  }
  return (
    <View style={[full, { overflow: 'hidden' }]}>
      <Box x={0} y={0} w={SCR_W} h={SCR_H} c={BLACK} />
      {/* loads it, unseen, before the change starts */}
      <Image source={src(id)} style={[full, { opacity: 0 }]} onLoad={() => setReady(id)} />
      {shown}
      <Box x={8} y={SCR_H - 42} w={166} h={34} r={10} c={CARD} />
      <T x={18} y={SCR_H - 24.5} f="big" at="ML" w={72}>{`${p(d.getHours())}:${p(d.getMinutes())}`}</T>
      <T x={92} y={SCR_H - 25} at="ML" w={80}>{`${DAY[d.getDay()]} ${d.getDate()} ${MONTH[d.getMonth()]}`}</T>
    </View>
  );
}
