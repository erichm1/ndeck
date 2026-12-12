// The app's icons, from the NUI.os logo the manager draws (tools/export_logo.py): no picture is kept in git.
const fs = require('fs');
const path = require('path');

const logo = path.join(__dirname, '..', '..', 'server', 'deck', 'static', 'deck', 'logo');
const assets = path.join(__dirname, '..', 'assets');
const files = { 'ndeck-1024.png': 'icon.png', 'ndeck-maskable-512.png': 'adaptive-icon.png' };

fs.mkdirSync(assets, { recursive: true });
for (const [from, to] of Object.entries(files)) {
  const src = path.join(logo, from);
  if (!fs.existsSync(src)) {
    console.error(`${src} is missing: run "env\\Scripts\\python tools\\export_logo.py" (or python tools/export_logo.py) first`);
    process.exit(1);
  }
  fs.copyFileSync(src, path.join(assets, to));
  console.log('assets/' + to);
}
