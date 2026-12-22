// The Monitor view (drawMonView): this PC or the deck, over 5 min, 30 min or 1 h. Four gauges, indicators, and
// NUI.os's charts, two a source (tap for the other one), like monChart().
import { Fragment, useState } from 'react';
import { View } from 'react-native';
import { Circle, Line, Path } from 'react-native-svg';

import { Api, Monitor } from '../api';
import { usePoll } from './hooks';
import { arc, Art, Box, c565, DIM, Gauge, Hit, Inline, SCR_H, SCR_W, T, useK, ViewHeader, W } from './ui';

const BLUE = '#338ced', ORANGE = '#e76624', WINDOWS = [300, 1800, 3600];
const BUTTONS: [number, number, string][] = [[4, 62, 'PC'], [70, 62, 'DECK'], [214, 32, '5m'], [248, 36, '30m'], [286, 30, '1h']];
const STATE = [0x0d64, 0xfd82, 0xf44b, 0xd9e7].map(c565);        // good, warning, serious, critical

function dur(t?: number | null) {
  if (t == null || t < 0) return '-';
  const d = Math.floor(t / 86400), h = Math.floor((t % 86400) / 3600), m = Math.floor((t % 3600) / 60);
  return d ? `${d} d ${h} h` : h ? `${h} h ${m} min` : m ? `${m} min` : `${Math.floor(t)} s`;
}

type ChipData = { name: string; v?: string; st?: number; word?: string };
function Chip({ name, v, st, word }: ChipData) {
  const k = useK();
  return (
    <View style={{ height: 20 * k, borderRadius: 10 * k, backgroundColor: c565(0x18e3), paddingHorizontal: 7 * k, marginVertical: 2 * k,
                   flexDirection: 'row', alignItems: 'center', gap: 4 * k }}>
      <Inline c={DIM}>{name}</Inline>
      {!!v && <Inline>{v}</Inline>}
      {st != null && <View style={{ width: 8 * k, height: 8 * k, borderRadius: 4 * k, backgroundColor: STATE[st] }} />}
      {!!word && <Inline>{word}</Inline>}
    </View>
  );
}

function pcChips(m: Monitor): ChipData[] {
  const b = m.b ?? -1, out: ChipData[] = [{ name: m.n, v: m.os }, { name: 'Up', v: dur(m.pu) }];
  if (b >= 0) {
    out.push({ name: 'Battery', v: `${b} %`, st: m.bc || b > 30 ? 0 : b > 15 ? 1 : 3,
               word: m.bc ? 'Plugged in' : b > 30 ? 'OK' : b > 15 ? 'Low' : 'Very low' });
  }
  if (m.pr) out.push({ name: 'Processes', v: String(m.pr) });
  return out;
}
function deckChips(m: Monitor): ChipData[] {
  const d = m.deck, out: ChipData[] = [{ name: 'Deck', st: m.online ? 0 : 3, word: m.online ? 'Online' : 'Offline' }];
  if (!d) return out;
  if (d.rssi != null) {
    const st = d.rssi >= -60 ? 0 : d.rssi >= -70 ? 1 : d.rssi >= -80 ? 2 : 3;
    out.push({ name: 'WiFi', v: `${d.rssi} dBm`, st, word: ['Strong', 'Fair', 'Weak', 'Very weak'][st] });
  }
  out.push({ name: 'Bluetooth', v: d.ble ? 'connected' : 'not connected' });
  if (d.temp != null) out.push({ name: 'Chip', v: `${Math.floor(d.temp)} C` });
  out.push({ name: 'Deck up', v: dur(d.uptime) });
  if (d.firmware) out.push({ name: 'Firmware', v: d.firmware });
  return out;
}

// NUI.os's four charts (static/deck/monitor.js specs()): their series, names, axis and unit (hi 0: from the data)
type Spec = { title: string; k: (keyof Monitor)[]; n: string[]; lo: number; hi: number; unit: 0 | 1 | 2 };
const SPECS: Spec[] = [
  { title: 'CPU and memory', k: ['h', 'm'], n: ['CPU', 'Memory'], lo: 0, hi: 100, unit: 0 },
  { title: 'Network', k: ['nd', 'nu'], n: ['Download', 'Upload'], lo: 0, hi: 0, unit: 1 },
  { title: 'Memory in use', k: ['dh'], n: ['In use'], lo: 0, hi: 100, unit: 0 },
  { title: 'WiFi signal', k: ['dr'], n: ['Signal'], lo: -100, hi: -20, unit: 2 },
];
const fmt = (v: number, u: number) => (u === 1 && v >= 1024 ? `${Math.floor(v / 1024)}.${Math.floor(((v % 1024) * 10) / 1024)} MB/s`
  : `${v}${[' %', ' KB/s', ' dBm'][u]}`);
