// NUI.os Remote for Android: sign in to NUI.os on the home network, then use the deck from the phone.
import { SourceSans3_500Medium } from '@expo-google-fonts/source-sans-3/500Medium';
import { SourceSans3_600SemiBold } from '@expo-google-fonts/source-sans-3/600SemiBold';
import { SourceSans3_700Bold } from '@expo-google-fonts/source-sans-3/700Bold';
import MaterialIcons from '@expo/vector-icons/MaterialIcons';
import { useFonts } from 'expo-font';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useMemo, useState } from 'react';
import { ActivityIndicator, View } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { Api } from './src/api';
import { Remote } from './src/Remote';
import * as session from './src/session';
import { SignIn } from './src/SignIn';
import { C } from './src/theme';

export default function App() {
  const [s, setS] = useState<session.Session | null | undefined>(undefined);   // undefined: still loading
  // the deck's letters and icons (a font that fails to load falls back to the phone's: the app still opens)
  const [loaded, noFonts] = useFonts({ SourceSans3_500Medium, SourceSans3_600SemiBold, SourceSans3_700Bold, ...MaterialIcons.font });
  const [notice, setNotice] = useState('');
  const api = useMemo(() => (s ? new Api(s.server, s.token) : null), [s]);

  useEffect(() => { session.load().then(setS); }, []);

  async function signedOut(why?: string) {           // NUI.os ended the token (Log out there, or a disabled login)
    await session.clear();
    setNotice(why ? `${why}.` : '');
    setS(null);
  }

  async function signOut() {                        // the app's own Sign out: the token ends on NUI.os too
    await api?.signOut();
    await signedOut();
  }

  return (
    <SafeAreaProvider>
      <StatusBar style="light" />
      {s === undefined || !(loaded || noFonts) ? (
        <View style={{ flex: 1, backgroundColor: C.bg, alignItems: 'center', justifyContent: 'center' }}>
          <ActivityIndicator color={C.green} size="large" />
        </View>
      ) : api ? (
        <Remote key={s!.token} api={api} onSignedOut={signedOut} onSignOut={signOut} />
      ) : (
        <SignIn notice={notice} onSignedIn={x => { setNotice(''); setS(x); }} />
      )}
    </SafeAreaProvider>
  );
}
