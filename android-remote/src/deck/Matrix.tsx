// The Matrix screen saver (matrixFrame): green characters falling in 32 columns of 10 x 16 px.
import { useEffect, useRef, useState } from 'react';
import { Text } from 'react-native';

import { BLACK, Box, c565, fontStyle, SCR_H, SCR_W, useK } from './ui';

const CW = 10, CH = 16, COLS = SCR_W / CW, ROWS = SCR_H / CH, GLYPHS = '0123456789ABCDEFHKLNPRSTUVXZ$+-*=<>:';
const HEAD = c565(0xcff9), BRIGHT = c565(0x07e8), MID = c565(0x0545), DARK = c565(0x0282);
const any = (n: number) => Math.floor(Math.random() * n), glyph = () => GLYPHS[any(GLYPHS.length)];
type Col = { head: number; speed: number; tick: number; text: string[] };     // text: the trail, its last one is the head
const fresh = (start: boolean): Col =>
  ({ head: start ? -any(ROWS * 2) : -any(6), speed: 1 + any(3), tick: 0, text: Array.from({ length: 5 + any(9) }, glyph) });

function fall(c: Col): Col {
  if (c.tick + 1 < c.speed) return { ...c, tick: c.tick + 1 };
  if (c.head - c.text.length > ROWS) return fresh(false);
  const text = [...c.text.slice(1), glyph()];
  if (!any(6)) text[any(text.length)] = glyph();               // one flickers now and then
  return { ...c, tick: 0, head: c.head + 1, text };
}

export function Matrix() {
  const k = useK(), cols = useRef<Col[]>([]), [, frame] = useState(0);
  if (!cols.current.length) cols.current = Array.from({ length: COLS }, () => fresh(true));
  useEffect(() => {
    const timer = setInterval(() => { cols.current = cols.current.map(fall); frame(n => n + 1); }, 70);
    return () => clearInterval(timer);
  }, []);
  return (
    <Box x={0} y={0} w={SCR_W} h={SCR_H} c={BLACK}>
      {cols.current.map(({ head, text }, i) => {
        const n = text.length, half = Math.floor(n / 2);
        return (
          <Text key={i} allowFontScaling={false}
                style={[fontStyle('text', k, MID), { position: 'absolute', left: i * CW * k, width: CW * k, top: (head - n + 1) * CH * k,
                                                     textAlign: 'center', lineHeight: CH * k }]}>
            {text.map((g, j) => (
              <Text key={j} style={{ color: j === n - 1 ? HEAD : j >= half ? BRIGHT : j > 1 ? MID : DARK }}>{j < n - 1 ? g + '\n' : g}</Text>
            ))}
          </Text>
        );
      })}
    </Box>
  );
}
