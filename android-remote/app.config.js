// The NUI.os remote for Android. Its version is the project's (../version.txt), so each GitHub release
// carries the app of that version (.github/workflows/android.yml).
const fs = require('fs');
const path = require('path');

const version = fs.readFileSync(path.join(__dirname, '..', 'version.txt'), 'utf8').trim();
const [major, minor, patch] = version.split('.').map(Number);

module.exports = {
  expo: {
    name: 'NUI.os Remote',
    slug: 'nuios-remote',
    version,
    orientation: 'default',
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
      'expo-secure-store',
      // NUI.os answers over plain HTTP on the home network (http://<PC>:8000)
      ['expo-build-properties', { android: { usesCleartextTraffic: true } }],
    ],
  },
};
