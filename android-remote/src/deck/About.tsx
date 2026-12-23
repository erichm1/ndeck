// About NDeck (drawAbout) with its three cards, and Storage behind the third one (drawStorage).
import { View } from 'react-native';

import { DeckInfo } from '../api';
import { useNow } from './hooks';
import { BAD, BLACK, Box, c565, CARD, Chevron, DIM, DIVIDER, Dot, fmtKB, fmtSize, Hit, Icon, IconName, Inline, MenuHeader, OK, Progress,
         SCR_W, SD_COL, T, useK, W } from './ui';

const Y = 32, CH = 118, CW = 102, cardX = (i: number) => 4 + i * (CW + 4);
const BLUE = c565(0x3d9f), TEAL = c565(0x0596), GREY = c565(0x8410);

function Card({ i, icon, title, c }: { i: number; icon: IconName; title: string; c: string }) {
  return (
    <>
      <Box x={cardX(i)} y={Y} w={CW} h={CH} r={8} c={CARD} />
      <Icon name={icon} x={cardX(i) + 6} y={Y + 5} c={c} />
      <T x={cardX(i) + 38} y={Y + 19} w={62}>{title}</T>
    </>
  );
}
function L({ i, n, c = W, children }: { i: number; n: number; c?: string; children: string }) {
  return <T x={cardX(i) + 7} y={Y + 46 + n * 17} f="small" c={c} w={CW - 10}>{children}</T>;
}

type Part = { name: string; bytes: number; c: string };
/** The deck's flash: the firmware, the rest of the partitions, and its files (it tells the phone their total only). */
function internal(info: DeckInfo | null) {
  const s = info?.storage, flash = s?.flash_size || 0, app = s?.app_used || 0, files = s?.fs_used || 0;
  const sys = Math.max(0, flash - (s?.fs_total || 0) - app);
  const parts: Part[] = [
    { name: 'Firmware', bytes: app, c: BLUE },
    { name: 'System and update space', bytes: sys, c: GREY },
    { name: 'Icons, wallpapers and pages', bytes: files, c: c565(0x2e8b) },
  ];
  return { total: flash, used: flash ? app + sys + files : 0, parts };
}
const percent = (used?: number | null, total?: number | null) => (total ? Math.floor(((used || 0) * 100) / total) : 0);

