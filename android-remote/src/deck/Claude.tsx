// The Claude Code view (drawClaudeView): the tokens of today, this week and this month, three ring gauges, the plan.
import { View } from 'react-native';
import { Line, Polygon, Rect } from 'react-native-svg';

import { Api, Claude } from '../api';
import { usePoll } from './hooks';
import { Art, BAD, Box, c565, CARD, CLAUDE, DIM, fmtTokens, Gauge, Hit, Inline, OK, SCR_H, SCR_W, SD_COL, T, useK, ViewHeader, W } from './ui';

const FAMILY: Record<string, string> = { opus: CLAUDE, sonnet: '#4a90e2', haiku: '#2eaa6e', fable: '#9b64dc' };
// how wide a figure is in the big font (bold digits, "67.2M"): the firmware measures it, a phone can't beforehand
const bigW = (s: string) => [...s].reduce((w, ch) => w + (ch === '.' ? 7 : ch === '-' ? 8 : ch === 'M' ? 22 : ch > '9' ? 16 : 13.5), 0);
const left = (m: number) => (m < 60 ? `${m}m` : m < 1440 ? `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, '0')}m`
  : `${Math.floor(m / 1440)}d ${Math.floor((m % 1440) / 60)}h`);

export function Spark({ x, y, r = 6 }: { x: number; y: number; r?: number }) {
  return (
    <Art x={x - r - 1} y={y - r - 1} w={2 * r + 2} h={2 * r + 2}>
      {Array.from({ length: 6 }, (_, i) => {
        const a = (i * Math.PI) / 6, dx = Math.cos(a) * r, dy = Math.sin(a) * r;
        return <Line key={i} x1={x - dx} y1={y - dy} x2={x + dx} y2={y + dy} stroke={CLAUDE} strokeWidth={1.6} />;
      })}
    </Art>
  );
}

function Tile({ i, label, prev, tokens, change }: { i: number; label: string; prev: string; tokens: number; change: number | null }) {
  const k = useK(), x = 5 + i * 105, y = 33, ty = y + 43, ax = x + 12, ay = ty + 5.5;
  const c = !change ? DIM : change > 0 ? OK : BAD, a = Math.abs(change ?? 0);
  return (
    <>
      <Box x={x} y={y} w={101} h={58} r={8} c={CARD} />
      <T x={x + 8} y={y + 6} f="small" c={DIM} at="TL" w={90}>{label}</T>
      <T x={x + 7} y={y + 18} f="big" at="TL" w={92}>{fmtTokens(tokens)}</T>
      {change == null ? <T x={x + 8} y={ty} f="small" c={DIM} at="TL" w={90}>no earlier data</T> : (
        <>
          <Art x={ax - 5} y={ay - 5} w={10} h={10}>
            {change > 0 ? <Polygon points={`${ax - 4},${ay + 3} ${ax + 4},${ay + 3} ${ax},${ay - 4}`} fill={c} />
              : change < 0 ? <Polygon points={`${ax - 4},${ay - 3} ${ax + 4},${ay - 3} ${ax},${ay + 4}`} fill={c} />
              : <Rect x={ax - 4} y={ay - 1} width={8} height={3} fill={c} />}
          </Art>
          <View style={{ position: 'absolute', left: (x + 20) * k, top: (ty - 1) * k, width: 80 * k, height: 13 * k, flexDirection: 'row',
                         alignItems: 'center', gap: 4 * k, overflow: 'hidden' }}>
            <Inline f="small" c={c}>{a >= 1000 ? `${((a + 100) / 100).toFixed(a >= 9900 ? 0 : 1)}x` : `${a}%`}</Inline>
            <Inline f="small" c={DIM}>{prev}</Inline>
          </View>
        </>
      )}
    </>
  );
}

