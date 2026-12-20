// The NUI.os remote for Android. Its version is the project's (../version.txt), so each GitHub release
// carries the app of that version (.github/workflows/android.yml).
const fs = require('fs');
const path = require('path');
const { AndroidConfig, withAndroidManifest } = require('expo/config-plugins');

const version = fs.readFileSync(path.join(__dirname, '..', 'version.txt'), 'utf8').trim();
const [major, minor, patch] = version.split('.').map(Number);

// Landscape only, like the deck: either way up (Expo's 'landscape' is one of them), and on tablets and foldables
// too, where Android 16 ignores an app's orientation unless it has this property.
const landscapeOnly = config => withAndroidManifest(config, c => {
  const main = AndroidConfig.Manifest.getMainActivityOrThrow(c.modResults);
  const name = 'android.window.PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY';
  main.$['android:screenOrientation'] = 'sensorLandscape';
  main.property = [...(main.property ?? []).filter(p => p.$['android:name'] !== name),
                   { $: { 'android:name': name, 'android:value': 'true' } }];
  return c;
});

module.exports = {
  expo: {
    name: 'NUI.os Remote',
    slug: 'nuios-remote',
    version,
    orientation: 'landscape',
    icon: './assets/icon.png',                 // from the NUI.os logo: npm run icons
    userInterfaceStyle: 'dark',
    backgroundColor: '#0b0b0c',
    android: {
      package: 'app.nuios.remote',
      versionCode: major * 10000 + minor * 100 + patch,
      adaptiveIcon: { foregroundImage: './assets/adaptive-icon.png', backgroundColor: '#44d62c' },
      predictiveBackGestureEnabled: false,
    },
    plugins: [
      landscapeOnly,
      'expo-secure-store',
      // NUI.os answers over plain HTTP on the home network (http://<PC>:8000)
      ['expo-build-properties', { android: { usesCleartextTraffic: true } }],
    ],
  },
};
