// The NUI.os logo (static/deck/ndeck.svg: a green tile, an N and three dots), drawn with views on a 64-unit grid.
import { View } from 'react-native';

import { C } from './theme';

export function Logo({ size = 32 }: { size?: number }) {
  const u = size / 64;
  const dark = '#0b0b0c';
  const box = (x: number, y: number, w: number, h: number) =>
    ({ position: 'absolute' as const, left: x * u, top: y * u, width: w * u, height: h * u, backgroundColor: dark });
  // the diagonal of the N, from (20.5, 13) to (43.5, 44), clipped to the N's box
  const len = Math.hypot(23, 31) + 8;
  return (
    <View style={{ width: size, height: size, borderRadius: 14 * u, backgroundColor: C.green }} accessibilityLabel="NUI.os">
      <View style={box(16, 13, 9, 31)} />
      <View style={box(39, 13, 9, 31)} />
      <View style={{ position: 'absolute', left: 16 * u, top: 13 * u, width: 32 * u, height: 31 * u, overflow: 'hidden' }}>
        <View style={{
          position: 'absolute', width: len * u, height: 7.4 * u, backgroundColor: dark,
          left: (16 - len / 2) * u, top: (15.5 - 3.7) * u, transform: [{ rotate: `${(Math.atan2(31, 23) * 180) / Math.PI}deg` }],
        }} />
      </View>
      {[24, 32, 40].map(x => (
        <View key={x} style={{ ...box(x - 2.5, 49.5, 5, 5), borderRadius: 2.5 * u }} />
      ))}
    </View>
  );
}
