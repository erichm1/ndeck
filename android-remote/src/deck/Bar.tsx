// The deck's top bar (barShapes): < | logo, apps | badges | moon, settings, WiFi, Bluetooth | page dots | >
import { ReactNode } from 'react';
import { Line, Path, Polygon } from 'react-native-svg';

import { Bar as BarState } from '../api';
import { Art, BAD, BAR_BG, BAR_H, BLACK, Box, c565, DeckLogo, Dot, Hit, Icon, IconName, INK, OK, SCR_W, SD_COL, W } from './ui';

export const LIGHT = 3, EINK = 4, HD = 5;             // themes
const LOGO_X = 22, APPS_X = 48, BADGES_X = APPS_X + 28, DOTS_END = 298;
export const barBg = (theme: number) => (theme === EINK ? W : theme === HD ? c565(0x10e4) : BAR_BG);
export const pageBg = (theme: number) => (theme === LIGHT ? c565(0xd69a) : theme === EINK ? W : theme === HD ? c565(0x0862) : BLACK);

function Tile({ x, c, on = true, theme, children }: {
  x: number; c: string; on?: boolean; theme: number; children: (ink: string) => ReactNode;
}) {
  const eink = theme === EINK;             // black and white: "off" is a white tile with a black edge
  return (
    <>
      <Box x={x} y={4} w={20} h={20} r={4} c={eink ? (on ? BLACK : W) : c} bc={eink && !on ? BLACK : undefined} />
      {children(eink ? (on ? W : BLACK) : INK)}
    </>
  );
}

function Glyph({ x, c, name, on, under, theme }: {
  x: number; c: string; name: IconName; on?: boolean; under?: IconName; theme: number;
}) {
  return (
    <Tile x={x} c={c} on={on} theme={theme}>{ink => (
      <>
        {under && <Icon name={under} x={x + 4} y={8} s={12} c={ink + '46'} />}
        <Icon name={name} x={x + 4} y={8} s={12} c={ink} />
      </>
    )}</Tile>
  );
}

/** A neon badge: its colours are the same on every theme. */
function Neon({ x, edge, glowIn, glowOut }: { x: number; edge: string; glowIn: string; glowOut: string }) {
  return (
    <>
      <Box x={x - 2} y={2} w={24} h={24} r={6} c={glowOut} />
      <Box x={x - 1} y={3} w={22} h={22} r={5} c={glowIn} />
      <Box x={x} y={4} w={20} h={20} r={4} c={c565(0x18a2)} bc={edge} />
    </>
  );
}

export function Rune({ x, ink }: { x: number; ink: string }) {
  const y = 14.5, p = { stroke: ink, strokeWidth: 1.8, strokeLinecap: 'round' as const };
  return (
    <Art x={x} y={4} w={20} h={20}>
      <Line x1={x + 10} y1={y - 6} x2={x + 10} y2={y + 6} {...p} />
      <Path d={`M${x + 7} ${y + 3}L${x + 13} ${y - 3}L${x + 10} ${y - 6}M${x + 7} ${y - 3}L${x + 13} ${y + 3}L${x + 10} ${y + 6}`}
            {...p} fill="none" />
    </Art>
  );
}

export function BtTile({ x, on, theme }: { x: number; on: boolean; theme: number }) {
  return <Tile x={x} c={on ? OK : BAD} on={on} theme={theme}>{ink => <Rune x={x} ink={ink} />}</Tile>;
}

export function WifiTile({ x, rssi, theme }: { x: number; rssi: number | null; theme: number }) {
  if (rssi == null) return <Glyph x={x} theme={theme} c={BAD} name="wifi-off" on={false} />;
  return <Glyph x={x} theme={theme} c={OK} under="wifi" name={rssi > -65 ? 'wifi' : rssi > -75 ? 'wifi-2-bar' : 'wifi-1-bar'} />;
}

