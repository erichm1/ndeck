// The deck on the phone: its screen, as large as fits, with the same bar, keys, menus and views as the device
// (src/deck/), and beside it what only the phone has: follow on the deck, and sign out.
import MaterialIcons from '@expo/vector-icons/MaterialIcons';
import * as Haptics from 'expo-haptics';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Animated, BackHandler, LayoutChangeEvent, Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Api, Bar as BarState, Command, DeckInfo, Key, Screen, Setting, SignedOut, State, Track } from './api';
import { About, Storage, StorageTab } from './deck/About';
import { Bar } from './deck/Bar';
import { ClaudeView } from './deck/Claude';
import { Clock } from './deck/Clock';
import { usePoll } from './deck/hooks';
import { Keys } from './deck/Keys';
import { Lock, Splash } from './deck/Lock';
import { MonitorView } from './deck/Monitor';
import { Network } from './deck/Network';
import { Player } from './deck/Player';
import { Settings, THEMES } from './deck/Settings';
import { BAD, BAR_H, Box, c565, fontStyle, OK, Scale, SCR_H, SCR_W } from './deck/ui';
import { C, R } from './theme';

type View_ = 'keys' | 'settings' | 'network' | 'about' | 'storage' | Screen;
const PARENT: Partial<Record<View_, View_>> = { storage: 'about', about: 'settings', network: 'settings' };   // the rest: the keys
const VIEW_KEYS: Record<string, Screen> = { sleep: 'clock', player: 'player', claude: 'claude', monitor: 'monitor' };
const DECK_ONLY: Record<string, string> = { markets: 'Markets', prompt: 'Prompt' };
const NOTE = c565(0x2b0c);                             // the toast's blue, for what is no error
const NO_BAR: BarState = { bt: false, rssi: null, sd: false, apps: '', music: false };

type Props = { api: Api; onSignedOut: (why?: string) => void; onSignOut: () => void };

