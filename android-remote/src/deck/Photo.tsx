// A photo of the library on the standby screen, with the time and the date on a dark plate (phClock), and how
// it takes the place of the one before: the same steps of 16x16 blocks as fxStep() in src/main.cpp.
import { useEffect, useRef, useState } from 'react';
import { Image, View } from 'react-native';

import { Api } from '../api';
import { BLACK, Box, CARD, SCR_H, SCR_W, T, useK } from './ui';

const FADE = 1, CROSS = 2, SLIDE = 3, WIPE = 4, SPLIT = 5, BOX = 6, BLINDS = 7, CHECKER = 8, DISSOLVE = 9, RANDOM = 10;
const B = 16, COLS = SCR_W / B, ROWS = SCR_H / B, CHANGE_MS = 1300;
const DAY = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTH = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const steps = (fx: number) => (fx === CHECKER ? 4 : fx === BLINDS ? 5 : 10);
function step(fx: number, x: number, y: number) {
  const dx = x < 10 ? 9 - x : x - 10;
  if (fx === WIPE) return x >> 1;
  if (fx === SPLIT) return dx;
  if (fx === BOX) return Math.max(dx, Math.trunc((Math.abs(y - 7) * 5) / 4));
  if (fx === BLINDS) return x % 5;
  if (fx === CHECKER) return (x + (y & 2)) & 3;
  if (fx === DISSOLVE) return (((x * 51 + y * 57) * (x * 57 + y * 7 + 5)) >> 3) % 10;
  return 0;
}

/** The blocks drawn so far, joined into strips: [x, y, width] in blocks. */
function strips(fx: number, pass: number) {
  const out: [number, number, number][] = [];
  for (let y = 0; y < ROWS; y++) {
    for (let x = 0, from = -1; x <= COLS; x++) {
      const on = x < COLS && step(fx, x, y) <= pass;
      if (on && from < 0) from = x;
      if (!on && from >= 0) { out.push([from, y, x - from]); from = -1; }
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
      const v = fx ? Math.min(1, (Date.now() - start) / CHANGE_MS) : 1;
      setT(v);
      if (v === 1) { old.current = id; clearInterval(timer); }
    }, 40);
    return () => clearInterval(timer);
  }, [ready, id, fx]);

  const src = (p: string) => api.image(`/api/remote/photo/${p}.jpg`), done = old.current === id || t === 1;
  const before = !!old.current && old.current !== id && <Image source={src(old.current)} style={full} />;
  const d = new Date(now), p = (v: number) => String(v).padStart(2, '0');
  let shown;
  if (done) shown = <Image source={src(id)} style={full} />;
  else if (fx === FADE) {
    shown = <>{t < 0.5 ? before : <Image source={src(id)} style={full} />}
      <View style={[full, { backgroundColor: BLACK, opacity: 1 - Math.abs(t - 0.5) * 2 }]} /></>;
  } else if (fx === CROSS) shown = <>{before}<Image source={src(id)} style={[full, { opacity: t }]} /></>;
  else if (fx === SLIDE) {
    shown = <><View style={[full, { left: -t * SCR_W * k }]}>{before}</View><Image source={src(id)} style={[full, { left: (1 - t) * SCR_W * k }]} /></>;
  } else {
    shown = <>{before}{strips(fx, Math.floor(t * steps(fx)) - 1).map(([x, y, w]) => (
      <View key={`${x},${y}`} style={{ position: 'absolute', overflow: 'hidden', left: x * B * k, top: y * B * k, width: w * B * k + 0.5, height: B * k + 0.5 }}>
        <Image source={src(id)} style={[full, { left: -x * B * k, top: -y * B * k }]} />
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
