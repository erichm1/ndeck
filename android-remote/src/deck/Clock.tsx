// The clock screen (drawIdle): time and date, the weather with the minimap, and a bottom row that takes turns every
// 10 s: music, the 4-day forecast, the stocks, Claude Code. Then a photo and the Matrix, when they are on.
import { Fragment } from 'react';
import { Image, Text, View } from 'react-native';
import { Line, Path, Polyline } from 'react-native-svg';

import { Api, Claude, Clock as ClockData, Stock, Track } from '../api';
import { Spark } from './Claude';
import { useNow, usePoll } from './hooks';
import { Matrix } from './Matrix';
import { Cover, trackPos } from './Player';
import { Art, BAD, BLACK, Box, c565, CARD, CLAUDE, DeckLogo, DIM, fmtTokens, fontStyle, Hit, Icon, IconName, Inline, mix, mmss, OK, Progress,
         SCR_H, SCR_W, T, useK, W } from './ui';

const WX_Y = 92, WX_H = 72, FC_Y = 170, FC_H = 66, TURN_MS = 10000, MAP_X = 240, FAINT = c565(0x6b4d);
const DAY = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const MONTH = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

/** A weather code's icon, colour and words (wxLook). */
function look(code: number, day: boolean): [IconName, string, string] {
  if (code === 0) return day ? ['wb-sunny', c565(0xfe60), 'Clear'] : ['bedtime', c565(0xbdff), 'Clear'];
  if (code <= 2) return day ? ['wb-cloudy', c565(0xfea0), 'Partly cloudy'] : ['nights-stay', c565(0xbdff), 'Partly cloudy'];
  if (code === 45 || code === 48) return ['foggy', c565(0xad55), 'Fog'];
  if (code >= 51 && code <= 57) return ['grain', c565(0x7ddf), 'Drizzle'];
  if (code >= 61 && code <= 67) return ['umbrella', c565(0x4c1f), 'Rain'];
  if (code >= 80 && code <= 82) return ['umbrella', c565(0x4c1f), 'Showers'];
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return ['ac-unit', c565(0xdf1f), 'Snow'];
  if (code >= 95) return ['thunderstorm', c565(0xfd20), 'Thunderstorm'];
  return ['cloud', c565(0xc618), 'Cloudy'];
}
const deg = (v: number) => String(Math.round(v) || 0);        // never "-0"

export function Clock({ api, track, trackAt, onWake, onStock, onError }: {
  api: Api; track: Track | null; trackAt: number; onWake: () => void; onStock: () => void; onError: (e: unknown) => void;
}) {
  const now = useNow(1000), k = useK();
  const { data: c, failed } = usePoll<ClockData>(() => api.clock(), 60000, onError);
  const claudeOn = !!c?.claude_on;
  const { data: use, failed: noUse } = usePoll<Claude | null>(async () => (claudeOn ? api.claude() : null), 60000, onError, [claudeOn]);

  const cards: ('music' | 'forecast' | 'stocks' | 'claude')[] = [];
  if (c?.music_on && track?.ok && track.playing) cards.push('music');
  if (c?.weather) cards.push('forecast');
  if (c?.stocks_on) cards.push('stocks');
  if (claudeOn) cards.push('claude');
  // the cards take one turn each, then a photo and the Matrix their own ones (no cards: the clock alone has one turn)
  const ph = c?.photos, shots = ph?.mode ? ph.ids : [], photo = shots.length ? Math.max(1, Math.floor(ph!.seconds / 10)) : 0;
  const matrix = Math.round((c?.matrix_s || 0) / 10), n = Math.max(1, cards.length), all = n + photo + matrix;
  const step = Math.floor(now / TURN_MS), turn = step % all;
  const wake = <Hit x={0} y={0} w={SCR_W} h={SCR_H} label="Back to the keys" onPress={onWake} />;
  if (photo && ph!.mode === 2) return <><Photo api={api} id={shots[Math.floor(step / photo) % shots.length]} now={now} />{wake}</>;
  if (turn >= n + photo) return <><Matrix />{wake}</>;
  if (turn >= n) return <><Photo api={api} id={shots[Math.floor(step / all) % shots.length]} now={now} />{wake}</>;
  const card = cards[turn];

  const d = new Date(now), p = (v: number) => String(v).padStart(2, '0'), wall = c?.wallpaper, faint = wall ? DIM : FAINT;
  return (
    <>
      <Box x={0} y={0} w={SCR_W} h={SCR_H} c={BLACK} />
      {!!wall && <Image source={api.image(`/api/remote/wallpaper/clock.png?v=${wall}`)}
                        style={{ position: 'absolute', width: SCR_W * k, height: SCR_H * k }} />}
      <T x={12} y={16} f="clock" at="TL" w={160}>{`${p(d.getHours())}:${p(d.getMinutes())}`}</T>
      <T x={310} y={16} f="big" at="TR" w={150}>{DAY[d.getDay()]}</T>
      <T x={310} y={44} c={DIM} at="TR" w={160}>{`${d.getDate()} ${MONTH[d.getMonth()]} ${d.getFullYear()}`}</T>
      <T x={310} y={62} c={faint} at="TR" w={160}>
        {c?.position ? `${c.position.lat.toFixed(5)}, ${c.position.lon.toFixed(5)}` : c?.city ?? ''}</T>
      <Weather api={api} c={c} failed={failed} />
      {card === 'music' ? <MusicCard api={api} track={track!} at={trackAt} now={now} />
        : card === 'forecast' ? <Forecast c={c!} />
        : card === 'stocks' ? <Stocks stocks={c!.stocks} />
        : card === 'claude' ? <ClaudeCard u={use} failed={noUse} />
        : <Hint faint={faint} />}
      {wake}
      {card === 'stocks' && c!.stocks.length > 0 && <Hit x={4} y={FC_Y} w={SCR_W - 8} h={FC_H} round={8} label="Stocks" onPress={onStock} />}
    </>
  );
}

