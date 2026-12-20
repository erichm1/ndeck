// The key page: 4 x 3 keys, each the picture NUI.os draws of it, in the deck's cells (80 x 70, 3 px around a key).
import { useEffect, useMemo, useRef, useState } from 'react';
import { Image, PanResponder, Pressable, View } from 'react-native';

import { Api, Key, Page } from '../api';
import { EINK, HD, LIGHT, pageBg } from './Bar';
import { BAD, BAR_H, Box, c565, DIM, OK, SCR_H, SCR_W, T, useK } from './ui';

const CELL_W = 80, CELL_H = 70, PAD = 3;

export function Keys({ api, page, theme, wallpaper, onKey, onSwipe }: {
  api: Api; page: Page | undefined; theme: number; wallpaper?: string;
  onKey: (index: number, key: NonNullable<Key>) => Promise<boolean>; onSwipe: (step: 1 | -1) => void;
}) {
  const k = useK();
  const swipe = useRef(onSwipe);
  swipe.current = onSwipe;
  const pan = useMemo(() => PanResponder.create({        // a swipe turns the page (the deck has < and > only)
    onMoveShouldSetPanResponderCapture: (_, g) => Math.abs(g.dx) > 24 && Math.abs(g.dx) > 2 * Math.abs(g.dy),
    onPanResponderRelease: (_, g) => { if (Math.abs(g.dx) > 50) swipe.current(g.dx < 0 ? 1 : -1); },
  }), []);
  const area = { position: 'absolute' as const, left: 0, top: BAR_H * k, width: SCR_W * k, height: (SCR_H - BAR_H) * k };
  return (
    <>
      <Box x={0} y={BAR_H} w={SCR_W} h={SCR_H - BAR_H} c={pageBg(theme)} />
      {wallpaper ? (
        <View style={[area, { overflow: 'hidden' }]}>
          <Image source={api.image(`/api/remote/wallpaper/keys.png?v=${wallpaper}`)}
                 style={{ width: SCR_W * k, height: SCR_H * k, marginTop: -BAR_H * k }} />
        </View>
      ) : null}
      <View {...pan.panHandlers} style={area}>
        {page?.keys.slice(0, 12).map((key, i) => (
          <KeyView key={`${page.index}-${i}`} api={api} k={key} theme={theme}
                   x={(i % 4) * CELL_W + PAD} y={Math.floor(i / 4) * CELL_H + PAD} onPress={() => onKey(i, key!)} />
        ))}
      </View>
      {!page && <T x={160} y={134} at="MC" c={DIM}>No pages yet: add some in NUI.os</T>}
    </>
  );
}

function KeyView({ api, k: key, theme, x, y, onPress }: {
  api: Api; k: Key; theme: number; x: number; y: number; onPress: () => Promise<boolean>;
}) {
  const k = useK();
  const [ring, setRing] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  const w = CELL_W - 2 * PAD, h = CELL_H - 2 * PAD, hd = theme === HD, r = hd ? 10 : 8;
  if (!key) {
    return <Box x={x} y={y} w={w} h={hd ? h - 3 : h} r={r}
                bc={c565(hd ? 0x18e4 : theme === LIGHT ? 0xb596 : theme === EINK ? 0xc618 : 0x2104)} />;
  }
  async function press() {                              // green: the deck did it; red: it didn't
    const ok = await onPress();
    setRing(ok ? OK : BAD);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setRing(null), 600);
  }
  return (
    <Pressable onPress={press} accessibilityRole="button" accessibilityLabel={key.label || 'Key'}
               style={({ pressed }) => ({
                 position: 'absolute', left: x * k, top: (y + (pressed ? 2 : 0)) * k, width: w * k, height: h * k, opacity: pressed ? 0.7 : 1,
               })}>
      <Image source={api.image(key.img)} style={{ width: '100%', height: '100%' }} resizeMode="stretch" fadeDuration={0} />
      {ring && <View style={{ position: 'absolute', left: 0, top: 0, right: 0, bottom: 0, borderRadius: r * k, borderWidth: 2 * k, borderColor: ring }} />}
    </Pressable>
  );
}
