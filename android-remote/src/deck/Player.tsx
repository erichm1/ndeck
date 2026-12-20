// The audio player (drawPlayer): what plays on the PC, its cover, the progress and five round buttons.
import { ReactNode, useEffect, useRef, useState } from 'react';
import { Image, Pressable, Text, View } from 'react-native';
import { Defs, LinearGradient, Path, Polygon, Rect, Stop } from 'react-native-svg';

import { Api, Command, Track } from '../api';
import { useNow } from './hooks';
import { Art, BLACK, Box, c565, CARD, DIM, Dot, fontStyle, Icon, IconName, INK, mix, mmss, OK, SCR_H, SCR_W, T, useK, ViewHeader, W } from './ui';

const ART_Y = 36, TX = 116, PROG_Y = 146, BTN_Y = 202, FADE_Y = PROG_Y - 12, QUIET_MS = 20000;
// each source's colour, and whether its mark is dark
const SOURCE: Record<string, [number, boolean?]> = {
  spotify: [0x1eac, true], youtube: [0xf800], vlc: [0xfc40], deezer: [0xa1df], apple: [0xf969], tidal: [0xffff, true],
  soundcloud: [0xfaa0], amazon: [0x269b, true], twitch: [0x923f], netflix: [0xe042], browser: [0x443e], media: [0x03da],
};
const MARK: Record<string, IconName> = { soundcloud: 'cloud', twitch: 'live-tv', netflix: 'movie', browser: 'language', media: 'play-arrow' };
const BUTTONS: [number, IconName, Command, string][] = [
  [34, 'volume-down', 'volume_down', 'Volume down'], [97, 'skip-previous', 'previous', 'Previous'],
  [160, 'play-arrow', 'play_pause', 'Play or pause'], [223, 'skip-next', 'next', 'Next'], [286, 'volume-up', 'volume_up', 'Volume up']];

/** Where the song is now: it went on since NUI.os said so (at). */
export function trackPos(t: Track, at: number, now: number) {
  const p = (t.position || 0) + (t.playing ? Math.max(0, now - at) / 1000 : 0);
  return t.duration ? Math.min(p, t.duration) : p;
}

export function Cover({ api, art, x, y, s }: { api: Api; art?: string; x: number; y: number; s: number }) {
  const k = useK(), i = s >= 90 ? 56 : 28;
  if (!art) {
    return <><Box x={x} y={y} w={s} h={s} r={8} c={CARD} /><Icon name="music-note" x={x + (s - i) / 2} y={y + (s - i) / 2} s={i} c={DIM} /></>;
  }
  return <Image source={api.image(`/api/nowplaying/art.png?v=${art}`)} fadeDuration={0}
                style={{ position: 'absolute', left: x * k, top: y * k, width: s * k, height: s * k, borderRadius: 8 * k }} />;
}

/** The source as a bar tile: its colour with its mark, 12 x 12 in the middle (sourceShapes). */
function Source({ id }: { id: string }) {
  const [col, dark] = SOURCE[id] || [0x6b4d], ink = dark ? INK : W, x = 288, gx = x + 4, gy = 8;
  let mark: ReactNode = null;
  if (id === 'spotify') {
    mark = [[12, 0.43, 2], [9, 0.47, 1.8], [6, 0.52, 1.6]].map(([r, t, w]) => {
      const dx = r * Math.sin(t), y = gy + 15 - r * Math.cos(t);
      return <Path key={r} d={`M${gx + 6 - dx} ${y}A${r} ${r} 0 0 1 ${gx + 6 + dx} ${y}`} stroke={ink} strokeWidth={w} strokeLinecap="round" fill="none" />;
    });
  } else if (id === 'youtube') {
    mark = <Polygon points={`${gx + 3.5},${gy + 2} ${gx + 10.5},${gy + 6} ${gx + 3.5},${gy + 10}`} fill={ink} />;
  } else if (id === 'vlc') {
    mark = (
      <>
        <Polygon points={`${gx + 4.5},${gy + 0.5} ${gx + 7.5},${gy + 0.5} ${gx + 10},${gy + 9} ${gx + 2},${gy + 9}`} fill={ink} />
        <Rect x={gx + 1} y={gy + 3} width={10} height={1.5} fill={c565(col)} />
        <Rect x={gx + 1} y={gy + 6} width={10} height={1.5} fill={c565(col)} />
        <Rect x={gx + 0.5} y={gy + 9.5} width={11} height={2.5} rx={1} fill={ink} />
      </>
    );
  } else if (id === 'deezer') {
    mark = [4, 8, 6, 11].map((h, i) => <Rect key={i} x={gx + 0.5 + 3 * i} y={gy + 11.5 - h} width={2} height={h} rx={0.5} fill={ink} />);
  } else if (id === 'tidal') {
    mark = [[2.5, 4], [6, 4], [9.5, 4], [6, 7.5]].map(([a, b], i) => (
      <Polygon key={i} fill={ink} points={`${gx + a},${gy + b - 1.7} ${gx + a + 1.7},${gy + b} ${gx + a},${gy + b + 1.7} ${gx + a - 1.7},${gy + b}`} />
    ));
  }
  return (
    <>
      <Box x={x} y={4} w={20} h={20} r={4} c={c565(col)} />
      {mark ? <Art x={x} y={4} w={20} h={20}>{mark}</Art> : <Icon name={MARK[id] || 'music-note'} x={gx} y={gy} s={12} c={ink} />}
    </>
  );
}