/** A photo of the library, full screen, with the time and the date on a dark plate in the corner (phClock). */
function Photo({ api, id, now }: { api: Api; id: string; now: number }) {
  const k = useK(), d = new Date(now), p = (v: number) => String(v).padStart(2, '0');
  return (
    <>
      <Box x={0} y={0} w={SCR_W} h={SCR_H} c={BLACK} />
      <Image source={api.image(`/api/remote/photo/${id}.jpg`)} style={{ position: 'absolute', width: SCR_W * k, height: SCR_H * k }} />
      <Box x={8} y={SCR_H - 42} w={166} h={34} r={10} c={CARD} />
      <T x={18} y={SCR_H - 24.5} f="big" at="ML" w={72}>{`${p(d.getHours())}:${p(d.getMinutes())}`}</T>
      <T x={92} y={SCR_H - 25} at="ML" w={80}>{`${DAY[d.getDay()].slice(0, 3)} ${d.getDate()} ${MONTH[d.getMonth()].slice(0, 3)}`}</T>
    </>
  );
}

/** "Tap anywhere to open NDeck" and the logo, centred together. */
function Hint({ faint }: { faint: string }) {
  const k = useK();
  return (
    <View style={{ position: 'absolute', left: 0, top: FC_Y * k, width: SCR_W * k, height: FC_H * k, flexDirection: 'row', gap: 8 * k,
                   alignItems: 'center', justifyContent: 'center' }}>
      <View style={{ width: 20 * k, height: 20 * k }}><DeckLogo x={0} y={0} s={20} /></View>
      <Inline c={faint}>Tap anywhere to open NDeck</Inline>
    </View>
  );
}