export function Remote({ api, onSignedOut, onSignOut }: Props) {
  const insets = useSafeAreaInsets();
  const { width: winW, height: winH } = useWindowDimensions();
  const landscape = winW > winH;
  const [view, setView] = useState<View_>('keys');
  const [tab, setTab] = useState<StorageTab>('internal');
  const [cur, setCur] = useState(0);
  const [follow, setFollow] = useState(true);
  const [toast, setToast] = useState<{ text: string; c: string } | null>(null);
  const [area, setArea] = useState({ w: 0, h: 0 });
  const toastTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const touched = useRef(Date.now());

  const say = useCallback((text: string, c = NOTE) => {
    setToast({ text, c });
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(null), text.length > 40 ? 4000 : 2500);
  }, []);
  /** A poll that failed shows on its own screen; only an ended sign-in matters here. */
  const pollFailed = useCallback((e: unknown) => { if (e instanceof SignedOut) onSignedOut(e.message); }, [onSignedOut]);
  const fail = useCallback((e: unknown) => {
    if (e instanceof SignedOut) onSignedOut(e.message);
    else say((e as Error).message, BAD);
  }, [onSignedOut, say]);

  const { data: told, failed: offline, refresh } = usePoll<State>(() => api.state(), 5000, pollFailed);
  // a setting changed here shows at once, until NUI.os says it too
  const [mine, setMine] = useState<{ theme?: number; icons_only?: boolean; optimize?: boolean }>({});
  const state: State | null = told && told.device ? { ...told, device: { ...told.device, ...mine } } : told;

  const locked = !!state?.lock.locked, open = !!state && !locked;
  const inMenu = open && ['settings', 'network', 'about', 'storage'].includes(view);
  const { data: deckInfo, refresh: askDeck } = usePoll<{ at: number; info: DeckInfo } | null>(
    async () => (inMenu ? { info: await api.deck(), at: Date.now() } : null), 6000, pollFailed, [inMenu]);
  const wantTrack = open && (view === 'player' || view === 'clock' || !!state!.bar?.music);
  const { data: song, failed: noSong, refresh: askSong } = usePoll<{ at: number; track: Track } | null>(
    async () => (wantTrack ? { track: await api.track(), at: Date.now() } : null), view === 'player' ? 3000 : 5000, pollFailed, [wantTrack]);

  const pages = state?.pages ?? [], page = Math.min(cur, Math.max(0, pages.length - 1));

  // ---- going around ----
  /** Open a view here, and on the deck too while following. */
  function show(screen: Screen) {
    setView(screen);
    if (follow) api.show(screen).catch(fail);
  }
  function home() {
    const wasView = view in { clock: 1, player: 1, claude: 1, monitor: 1 };
    setView('keys');
    if (follow && wasView && pages[page]) api.showPage(pages[page].index).catch(fail);
  }
  const back = () => (PARENT[view] ? setView(PARENT[view]!) : home());
  function turn(step: 1 | -1) {
    if (pages.length < 2) return;
    const i = (page + step + pages.length) % pages.length;
    setCur(i);
    Haptics.selectionAsync();
    if (follow) api.showPage(pages[i].index).catch(fail);
  }

  // Android's back: to the screen before, and out of the app from the keys
  const goBack = useRef(back);
  goBack.current = back;
  const away = open && view !== 'keys';
  useEffect(() => {
    if (!away) return;
    const sub = BackHandler.addEventListener('hardwareBackPress', () => { goBack.current(); return true; });
    return () => sub.remove();
  }, [away]);
  useEffect(() => { if (locked) setView('keys'); }, [locked]);

  // nobody touched it: the player (music plays) or the clock, after the same minutes as on the deck
  const idle = state?.device?.idle_minutes ?? 0, auto = state?.device?.player_minutes ?? 0, playing = !!state?.bar?.music;
  useEffect(() => {
    const timer = setInterval(() => {
      const min = (Date.now() - touched.current) / 60000;
      if (!open || view === 'player' || view === 'claude' || view === 'monitor') return;
      if (playing && auto && min >= auto) setView('player');
      else if (view !== 'clock' && idle && min >= idle) setView('clock');
    }, 5000);
    return () => clearInterval(timer);
  }, [open, view, idle, auto, playing]);

  // ---- what the keys and the settings do ----
  async function onKey(index: number, key: NonNullable<Key>) {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
    const screen = VIEW_KEYS[key.action];
    if (screen) { show(screen); return true; }
    if (key.action === 'none') return true;
    try {
      await api.press(pages[page].index, index);
      if (DECK_ONLY[key.action]) say(`${DECK_ONLY[key.action]} opened on the deck: it isn't on the phone`);
      return true;
    } catch (e) {
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
      fail(e);
      return false;
    }
  }
  const setTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const unsent = useRef<typeof mine>({});
  /** Change a setting: shown now, sent when the finger rests (tapping through the themes is one sync), then checked. */
  function set(s: typeof mine) {
    if (!state?.device) return;
    setMine(m => ({ ...m, ...s }));
    Object.assign(unsent.current, s);
    clearTimeout(setTimer.current);
    setTimer.current = setTimeout(async () => {
      const { theme, ...others } = unsent.current;
      unsent.current = {};
      try {
        for (const [name, on] of Object.entries(others)) await api.set({ [name]: on } as Setting);
        if (theme !== undefined) await api.set({ theme });
        say(theme !== undefined ? `Theme ${THEMES[theme]}: syncing the deck` : 'Syncing the deck');
      } catch (e) { fail(e); }
      refresh();
      setTimeout(() => { if (!Object.keys(unsent.current).length) setMine({}); }, 1500);
    }, 800);
  }
  async function command(c: Command) {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
    try { await api.control(c); setTimeout(askSong, 400); } catch (e) { fail(e); }
  }
  async function rotate() {
    if (!deckInfo) { say('Asking the deck: try again in a moment'); return; }
    const to = deckInfo.info.deck.rotation === 180 ? 0 : 180;
    try { await api.rotate(to); say("The deck's screen is turned", NOTE); askDeck(); } catch (e) { fail(e); }
  }

  // the moment it unlocks: the green badge, then it fades into the keys
  const [unlocking, setUnlocking] = useState(false);
  const fade = useRef(new Animated.Value(1)).current;
  const was = useRef(false);
  useEffect(() => {
    if (was.current && open) {
      setUnlocking(true);
      fade.setValue(1);
      Animated.timing(fade, { toValue: 0, delay: 1200, duration: 1200, useNativeDriver: true }).start(() => setUnlocking(false));
    }
    was.current = locked;
  }, [locked, open, fade]);

  // ---- the screen ----
  const k = Math.max(0, Math.min(area.w / SCR_W, area.h / SCR_H)), bar = state?.bar ?? NO_BAR;
  const d = state?.device, info = deckInfo?.info ?? null, online = !!state?.lock.deck_online && !offline;
  let screen;
  if (!state) screen = <Splash line={offline ? "Can't reach NUI.os: is the PC on?" : 'starting...'} />;
  else if (!d) screen = <Splash line="No deck is set up in NUI.os yet" />;
  else if (locked) screen = <Lock state={state} bar={bar} />;
  else if (view === 'settings') {
    screen = <Settings state={state} info={info} onBack={home} onNetwork={() => setView('network')} onAbout={() => setView('about')}
                       onRotate={rotate} onBrightness={v => api.brightness(v).catch(fail)}
                       onTheme={() => (d.optimize ? say('Optimize is on: E-ink only') : set({ theme: (d.theme + 1) % THEMES.length }))}
                       onLabels={() => set({ icons_only: !d.icons_only })}
                       onOptimize={() => set({ optimize: !d.optimize })} />;
  } else if (view === 'network') screen = <Network info={info} onBack={back} onDeckOnly={what => say(`${what}: do it on the deck itself`)} />;
  else if (view === 'about') screen = <About info={info} at={deckInfo?.at ?? 0} onBack={back} onStorage={() => { setTab('internal'); setView('storage'); }} />;
  else if (view === 'storage') screen = <Storage info={info} tab={tab} onTab={setTab} onBack={back} />;
  else if (view === 'clock') {
    screen = <Clock api={api} track={song?.track ?? null} trackAt={song?.at ?? 0} onWake={home} onError={pollFailed}
                    onStock={() => say('Markets is on the deck and the PC only')} />;
  } else if (view === 'player') {
    screen = <Player api={api} track={song?.track ?? null} at={song?.at ?? 0} failed={noSong} onBack={home} onCommand={command}
                     onQuiet={() => (idle ? setView('clock') : home())} />;
  } else if (view === 'claude') screen = <ClaudeView api={api} onBack={home} onError={pollFailed} />;
  else if (view === 'monitor') screen = <MonitorView api={api} onBack={home} onError={pollFailed} />;
  else {
    screen = (
      <>
        <Keys api={api} page={pages[page]} theme={d.theme} wallpaper={d.wallpaper} onKey={onKey} onSwipe={turn} />
        <Bar theme={d.theme} bar={bar} optimize={d.optimize} pages={pages.length} page={page} onPrev={() => turn(-1)} onNext={() => turn(1)}
             onSleep={() => show('clock')} onSettings={() => setView('settings')} onStorage={() => { setTab('sd'); setView('storage'); }} />
      </>
    );
  }

  return (
    <View style={[styles.root, { paddingTop: insets.top, paddingBottom: insets.bottom, paddingLeft: insets.left, paddingRight: insets.right },
                  landscape && { flexDirection: 'row' }]}
          onStartShouldSetResponderCapture={() => { touched.current = Date.now(); return false; }}>
      <View style={styles.area} onLayout={(e: LayoutChangeEvent) => setArea({ w: e.nativeEvent.layout.width, h: e.nativeEvent.layout.height })}>
        {k > 0 && (
          <Scale.Provider value={k}>
            <View style={{ width: SCR_W * k, height: SCR_H * k, backgroundColor: '#000000', overflow: 'hidden' }}>
              {screen}
              {unlocking && state && (
                <Animated.View pointerEvents="none" style={[StyleSheet.absoluteFill, { opacity: fade }]}><Lock state={state} bar={bar} open /></Animated.View>
              )}
              {toast && <Toast k={k} {...toast} />}
            </View>
          </Scale.Provider>
        )}
      </View>

      {/* the phone's own controls, beside the deck's screen */}
      <View style={[styles.side, landscape ? styles.sideRow : styles.sideCol]}>
        {!landscape && (
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text style={styles.name} numberOfLines={1}>{d?.name ?? 'NUI.os'}{pages[page] && !locked ? `  ·  ${pages[page].name}` : ''}</Text>
            <View style={styles.status}>
              <View style={[styles.dot, { backgroundColor: online ? OK : BAD }]} />
              <Text style={styles.statusText} numberOfLines={1}>
                {offline ? 'NUI.os not reachable' : !state ? 'Connecting…' : online ? 'Deck online' : 'Deck offline'}</Text>
            </View>
          </View>
        )}
        <SideButton name="sync" on={follow} label={follow ? 'Follow on the deck: on' : 'Follow on the deck: off'}
                    onPress={() => { setFollow(!follow); say(follow ? 'Only the phone changes now' : 'The deck follows the phone'); }} />
        <SideButton name="logout" label="Sign out" onPress={onSignOut} />
      </View>
    </View>
  );
}

