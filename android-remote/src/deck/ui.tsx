// The deck's screen on the phone: 320 x 240 units like the CYD's panel, scaled to the space there is. Each
// screen is drawn with these pieces at the coordinates src/main.cpp uses, so the two can be compared line by line.
import MaterialIcons from '@expo/vector-icons/MaterialIcons';
import { createContext, ReactNode, useContext } from 'react';
import { Pressable, StyleProp, Text, TextStyle, View } from 'react-native';
import Svg, { Path } from 'react-native-svg';

export const SCR_W = 320, SCR_H = 240, BAR_H = 28;

export const Scale = createContext(1);              // phone pixels per deck pixel
export const useK = () => useContext(Scale);

/** One of the firmware's RGB565 colours (0x2124) as #rrggbb, the bits spread like the panel does. */
export function c565(v: number) {
  const r = (v >> 11) & 31, g = (v >> 5) & 63, b = v & 31;
  return hex((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2));
}
const hex = (r: number, g: number, b: number) => '#' + [r, g, b].map(x => Math.round(x).toString(16).padStart(2, '0')).join('');
/** mix(a, b, 60): a over b with alpha 60 of 255, like the firmware's mix(). */
export function mix(a: string, b: string, alpha: number) {
  const p = (s: string) => [1, 3, 5].map(i => parseInt(s.slice(i, i + 2), 16));
  const [x, y] = [p(a), p(b)], t = alpha / 255;
  return hex(x[0] * t + y[0] * (1 - t), x[1] * t + y[1] * (1 - t), x[2] * t + y[2] * (1 - t));
}

export const W = '#ffffff', BLACK = '#000000';
export const BAR_BG = c565(0x18e3), CARD = c565(0x2124), DIM = c565(0x9cf3), OK = c565(0x2fe6), BAD = c565(0xf8c3);
export const INK = '#0b0b0c', GREEN = '#44d62c', SD_COL = c565(0xfd20), DIVIDER = c565(0x18e3), CLAUDE = '#d97757';

// The deck's fonts (src/fonts_hd.h) are cut from Noto Sans SC, whose Latin letters are Source Sans at 113 %.
// asc: how far the tallest letter rises over the baseline, desc: how far the lowest falls under it (in sizes).
const FONT_SCALE = 1.13;
export const F = {
  small: { size: 10, family: 'SourceSans3_500Medium', asc: 0.88, desc: 0.22 },        // font 1
  text: { size: 15, family: 'SourceSans3_500Medium', asc: 0.88, desc: 0.22 },         // font 2
  label: { size: 15, family: 'SourceSans3_600SemiBold', asc: 0.88, desc: 0.22 },      // the keys' labels, the toast
  big: { size: 22, family: 'SourceSans3_700Bold', asc: 0.88, desc: 0.22 },            // font 4
  clock: { size: 48, family: 'SourceSans3_600SemiBold', asc: 0.74, desc: 0.01 },      // font 7
} as const;
export type FontName = keyof typeof F;
const LINE = 1.6, BASE = LINE / 2 + 0.355;          // a line's height, and where its baseline falls (in sizes)

export function fontStyle(f: FontName, k: number, color: string): TextStyle {
  return { fontFamily: F[f].family, fontSize: F[f].size * FONT_SCALE * k, lineHeight: F[f].size * LINE * k, color,
           includeFontPadding: false };
}

type At = `${'T' | 'M' | 'B'}${'L' | 'C' | 'R'}`;    // the firmware's text datums: TL_DATUM, MC_DATUM...
/** One line of text with its datum at x, y; w: the room it has (the end is cut with "..."). */
export function T({ x, y, f = 'text', c = W, at = 'ML', w, children, style }: {
  x: number; y: number; f?: FontName; c?: string; at?: At; w?: number; children: ReactNode; style?: StyleProp<TextStyle>;
}) {
  const k = useK(), { size, asc, desc } = F[f];
  const room = w ?? (at[1] === 'L' ? SCR_W - x : at[1] === 'R' ? x : 2 * Math.min(x, SCR_W - x));
  const left = at[1] === 'L' ? x : at[1] === 'R' ? x - room : x - room / 2;
  const base = at[0] === 'T' ? y + asc * size : at[0] === 'B' ? y - desc * size : y + ((asc - desc) / 2) * size;
  return (
    <Text numberOfLines={1} ellipsizeMode="tail" allowFontScaling={false}
          style={[fontStyle(f, k, c), { position: 'absolute', left: left * k, width: room * k, top: (base - BASE * size) * k,
            textAlign: at[1] === 'L' ? 'left' : at[1] === 'R' ? 'right' : 'center' }, style]}>
      {children}
    </Text>
  );
}
/** Text inside a row (pills and chips size themselves around it). */
export function Inline({ f = 'text', c = W, children }: { f?: FontName; c?: string; children: ReactNode }) {
  const k = useK();
  return <Text numberOfLines={1} allowFontScaling={false} style={[fontStyle(f, k, c), { lineHeight: F[f].size * 1.25 * k }]}>{children}</Text>;
}

