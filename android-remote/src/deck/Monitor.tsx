// The Monitor view (drawMonView): this PC or the deck, over 5 min, 30 min or 1 h. Four gauges, indicators, a chart.
import { Fragment, useState } from 'react';
import { View } from 'react-native';
import { Line, Path } from 'react-native-svg';

import { Api, Monitor } from '../api';
import { usePoll } from './hooks';
import { arc, Art, Box, c565, DIM, Gauge, Hit, Inline, SCR_W, T, useK, ViewHeader, W } from './ui';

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

// the chart: 60 points from left to right, 0 to 100 %
const L = 28, R = SCR_W - 8, TOP = 188, BOTTOM = 234;
const atX = (i: number) => L + ((R - L) * i) / 59, atY = (v: number) => BOTTOM - ((BOTTOM - TOP) * Math.min(v, 100)) / 100;
/** A series as a line; -1 is a gap, and a short one is joined (the deck reports less often than the PC). */
function linePath(a: number[] = []) {
  let d = '', last = -1;
  a.forEach((v, i) => {
    if (v < 0) return;
    d += `${last >= 0 && i - last <= 6 ? 'L' : 'M'}${atX(i)} ${atY(v)}`;
    last = i;
  });
  return d;
}

export function MonitorView({ api, onBack, onError }: { api: Api; onBack: () => void; onError: (e: unknown) => void }) {
  const k = useK();
  const [deck, setDeck] = useState(false), [win, setWin] = useState(0);
  const { data: m, failed, refresh } = usePoll<Monitor>(() => api.monitor(WINDOWS[win]), 3000, onError, [win]);
  const d = m?.deck, pc = m?.ok ? m : null;
  const gauges: [string, number | null | undefined][] = deck
    ? [['MEMORY', d?.heap], ['WIFI', d?.wifi], ['CHIP', d?.temp], ['FLASH', d?.flash]]
    : [['CPU', pc?.c], ['MEMORY', pc?.r], ['DISK', pc?.d], ['BATTERY', pc?.b]];
  const series: [string, number[] | undefined, string][] = deck
    ? [['MEMORY', m?.dh, BLUE], ['WIFI', m?.dq, ORANGE]] : [['CPU', m?.h, BLUE], ['MEMORY', m?.m, ORANGE]];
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
      <View style={{ position: 'absolute', left: L * k, top: 170 * k, height: 16 * k, flexDirection: 'row', alignItems: 'center', gap: 14 * k }}>
        {series.map(([name, , c]) => (
          <View key={name} style={{ flexDirection: 'row', alignItems: 'center', gap: 4 * k }}>
            <View style={{ width: 12 * k, height: 2 * k, backgroundColor: c }} />
            <Inline f="small">{name}</Inline>
          </View>
        ))}
      </View>
      {[0, 50, 100].map(v => <T key={v} x={L - 4} y={atY(v)} f="small" c={DIM} at="MR" w={24}>{String(v)}</T>)}
      <Art y={170} h={70}>
        {[0, 50, 100].map(v => <Line key={v} x1={L} x2={R} y1={atY(v)} y2={atY(v)} stroke={c565(v ? 0x2104 : 0x39c7)} strokeWidth={1} />)}
        {series.map(([name, a, c]) => {
          const p = linePath(a);
          return p ? <Path key={name} d={p} stroke={c} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" fill="none" /> : null;
        })}
      </Art>
      <Hit x={0} y={56} w={SCR_W} h={184} label="Refresh" onPress={refresh} />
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
