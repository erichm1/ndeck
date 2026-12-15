/* Weather tab: now, the next hours and 10 days, for up to 5 cities (deck/weather.py, GET /api/weather/).
   Weather.mount(el, {api, esc, toast, locale, device}) -> {show(), hide()}.
   The deck's city (Clock screen) is the first; up to 4 more are kept in this browser. Each card shows the weather
   now; the chosen one shows its details, its hours as two charts (temperature; chance of rain: one axis each)
   with a crosshair, and its 10 days. A day of the list shows that day's hours and details.
   Times are the place's own: unix time + its UTC offset, shown as UTC. */
(function (root) {
'use strict';
const ORANGE = '#e76624', BLUE = '#338ced';            // validated on the panel (#121214), as the Monitor's
const GRID = '#232329', INK = '#8a8a93', TEXT = '#c9c9d0';
const ST = {good: ['#0aac23', 'bi-check-circle-fill'], warning: ['#fbb315', 'bi-exclamation-triangle-fill'],
            serious: ['#f18a59', 'bi-exclamation-octagon-fill'], critical: ['#dc3c3d', 'bi-x-octagon-fill']};
const MAX = 5, EVERY_MS = 10 * 60 * 1000, STORE = 'ndeck-weather-places', SEL = 'ndeck-weather-sel', UNITS = 'ndeck-weather-units';

// WMO weather codes: [name, day icon, night icon]
const CODES = {
  0: ['Clear sky', 'bi-sun', 'bi-moon-stars'], 1: ['Mainly clear', 'bi-sun', 'bi-moon-stars'],
  2: ['Partly cloudy', 'bi-cloud-sun', 'bi-cloud-moon'], 3: ['Overcast', 'bi-clouds', 'bi-clouds'],
  45: ['Fog', 'bi-cloud-fog2', 'bi-cloud-fog2'], 48: ['Freezing fog', 'bi-cloud-fog2', 'bi-cloud-fog2'],
  51: ['Light drizzle', 'bi-cloud-drizzle', 'bi-cloud-drizzle'], 53: ['Drizzle', 'bi-cloud-drizzle', 'bi-cloud-drizzle'],
  55: ['Heavy drizzle', 'bi-cloud-drizzle', 'bi-cloud-drizzle'], 56: ['Freezing drizzle', 'bi-cloud-sleet', 'bi-cloud-sleet'],
  57: ['Freezing drizzle', 'bi-cloud-sleet', 'bi-cloud-sleet'], 61: ['Light rain', 'bi-cloud-rain', 'bi-cloud-rain'],
  63: ['Rain', 'bi-cloud-rain', 'bi-cloud-rain'], 65: ['Heavy rain', 'bi-cloud-rain-heavy', 'bi-cloud-rain-heavy'],
  66: ['Freezing rain', 'bi-cloud-sleet', 'bi-cloud-sleet'], 67: ['Freezing rain', 'bi-cloud-sleet', 'bi-cloud-sleet'],
  71: ['Light snow', 'bi-cloud-snow', 'bi-cloud-snow'], 73: ['Snow', 'bi-cloud-snow', 'bi-cloud-snow'],
  75: ['Heavy snow', 'bi-snow', 'bi-snow'], 77: ['Snow grains', 'bi-cloud-snow', 'bi-cloud-snow'],
  80: ['Rain showers', 'bi-cloud-drizzle', 'bi-cloud-drizzle'], 81: ['Rain showers', 'bi-cloud-rain', 'bi-cloud-rain'],
  82: ['Violent rain showers', 'bi-cloud-rain-heavy', 'bi-cloud-rain-heavy'], 85: ['Snow showers', 'bi-cloud-snow', 'bi-cloud-snow'],
  86: ['Heavy snow showers', 'bi-snow', 'bi-snow'], 95: ['Thunderstorm', 'bi-cloud-lightning-rain', 'bi-cloud-lightning-rain'],
  96: ['Thunderstorm with hail', 'bi-cloud-hail', 'bi-cloud-hail'], 99: ['Thunderstorm with hail', 'bi-cloud-hail', 'bi-cloud-hail'],
};
const code = c => CODES[c] || ['Unknown', 'bi-question-circle', 'bi-question-circle'];
const icon = (c, day = 1) => code(c)[day === 0 ? 2 : 1];
const COMPASS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
const compass = d => (d == null ? '' : COMPASS[Math.round(((d % 360) + 360) % 360 / 45) % 8]);
function uvLevel(u) {
  if (u == null) return null;
  return u < 3 ? ['good', 'Low'] : u < 6 ? ['warning', 'Moderate'] : u < 8 ? ['serious', 'High'] : u < 11 ? ['critical', 'Very high'] : ['critical', 'Extreme'];
}
function aqiLevel(a) {                                    // the European index
  if (a == null) return null;
  return a <= 20 ? ['good', 'Good'] : a <= 40 ? ['good', 'Fair'] : a <= 60 ? ['warning', 'Moderate'] : a <= 80 ? ['serious', 'Poor']
    : a <= 100 ? ['critical', 'Very poor'] : ['critical', 'Extremely poor'];
}

function mount(el, {api, esc, toast, locale, device}) {
  const tr = s => (root.ndeckI18n ? root.ndeckI18n.t(s) : s);
  let saved = [];
  try { saved = (JSON.parse(localStorage.getItem(STORE)) || []).filter(p => p && p.label && isFinite(p.latitude) && isFinite(p.longitude)); } catch (e) { /* none */ }
  let sel = localStorage.getItem(SEL) || 'home', units = localStorage.getItem(UNITS) || '';
  let data = {}, day = 0, timer = null, shown = false, searchT = 0;

  el.innerHTML = `
  <div class="panel mb-3"><div class="panel-b cl-head">
    <i class="bi bi-cloud-sun fs-4 wx-ico"></i>
    <div><div class="fw-bold fs-5">Weather</div><div class="muted small" data-wx="updated">Loading…</div></div>
    <div class="ms-auto d-flex flex-wrap gap-2 align-items-center">
      <div class="btn-group btn-group-sm" role="group" aria-label="Units">
        <button type="button" class="btn btn-ghost" data-units="c">°C, km/h</button>
        <button type="button" class="btn btn-ghost" data-units="f">°F, mph</button>
      </div>
      <button type="button" class="btn btn-ghost btn-sm" data-wx="reload" title="Download the forecast again"><i class="bi bi-arrow-clockwise"></i></button>
      <button type="button" class="btn btn-acc" data-wx="deck" title="The deck shows its clock and weather screen now"><i class="bi bi-display me-1"></i>Show on the deck</button>
    </div></div></div>
  <div class="wx-places mb-3" data-wx="places"></div>
  <div data-wx="body"></div>`;
  const $ = s => el.querySelector(s);

  // ---- the places: the deck's city first, then up to 4 more ----
  const home = () => { const d = device(); return d && d.latitude != null ? {key: 'home', label: d.weather_city || 'Deck', deck: true} : null; };
  const keyOf = p => `${(+p.latitude).toFixed(3)},${(+p.longitude).toFixed(3)}`;
  const places = () => [...(home() ? [home()] : []), ...saved.map(p => ({...p, key: keyOf(p)}))].slice(0, MAX);
  const current = () => { const all = places(); return all.find(p => p.key === sel) || all[0] || null; };
  const save = () => localStorage.setItem(STORE, JSON.stringify(saved.map(({label, latitude, longitude}) => ({label, latitude, longitude}))));
  const unitQ = () => (units ? `&units=${units}` : '');
  const url = p => (p.deck ? `/api/weather/?device=${device() ? device().id : ''}${unitQ()}`
    : `/api/weather/?lat=${p.latitude}&lon=${p.longitude}&label=${encodeURIComponent(p.label)}${unitQ()}`);

  // ---- formatting, in the place's own time ----
  const num = (v, d = 0) => (v == null ? '–' : (+v).toLocaleString(locale, {minimumFractionDigits: d, maximumFractionDigits: d}));
  const deg = v => (v == null ? '–' : `${num(v)}°`);
  const at = (w, t, opts) => new Date((t + (w.offset || 0)) * 1000).toLocaleString(locale, {timeZone: 'UTC', ...opts});
  const hour = (w, t) => at(w, t, {hour: '2-digit', minute: '2-digit'});
  const dayName = (w, t, i) => (i === 0 ? tr('Today') : i === 1 ? tr('Tomorrow') : at(w, t, {weekday: 'short', day: 'numeric'}));
  const status = (lv, value) => (lv ? `<span class="wx-st" style="color:${ST[lv[0]][0]}"><i class="bi ${ST[lv[0]][1]}"></i></span>
      <span class="wx-st-w">${esc(lv[1])}</span>` : '');

  async function load(p, force) {
    if (!p) return;
    const k = p.key;
    if (!force && data[k] && data[k].w && Date.now() - data[k].at < EVERY_MS && data[k].units === units) return;
    data[k] = {...(data[k] || {}), busy: true};
    try {
      const w = await api(url(p));
      data[k] = {w, at: Date.now(), units};
    } catch (e) {
      data[k] = {err: e.message, at: Date.now(), units};
    }
  }
  async function refresh(force) {
    const all = places();
    if (!all.length) { renderPlaces(); renderBody(); return; }
    const cur = current();
    await load(cur, force);                              // the one shown first
    renderPlaces(); renderBody();
    await Promise.all(all.filter(p => p.key !== cur.key).map(p => load(p, force)));
    renderPlaces();
  }

  function renderPlaces() {
    const all = places(), cur = current();
    const cards = all.map(p => {
      const d = data[p.key] || {}, w = d.w, c = w && w.current;
      return `<div class="wx-place${cur && p.key === cur.key ? ' on' : ''}" role="button" tabindex="0" data-place="${esc(p.key)}" title="See its details">
        <div class="wx-pl-h"><span class="wx-pl-n" data-no-t>${esc(p.label.split(',')[0])}</span>
          ${p.deck ? '<span class="wx-tag"><i class="bi bi-grid-3x3-gap me-1"></i>Deck</span>'
                   : `<button type="button" class="wx-x" data-drop="${esc(p.key)}" title="Remove this city" aria-label="Remove this city"><i class="bi bi-x"></i></button>`}</div>
        ${c ? `<div class="wx-pl-now"><i class="bi ${icon(c.code, c.day)}"></i><b data-no-t>${deg(c.temp)}</b></div>
          <div class="wx-pl-c">${esc(code(c.code)[0])}</div>
          <div class="wx-pl-hl muted" data-no-t>↑ ${deg(w.daily[0] && w.daily[0].hi)}  ↓ ${deg(w.daily[0] && w.daily[0].lo)} · ${esc(hour(w, Math.floor(Date.now() / 1000)))}</div>`
          : d.err ? `<div class="wx-pl-c text-warning small">${esc(d.err)}</div>` : '<div class="wx-pl-c muted">Loading…</div>'}
      </div>`;
    });
    const full = all.length >= MAX;
    cards.push(`<div class="wx-place wx-add">
      <div class="wx-pl-h"><span class="wx-pl-n"><i class="bi bi-plus-lg me-1"></i>Add a city</span><span class="muted small" data-no-t>${all.length}/${MAX}</span></div>
      <input class="form-control form-control-sm" data-wx="q" placeholder="${full ? 'Up to 5 cities: remove one first' : 'Search a city'}" ${full ? 'disabled' : ''} autocomplete="off" aria-label="Search a city">
      <div class="wx-hits" data-wx="hits" hidden></div></div>`);
    $('[data-wx="places"]').innerHTML = cards.join('');
  }

  function tile(ic, label, value, sub = '') {
    return `<div class="wx-tile"><div class="wx-tl"><i class="bi ${ic}"></i>${esc(label)}</div><div class="wx-tv" data-no-t>${value}</div>${sub ? `<div class="wx-ts">${sub}</div>` : ''}</div>`;
  }
  function renderBody() {
    const box = $('[data-wx="body"]'), p = current();
    if (!p) {
      box.innerHTML = `<div class="panel"><div class="panel-b muted">No city yet. Set the deck's city in Clock screen, or add a city above.</div></div>`;
      $('[data-wx="updated"]').textContent = '';
      return;
    }
    const d = data[p.key] || {}, w = d.w;
    if (!w) { box.innerHTML = `<div class="panel"><div class="panel-b ${d.err ? 'text-warning' : 'muted'}">${esc(d.err || tr('Loading…'))}</div></div>`; return; }
    const U = w.units, c = w.current, today = w.daily[0] || {}, dd = w.daily[day] || today;
    $('[data-wx="updated"]').innerHTML = `<span data-no-t>${esc(p.label)}</span> · <span>Open-Meteo</span> · <span data-no-t>${esc(new Date(w.at * 1000).toLocaleTimeString(locale, {hour: '2-digit', minute: '2-digit'}))}</span>`;
    $$('[data-units]').forEach(b => b.classList.toggle('active', b.dataset.units === (w.fahrenheit ? 'f' : 'c')));
    const uv = day === 0 ? c.uv : dd.uv, air = w.air;
    const tiles = day === 0 ? [
      tile('bi-thermometer-half', tr('Feels like'), `${deg(c.feels)}`),
      tile('bi-droplet', tr('Humidity'), `${num(c.hum)}%`, `<span>Dew point</span> <span data-no-t>${deg(c.dew)}</span>`),
      tile('bi-wind', tr('Wind'), `${num(c.wind)} ${U.wind} <i class="bi bi-arrow-up wx-dir" style="transform:rotate(${(c.dir || 0) + 180}deg)"></i> ${compass(c.dir)}`,
           `<span>Gusts</span> <span data-no-t>${num(c.gust)} ${U.wind}</span>`),
      tile('bi-sun', tr('UV index'), num(uv, 1), status(uvLevel(uv))),
      tile('bi-speedometer', tr('Pressure'), `${num(c.pressure)} ${U.pressure}`),
      tile('bi-eye', tr('Visibility'), c.vis == null ? '–' : w.fahrenheit ? `${num(c.vis / 1609.34, 1)} mi` : `${num(c.vis / 1000, 1)} km`),
      tile('bi-cloud', tr('Cloud cover'), `${num(c.cloud)}%`),
      tile('bi-umbrella', tr('Precipitation'), `${num(c.precip, 1)} ${U.precip}`, `<span>Today</span> <span data-no-t>${num(today.precip, 1)} ${U.precip} · ${num(today.pp)}%</span>`),
      tile('bi-sunrise', tr('Sunrise'), hour(w, today.sunrise), `<span>Sunset</span> <span data-no-t>${hour(w, today.sunset)}</span>`),
      tile('bi-hourglass-split', tr('Daylight'), dur(today.daylight)),
      air ? tile('bi-lungs', tr('Air quality'), `${num(air.eu)}`, `${status(aqiLevel(air.eu))} <span class="muted" data-no-t>· PM2.5 ${num(air.pm25, 1)} · PM10 ${num(air.pm10, 1)} µg/m³</span>`) : '',
    ] : [
      tile('bi-thermometer-half', tr('Feels like'), `${deg(dd.feels_hi)} / ${deg(dd.feels_lo)}`),
      tile('bi-umbrella', tr('Precipitation'), `${num(dd.precip, 1)} ${U.precip}`, `<span>Chance</span> <span data-no-t>${num(dd.pp)}%</span>`),
      tile('bi-wind', tr('Wind'), `${num(dd.wind)} ${U.wind} <i class="bi bi-arrow-up wx-dir" style="transform:rotate(${(dd.dir || 0) + 180}deg)"></i> ${compass(dd.dir)}`,
           `<span>Gusts</span> <span data-no-t>${num(dd.gust)} ${U.wind}</span>`),
      tile('bi-sun', tr('UV index'), num(uv, 1), status(uvLevel(uv))),
      tile('bi-sunrise', tr('Sunrise'), hour(w, dd.sunrise), `<span>Sunset</span> <span data-no-t>${hour(w, dd.sunset)}</span>`),
      tile('bi-hourglass-split', tr('Daylight'), dur(dd.daylight)),
    ];
    const hero = day === 0
      ? `<div class="wx-big"><i class="bi ${icon(c.code, c.day)}"></i><span data-no-t>${deg(c.temp)}</span></div>
         <div class="fs-5">${esc(code(c.code)[0])}</div>
         <div class="muted"><span>Feels like</span> <span data-no-t>${deg(c.feels)} · ↑ ${deg(today.hi)}  ↓ ${deg(today.lo)}</span></div>`
      : `<div class="wx-big"><i class="bi ${icon(dd.code)}"></i><span data-no-t>${deg(dd.hi)}</span><span class="wx-lo" data-no-t>${deg(dd.lo)}</span></div>
         <div class="fs-5">${esc(code(dd.code)[0])}</div>
         <div class="muted" data-no-t>${esc(at(w, dd.t, {weekday: 'long', day: 'numeric', month: 'long'}))}</div>`;
    box.innerHTML = `
    <div class="row g-3 mb-3">
      <div class="col-lg-4"><div class="panel h-100"><div class="panel-b wx-hero h-100">
        <div class="muted small" data-no-t>${esc(p.label)}</div>${hero}
        ${day ? '<button type="button" class="btn btn-ghost btn-sm mt-2" data-day="0"><i class="bi bi-arrow-left me-1"></i>Back to now</button>' : ''}
      </div></div></div>
      <div class="col-lg-8"><div class="wx-tiles">${tiles.join('')}</div></div>
    </div>
    <div class="panel mb-3"><div class="panel-h"><i class="bi bi-clock"></i><span>${day === 0 ? 'The next 24 hours' : 'Hour by hour'}</span></div>
      <div class="panel-b">
        <div class="wx-strip" data-wx="strip"></div>
        <div class="wx-ch-t">Temperature <span class="muted" data-no-t>(${U.temp})</span></div>
        <div class="wx-chart" data-wx="temp"></div>
        <div class="wx-ch-t">Chance of rain <span class="muted" data-no-t>(%)</span></div>
        <div class="wx-chart" data-wx="rain"></div>
        <div class="wx-tip" data-wx="tip"></div>
      </div></div>
    <div class="panel"><div class="panel-h"><i class="bi bi-calendar3"></i><span>10 days</span><span class="muted small ms-2">Click a day for its hours and details</span></div>
      <div class="panel-b p-0"><div class="wx-days" data-wx="days"></div></div></div>`;
    renderHours(w); renderDays(w);
  }
  function dur(s) { if (s == null) return '–'; const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60); return `${h} h ${String(m).padStart(2, '0')} min`; }

  function hoursOf(w) {
    const now = Math.floor(Date.now() / 1000);
    if (day === 0) { const i = Math.max(0, w.hourly.findIndex(h => h.t > now - 3600)); return w.hourly.slice(i, i + 25); }
    const d0 = w.daily[day].t; return w.hourly.filter(h => h.t >= d0 && h.t < d0 + 86400);
  }
  function renderHours(w) {
    const hs = hoursOf(w);
    $('[data-wx="strip"]').innerHTML = hs.filter((h, i) => i % 3 === 0).map(h => `<div class="wx-h"><div class="muted small" data-no-t>${esc(hour(w, h.t))}</div>
      <i class="bi ${icon(h.code, h.day)}" title="${esc(tr(code(h.code)[0]))}"></i><b data-no-t>${deg(h.temp)}</b>
      <div class="wx-pp" data-no-t>${h.pp ? `<i class="bi bi-droplet-fill"></i>${num(h.pp)}%` : ''}</div></div>`).join('');
    chart($('[data-wx="temp"]'), w, hs, 'temp', 150);
    chart($('[data-wx="rain"]'), w, hs, 'pp', 90);
  }
  // one series per chart, one axis: a line for the temperature, bars for the chance of rain; a crosshair and a tip on both
  function chart(box, w, hs, key, H) {
    const W = Math.max(320, box.clientWidth || 700), L = 38, R = 12, T = 12, B = 20;
    const vals = hs.map(h => h[key]).filter(v => v != null);
    if (!vals.length) { box.innerHTML = '<div class="muted small">No data</div>'; return; }
    let lo = key === 'pp' ? 0 : Math.floor(Math.min(...vals)) - 2, hi = key === 'pp' ? 100 : Math.ceil(Math.max(...vals)) + 2;
    if (hi - lo < 4) { hi += 2; lo -= 2; }
    // half a bar in from each side, on both charts: the hours line up and the bars stay off the axis
    const n = hs.length, pad = (W - L - R) / Math.max(1, n) / 2;
    const x = i => L + pad + (W - L - R - 2 * pad) * (n < 2 ? 0.5 : i / (n - 1)), y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
    const ticks = [0, 0.5, 1].map(f => lo + (hi - lo) * f);
    const g = [];
    ticks.forEach(v => g.push(`<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="${GRID}"/>
      <text x="${L - 6}" y="${y(v) + 3}" fill="${INK}" font-size="10" text-anchor="end">${num(v)}</text>`));
    hs.forEach((h, i) => { if (i % 3 === 0) g.push(`<text x="${x(i)}" y="${H - 5}" fill="${INK}" font-size="10" text-anchor="middle">${esc(hour(w, h.t))}</text>`); });
    if (key === 'pp') {
      const bw = Math.max(2, 2 * pad - 2);
      hs.forEach((h, i) => { if (h.pp) g.push(`<rect x="${x(i) - bw / 2}" y="${y(h.pp)}" width="${bw}" height="${Math.max(0, y(0) - y(h.pp))}" rx="2" fill="${BLUE}"/>`); });
    } else {
      const pts = hs.map((h, i) => (h.temp == null ? null : `${x(i).toFixed(1)},${y(h.temp).toFixed(1)}`)).filter(Boolean);
      g.push(`<polyline points="${pts.join(' ')}" fill="none" stroke="${ORANGE}" stroke-width="2" stroke-linejoin="round"/>`);
      const iMax = hs.reduce((a, h, i) => (h.temp != null && h.temp > hs[a].temp ? i : a), 0);
      const iMin = hs.reduce((a, h, i) => (h.temp != null && h.temp < hs[a].temp ? i : a), 0);
      [[iMax, -7], [iMin, 14]].forEach(([i, dy]) => g.push(`<text x="${x(i)}" y="${y(hs[i].temp) + dy}" fill="${TEXT}" font-size="11" text-anchor="middle">${deg(hs[i].temp)}</text>`));
    }
    box.innerHTML = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(tr(key === 'pp' ? 'Chance of rain' : 'Temperature'))}">${g.join('')}
      <line data-x x1="0" x2="0" y1="${T}" y2="${H - B}" stroke="${INK}" stroke-dasharray="3 3" visibility="hidden"/>
      <circle data-dot r="4" fill="${key === 'pp' ? BLUE : ORANGE}" stroke="#121214" stroke-width="2" visibility="hidden"/>
      <rect x="${L}" y="0" width="${W - L - R}" height="${H}" fill="transparent" data-hit/></svg>`;
    const svg = box.querySelector('svg'), tip = $('[data-wx="tip"]');
    svg.querySelector('[data-hit]').addEventListener('pointermove', e => {
      const r = svg.getBoundingClientRect(), i = Math.max(0, Math.min(n - 1, Math.round((e.clientX - r.left - L - pad) / ((W - L - R - 2 * pad) / Math.max(1, n - 1))))), h = hs[i];
      el.querySelectorAll('.wx-chart svg').forEach(s => {        // the same hour on both charts
        const k = s === svg ? key : key === 'pp' ? 'temp' : 'pp';
        s.querySelector('[data-x]').setAttribute('x1', x(i)); s.querySelector('[data-x]').setAttribute('x2', x(i));
        s.querySelector('[data-x]').setAttribute('visibility', 'visible');
        const dot = s.querySelector('[data-dot]');
        if (s === svg && h[k] != null) { dot.setAttribute('cx', x(i)); dot.setAttribute('cy', y(h[k])); dot.setAttribute('visibility', 'visible'); }
        else dot.setAttribute('visibility', 'hidden');
      });
      tip.innerHTML = `<b data-no-t>${esc(at(w, h.t, {weekday: 'short', hour: '2-digit', minute: '2-digit'}))}</b> · ${esc(tr(code(h.code)[0]))}<br>
        <span data-no-t>${deg(h.temp)}</span> (<span>Feels like</span> <span data-no-t>${deg(h.feels)}</span>) · <i class="bi bi-droplet"></i> <span data-no-t>${num(h.pp)}% · ${num(h.precip, 1)} ${w.units.precip}</span><br>
        <i class="bi bi-wind"></i> <span data-no-t>${num(h.wind)} ${w.units.wind} ${compass(h.dir)} · UV ${num(h.uv, 1)} · ${num(h.hum)}%</span>`;
      const pr = tip.parentElement.getBoundingClientRect();
      tip.style.display = 'block';
      tip.style.left = `${Math.min(pr.width - 120, Math.max(120, e.clientX - pr.left))}px`;
      tip.style.top = `${e.clientY - pr.top - 12}px`;
    });
    svg.querySelector('[data-hit]').addEventListener('pointerleave', () => {
      tip.style.display = 'none';
      el.querySelectorAll('.wx-chart svg [data-x], .wx-chart svg [data-dot]').forEach(e => e.setAttribute('visibility', 'hidden'));
    });
  }
  function renderDays(w) {
    const lo = Math.min(...w.daily.map(d => d.lo).filter(v => v != null)), hi = Math.max(...w.daily.map(d => d.hi).filter(v => v != null));
    const pos = v => ((v - lo) / Math.max(1, hi - lo) * 100).toFixed(1);
    $('[data-wx="days"]').innerHTML = w.daily.map((d, i) => `<button type="button" class="wx-day${i === day ? ' on' : ''}" data-day="${i}">
      <span class="wx-dn" data-no-t>${esc(dayName(w, d.t, i))}</span>
      <i class="bi ${icon(d.code)}" title="${esc(tr(code(d.code)[0]))}"></i>
      <span class="wx-dpp" data-no-t>${d.pp ? `<i class="bi bi-droplet-fill"></i>${num(d.pp)}%` : ''}</span>
      <span class="wx-dlo" data-no-t>${deg(d.lo)}</span>
      <span class="wx-range"><span style="left:${pos(d.lo)}%;right:${(100 - pos(d.hi)).toFixed(1)}%"></span></span>
      <span class="wx-dhi" data-no-t>${deg(d.hi)}</span></button>`).join('');
  }
  const $$ = s => el.querySelectorAll(s);

  // ---- what you do ----
  el.addEventListener('click', async e => {
    const drop = e.target.closest('[data-drop]');
    if (drop) {
      e.stopPropagation();
      saved = saved.filter(p => keyOf(p) !== drop.dataset.drop); save();
      if (sel === drop.dataset.drop) { sel = 'home'; localStorage.setItem(SEL, sel); day = 0; }
      renderPlaces(); renderBody(); refresh(); return;
    }
    const pl = e.target.closest('[data-place]');
    if (pl) { sel = pl.dataset.place; localStorage.setItem(SEL, sel); day = 0; renderPlaces(); renderBody(); await load(current()); renderPlaces(); renderBody(); return; }
    const hit = e.target.closest('[data-hit-place]');
    if (hit) {
      const p = JSON.parse(hit.dataset.hitPlace);
      if (places().some(q => q.key === keyOf(p))) { toast(tr('That city is already in the list')); return; }
      if (places().length >= MAX) { toast(tr('Up to 5 cities: remove one first')); return; }
      saved.push(p); save(); sel = keyOf(p); localStorage.setItem(SEL, sel); day = 0;
      renderPlaces(); renderBody(); await load(current()); renderPlaces(); renderBody(); return;
    }
    const dy = e.target.closest('[data-day]');
    if (dy) { day = +dy.dataset.day; renderBody(); return; }
    const u = e.target.closest('[data-units]');
    if (u) { units = u.dataset.units; localStorage.setItem(UNITS, units); data = {}; refresh(); return; }
    if (e.target.closest('[data-wx="reload"]')) { refresh(true); return; }
    if (e.target.closest('[data-wx="deck"]')) {
      const d = device(); if (!d) return;
      try { await api(`/api/devices/${d.id}/show-idle/`, {method: 'POST'}); toast(tr('The deck shows its clock and weather screen')); }
      catch (err) { toast(err.message, true); }
    }
  });
  el.addEventListener('keydown', e => {
    const pl = e.target.closest('[data-place]');
    if (pl && (e.key === 'Enter' || e.key === ' ') && e.target === pl) { e.preventDefault(); pl.click(); }
    if (e.target.matches('[data-wx="q"]') && e.key === 'Escape') { e.target.value = ''; $('[data-wx="hits"]').hidden = true; }
  });
  el.addEventListener('input', e => {
    if (!e.target.matches('[data-wx="q"]')) return;
    const q = e.target.value.trim(), box = $('[data-wx="hits"]');
    clearTimeout(searchT);
    if (q.length < 2) { box.hidden = true; return; }
    searchT = setTimeout(async () => {
      try {
        const hits = await api(`/api/weather/search/?q=${encodeURIComponent(q)}`);
        if ($('[data-wx="q"]').value.trim() !== q) return;
        box.innerHTML = hits.length ? hits.map(h => `<button type="button" data-hit-place="${esc(JSON.stringify(h))}" data-no-t>${esc(h.label)}</button>`).join('')
          : `<div class="muted small px-2 py-1">${esc(tr('Nothing found.'))}</div>`;
        box.hidden = false;
      } catch (err) { box.innerHTML = `<div class="text-warning small px-2 py-1">${esc(err.message)}</div>`; box.hidden = false; }
    }, 350);
  });
  let resizeT = 0;
  window.addEventListener('resize', () => { if (!shown) return; clearTimeout(resizeT); resizeT = setTimeout(() => { const p = current(), d = p && data[p.key]; if (d && d.w) renderHours(d.w); }, 150); });

  return {
    show() {
      if (shown) return;
      shown = true; renderPlaces(); refresh();
      timer = setInterval(() => refresh(), EVERY_MS);
    },
    hide() { shown = false; clearInterval(timer); timer = null; },
  };
}
root.Weather = {mount, CODES, uvLevel, aqiLevel};
})(typeof window !== 'undefined' ? window : globalThis);