/** A rectangle: fillRect, fillRoundRect (r) and drawRoundRect (bc, bw). */
export function Box({ x, y, w, h, r = 0, c, bc, bw = 1, children }: {
  x: number; y: number; w: number; h: number; r?: number; c?: string; bc?: string; bw?: number; children?: ReactNode;
}) {
  const k = useK();
  return (
    <View style={{ position: 'absolute', left: x * k, top: y * k, width: w * k, height: h * k, borderRadius: r * k,
                   backgroundColor: c, borderColor: bc, borderWidth: bc ? bw * k : 0, overflow: children ? 'hidden' : undefined }}>
      {children}
    </View>
  );
}
export function Dot({ x, y, r, c, bc }: { x: number; y: number; r: number; c?: string; bc?: string }) {
  return <Box x={x - r} y={y - r} w={2 * r} h={2 * r} r={r} c={c} bc={bc} />;
}

export type IconName = keyof typeof MaterialIcons.glyphMap;
/** A Material icon: the firmware keeps the same ones as bitmaps of 12, 28 and 56 px. */
export function Icon({ name, x, y, s = 28, c = W }: { name: IconName; x: number; y: number; s?: number; c?: string }) {
  const k = useK();
  return <MaterialIcons name={name} size={s * k} color={c} allowFontScaling={false}
                        style={{ position: 'absolute', left: x * k, top: y * k, width: s * k, height: s * k, lineHeight: s * k }} />;
}

/** Shapes in the deck's coordinates, in the box x, y, w, h. */
export function Art({ x = 0, y = 0, w = SCR_W, h = SCR_H, children }: { x?: number; y?: number; w?: number; h?: number; children: ReactNode }) {
  const k = useK();
  return (
    <View pointerEvents="none" style={{ position: 'absolute', left: x * k, top: y * k }}>
      <Svg width={w * k} height={h * k} viewBox={`${x} ${y} ${w} ${h}`}>{children}</Svg>
    </View>
  );
}
/** drawSmoothArc(): a ring from angle a0 to a1; 0 is straight down, clockwise. */
export function arc(cx: number, cy: number, ro: number, ri: number, a0: number, a1: number) {
  const r = (ro + ri) / 2, p = (a: number) => `${cx - r * Math.sin((a * Math.PI) / 180)} ${cy + r * Math.cos((a * Math.PI) / 180)}`;
  return `M${p(a0)}A${r} ${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${p(a1)}`;
}
/** The ring gauges of the Claude Code and Monitor views: open at the bottom, pct % of it filled. */
export function Gauge({ x, y, ro, ri, pct, c }: { x: number; y: number; ro: number; ri: number; pct: number; c: string }) {
  const sw = ro - ri, p = Math.max(0, Math.min(100, pct));
  return (
    <Art x={x - ro - 1} y={y - ro - 1} w={2 * ro + 2} h={2 * ro + 2}>
      <Path d={arc(x, y, ro, ri, 50, 310)} stroke={c565(0x2945)} strokeWidth={sw} strokeLinecap="round" fill="none" />
      {p > 0 && <Path d={arc(x, y, ro, ri, 50, 50 + Math.max(2, (260 * p) / 100))} stroke={c} strokeWidth={sw} strokeLinecap="round" fill="none" />}
    </Art>
  );
}

/** A zone that can be tapped; what is under it is drawn by the others. */
export function Hit({ x, y, w, h, label, onPress, round }: {
  x: number; y: number; w: number; h: number; label: string; onPress: () => void; round?: number;
}) {
  const k = useK();
  return <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel={label}
                    style={({ pressed }) => ({ position: 'absolute', left: x * k, top: y * k, width: w * k, height: h * k,
                      borderRadius: (round ?? 0) * k, backgroundColor: pressed ? 'rgba(255,255,255,0.13)' : undefined })} />;
}

