// Sign in to NUI.os: its address on the home network, and a NUI.os login. The app keeps a token, not the password.
import { useEffect, useState } from 'react';
import {
  ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { normalizeServer, signIn } from './api';
import { Logo } from './Logo';
import { lastServer, save, Session } from './session';
import { C, R } from './theme';

function deviceName() {
  const c = Platform.constants as { Brand?: string; Model?: string };
  return [c.Brand, c.Model].filter(Boolean).join(' ').slice(0, 60) || 'Android';
}

export function SignIn({ onSignedIn, notice }: { onSignedIn: (s: Session) => void; notice?: string }) {
  const insets = useSafeAreaInsets();
  const [server, setServer] = useState('');
  const [user, setUser] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(notice || '');

  useEffect(() => { lastServer().then(s => s && setServer(s.replace(/^http:\/\//, ''))); }, []);

  async function submit() {
    const base = normalizeServer(server);
    if (!base || !user || !password) {
      setError('Fill in the address, the username and the password.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const r = await signIn(base, user.trim(), password, deviceName());
      const s = { server: base, user: r.user, token: r.token };
      await save(s);
      setPassword('');
      onSignedIn(s);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: C.bg }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={[styles.wrap, { paddingTop: insets.top + 48, paddingBottom: insets.bottom + 24 }]}
                  keyboardShouldPersistTaps="handled">
        <Logo size={72} />
        <Text style={styles.title}>NUI.os Remote</Text>
        <Text style={styles.lead}>Use your deck from this phone. The phone and the PC that runs NUI.os must be on the same WiFi.</Text>

        <Text style={styles.label}>NUI.os address</Text>
        <TextInput style={styles.input} value={server} onChangeText={setServer} placeholder="192.168.1.10:8000"
                   placeholderTextColor={C.muted} autoCapitalize="none" autoCorrect={false} keyboardType="url"
                   returnKeyType="next" />
        <Text style={styles.hint}>The PC's address on your network and NUI.os's port (8000 unless you changed it).</Text>

        <Text style={styles.label}>Username or email</Text>
        <TextInput style={styles.input} value={user} onChangeText={setUser} autoCapitalize="none" autoCorrect={false}
                   autoComplete="username" textContentType="username" returnKeyType="next" />

        <Text style={styles.label}>Password</Text>
        <TextInput style={styles.input} value={password} onChangeText={setPassword} secureTextEntry
                   autoComplete="current-password" textContentType="password" returnKeyType="go" onSubmitEditing={submit} />

        {error ? <Text style={styles.error} accessibilityLiveRegion="polite">{error}</Text> : null}

        <Pressable onPress={submit} disabled={busy} accessibilityRole="button"
                   style={({ pressed }) => [styles.button, (pressed || busy) && { opacity: 0.75 }]}>
          {busy ? <ActivityIndicator color={C.onGreen} /> : <Text style={styles.buttonText}>Sign in</Text>}
        </Pressable>
        <Text style={styles.hint}>Signing in here doesn't unlock the deck: unlock it on NUI.os or with its code.</Text>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  wrap: { paddingHorizontal: 24, gap: 6, maxWidth: 480, width: '100%', alignSelf: 'center' },
  title: { color: C.text, fontSize: 26, fontWeight: '700', marginTop: 16 },
  lead: { color: C.muted, fontSize: 15, lineHeight: 21, marginBottom: 18 },
  label: { color: C.text, fontSize: 13, fontWeight: '600', marginTop: 12, letterSpacing: 0.3 },
  input: {
    backgroundColor: C.surface, borderColor: C.line, borderWidth: 1, borderRadius: R.m, color: C.text,
    fontSize: 16, paddingHorizontal: 14, height: 50,
  },
  hint: { color: C.muted, fontSize: 12.5, lineHeight: 18, marginTop: 4 },
  error: { color: C.red, fontSize: 14, lineHeight: 20, marginTop: 12 },
  button: {
    backgroundColor: C.green, borderRadius: R.m, height: 52, alignItems: 'center', justifyContent: 'center', marginTop: 20,
  },
  buttonText: { color: C.onGreen, fontSize: 16, fontWeight: '700', letterSpacing: 0.5 },
});