export function Player({ api, track, at, failed, onBack, onCommand, onQuiet }: {
  api: Api; track: Track | null; at: number; failed: boolean; onBack: () => void; onCommand: (c: Command) => void; onQuiet: () => void;
}) {
  const now = useNow(1000), k = useK();
  const [lit, setLit] = useState(-1);
  const t = track?.ok ? track : null, playing = !!t?.playing;
  // nothing plays and nobody touches it for 20 s: the clock takes over, like on the deck
  const since = useRef(Date.now()), quiet = useRef(onQuiet);
  quiet.current = onQuiet;
  useEffect(() => {
    if (playing || !track) since.current = now;
    else if (now - since.current > QUIET_MS) { since.current = now; quiet.current(); }
  }, [now, playing, track]);

  const tint = t?.tint || BLACK, w = SCR_W - TX - 8;
  const under = (y: number) => mix(tint, BLACK, 255 - ((y - FADE_Y) * 255) / (SCR_H - FADE_Y));        // the background at row y
  const dim = t?.tint ? mix(W, tint, 175) : DIM, faint = mix(W, under(PROG_Y + 12), 170);
  const pos = t ? trackPos(t, at, now) : 0, len = t?.duration || 0, done = len ? (300 * pos) / len : 0;
  return (
    <>
      <Art>
        <Defs>
          <LinearGradient id="fade" x1={0} y1={FADE_Y} x2={0} y2={SCR_H} gradientUnits="userSpaceOnUse">
            <Stop offset="0" stopColor={tint} /><Stop offset="1" stopColor={BLACK} />
          </LinearGradient>
        </Defs>
        <Rect x={0} y={28} width={SCR_W} height={SCR_H - 28} fill="url(#fade)" />
      </Art>
      <ViewHeader onBack={onBack}>
        {t ? <><T x={282} y={14} at="MR" w={180}>{t.app}</T><Source id={t.src || 'other'} /></>
          : <T x={310} y={14} c={DIM} at="MR" w={150}>Audio player</T>}
      </ViewHeader>
      <Cover api={api} art={t?.art} x={10} y={ART_Y} s={96} />
      {t ? (
        <View style={{ position: 'absolute', left: TX * k, top: (ART_Y - 4) * k, width: w * k, minHeight: 104 * k }}>
          <Text numberOfLines={2} allowFontScaling={false} style={[fontStyle('big', k, W), { lineHeight: 25 * k }]}>{t.title || '(no title)'}</Text>
          <Text numberOfLines={1} allowFontScaling={false} style={[fontStyle('text', k, W), { lineHeight: 18 * k, marginTop: 4 * k }]}>{t.artist}</Text>
          {!!t.album && <Text numberOfLines={1} allowFontScaling={false} style={[fontStyle('text', k, dim), { lineHeight: 18 * k }]}>{t.album}</Text>}
          {!playing && <Text allowFontScaling={false} style={[fontStyle('text', k, c565(0xfd20)), { lineHeight: 18 * k, marginTop: 'auto' }]}>paused</Text>}
        </View>
      ) : (
        <>
          <T x={TX} y={ART_Y + 4} f="big" at="TL" w={w}>{failed ? 'PC not reachable' : track ? 'Nothing playing' : 'Loading...'}</T>
          {(failed || track) && <T x={TX} y={ART_Y + 36} c={dim} at="TL" w={SCR_W - TX}>{failed ? 'Start NUI.os' : 'Play music in Spotify,'}</T>}
          {track && !failed && <T x={TX} y={ART_Y + 54} c={dim} at="TL" w={w}>Deezer, a browser...</T>}
        </>
      )}
      {t && (
        <>
          <Box x={10} y={PROG_Y} w={300} h={5} r={2} c={mix(W, under(PROG_Y), 60)} />
          {done > 0 && <Box x={10} y={PROG_Y} w={Math.max(done, 5)} h={5} r={2} c={OK} />}
          {len > 0 && <Dot x={10 + done} y={PROG_Y + 2.5} r={5} c={W} />}
          <T x={10} y={PROG_Y + 8} c={faint} at="TL" w={80}>{mmss(pos)}</T>
          <T x={310} y={PROG_Y + 8} c={faint} at="TR" w={80}>{len ? mmss(len) : 'live'}</T>
        </>
      )}
      {BUTTONS.map(([x, icon, cmd, label], i) => {
        const main = cmd === 'play_pause', r = main ? 27 : 22, on = lit === i;
        return (
          <Pressable key={cmd} accessibilityRole="button" accessibilityLabel={label} hitSlop={4 * k}
                     onPressIn={() => setLit(i)} onPressOut={() => setLit(-1)}
                     onPress={() => { since.current = Date.now(); onCommand(cmd); }}
                     style={{ position: 'absolute', left: (x - r) * k, top: (BTN_Y - r) * k, width: 2 * r * k, height: 2 * r * k, borderRadius: r * k,
                              backgroundColor: main ? (on ? c565(0x1c83) : OK) : on ? c565(0x4208) : mix(W, under(BTN_Y), 28) }}>
            {main && playing
              ? <><Box x={r - 9} y={r - 11} w={6} h={22} r={2} c={BLACK} /><Box x={r + 3} y={r - 11} w={6} h={22} r={2} c={BLACK} /></>
              : <Icon name={icon} x={r - 14} y={r - 14} c={main ? BLACK : W} />}
          </Pressable>
        );
      })}
    </>
  );
}
