// The Network screen (drawNetScreen). Its status is live. Its buttons can cut the deck off from the phone or the PC,
// which only someone at the deck can undo: they are drawn in their place, and say to use them there.
import { DeckInfo } from '../api';
import { BAD, Box, c565, CARD, DIM, Hit, Icon, MenuHeader, OK, SCR_W, T } from './ui';

export function Network({ info, onBack, onDeckOnly }: { info: DeckInfo | null; onBack: () => void; onDeckOnly: (what: string) => void }) {
  const wifi = !!info?.online && !!info.wifi.connected, bt = !!info?.bluetooth.connected, n = info?.bluetooth.paired ?? 0;
  const button = (y: number, label: string) => (
    <>
      <Box x={214} y={y} w={96} h={30} r={6} c={c565(0x2945)} />
      <T x={262} y={y + 15} c={DIM} at="MC" w={94}>{label}</T>
      <Hit x={214} y={y} w={96} h={30} round={6} label={label} onPress={() => onDeckOnly(label)} />
    </>
  );
  return (
    <>
      <MenuHeader title="Network" onBack={onBack} />
      <Box x={4} y={34} w={SCR_W - 8} h={76} r={8} c={CARD} />
      <Icon name="wifi" x={10} y={40} c={wifi ? OK : info ? BAD : DIM} />
      <T x={44} y={48} w={166}>WiFi</T>
      <T x={44} y={66} f="small" c={!info ? DIM : wifi ? OK : BAD} w={166}>
        {!info ? 'asking the deck...' : wifi ? `Connected  ${info.wifi.rssi} dBm` : 'Deck not reachable'}</T>
      <T x={10} y={84} f="small" c={DIM} w={200}>{`http://${info?.wifi.hostname ?? 'ndeck.local'}`}</T>
      <T x={10} y={98} f="small" c={DIM} w={200}>{info?.wifi.ip ?? ''}</T>
      {button(42, 'Setup WiFi')}
      {button(76, 'Choose WiFi')}

      <Box x={4} y={116} w={SCR_W - 8} h={58} r={8} c={CARD} />
      <Icon name="bluetooth" x={10} y={122} c={bt ? OK : info ? BAD : DIM} />
      <T x={44} y={130} w={166}>Bluetooth: NDeck</T>
      <T x={44} y={148} f="small" c={!info ? DIM : bt ? OK : BAD} w={166}>
        {!info ? 'asking the deck...' : bt ? 'Connected to your PC' : 'Waiting for a PC'}</T>
      <T x={44} y={162} f="small" c={DIM} w={166}>{`${n} paired PC${n === 1 ? '' : 's'}`}</T>
      {button(130, 'Re-pair')}

      <Box x={4} y={180} w={SCR_W - 8} h={54} r={8} c={CARD} bc={c565(0x78a3)} />
      <T x={160} y={198} c={DIM} at="MC">Reset network</T>
      <T x={160} y={218} f="small" c={DIM} at="MC">Forgets the WiFi and Bluetooth pairings, then restarts</T>
      <Hit x={4} y={180} w={SCR_W - 8} h={54} round={8} label="Reset network" onPress={() => onDeckOnly('Reset network')} />
    </>
  );
}
