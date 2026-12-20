// The lock screen (drawLockScreen), the moment it unlocks, and the start screen (drawSplash).
import { Circle, Path, Rect } from 'react-native-svg';

import { Bar as BarState, State } from '../api';
import { barBg, BtTile, EINK, WifiTile } from './Bar';
import { Art, BLACK, Box, c565, DeckLogo, DIM, mix, SCR_H, SCR_W, T, W } from './ui';

const BG = c565(0x0861), RED = c565(0xe249), GREEN = c565(0x2de9);

function Shield({ c, open }: { c: string; open: boolean }) {
  const x = 160, y = 34, sy = y + (open ? 20 : 27), by = y + 31;      // the shackle's centre, the padlock's top
  return (
    <Art x={x - 28} y={y} w={56} h={68}>
      <Path d={`M${x} ${y}L${x + 26} ${y + 9}V${y + 28}A26 38 0 0 1 ${x - 26} ${y + 28}V${y + 9}Z`} fill={c} />
      <Path d={`M${x - 8} ${open ? sy + 4 : by + 2}V${sy}A8 8 0 0 1 ${x + 8} ${sy}V${by + 2}`} stroke={W} strokeWidth={4.5} fill="none" />
      <Rect x={x - 13} y={by} width={26} height={19} rx={4} fill={W} />
      <Circle cx={x} cy={by + 8} r={3} fill={c} />
      <Rect x={x - 1.2} y={by + 9} width={2.4} height={6} fill={c} />
    </Art>
  );
}

export function Lock({ state, bar, open }: { state: State; bar: BarState; open?: boolean }) {
  const theme = state.device?.theme ?? 0, edge = open ? GREEN : RED, { user, deck_online: online } = state.lock;
  return (
    <>
      <Box x={0} y={0} w={SCR_W} h={SCR_H} c={BG} />
      <Box x={0} y={0} w={SCR_W} h={28} c={barBg(theme)} />
      <DeckLogo x={8} y={4} s={20} />
      <T x={34} y={14} c={theme === EINK ? BLACK : W} w={100}>NDeck</T>
      <WifiTile x={248} rssi={bar.rssi} theme={theme} />
      <BtTile x={272} on={bar.bt} theme={theme} />
      <Shield c={edge} open={!!open} />
      <Box x={14} y={112} w={SCR_W - 28} h={58} r={10} c={mix(edge, BG, 50)} bc={edge} bw={2} />
      <T x={160} y={132} f="big" at="MC">{open ? 'NDeck unlocked' : 'NDeck locked'}</T>
      <T x={160} y={155} c={c565(open ? 0xc7f8 : 0xfe18)} at="MC" w={SCR_W - 44}>
        {open ? (user ? `Welcome, ${user}` : 'Welcome back') : 'Log in to NUI.os to unlock'}</T>
      {!open && (
        <>
          <T x={160} y={196} at="MC">{online ? 'On your PC, open NUI.os' : 'Deck not reachable'}</T>
          <T x={160} y={216} c={DIM} at="MC">{online ? 'and log in: the deck unlocks by itself' : 'Is it on, and on this WiFi?'}</T>
        </>
      )}
    </>
  );
}

export function Splash({ line }: { line: string }) {
  return (
    <>
      <DeckLogo x={(SCR_W - 96) / 2} y={40} s={96} />
      <T x={160} y={166} f="big" at="MC">NDeck</T>
      <T x={160} y={194} c={DIM} at="MC">{line}</T>
    </>
  );
}
