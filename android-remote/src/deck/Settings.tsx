// The deck's Settings (drawSettings): seven rows of 30 px under the header, each with a coloured tile.
import Slider from '@react-native-community/slider';
import { ReactNode, useEffect, useRef, useState } from 'react';
import { View } from 'react-native';
import { Path, Polygon } from 'react-native-svg';

import { DeckInfo, State } from '../api';
import { arc, Art, BAD, Box, c565, Chevron, DIM, DIVIDER, Dot, Hit, Icon, IconName, MenuHeader, OK, T, useK, W } from './ui';

export const THEMES = ['Classic', 'Neon', 'Glossy', 'Light', 'E-ink', 'HD'];
const ROWS: [IconName, number][] = [['wifi', 0x1c9f], ['bluetooth', 0x5a9f], ['light-mode', 0xfc60], ['layers', 0xa25f],
  ['text-fields', 0x05f3], ['bolt', 0x04df], ['developer-board', 0x632c]];
const Y0 = 30, H = 30, SL_X = 54, SL_W = 206, ORANGE = c565(0xfc60);
const mid = (i: number) => Y0 + i * H + H / 2;

function Row({ i, title, sub, subColor = DIM, w = 220, onPress, children }: {
  i: number; title?: string; sub?: string; subColor?: string; w?: number; onPress?: () => void; children?: ReactNode;
}) {
  const cy = mid(i);
  return (
    <>
      {i > 0 && <Box x={50} y={cy - H / 2} w={270} h={1} c={DIVIDER} />}
      <Box x={10} y={cy - 14} w={28} h={28} r={6} c={c565(ROWS[i][1])} />
      <Icon name={ROWS[i][0]} x={12} y={cy - 12} s={24} />
      {title && <T x={50} y={cy - 5} w={w}>{title}</T>}
      {sub && <T x={50} y={cy + 9} f="small" c={subColor} w={w}>{sub}</T>}
      {children}
      {onPress && <Hit x={0} y={cy - H / 2} w={320} h={H} label={title || ''} onPress={onPress} />}
    </>
  );
}

function Switch({ y, on }: { y: number; on: boolean }) {
  return (
    <>
      <Box x={276} y={y - 9} w={34} h={18} r={9} c={on ? OK : c565(0x4a69)} />
      <Dot x={on ? 301 : 285} y={y} r={6} c={on ? W : c565(0xbdf7)} />
    </>
  );
}

export function Settings({ state, info, onBack, onNetwork, onAbout, onRotate, onBrightness, onTheme, onLabels, onOptimize }: {
  state: State; info: DeckInfo | null; onBack: () => void; onNetwork: () => void; onAbout: () => void; onRotate: () => void;
  onBrightness: (v: number) => void; onTheme: () => void; onLabels: () => void; onOptimize: () => void;
}) {
  const k = useK(), d = state.device!;
  const [bright, setBright] = useState(80);
  const held = useRef(0);                              // what the finger set wins for a moment over the deck's last answer
  const told = info?.deck.brightness;
  useEffect(() => { if (told != null && Date.now() - held.current > 6000) setBright(told); }, [info, told]);
  const move = (v: number) => { held.current = Date.now(); setBright(v); };
  const fill = (SL_W * (bright - 10)) / 90;

  const wifi = !!info?.online && !!info.wifi.connected, bt = !!info?.bluetooth.connected, n = info?.bluetooth.paired ?? 0;
  const wait = info ? '' : 'asking the deck...', pages = state.pages.length;
  return (
    <>
      <MenuHeader title="Settings" onBack={onBack}>
        <Art x={258} y={2} w={26} h={24}>
          <Path d={arc(270, 14, 8, 6, 30, 300)} stroke={W} strokeWidth={2} fill="none" />
          <Polygon points="273,16 280,19 274,22" fill={W} />
        </Art>
        <Hit x={254} y={0} w={32} h={27} round={8} label="Turn the deck's screen" onPress={onRotate} />
      </MenuHeader>
      <Row i={0} title="Network & internet" onPress={onNetwork} subColor={!info || wifi ? DIM : BAD}
           sub={wait || (wifi ? `Connected  ${info!.wifi.rssi} dBm` : 'Deck not reachable')}>
        <Chevron x={300} y={mid(0)} />
      </Row>
      <Row i={1} title="Bluetooth" onPress={onNetwork} subColor={!info || bt ? DIM : BAD}
           sub={wait || `${bt ? 'Connected' : 'Waiting for a PC'}  -  ${n} paired PC${n === 1 ? '' : 's'}`}>
        <Chevron x={300} y={mid(1)} />
      </Row>
      <Row i={2}>
        <Box x={SL_X} y={mid(2) - 5} w={SL_W} h={10} r={5} c={c565(0x39e7)} />
        {fill > 0 && <Box x={SL_X} y={mid(2) - 5} w={Math.max(fill, 10)} h={10} r={5} c={ORANGE} />}
        <Dot x={SL_X + fill} y={mid(2)} r={9} c={W} />
        <Dot x={SL_X + fill} y={mid(2)} r={4} c={ORANGE} />
        <T x={312} y={mid(2)} at="MR" w={50}>{`${Math.round(bright)}%`}</T>
        {/* the touch of it: a real slider, unseen, over the drawn one */}
        <View style={{ position: 'absolute', left: (SL_X - 12) * k, top: (mid(2) - H / 2) * k, width: (SL_W + 24) * k, height: H * k, opacity: 0.02 }}>
          <Slider style={{ flex: 1 }} minimumValue={10} maximumValue={100} step={5} value={bright} tapToSeek
                  accessibilityLabel="Deck brightness" onValueChange={move}
                  onSlidingComplete={v => { move(v); onBrightness(Math.round(v)); }} />
        </View>
      </Row>
      <Row i={3} title="Theme" w={190} onPress={onTheme}
           sub={THEMES[d.theme] + (d.optimize ? '  -  Optimize: E-ink only' : '  -  tap for the next one')}>
        {THEMES.map((name, t) => {
          const x = 312 - (THEMES.length - 1 - t) * 12;
          return t === d.theme ? <Dot key={name} x={x} y={mid(3)} r={4} c={OK} /> : <Dot key={name} x={x} y={mid(3)} r={3.5} bc={DIM} />;
        })}
      </Row>
      <Row i={4} title="Button labels" sub={d.icons_only ? 'Icons only' : 'Icons + text'} onPress={onLabels}>
        <Switch y={mid(4)} on={!d.icons_only} />
      </Row>
      <Row i={5} title="Optimize" onPress={onOptimize}
           sub={d.optimize ? `${pages} page${pages === 1 ? '' : 's'}, E-ink, compact sync` : 'Faster sync: up to 4 pages, E-ink'}>
        <Switch y={mid(5)} on={d.optimize} />
      </Row>
      <Row i={6} title="About NDeck" onPress={onAbout} w={245}
           sub={`v${info?.firmware || d.firmware || '?'}  -  ${info?.cpu.model || 'ESP32'}  -  CPU, memory, storage`}>
        <Chevron x={300} y={mid(6)} />
      </Row>
    </>
  );
}