function Ring({ i, label, on, tokens, gone, share, resets, minutes }: {
  i: number; label: string; on: boolean; tokens: number; gone: number; share: number; resets: string; minutes: number;
}) {
  const x = 55 + i * 105, y = 141, c = share > 100 ? BAD : CLAUDE, v = on ? fmtTokens(tokens) : '-';   // red: above your busiest
  return (
    <>
      <Gauge x={x} y={y} ro={38} ri={31} pct={on ? gone : 0} c={c} />
      <T x={x} y={y - 7} f={bigW(v) <= 54 ? 'big' : 'text'} at="MC" w={60}>{v}</T>
      <T x={x} y={y + 13} f="small" c={DIM} at="MC" w={60}>{on ? 'tokens' : i === 0 ? 'no block' : 'idle'}</T>
      <T x={x} y={y + 32} f="small" c={on ? c : DIM} at="MC" w={60}>{label}</T>
      <T x={x} y={y + 47} f="small" at="MC" w={104}>{on ? `resets ${resets}` : '-'}</T>
      {on && <T x={x} y={y + 58} f="small" c={DIM} at="MC" w={104}>{`${left(minutes)} left`}</T>}
    </>
  );
}

export function ClaudeView({ api, onBack, onError }: { api: Api; onBack: () => void; onError: (e: unknown) => void }) {
  const k = useK();
  const { data: u, failed, refresh } = usePoll<Claude>(() => api.claude(), 30000, onError);
  const name = u?.cm || u?.m;
  return (
    <>
      <ViewHeader onBack={onBack}>
        <Spark x={122} y={14} />
        <T x={133} y={14} w={100}>Claude Code</T>
        {!!name && (
          <View style={{ position: 'absolute', right: 6 * k, top: 6 * k, height: 16 * k, borderRadius: 8 * k, paddingHorizontal: 7 * k,
                         justifyContent: 'center', backgroundColor: FAMILY[u!.cf] || c565(0x6b4d) }}>
            <Inline f="small">{name}</Inline>
          </View>
        )}
      </ViewHeader>
      {!u?.ok ? (
        <>
          <T x={160} y={118} f="big" at="MC">{u ? 'Claude Code not found' : failed ? 'NUI.os not reachable' : 'Loading...'}</T>
          <T x={160} y={148} c={DIM} at="MC">{u ? 'no Claude Code logs on the PC' : failed ? 'start NUI.os on the PC' : 'asking NUI.os'}</T>
        </>
      ) : (
        <>
          <Tile i={0} label="TODAY" prev="yesterday" tokens={u.dt} change={u.dc} />
          <Tile i={1} label="THIS WEEK" prev="last week" tokens={u.wt} change={u.wc} />
          <Tile i={2} label="THIS MONTH" prev="last month" tokens={u.mt} change={u.mc} />
          <Ring i={0} label="5-HOUR" on={!!u.act} tokens={u.gbk} gone={u.gbt} share={u.gb} resets={u.gbr} minutes={u.gbl} />
          <Ring i={1} label="TODAY" on tokens={u.gdk} gone={u.gdt} share={u.gd} resets={u.gdr} minutes={u.gdl} />
          <Ring i={2} label="7-DAY" on={!!u.gwr} tokens={u.gwk} gone={u.gwt} share={u.gw} resets={u.gwr} minutes={u.gwl} />
          {!!u.pl && (
            <View style={{ position: 'absolute', left: 0, top: 213 * k, width: SCR_W * k, alignItems: 'center' }}>
              <View style={{ height: 22 * k, borderRadius: 11 * k, paddingHorizontal: 10 * k, backgroundColor: CARD, flexDirection: 'row',
                             alignItems: 'center', gap: 6 * k }}>
                <View style={{ width: 6 * k, height: 6 * k, borderRadius: 3 * k, backgroundColor: u.pa ? OK : SD_COL }} />
                <Inline c={W}>{u.pl}</Inline>
                <Inline c={DIM}>·</Inline>
                <Inline c={DIM}>{u.pu ? `paid until ${u.pu}` : u.pa ? 'active' : 'signed out'}</Inline>
              </View>
            </View>
          )}
        </>
      )}
      <Hit x={0} y={32} w={SCR_W} h={SCR_H - 32} label="Refresh" onPress={refresh} />
    </>
  );
}
