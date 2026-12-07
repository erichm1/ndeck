// Takes the pictures of the Help center (server/deck/static/deck/help/*.png) from the running manager.
//   1. start the manager (start_manager.bat), 2. node tools/help_screenshots.js
// Needs Node 22+ (built-in WebSocket) and Google Chrome. Nothing is changed in the manager:
// it only opens tabs, selects a key and opens the "Add a page" window. The API key and the
// WiFi name are hidden in the pictures.
const {spawn} = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path');

const BASE = process.env.DECK_URL || 'http://127.0.0.1:8000/';
const OUT = path.join(__dirname, '..', 'server', 'deck', 'static', 'deck', 'help');
const CHROME = process.env.CHROME || ['C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe', '/usr/bin/google-chrome',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'].find(p => fs.existsSync(p));
const PORT = 9400 + Math.floor(Math.random() * 400);
const sleep = ms => new Promise(r => setTimeout(r, ms));

const HIDE = `(() => {
  const k = document.querySelector('#devForm [name=api_key]'); if (k) k.value = '••••••••';
  document.querySelectorAll('#statusBody span').forEach(s => { if (/^WiFi:/.test(s.textContent.trim()))
    s.innerHTML = s.innerHTML.replace(/WiFi: [^·<]+/, 'WiFi: MyNetwork '); });
  document.querySelectorAll('.toast').forEach(t => t.remove());
})()`;
const tab = id => `showTab('${id}')`;
const SHOTS = [
  {name: 'profiles', run: [tab('#tabProfiles')]},
  {name: 'keys', run: [tab('#tabKeys'), "document.querySelector('#grid .key.filled')?.click()"]},
  {name: 'addpage', run: [tab('#tabKeys'), "document.querySelector('#btnPageAdd').click()"], wait: 2500},
  {name: 'themes', run: [tab('#tabKeys')], clip: '#deckPanel'},
  {name: 'macros', run: [tab('#tabMacros')]},
  {name: 'music', run: [tab('#tabMusic')]},
  {name: 'clock', run: [tab('#tabClock')]},
  {name: 'device', run: [tab('#tabDevice'), 'refreshStatus(true)'], wait: 3000},
  {name: 'logs', run: [tab('#tabLogs')], wait: 2000},
];

(async () => {
  if (!CHROME) throw new Error('Chrome not found: set CHROME to its path');
  fs.mkdirSync(OUT, {recursive: true});
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'deckshots-'));
  const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--hide-scrollbars', `--remote-debugging-port=${PORT}`,
                                `--user-data-dir=${profile}`, 'about:blank'], {stdio: 'ignore'});
  try {
    let tabs;
    for (let i = 0; i < 60 && !tabs; i++) { try { tabs = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json(); } catch { await sleep(250); } }
    const ws = new WebSocket(tabs.find(t => t.type === 'page').webSocketDebuggerUrl);
    let id = 0; const pending = {};
    ws.onmessage = m => { const d = JSON.parse(m.data); if (pending[d.id]) { pending[d.id](d); delete pending[d.id]; } };
    await new Promise(r => ws.onopen = r);
    const send = (method, params = {}) => new Promise(r => { pending[++id] = r; ws.send(JSON.stringify({id, method, params})); });
    const js = async expr => {
      const r = await send('Runtime.evaluate', {expression: expr, awaitPromise: true, returnByValue: true});
      if (r.result?.exceptionDetails) console.warn('  !', expr, r.result.exceptionDetails.text);
      return r.result?.result?.value;
    };
    await send('Emulation.setDeviceMetricsOverride', {width: 1440, height: 900, deviceScaleFactor: 1, mobile: false});
    for (const shot of SHOTS) {
      await send('Page.navigate', {url: BASE + '#notour'});
      await sleep(400);
      await js("localStorage.setItem('ndeckTourDone', '1')");          // no onboarding tour in the pictures
      await send('Page.navigate', {url: BASE + '?' + Date.now()});
      await sleep(3500);
      for (const step of shot.run) { await js(step); await sleep(600); }
      await sleep(shot.wait || 1200);
      await js(HIDE);
      const params = {format: 'png'};
      if (shot.clip) {
        const r = await js(`(() => { const r = document.querySelector('${shot.clip}').getBoundingClientRect();
                                     return {x: r.x, y: r.y + scrollY, width: r.width, height: r.height}; })()`);
        params.clip = {...r, scale: 1};
      }
      const png = await send('Page.captureScreenshot', params);
      fs.writeFileSync(path.join(OUT, shot.name + '.png'), Buffer.from(png.result.data, 'base64'));
      console.log('saved', shot.name + '.png');
    }
    ws.close();
  } finally {
    chrome.kill();
    await sleep(500);
    fs.rmSync(profile, {recursive: true, force: true, maxRetries: 3});
  }
})().catch(e => { console.error(e.message); process.exit(1); });