export function About({ info, at, onBack, onStorage }: { info: DeckInfo | null; at: number; onBack: () => void; onStorage: () => void }) {
  const now = useNow(1000), k = useK();
  const cpu = info?.cpu, m = info?.memory, st = info?.storage, sd = info?.sd, wifi = info?.wifi;
  // the deck's uptime goes on between its answers
  const s = cpu?.uptime_s == null ? null : cpu.uptime_s + (info!.online ? Math.max(0, Math.round((now - at) / 1000)) : 0);
  const p = (v: number) => String(Math.floor(v)).padStart(2, '0');
  const up = s == null ? '-' : s >= 86400 ? `${Math.floor(s / 86400)}d ${p((s / 3600) % 24)}h` : `${p(s / 3600)}:${p((s / 60) % 60)}:${p(s % 60)}`;
  const heap = percent((m?.heap_total || 0) - (m?.heap_free || 0), m?.heap_total);
  const flash = internal(info), pI = percent(flash.used, flash.total), card = !!sd?.present && !!sd.formatted;
  const y = Y + CH + 4;
  return (
    <>
      <MenuHeader title="About NDeck" onBack={onBack} />
      <Card i={0} icon="memory" title="CPU" c={c565(0xfc60)} />
      <L i={0} n={0}>{`${cpu?.mhz ?? '-'} MHz`}</L>
      <L i={0} n={1}>{`${cpu?.cores ?? '-'} cores`}</L>
      <L i={0} n={2} c={DIM}>{`up ${up}`}</L>
      <L i={0} n={3} c={DIM}>{`${cpu?.model ?? 'ESP32'}${cpu?.revision != null ? ` r${cpu.revision}` : ''}`}</L>
      <Card i={1} icon="developer-board" title="Memory" c={TEAL} />
      <L i={1} n={0}>{`used ${heap}%`}</L>
      <L i={1} n={1} c={DIM}>{`free ${fmtKB(m?.heap_free)}`}</L>
      <L i={1} n={2} c={DIM}>{`of ${fmtKB(m?.heap_total)}`}</L>
      <Progress x={cardX(1) + 7} y={Y + 102} w={CW - 14} h={7} pct={heap} c={heap > 85 ? BAD : TEAL} />
      <Card i={2} icon="sd-storage" title="Storage" c={c565(0x8a3f)} />
      <Chevron x={cardX(2) + CW - 7} y={Y + 19} />
      <L i={2} n={0}>{`Internal ${pI}%`}</L>
      <Progress x={cardX(2) + 7} y={Y + 54} w={CW - 14} h={5} pct={pI} c={pI > 90 ? BAD : BLUE} />
      <L i={2} n={2} c={sd?.present ? SD_COL : DIM}>{card ? `SD ${fmtSize(sd!.total)}` : sd?.present ? 'SD: format it' : 'no SD card'}</L>
      {card && <Progress x={cardX(2) + 7} y={Y + 86} w={CW - 14} h={5} pct={percent(sd!.used, sd!.total)} c={SD_COL} />}
      <L i={2} n={3} c={DIM}>details</L>
      <Hit x={cardX(2)} y={Y} w={CW} h={CH} round={8} label="Storage" onPress={onStorage} />

      <Box x={4} y={y} w={SCR_W - 8} h={82} r={8} c={CARD} />
      <T x={14} y={y + 14}>Firmware</T>
      <View style={{ position: 'absolute', right: 14 * k, top: (y + 7.5) * k, height: 13 * k, borderRadius: 6.5 * k, paddingHorizontal: 5 * k,
                     backgroundColor: OK, justifyContent: 'center' }}>
        <Inline f="small" c={BLACK}>{`v${info?.firmware ?? '?'}`}</Inline>
      </View>
      <T x={14} y={y + 34}>NUI.os runs on</T>
      <View style={{ position: 'absolute', right: 14 * k, top: (y + 27.5) * k, height: 13 * k, borderRadius: 6.5 * k, paddingHorizontal: 5 * k,
                     backgroundColor: c565(info?.system ? 0x1338 : 0x4208), justifyContent: 'center' }}>
        <Inline f="small">{info?.system ?? 'not heard yet'}</Inline>
      </View>
      <T x={14} y={y + 53} f="small" c={DIM} w={170}>{`http://${wifi?.hostname ?? 'ndeck.local'}`}</T>
      <T x={SCR_W - 14} y={y + 53} f="small" c={DIM} at="MR" w={120}>
        {!info ? 'asking the deck...' : info.online ? wifi?.ip ?? '' : 'deck not reachable'}</T>
      <T x={14} y={y + 69} f="small" c={DIM} w={170}>Bluetooth name: NDeck</T>
      <T x={SCR_W - 14} y={y + 69} f="small" c={DIM} at="MR" w={120}>{`app ${fmtKB(st?.app_used)} of ${fmtKB(st?.app_total)}`}</T>
    </>
  );
}

function Summary({ used, total, parts, c }: { used: number; total: number; parts: Part[]; c: string }) {
  const k = useK(), bw = SCR_W - 24;
  return (
    <>
      <View style={{ position: 'absolute', left: 12 * k, top: 66 * k, height: 26 * k, flexDirection: 'row', alignItems: 'center',
                     gap: 4 * k }}>
        <Inline f="big">{fmtSize(used)}</Inline><Inline c={DIM}>used</Inline>
      </View>
      <T x={SCR_W - 12} y={79} f="big" c={c} at="MR" w={80}>{`${percent(used, total)}%`}</T>
      <T x={12} y={98} f="small" c={DIM}>{`of ${fmtSize(total)}  -  ${fmtSize(Math.max(0, total - used))} free`}</T>
      <View style={{ position: 'absolute', left: 12 * k, top: 107 * k, width: bw * k, height: 12 * k, borderRadius: 6 * k, overflow: 'hidden',
                     backgroundColor: c565(0x2945), flexDirection: 'row', gap: 2 * k }}>
        {parts.filter(p => p.bytes && total).map(p => (
          <View key={p.name} style={{ width: Math.max(3, (p.bytes * bw) / total) * k, backgroundColor: p.c, flexShrink: 1 }} />
        ))}
      </View>
    </>
  );
}

