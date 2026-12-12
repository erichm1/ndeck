// The remote: the deck's pages and keys (swipe between pages), what plays on the PC, and the deck's brightness.
import MaterialIcons from '@expo/vector-icons/MaterialIcons';
import Slider from '@react-native-community/slider';
import * as Haptics from 'expo-haptics';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator, AppState, FlatList, Image, LayoutChangeEvent, Pressable, ScrollView, StyleSheet, Text, View,
  useWindowDimensions,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Api, Key, NowPlaying, Page, SignedOut, State } from './api';
import { Logo } from './Logo';
import { C, R } from './theme';

const POLL_MS = 5000;
const GAP = 8;
const KEY_W = 80, KEY_H = 76;                       // a deck key's shape: its pictures are never cropped

type Props = { api: Api; onSignedOut: (why?: string) => void; onSignOut: () => void };

export function Remote({ api, onSignedOut, onSignOut }: Props) {
  const insets = useSafeAreaInsets();
  const { width: winW, height: winH } = useWindowDimensions();
  const landscape = winW > winH;
  const [state, setState] = useState<State | null>(null);
  const [np, setNp] = useState<NowPlaying | null>(null);
  const [cur, setCur] = useState(0);
  const [follow, setFollow] = useState(true);
  const [bright, setBright] = useState(80);
  const [toast, setToast] = useState('');
  const [area, setArea] = useState({ w: 0, h: 0 });
  const list = useRef<FlatList<Page>>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout>>(undefined);

  const say = useCallback((msg: string) => {
    setToast(msg);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(''), 3500);
  }, []);

  const fail = useCallback((e: unknown) => {
    if (e instanceof SignedOut) onSignedOut(e.message);
    else say((e as Error).message);
  }, [onSignedOut, say]);

  const load = useCallback(async () => {
    try { setState(await api.state()); } catch (e) { fail(e); }
    try { setNp(await api.nowPlaying()); } catch { setNp(null); }
  }, [api, fail]);

  // poll while the app is open (not in the background)
  useEffect(() => {
    let timer: ReturnType<typeof setInterval> | undefined;
    const start = () => { load(); clearInterval(timer); timer = setInterval(load, POLL_MS); };
    start();
    const sub = AppState.addEventListener('change', s => (s === 'active' ? start() : clearInterval(timer)));
    return () => { clearInterval(timer); sub.remove(); };
  }, [load]);

  const pages = state?.pages ?? [];
  const page = Math.min(cur, Math.max(0, pages.length - 1));

  // turned sideways or back: the pages are another width, so stay on the same one
  useEffect(() => {
    if (area.w > 0 && pages.length) list.current?.scrollToIndex({ index: page, animated: false });
  }, [area.w]);      // eslint-disable-line react-hooks/exhaustive-deps

  function goTo(i: number, fromSwipe = false) {
    if (i === page && fromSwipe) return;
    setCur(i);
    if (!fromSwipe) list.current?.scrollToIndex({ index: i, animated: true });
    Haptics.selectionAsync();
    if (follow && pages[i]) api.showPage(pages[i].index).catch(fail);
  }

  // the keys: as large as fit, in the deck's shape (3 x 4 upright, 4 x 3 sideways)
  const cols = landscape ? 4 : 3, rows = landscape ? 3 : 4;
  const keyW = Math.max(0, Math.min((area.w - GAP * (cols - 1)) / cols,
                                    ((area.h - GAP * (rows - 1)) / rows) * (KEY_W / KEY_H)));
  const keyH = (keyW * KEY_H) / KEY_W;

  const online = !!state?.lock.deck_online;
  const locked = !!state?.lock.locked;
  const fw = state?.device?.firmware ? ` · v${state.device.firmware}` : '';

  return (
    <View style={[styles.screen, { paddingTop: insets.top, paddingLeft: insets.left, paddingRight: insets.right }]}>
      {/* top bar */}
      <View style={styles.bar}>
        <Logo size={30} />
        <View style={styles.titleBox}>
          <Text style={styles.title} numberOfLines={1}>{state?.device?.name ?? 'NUI.os'}</Text>
          <View style={styles.statusRow}>
            <View style={[styles.dot, { backgroundColor: online ? C.green : C.red }]} />
            <Text style={[styles.status, !online && { color: C.red }]} numberOfLines={1}>
              {state ? (online ? `Online${fw}` : 'Deck offline') : 'Connecting…'}
            </Text>
          </View>
        </View>
        <View style={[styles.lock, { backgroundColor: locked ? C.redDim : C.greenDim }]}
              accessibilityLabel={locked ? 'Locked' : 'Unlocked'} accessibilityRole="text">
          <MaterialIcons name={locked ? 'lock' : 'lock-open'} size={18} color={locked ? C.red : C.green} />
        </View>
        <IconButton name="sync" on={follow} label={follow ? 'Follow on the deck: on' : 'Follow on the deck: off'}
                    onPress={() => { setFollow(f => !f); say(follow ? 'Pages change here only' : 'Pages change on the deck too'); }} />
        <IconButton name="logout" label="Sign out" onPress={onSignOut} />
      </View>

      {/* page tabs */}
      {pages.length > 1 && (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.tabs} contentContainerStyle={{ paddingHorizontal: 8 }}>
          {pages.map((p, i) => (
            <Pressable key={p.index} onPress={() => goTo(i)} style={styles.tab} accessibilityRole="tab"
                       accessibilityState={{ selected: i === page }}>
              <Text style={[styles.tabText, i === page && { color: C.green }]} numberOfLines={1}>{p.name}</Text>
              <View style={[styles.tabLine, i === page && { backgroundColor: C.green }]} />
            </Pressable>
          ))}
        </ScrollView>
      )}

      {locked && state && (
        <View style={styles.banner}>
          <MaterialIcons name="lock" size={18} color={C.red} />
          <Text style={styles.bannerText}>The deck is locked. Unlock it on NUI.os or with the deck's code.</Text>
        </View>
      )}

      <View style={[styles.body, landscape && { flexDirection: 'row' }, { paddingBottom: insets.bottom + 10 }]}>
        {/* the keys */}
        <View style={styles.keys} onLayout={(e: LayoutChangeEvent) =>
          setArea({ w: e.nativeEvent.layout.width, h: e.nativeEvent.layout.height })}>
          {!state ? <ActivityIndicator color={C.green} size="large" /> :
            pages.length === 0 ? <Text style={styles.empty}>No pages on the deck yet. Add some in NUI.os.</Text> :
            area.w > 0 && (
              <FlatList
                ref={list}
                data={pages}
                horizontal
                pagingEnabled
                showsHorizontalScrollIndicator={false}
                keyExtractor={p => String(p.index)}
                getItemLayout={(_, i) => ({ length: area.w, offset: area.w * i, index: i })}
                initialScrollIndex={page}
                onMomentumScrollEnd={e => goTo(Math.round(e.nativeEvent.contentOffset.x / area.w), true)}
                renderItem={({ item }) => (
                  <View style={{ width: area.w, height: area.h, alignItems: 'center', justifyContent: 'center' }}>
                    <View style={{ width: keyW * cols + GAP * (cols - 1), flexDirection: 'row', flexWrap: 'wrap', gap: GAP }}>
                      {item.keys.slice(0, 12).map((k, i) => (
                        <KeyView key={i} k={k} w={keyW} h={keyH} api={api}
                                 onPress={() => api.press(item.index, i)} onError={fail} />
                      ))}
                    </View>
                  </View>
                )}
              />
            )}
        </View>

        {/* what plays on the PC, and the brightness */}
        <View style={[styles.controls, landscape && { width: Math.min(320, winW * 0.4), justifyContent: 'center' }]}>
          {np?.title ? (
            <View style={[styles.card, styles.np]}>
              <Image source={{ uri: api.url(`/api/nowplaying/art.png?v=${encodeURIComponent(np.art || np.title)}`),
                               headers: api.imageHeaders }}
                     style={styles.art} accessibilityIgnoresInvertColors />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={styles.npTitle} numberOfLines={1}>{np.title}</Text>
                <Text style={styles.npSub} numberOfLines={1}>{[np.artist, np.app].filter(Boolean).join(' · ')}</Text>
              </View>
              <IconButton name="skip-previous" label="Previous" onPress={() => media('previous')} />
              <Pressable onPress={() => media('play_pause')} accessibilityLabel={np.playing ? 'Pause' : 'Play'}
                         style={({ pressed }) => [styles.play, { borderRadius: np.playing ? 22 : R.m }, pressed && { opacity: 0.8 }]}>
                <MaterialIcons name={np.playing ? 'pause' : 'play-arrow'} size={26} color={C.onGreen} />
              </Pressable>
              <IconButton name="skip-next" label="Next" onPress={() => media('next')} />
            </View>
          ) : null}
          <View style={[styles.card, styles.slider]}>
            <MaterialIcons name="brightness-6" size={20} color={C.muted} />
            <Slider style={{ flex: 1, height: 40 }} minimumValue={10} maximumValue={100} step={1} value={bright}
                    minimumTrackTintColor={C.green} maximumTrackTintColor={C.line} thumbTintColor={C.green}
                    accessibilityLabel="Deck brightness"
                    onValueChange={setBright}
                    onSlidingComplete={v => api.brightness(Math.round(v)).catch(fail)} />
            <Text style={styles.sliderValue}>{Math.round(bright)}%</Text>
          </View>
        </View>
      </View>

      {toast ? (
        <View style={[styles.toast, { bottom: insets.bottom + 16 }]} accessibilityLiveRegion="polite">
          <Text style={styles.toastText}>{toast}</Text>
        </View>
      ) : null}
    </View>
  );

  async function media(cmd: 'play_pause' | 'next' | 'previous') {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
    try { await api.control(cmd); setTimeout(load, 400); } catch (e) { fail(e); }
  }
}