/** The deck's toast, over the bar (showToast); a long one takes two small lines. */
function Toast({ k, text, c }: { k: number; text: string; c: string }) {
  const long = text.length > 40;
  return (
    <Box x={0} y={0} w={SCR_W} h={BAR_H} c={c}>
      <View style={{ flex: 1, justifyContent: 'center' }} accessibilityLiveRegion="polite">
        <Text numberOfLines={long ? 2 : 1} allowFontScaling={false}
              style={[fontStyle(long ? 'small' : 'label', k, '#ffffff'), { textAlign: 'center', paddingHorizontal: 6 * k }, long && { lineHeight: 12 * k }]}>
          {text}</Text>
      </View>
    </Box>
  );
}

function SideButton({ name, label, onPress, on }: { name: keyof typeof MaterialIcons.glyphMap; label: string; onPress: () => void; on?: boolean }) {
  return (
    <Pressable onPress={onPress} accessibilityLabel={label} accessibilityRole="button"
               style={({ pressed }) => [styles.button, on && { backgroundColor: C.greenDim }, pressed && { opacity: 0.6 }]}>
      <MaterialIcons name={name} size={22} color={on ? C.green : C.text} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: C.bg },
  area: { flex: 1, minWidth: 0, minHeight: 0, alignItems: 'center', justifyContent: 'center' },
  side: { gap: 8, padding: 8 },
  sideRow: { justifyContent: 'center' },
  sideCol: { flexDirection: 'row', alignItems: 'center', paddingLeft: 16, backgroundColor: C.surface },
  name: { color: C.text, fontSize: 15, fontWeight: '600' },
  status: { flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: 2 },
  dot: { width: 8, height: 8, borderRadius: 4 },
  statusText: { color: C.muted, fontSize: 12.5 },
  button: { width: 48, height: 48, borderRadius: R.l, alignItems: 'center', justifyContent: 'center' },
});