export function Bar({ theme, bar, optimize, pages, page, onPrev, onNext, onSleep, onSettings, onStorage }: {
  theme: number; bar: BarState; optimize: boolean; pages: number; page: number;
  onPrev: () => void; onNext: () => void; onSleep: () => void; onSettings: () => void; onStorage: () => void;
}) {
  const fg = theme === EINK ? BLACK : W;
  // The deck's order, with more air: its 3-4 px gaps look crammed as large as a phone shows them. The arrows sit
  // nearer the edges, and the tiles are 6 px apart, or 5 or 4 (the deck's) when many pages take the room.
  const dotsW = pages > 1 ? (pages - 1) * 6 + 5 : 0, bt = DOTS_END - (dotsW ? dotsW + 7 : 0) - 20;
  const place = (gap: number) => {
    const step = 20 + gap, wifi = bt - step, gear = wifi - step, moon = gear - step, sd = moon - step;
    const opt = (bar.sd ? sd : moon) - step - 2, music = optimize ? opt - step - 4 : opt;
    return { wifi, gear, moon, sd, opt, music };
  };
  const { wifi, gear, moon, sd, opt, music } = [6, 5].map(place).find(p => p.music >= BADGES_X) ?? place(4);
  const moonX = moon - (bar.sd || optimize || bar.music ? 2 : 8);       // its zone never covers a badge
  return (
    <>
      <Box x={0} y={0} w={SCR_W} h={BAR_H} c={barBg(theme)} />
      {(theme === EINK || theme === HD) && <Box x={0} y={BAR_H - 1} w={SCR_W} h={1} c={theme === HD ? c565(0x2987) : BLACK} />}
      <DeckLogo x={LOGO_X} y={4} s={20} />
      {bar.apps !== '' && (
        <Glyph x={APPS_X} theme={theme} c={c565({ D: 0x3d9f, P: 0x46a5, B: 0xfd20 }[bar.apps])}
               name={bar.apps === 'D' ? 'desktop-windows' : bar.apps === 'P' ? 'smartphone' : 'power'} />
      )}
      {bar.music && music >= BADGES_X && (
        <>
          <Neon x={music} edge={c565(0xb27f)} glowIn={c565(0x6973)} glowOut={c565(0x30a9)} />
          <Icon name="music-note" x={music + 4} y={8} s={12} c={c565(0xdd9f)} />
        </>
      )}
      {optimize && (
        <>
          <Neon x={opt} edge={c565(0xf95a)} glowIn={c565(0xa0f2)} glowOut={c565(0x5869)} />
          <Art x={opt} y={4} w={20} h={20}>
            <Path d={`M${opt + 7} 19V10H${opt + 10.5}a2.5 2.5 0 0 1 0 5H${opt + 7}`} stroke={c565(0xfc7e)} strokeWidth={2} fill="none" />
          </Art>
        </>
      )}
      {bar.sd && <Glyph x={sd} theme={theme} c={SD_COL} name="sd-card" />}
      <Glyph x={moon} theme={theme} c={c565(0xbdff)} name="bedtime" />
      <Glyph x={gear} theme={theme} c={c565(0x8c51)} name="settings" />
      <WifiTile x={wifi} rssi={bar.rssi} theme={theme} />
      <BtTile x={bt} on={bar.bt} theme={theme} />
      {pages > 1 && (
        <>
          <Art w={SCR_W} h={BAR_H}>
            <Polygon points="4,14.5 14,7.5 14,21.5" fill={fg} />
            <Polygon points="316,14.5 306,7.5 306,21.5" fill={fg} />
          </Art>
          {Array.from({ length: pages }, (_, i) => (
            <Dot key={i} x={DOTS_END + 2.5 - dotsW + i * 6} y={14.5} r={2.5} c={i === page ? fg : c565(theme === EINK ? 0xc618 : 0x4208)} />
          ))}
          <Hit x={0} y={0} w={44} h={BAR_H} label="Previous page" onPress={onPrev} />
          <Hit x={SCR_W - 44} y={0} w={44} h={BAR_H} label="Next page" onPress={onNext} />
        </>
      )}
      {bar.sd && <Hit x={sd - 2} y={0} w={24} h={BAR_H} label="Storage" onPress={onStorage} />}
      <Hit x={moonX} y={0} w={gear - 2 - moonX} h={BAR_H} label="Clock screen" onPress={onSleep} />
      <Hit x={gear - 2} y={0} w={wifi + 12 - gear} h={BAR_H} label="Settings" onPress={onSettings} />
    </>
  );
}