function KeyView({ k, w, h, api, onPress, onError }: {
  k: Key; w: number; h: number; api: Api; onPress: () => Promise<unknown>; onError: (e: unknown) => void;
}) {
  const [ring, setRing] = useState<'ok' | 'err' | null>(null);
  if (!k) return <View style={[styles.keyEmpty, { width: w, height: h }]} />;
  async function press() {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
    try {
      await onPress();
      setRing('ok');
    } catch (e) {
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
      setRing('err');
      onError(e);
    }
    setTimeout(() => setRing(null), 600);
  }
  return (
    <Pressable onPress={press} accessibilityRole="button" accessibilityLabel={k.label || 'Key'}
               style={({ pressed }) => [styles.key, { width: w, height: h, transform: [{ scale: pressed ? 0.94 : 1 }] },
                 ring && { borderColor: ring === 'ok' ? C.green : C.red }]}>
      <Image source={{ uri: api.url(k.img), headers: api.imageHeaders }} style={{ width: '100%', height: '100%' }}
             resizeMode="cover" />
    </Pressable>
  );
}

function IconButton({ name, label, onPress, on }: {
  name: keyof typeof MaterialIcons.glyphMap; label: string; onPress: () => void; on?: boolean;
}) {
  return (
    <Pressable onPress={onPress} accessibilityLabel={label} accessibilityRole="button" hitSlop={4}
               style={({ pressed }) => [styles.iconBtn, on && { backgroundColor: C.greenDim }, pressed && { opacity: 0.6 }]}>
      <MaterialIcons name={name} size={22} color={on ? C.green : C.text} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: C.bg },
  bar: { height: 56, flexDirection: 'row', alignItems: 'center', paddingLeft: 12, paddingRight: 4, gap: 4,
         backgroundColor: C.surface },
  titleBox: { flex: 1, minWidth: 0, marginLeft: 8 },
  title: { color: C.text, fontSize: 16, fontWeight: '600' },
  statusRow: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  dot: { width: 8, height: 8, borderRadius: 4 },
  status: { color: C.muted, fontSize: 12.5 },
  lock: { width: 34, height: 32, borderRadius: R.s, alignItems: 'center', justifyContent: 'center', marginRight: 2 },
  iconBtn: { width: 40, height: 40, borderRadius: 20, alignItems: 'center', justifyContent: 'center' },
  tabs: { flexGrow: 0, backgroundColor: C.surface, borderBottomColor: C.line, borderBottomWidth: StyleSheet.hairlineWidth },
  tab: { paddingHorizontal: 14, height: 44, justifyContent: 'center', minWidth: 64, alignItems: 'center' },
  tabText: { color: C.muted, fontSize: 15, fontWeight: '600' },
  tabLine: { position: 'absolute', bottom: 0, left: 10, right: 10, height: 3, borderTopLeftRadius: 3, borderTopRightRadius: 3 },
  banner: { flexDirection: 'row', alignItems: 'center', gap: 8, margin: 12, marginBottom: 0, padding: 12,
            borderRadius: R.m, backgroundColor: C.redDim },
  bannerText: { color: C.text, flex: 1, fontSize: 13.5, lineHeight: 19 },
  body: { flex: 1, minHeight: 0, padding: 12, gap: 10 },
  keys: { flex: 1, minHeight: 0, alignItems: 'center', justifyContent: 'center' },
  empty: { color: C.muted, fontSize: 15, textAlign: 'center', paddingHorizontal: 24 },
  key: { borderRadius: R.m, overflow: 'hidden', backgroundColor: C.surfaceHigh, borderWidth: 2, borderColor: 'transparent' },
  keyEmpty: { borderRadius: R.m, borderWidth: 1, borderStyle: 'dashed', borderColor: C.line },
  controls: { gap: 8 },
  card: { backgroundColor: C.surface, borderRadius: R.m },
  np: { flexDirection: 'row', alignItems: 'center', gap: 6, height: 64, paddingLeft: 8, paddingRight: 4 },
  art: { width: 48, height: 48, borderRadius: R.s, backgroundColor: C.surfaceHigh, marginRight: 6 },
  npTitle: { color: C.text, fontSize: 14, fontWeight: '600' },
  npSub: { color: C.muted, fontSize: 12.5 },
  play: { width: 44, height: 44, backgroundColor: C.green, alignItems: 'center', justifyContent: 'center' },
  slider: { flexDirection: 'row', alignItems: 'center', gap: 10, height: 52, paddingHorizontal: 14 },
  sliderValue: { color: C.muted, minWidth: 40, textAlign: 'right', fontVariant: ['tabular-nums'] },
  toast: { position: 'absolute', left: 16, right: 16, padding: 14, borderRadius: R.s, backgroundColor: '#e6e6ea',
           maxWidth: 560, alignSelf: 'center' },
  toastText: { color: '#141416', fontSize: 14 },
});