const smallW = (s: string) => s.length * 5.4;          // the small font's width, near enough (the deck measures it)
const CY = 170, PT = CY + 18, PB = SCR_H - 17, PL = 30;

/** One chart like the tab's: title and legend, the scale, the times, lines broken over 45 s, the last values named. */
function Chart({ m, spec, win, pick, failed }: { m: Monitor | null; spec: Spec; win: number; pick: number; failed: boolean }) {
  const k = useK(), cols = [BLUE, ORANGE], ns = spec.k.length;
  const series = spec.k.map(key => ((m?.[key] as number[] | undefined) ?? []));
  const last = series.map(a => a.reduce((j, v, i) => (v !== -1 ? i : j), -1));
  const top = Math.max(0, ...series.flat().filter(v => v !== -1));
  const ends = series.map((a, s) => (last[s] < 0 ? '' : (ns > 1 ? spec.n[s] + ' ' : '') + fmt(a[last[s]], spec.unit)));
  let hi = spec.hi;
  if (!hi) {                                            // a round top over the highest, never under 4 (niceMax)
    const x = Math.max(top * 11, 40);
    let p = 1;
    while (p * 100 <= x) p *= 10;
    hi = (([10, 12, 16, 20, 24, 30, 40, 50, 60, 80, 100].find(v => v * p >= x) ?? 100) * p) / 10;
  }
  const lo = spec.lo, PR = SCR_W - 22 - Math.max(0, ...ends.map(smallW)), pw = PR - PL, ph = PB - PT;
  const yOf = (v: number) => PB - (ph * (Math.min(hi, Math.max(lo, v)) - lo)) / (hi - lo);
  const xOf = (i: number) => PL + (pw * (2 * i + 1)) / 120;
  const gap = Math.floor(45 / (win / 60));
  const lines = series.map(a => {
    let d = '', prev = -1;
    a.forEach((v, i) => {
      if (v === -1) return;
      d += `${prev >= 0 && i - prev - 1 <= gap ? 'L' : 'M'}${xOf(i)} ${yOf(v)}`;
      prev = i;
    });
    return d;
  });
  const ey = series.map((a, s) => (last[s] < 0 ? 0 : yOf(a[last[s]])));
  if (ns > 1 && last[0] >= 0 && last[1] >= 0 && Math.abs(ey[0] - ey[1]) < 11) {
    const u = ey[0] < ey[1] ? 0 : 1;
    ey[1 - u] = ey[u] + 11;
  }
  // the times under the axis: whole minutes far enough apart to never touch, from the phone's clock
  const now = new Date(), t1 = now.getHours() * 3600 + now.getMinutes() * 60 + now.getSeconds() + 86400, t0 = t1 - win;
  const st = [60, 120, 300, 600, 900, 1800].find(x => win / x <= 5 && (pw * x) / win >= 40) ?? 1800;
  const times: [number, string][] = [];
  for (let t = Math.floor(t0 / st) * st + st; t <= t1; t += st) {
    const x = PL + (pw * (t - t0)) / win, p = (v: number) => String(v).padStart(2, '0');
    if (x >= PL + 14 && x <= PR - 14) times.push([x, `${p(Math.floor(t / 3600) % 24)}:${p(Math.floor(t / 60) % 60)}`]);
  }
  const empty = last.every(j => j < 0);
  return (
    <>
      <T x={4} y={CY + 6} f="small" w={150}>{spec.title}</T>
      {ns > 1 && (                                     // the legend, right of the title, ending before the dots
        <View style={{ position: 'absolute', right: 26 * k, top: CY * k, height: 12 * k, flexDirection: 'row', alignItems: 'center', gap: 4 * k }}>
          {spec.n.map((name, s) => (
            <Fragment key={name}>
              <View style={{ width: 12 * k, height: 2 * k, backgroundColor: cols[s], marginLeft: s ? 14 * k : 0 }} />
              <Inline f="small">{name}</Inline>
            </Fragment>
          ))}
        </View>
      )}
      <Art y={CY} h={SCR_H - CY}>
        {[0, 1].map(i => <Circle key={i} cx={SCR_W - 15 + i * 7} cy={CY + 6} r={2} fill={i === pick ? W : c565(0x4208)} />)}
        {!empty && [0, 1, 2].map(i => (
          <Line key={i} x1={PL} x2={PR} y1={PB - (ph * i) / 2} y2={PB - (ph * i) / 2} stroke={c565(i ? 0x2104 : 0x39c7)} strokeWidth={1} />))}
        {!empty && times.map(([x]) => <Line key={x} x1={x} x2={x} y1={PB + 1} y2={PB + 4} stroke={c565(0x39c7)} strokeWidth={1} />)}
        {lines.map((d, s) => (d ? <Path key={s} d={d} stroke={cols[s]} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" fill="none" /> : null))}
        {ends.map((e, s) => (e ? <Line key={s} x1={PR + 4} x2={PR + 10} y1={ey[s]} y2={ey[s]} stroke={cols[s]} strokeWidth={2} /> : null))}
      </Art>
      {empty ? (
        (m || failed) && <T x={160} y={(PT + PB) / 2} c={DIM} at="MC">
          {failed ? 'NUI.os not reachable' : spec.k[0] === 'dh' || spec.k[0] === 'dr' ? 'No numbers from the deck yet' : 'Collecting this PC...'}</T>
      ) : (
        <>
          {[0, 1, 2].map(i => <T key={i} x={PL - 4} y={PB - (ph * i) / 2} f="small" c={DIM} at="MR" w={28}>{String(lo + ((hi - lo) * i) / 2)}</T>)}
          {times.map(([x, s]) => <T key={x} x={x} y={PB + 10} f="small" c={DIM} at="MC" w={36}>{s}</T>)}
          {ends.map((e, s) => (e ? <T key={s} x={PR + 14} y={ey[s]} f="small" w={SCR_W - PR - 14}>{e}</T> : null))}
        </>
      )}
    </>
  );
}

export function MonitorView({ api, onBack, onError }: { api: Api; onBack: () => void; onError: (e: unknown) => void }) {
  const k = useK();
  const [deck, setDeck] = useState(false), [win, setWin] = useState(0), [pick, setPick] = useState(0);
  const { data: m, failed, refresh } = usePoll<Monitor>(() => api.monitor(WINDOWS[win]), 3000, onError, [win]);
  const d = m?.deck, pc = m?.ok ? m : null;
  const gauges: [string, number | null | undefined][] = deck
    ? [['MEMORY', d?.heap], ['WIFI', d?.wifi], ['CHIP', d?.temp], ['FLASH', d?.flash]]
    : [['CPU', pc?.c], ['MEMORY', pc?.r], ['DISK', pc?.d], ['BATTERY', pc?.b]];
  return (
    <>
      <ViewHeader onBack={onBack}>
        <T x={290} y={14} at="MR" w={100}>Monitor</T>
        <Art x={295} y={5} w={20} h={20}>
          <Path d={arc(304, 16, 7, 5, 50, 310)} stroke={BLUE} strokeWidth={2} strokeLinecap="round" fill="none" />
        </Art>
      </ViewHeader>
      {gauges.map(([label, v], i) => {
        const has = v != null && v >= 0, x = i * 80 + 40;
        return (
          <Fragment key={label}>
            <Gauge x={x} y={84} ro={30} ri={24} pct={has ? v : 0} c={BLUE} />
            <T x={x} y={85} f="big" at="MC" w={48}>{has ? String(Math.floor(v)) : '-'}</T>
            <T x={x} y={114} c={DIM} at="MC" w={80}>{label}</T>
          </Fragment>
        );
      })}
      {/* two rows of indicators; what doesn't fit is left out, like on the deck */}
      <View style={{ position: 'absolute', left: 4 * k, top: 122 * k, width: (SCR_W - 8) * k, height: 48 * k, flexDirection: 'row', flexWrap: 'wrap',
                     columnGap: 4 * k, overflow: 'hidden', alignContent: 'flex-start' }}>
        {m && (deck || pc) ? (deck ? deckChips(m) : pcChips(m)).map(c => <Chip key={c.name} {...c} />)
          : <Inline c={DIM}>{failed ? 'NUI.os not reachable' : 'asking NUI.os...'}</Inline>}
      </View>
      <Chart m={m} spec={SPECS[(deck ? 2 : 0) + pick]} win={WINDOWS[win]} pick={pick} failed={failed && !m} />
      <Hit x={0} y={56} w={SCR_W} h={CY - 56} label="Refresh" onPress={refresh} />
      <Hit x={0} y={CY} w={SCR_W} h={SCR_H - CY} label="The other chart" onPress={() => setPick(1 - pick)} />
      {BUTTONS.map(([x, w, label], i) => {
        const on = i < 2 ? deck === (i === 1) : win === i - 2;
        return (
          <Fragment key={label}>
            <Box x={x} y={31} w={w} h={19} r={6} c={on ? BLUE : c565(0x2104)} />
            <T x={x + w / 2} y={41} c={on ? W : DIM} at="MC" w={w}>{label}</T>
            <Hit x={x - 1} y={29} w={w + 2} h={26} round={6} label={label} onPress={() => (i < 2 ? setDeck(i === 1) : setWin(i - 2))} />
          </Fragment>
        );
      })}
    </>
  );
}