function StoRow({ i, c, name, value }: { i: number; c: string; name: string; value: string }) {
  const y = 124 + i * 22;
  return (
    <>
      {i > 0 && <Box x={32} y={y} w={SCR_W - 44} h={1} c={DIVIDER} />}
      <Dot x={18} y={y + 11} r={5} c={c} />
      <T x={32} y={y + 11} w={222}>{name}</T>
      <T x={SCR_W - 12} y={y + 11} c={DIM} at="MR" w={150}>{value}</T>
    </>
  );
}

function Tab({ x, label, on, dot, onPress }: { x: number; label: string; on: boolean; dot?: boolean; onPress: () => void }) {
  const k = useK();
  return (
    <>
      <Box x={x} y={36} w={140} h={24} r={12} c={on ? c565(0x2a69) : undefined} bc={on ? undefined : c565(0x39e7)} />
      <View style={{ position: 'absolute', left: x * k, top: 36 * k, width: 140 * k, height: 24 * k, flexDirection: 'row', gap: 5 * k,
                     alignItems: 'center', justifyContent: 'center' }}>
        {dot && <View style={{ width: 8 * k, height: 8 * k, borderRadius: 4 * k, backgroundColor: SD_COL }} />}
        <Inline c={on ? W : DIM}>{label}</Inline>
      </View>
      <Hit x={x} y={32} w={140} h={34} round={12} label={label} onPress={onPress} />
    </>
  );
}

export type StorageTab = 'internal' | 'sd';
export function Storage({ info, tab, onTab, onBack }: {
  info: DeckInfo | null; tab: StorageTab; onTab: (t: StorageTab) => void; onBack: () => void;
}) {
  const sd = info?.sd, busy = sd?.job === 'formatting', flash = internal(info);
  return (
    <>
      <MenuHeader title="Storage" onBack={onBack} />
      <Tab x={12} label="Internal" on={tab === 'internal'} onPress={() => onTab('internal')} />
      <Tab x={SCR_W - 152} label="SD card" on={tab === 'sd'} dot={!!sd?.present} onPress={() => onTab('sd')} />
      {tab === 'internal' ? (
        <>
          <Summary {...flash} c={BLUE} />
          {flash.parts.map((p, i) => <StoRow key={p.name} i={i} c={p.c} name={p.name} value={fmtSize(p.bytes)} />)}
        </>
      ) : !sd?.present || !sd.formatted || busy ? (
        <>
          <Box x={138} y={88} w={44} h={44} r={10} c={sd?.present ? SD_COL : c565(0x4208)} />
          <Icon name="sd-card" x={146} y={96} />
          <T x={160} y={150} f="big" at="MC">{busy ? 'Formatting...' : sd?.present ? 'Not formatted' : 'No SD card'}</T>
          <T x={160} y={176} c={DIM} at="MC">
            {busy ? 'Every file on the card is erased' : sd?.present ? `${sd.type} card, ${fmtSize(sd.size)}` : 'Put a microSD card in the slot'}</T>
          {!busy && <T x={160} y={196} c={DIM} at="MC">{sd?.present ? 'Format it in the web panel: Device tab' : 'The deck finds it in a few seconds'}</T>}
        </>
      ) : (
        <>
          <Summary used={sd.used || 0} total={sd.total || 0} parts={[{ name: 'Used', bytes: sd.used || 0, c: SD_COL }]} c={SD_COL} />
          <StoRow i={0} c={SD_COL} name="Used" value={fmtSize(sd.used)} />
          <StoRow i={1} c={c565(0x2945)} name="Free" value={fmtSize(Math.max(0, (sd.total || 0) - (sd.used || 0)))} />
          <StoRow i={2} c={GREY} name="Card" value={`${sd.type}  -  ${fmtSize(sd.size)}`} />
          <StoRow i={3} c={sd.ndeck ? OK : GREY} name="File system" value={`${sd.fs}${sd.ndeck ? '  -  NDeck' : ''}`} />
        </>
      )}
    </>
  );
}