function Weather({ api, c, failed }: { api: Api; c: ClockData | null; failed: boolean }) {
  const k = useK(), pos = c?.position, w = c?.weather;
  const card = (
    <>
      <Box x={4} y={WX_Y} w={SCR_W - 8} h={WX_H} r={10} c={CARD} />
      {pos && (
        <View style={{ position: 'absolute', left: (MAP_X - 1) * k, top: (WX_Y + 3) * k, width: 74 * k, height: 66 * k, borderRadius: 4 * k,
                       borderWidth: k, borderColor: c565(0x4208), overflow: 'hidden' }}>
          <Image source={api.image(`/api/remote/map.png?v=${pos.map}`)} style={{ width: '100%', height: '100%' }} />
        </View>
      )}
    </>
  );
  if (!w) {
    const [a, b] = !c ? (failed ? ['NUI.os not reachable', 'Is the PC on?'] : ['Loading the weather...', ''])
      : !c.located ? ['Set your city in NUI.os', 'Clock screen tab, then Sync'] : ['Weather service not reachable', 'Trying again in a minute'];
    const x = pos ? MAP_X / 2 : SCR_W / 2, room = pos ? MAP_X - 16 : 300;
    return <>{card}<T x={x} y={WX_Y + 27} at="MC" w={room}>{a}</T><T x={x} y={WX_Y + 46} c={DIM} at="MC" w={room}>{b}</T></>;
  }
  const [icon, color, text] = look(w.code, w.day), t = deg(w.temp);
  // after the temperature: the 48 px digits are 27 wide, the minus 16, then the degree and the unit
  const tw = [...t].reduce((s, ch) => s + (ch === '-' ? 16 : 27), 0), rx = pos ? Math.max(76 + tw + 33, 150) : 200;
  // "-12" leaves less room before the map: a shorter word there
  const lines = [`Feels ${deg(w.feels)}°`, `${rx > 168 ? 'Hum.' : 'Humidity'} ${w.hum}%`, `Wind ${deg(w.wind)} ${c!.fahrenheit ? 'mph' : 'km/h'}`];
  return (
    <>
      {card}
      <Icon name={icon} x={12} y={WX_Y + 8} s={56} c={color} />
      <T x={76} y={WX_Y + 12} f="clock" at="TL" w={110}>{t}</T>
      <Box x={78 + tw} y={WX_Y + 14} w={8} h={8} r={4} bc={W} bw={2} />
      <T x={89 + tw} y={WX_Y + 12} f="big" at="TL" w={20}>{c!.fahrenheit ? 'F' : 'C'}</T>
      <T x={rx} y={WX_Y + (pos ? 6 : 4)} at="TL" w={pos ? MAP_X - 4 - rx : 112}>{text}</T>
      {lines.map((s, i) => pos
        ? <T key={i} x={rx} y={WX_Y + 28 + 14 * i} f="small" c={DIM} at="TL" w={90}>{s}</T>
        : <T key={i} x={rx} y={WX_Y + 20 + 16 * i} c={DIM} at="TL" w={112}>{s}</T>)}
    </>
  );
}

function Forecast({ c }: { c: ClockData }) {
  const cw = 75;
  return c.weather!.days.map((d, i) => {
    const x = 4 + i * (cw + 4), mid = x + cw / 2, [icon, color] = look(d.code, true);
    return (
      <Fragment key={d.t}>
        <Box x={x} y={FC_Y} w={cw} h={FC_H} r={8} c={CARD} />
        <T x={mid} y={FC_Y + 3} c={i ? DIM : W} at="TC" w={cw}>{i ? DAY[new Date(d.t * 1000).getUTCDay()].slice(0, 3) : 'Today'}</T>
        <Icon name={icon} x={mid - 14} y={FC_Y + 20} c={color} />
        <T x={mid - 1} y={FC_Y + 48} at="TR" w={cw / 2 - 2}>{`${deg(d.hi)}°`}</T>
        <T x={mid + 4} y={FC_Y + 48} c={DIM} at="TL" w={cw / 2 - 5}>{`${deg(d.lo)}°`}</T>
      </Fragment>
    );
  });
}

const price = (p: number) => p.toFixed(Math.abs(p) >= 1000 ? 0 : Math.abs(p) >= 1 ? 2 : 4);

function Stocks({ stocks }: { stocks: Stock[] }) {
  if (!stocks.length) {
    return <><Box x={4} y={FC_Y} w={SCR_W - 8} h={FC_H} r={8} c={CARD} /><T x={160} y={FC_Y + 33} at="MC">No prices for these symbols</T></>;
  }
  const w = 101, total = stocks.length * (w + 4) - 4;
  return stocks.map((s, i) => <StockCard key={s.s} s={s} x={(SCR_W - total) / 2 + i * (w + 4)} w={w} />);
}

function StockCard({ s, x, w }: { s: Stock; x: number; w: number }) {
  const k = useK(), up = s.c >= 0, col = up ? OK : BAD;
  const cx = x + 5, cw = w - 10, cy = FC_Y + 35, ch = FC_H - 39;
  const lo = Math.min(s.b, ...s.pts), hi = Math.max(s.b, ...s.pts), flat = hi - lo < 1e-6;
  const yOf = (v: number) => cy + ch - 1 - (flat ? 0.5 : (v - lo) / (hi - lo)) * (ch - 1);
  const pts = s.pts.map((v, i) => `${cx + (i * cw) / Math.max(1, s.pts.length - 1)},${yOf(v)}`);
  return (
    <>
      <Box x={x} y={FC_Y} w={w} h={FC_H} r={8} c={CARD} />
      <View style={{ position: 'absolute', left: (x + 6) * k, top: (FC_Y + 1) * k, width: (w - 11) * k, height: 18 * k, flexDirection: 'row',
                     alignItems: 'center', gap: 4 * k }}>
        <Text numberOfLines={1} allowFontScaling={false} style={[fontStyle('text', k, W), { flex: 1, lineHeight: 18 * k }]}>{s.s.split('.')[0]}</Text>
        <Inline f="small" c={col}>{`${up ? '+' : ''}${s.c.toFixed(Math.abs(s.c) >= 10 ? 1 : 2)}%`}</Inline>
      </View>
      <View style={{ position: 'absolute', left: (x + 6) * k, top: (FC_Y + 16) * k, height: 18 * k, flexDirection: 'row', alignItems: 'center', gap: 3 * k }}>
        <Inline>{price(s.p)}</Inline><Inline f="small" c={DIM}>{s.cur}</Inline>
      </View>
      {pts.length > 1 && (
        <Art x={x} y={cy - 1} w={w} h={ch + 2}>
          <Path d={`M${pts.join('L')}L${cx + cw},${cy + ch}L${cx},${cy + ch}Z`} fill={mix(col, CARD, 55)} />
          <Line x1={cx} x2={cx + cw} y1={yOf(s.b)} y2={yOf(s.b)} stroke={DIM} strokeWidth={0.8} strokeDasharray="1 2" />
          <Polyline points={pts.join(' ')} stroke={col} strokeWidth={1.3} fill="none" />
        </Art>
      )}
    </>
  );
}

