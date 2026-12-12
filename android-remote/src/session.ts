// The sign-in, kept in the phone's secure storage (Android Keystore): NUI.os's address, the user and the token.
import * as SecureStore from 'expo-secure-store';

export type Session = { server: string; user: string; token: string };

const KEY = 'nuios.session';
const LAST_SERVER = 'nuios.server';

export async function load(): Promise<Session | null> {
  try {
    const s = await SecureStore.getItemAsync(KEY);
    return s ? (JSON.parse(s) as Session) : null;
  } catch {
    return null;
  }
}

export async function save(s: Session) {
  await SecureStore.setItemAsync(KEY, JSON.stringify(s));
  await SecureStore.setItemAsync(LAST_SERVER, s.server);
}

export async function clear() {
  await SecureStore.deleteItemAsync(KEY);
}

/** The last NUI.os address, to fill in the sign-in form again. */
export async function lastServer() {
  return (await SecureStore.getItemAsync(LAST_SERVER)) || '';
}