/** The NDeck logo: a green tile, an N and three dots (logoShapes). */
export function DeckLogo({ x, y, s }: { x: number; y: number; s: number }) {
  const u = s / 64, X = (v: number) => x + v * u, Y = (v: number) => y + v * u;
  const dots = [24, 32, 40].map(d => `M${X(d - 2.6)} ${Y(52)}a${2.6 * u} ${2.6 * u} 0 1 0 ${5.2 * u} 0a${2.6 * u} ${2.6 * u} 0 1 0 ${-5.2 * u} 0`).join('');
  return (
    <>
      <Box x={x} y={y} w={s} h={s} r={14 * u} c={GREEN} />
      <Art x={x} y={y} w={s} h={s}>
        <Path fill={INK} d={`M${X(16)} ${Y(13)}H${X(25)}V${Y(44)}H${X(16)}ZM${X(39)} ${Y(13)}H${X(48)}V${Y(44)}H${X(39)}ZM${X(16)} ${Y(13)}H${X(25)}L${X(48)} ${Y(44)}H${X(39)}Z`} />
        <Path fill={INK} d={dots} />
      </Art>
    </>
  );
}

/** "< NDeck": the header of the player, Claude Code and Monitor views. A tap goes back to the keys. */
export function ViewHeader({ onBack, children }: { onBack: () => void; children?: ReactNode }) {
  return (
    <>
      <Box x={0} y={0} w={SCR_W} h={BAR_H} c={BAR_BG} />
      <Art x={8} y={4} w={14} h={20}><Path d="M17.5 8L11.5 14L17.5 20" stroke={W} strokeWidth={2} fill="none" /></Art>
      <DeckLogo x={24} y={4} s={20} />
      <T x={50} y={14} w={70}>NDeck</T>
      {children}
      <Hit x={0} y={0} w={SCR_W} h={BAR_H + 4} label="Back to the keys" onPress={onBack} />
    </>
  );
}

/** "<- Title", the logo on the right: Settings, Network, About, Storage (drawSettingsHeader). */
export function MenuHeader({ title, onBack, children }: { title: string; onBack: () => void; children?: ReactNode }) {
  return (
    <>
      <Art x={8} y={4} w={20} h={20}><Path d="M24 13.5H10.5M16.5 7.5L10.5 13.5L16.5 19.5" stroke={W} strokeWidth={2} fill="none" /></Art>
      <T x={36} y={15} f="big" w={200}>{title}</T>
      {children}
      <DeckLogo x={292} y={4} s={20} />
      <Box x={0} y={BAR_H - 1} w={SCR_W} h={1} c={DIVIDER} />
      <Hit x={0} y={0} w={160} h={BAR_H} label="Back" onPress={onBack} />
    </>
  );
}
export function Chevron({ x, y, c = DIM }: { x: number; y: number; c?: string }) {
  return <Art x={x - 1} y={y - 7} w={10} h={14}><Path d={`M${x + 0.5} ${y - 5}L${x + 5.5} ${y}L${x + 0.5} ${y + 5}`} stroke={c} strokeWidth={1.8} fill="none" /></Art>;
}
/** drawProgress(): a thin bar, pct % of it in colour. */
export function Progress({ x, y, w, h, pct, c }: { x: number; y: number; w: number; h: number; pct: number; c: string }) {
  const p = Math.max(0, Math.min(100, pct));
  return (
    <>
      <Box x={x} y={y} w={w} h={h} r={h / 2} c={c565(0x39e7)} />
      {p > 0 && <Box x={x} y={y} w={Math.max(h, (w * p) / 100)} h={h} r={h / 2} c={c} />}
    </>
  );
}

// ---- numbers as the deck writes them ----
export function fmtSize(b?: number | null) {
  const n = b || 0;
  if (n >= 1000 * 1048576) return (n / 1073741824).toFixed(2) + ' GB';
  if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
  return n >= 1024 ? Math.floor(n / 1024) + ' KB' : n + ' B';
}
export const fmtKB = (b?: number | null) => ((b || 0) >= 1048576 ? ((b || 0) / 1048576).toFixed(1) + 'M' : Math.floor((b || 0) / 1024) + 'K');
export function mmss(s: number) {
  const n = Math.max(0, Math.floor(s)), p = (v: number) => String(v).padStart(2, '0');
  return n >= 3600 ? `${Math.floor(n / 3600)}:${p(Math.floor(n / 60) % 60)}:${p(n % 60)}` : `${Math.floor(n / 60)}:${p(n % 60)}`;
}
export function fmtTokens(n: number) {
  if (n < 1000) return String(n);
  if (n < 10000) return (n / 1000).toFixed(1) + 'K';
  if (n < 1e6) return Math.floor(n / 1000) + 'K';
  if (n < 1e9) return (n / 1e6).toFixed(n < 1e8 ? 1 : 0) + 'M';
  return (n / 1e9).toFixed(n < 1e10 ? 2 : 1) + 'B';
}