function MusicCard({ api, track, at, now }: { api: Api; track: Track; at: number; now: number }) {
  const x = 75, w = 237, y = FC_Y + 50, pos = trackPos(track, at, now), len = track.duration || 0, bw = w - 82;
  return (
    <>
      <Box x={4} y={FC_Y} w={SCR_W - 8} h={FC_H} r={8} c={CARD} />
      <Cover api={api} art={track.art} x={9} y={FC_Y + 5} s={56} />
      <T x={x} y={FC_Y + 6} at="TL" w={w - 6}>{track.title || '(no title)'}</T>
      <T x={x} y={FC_Y + 25} c={DIM} at="TL" w={w - 6}>{[track.artist, track.app].filter(Boolean).join('  -  ')}</T>
      <Box x={x} y={y + 4} w={bw} h={3} r={1} c={c565(0x39e7)} />
      {len > 0 && <Box x={x} y={y + 4} w={Math.max(3, (bw * pos) / len)} h={3} r={1} c={OK} />}
      <T x={x + w - 5} y={y + 5.5} f="small" c={DIM} at="MR" w={76}>{mmss(pos) + (len ? ' / ' + mmss(len) : '')}</T>
    </>
  );
}

function ClaudeCard({ u, failed }: { u: Claude | null; failed: boolean }) {
  const cw = 97;
  const column = (i: number, label: string, v: string, sub: string, c = W) => (
    <>
      <T x={14 + i * cw} y={FC_Y + 23} f="small" c={DIM} at="TL" w={cw - 4}>{label}</T>
      <T x={14 + i * cw} y={FC_Y + 32} c={c} at="TL" w={cw - 4}>{v}</T>
      <T x={14 + i * cw} y={FC_Y + 49} f="small" c={DIM} at="TL" w={cw - 4}>{sub}</T>
    </>
  );
  return (
    <>
      <Box x={4} y={FC_Y} w={SCR_W - 8} h={FC_H} r={8} c={CARD} />
      <Spark x={16} y={FC_Y + 11} />
      <T x={28} y={FC_Y + 11} w={100}>Claude Code</T>
      {!u?.ok ? (
        <T x={160} y={FC_Y + 42} c={DIM} at="MC">
          {u ? 'Claude Code not found on the PC' : failed ? 'NUI.os not reachable' : 'Loading usage...'}</T>
      ) : (
        <>
          <T x={308} y={FC_Y + 11} f="small" c={DIM} at="MR" w={180}>
            {(u.act ? `${Math.floor(u.bl / 60)}h ${String(u.bl % 60).padStart(2, '0')}m left  ` : '') + u.m}</T>
          {u.act ? column(0, '5H BLOCK', fmtTokens(u.bt), `resets ${u.br}`, CLAUDE) : column(0, '5H BLOCK', '-', 'no block running', DIM)}
          {!!u.act && <Progress x={14} y={FC_Y + 61} w={cw - 14} h={3} pct={((300 - Math.min(u.bl, 300)) * 100) / 300} c={CLAUDE} />}
          {column(1, 'TODAY', fmtTokens(u.td), `${u.tn} ${u.tn === 1 ? 'reply' : 'replies'}`)}
          {column(2, 'OUTPUT', fmtTokens(u.to), `${u.ts} session${u.ts === 1 ? '' : 's'}`)}
        </>
      )}
    </>
  );
}
