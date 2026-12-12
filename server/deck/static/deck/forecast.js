/* The Forecast window of the Markets tab (deck/forecast on the manager): the chance of a rise of one
   stock after 1 week, 1 month, 3 months, with how often the model was right; possible futures under a
   scenario and the odds of a target; the news now. Everything runs on the manager, nothing on the deck.
   Forecast.open(el, {api, esc, toast, symbol}) fills el and polls while the forecast is built. */
(function (root) {
'use strict';
const HZ = [['1w', '1 week'], ['1m', '1 month'], ['3m', '3 months']];
const SIM_H = [['1w', '1 week'], ['1m', '1 month'], ['3m', '3 months'], ['6m', '6 months'], ['1y', '1 year'], ['3y', '3 years']];
const TARGETS = [1.5, 2, 5, 10];
const SKILL = {none: ['No skill', 'fc-sk0', 'In testing it was not right more often than history alone: the chance shown is history\'s own rate.'],
               weak: ['Weak skill', 'fc-sk1', 'A small edge in testing: the chance shown is pulled toward history\'s rate.'],
               some: ['Some skill', 'fc-sk2', 'A clear edge in testing, which can still vanish when the market changes.']};
const BAND = '79,140,255';
const pc = x => x == null ? '-' : Math.round(x * 100) + '%';
const pc1 = x => x == null ? '-' : (x * 100).toFixed(1) + '%';
const sgn = x => x == null ? '-' : (x >= 0 ? '+' : '') + (x * 100).toFixed(1) + '%';
const clock = sec => { sec = Math.max(0, Math.round(sec)); const h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, s = sec % 60;
  return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(s).padStart(2, '0'); };
const num = (x, d = 2) => x == null ? '-' : Number(x).toLocaleString(undefined, {minimumFractionDigits: d, maximumFractionDigits: d});

function open(el, {api, esc, toast, symbol}) {
  const st = {symbol, res: null, scen: 'base', hz: '1m', target: null, poll: 0, sim: null, alive: true, job: null, jobAt: 0, tick: 0};
  const $ = s => el.querySelector(s);
  const q = p => api(`/api/forecast/${p}`);

  el.innerHTML = `<div class="fc-wrap"><div class="fc-msg" id="fcMsg"><span class="spinner-border spinner-border-sm me-2"></span>Loading…</div></div>`;

  async function load() {
    clearTimeout(st.poll);
    if (!st.alive) return;
    let d;
    try { d = await q(`?s=${encodeURIComponent(st.symbol)}`); } catch (e) { return fail(e.message); }
    st.scenarios = d.scenarios;
    st.job = d.job; st.jobAt = Date.now();
    if (d.result) {
      // the page is drawn once per trained model: a poll while it trains again only moves the bar
      const fresh = !st.res || st.res.trained_at !== d.result.trained_at || !$('#fcSim');
      st.res = d.result;
      if (fresh) render(d.job); else status(d.job);
    } else progress(d.job);
    if (d.job && (d.job.state === 'queued' || d.job.state === 'running')) st.poll = setTimeout(load, 2000);
    else if (d.job && d.job.state === 'done' && st.wasBusy) { st.wasBusy = false; toast('Forecast updated'); }
  }
  function fail(msg) {
    el.innerHTML = `<div class="fc-wrap"><div class="fc-msg text-danger"><i class="bi bi-exclamation-triangle me-1"></i>${esc(msg)}</div>
      <button class="btn btn-sm btn-ghost" id="fcAgain"><i class="bi bi-arrow-repeat me-1"></i>Try again</button></div>`;
    $('#fcAgain').onclick = retrain;
  }
  // ---------------- the build's progress (the Version & UI report's bar) ----------------
  // The manager times every part of a build on this PC (forecast/engine.py _Clock): elapsed and eta come
  // with each poll, and count on by the second in between.
  function timeLeft(job) {
    const dt = (Date.now() - st.jobAt) / 1000;
    if (!job || job.state !== 'running' || job.elapsed == null) return '';
    if (job.eta == null) return `${clock(job.elapsed + dt)} elapsed · timing this PC…`;
    return `${clock(job.elapsed + dt)} elapsed · about ${clock(Math.max(1, job.eta - dt))} left`;
  }
  function bar(job, big) {
    const pct = job ? job.pct || 0 : 0;
    return `<div class="rp-card running ${big ? 'fc-build' : 'fc-busy'}" id="fcProg">
      ${big ? `<h6><i class="bi bi-cpu"></i><span>Building the forecast of ${esc(st.symbol)}</span></h6>
      <div class="muted small">The first time takes a minute or two: decades of daily prices, the company's reports and the news. After that, the manager keeps it trained by itself.</div>` : ''}
      <div class="rp-bar" role="progressbar" aria-label="Forecast progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><i style="width:${pct}%"></i></div>
      <div class="small d-flex flex-wrap gap-2"><span id="fcStep">${esc(job ? job.step : 'Starting')}</span><span class="muted ms-auto" data-no-t id="fcPct">${pct}%</span></div>
      <div class="small muted" id="fcTime">${esc(timeLeft(job))}</div></div>`;
  }
  function moveBar(job) {                              // in place, so the bar slides instead of jumping
    const p = $('#fcProg'); if (!p) return false;
    const pct = job ? job.pct || 0 : 0;
    p.querySelector('.rp-bar i').style.width = pct + '%';
    p.querySelector('.rp-bar').setAttribute('aria-valuenow', pct);
    $('#fcStep').textContent = job ? job.step : 'Starting';
    $('#fcPct').textContent = pct + '%';
    $('#fcTime').textContent = timeLeft(job);
    return true;
  }
  function ticking(on) {
    clearInterval(st.tick);
    if (on) st.tick = setInterval(() => { const t = $('#fcTime'); if (t) t.textContent = timeLeft(st.job); else clearInterval(st.tick); }, 1000);
  }
  function progress(job) {
    if (job && job.state === 'error') { ticking(false); return fail(job.error); }
    st.wasBusy = true;
    if (!$('#fcProg.fc-build') || !moveBar(job)) el.innerHTML = `<div class="fc-wrap">${bar(job, true)}</div>`;
    ticking(true);
  }
  // training again while a forecast is shown: a slim bar under the title, the rest of the page stays
  function status(job) {
    const busy = job && (job.state === 'queued' || job.state === 'running');
    if (busy) st.wasBusy = true;
    const slot = $('#fcStatus'); if (!slot) return;
    if (!busy) { slot.innerHTML = ''; ticking(false); }
    else if (!moveBar(job)) slot.innerHTML = bar(job, false);
    if (busy) ticking(true);
    const b = $('#fcRetrain'); if (b) b.disabled = !!busy;
  }
  async function retrain() {
    try { await api('/api/forecast/retrain/', {method: 'POST', json: {s: st.symbol}}); st.wasBusy = true; load(); }
    catch (e) { toast(e.message, true); }
  }

  // ---------------- the forecast ----------------
  function render(job) {
    const r = st.res, busy = job && (job.state === 'queued' || job.state === 'running');
    const ago = Math.max(0, Math.round((Date.now() - Date.parse(r.trained_at)) / 60000));
    el.innerHTML = `<div class="fc-wrap">
      <div class="fc-head">
        <div><h5 class="mb-0">${esc(r.symbol)} <span class="muted fw-normal">${esc(r.name)}</span></h5>
          <div class="small muted">${ago < 60 ? `Prices up to ${esc(r.data_end)} · trained ${ago} min ago · ${r.rows.toLocaleString()} trading days since ${esc(r.from.slice(0, 4))}`
            : `Prices up to ${esc(r.data_end)} · trained ${Math.round(ago / 60)} h ago · ${r.rows.toLocaleString()} trading days since ${esc(r.from.slice(0, 4))}`}</div></div>
        <span class="ms-auto"></span>
        <button class="btn btn-sm btn-ghost" id="fcRetrain" ${busy ? 'disabled' : ''} title="Download what is new and train again now"><i class="bi bi-arrow-repeat me-1"></i>Train again</button>
      </div>
      <div id="fcStatus"></div>
      <div class="fc-warn"><i class="bi bi-info-circle me-1"></i>A forecast is a chance, not a promise. Prices move mostly at random: even the best funds are right only a little more often than not. This model says how often it was right; trust that number, not the chance alone.</div>
      <h6 class="fc-h">Chance of a higher price</h6>
      <div class="fc-cards">${HZ.map(([h, name]) => card(h, name)).join('')}</div>
      <h6 class="fc-h">Scenarios</h6>
      <div class="fc-sim">
        <div class="fc-ctl">
          <label>Scenario <select class="form-select form-select-sm" id="fcScen">${(st.scenarios || []).map(([k, n]) => `<option value="${k}" ${k === st.scen ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></label>
          <div class="mkt-grp" id="fcHz">${SIM_H.map(([h, n]) => `<button type="button" data-h="${h}" class="${h === st.hz ? 'on' : ''}">${n}</button>`).join('')}</div>
          <div class="fc-tg"><span>Target</span><div class="mkt-grp" id="fcTg">${TARGETS.map(t => `<button type="button" data-t="${t}" class="${t === st.target ? 'on' : ''}">${t}x</button>`).join('')}</div>
            <input type="number" min="1.01" max="100" step="0.1" id="fcTgIn" placeholder="x" aria-label="Target, a multiple of the price" value="${st.target && !TARGETS.includes(st.target) ? st.target : ''}"></div>
        </div>
        <div id="fcSim" class="fc-sim-box"></div>
      </div>
      <div class="fc-cols">
        <div><h6 class="fc-h">The news now</h6><div id="fcNewsNow">${newsNow(r.news_now)}</div><div id="fcHeads" class="fc-heads"><div class="muted small">Loading the headlines…</div></div></div>
        <div><h6 class="fc-h">The data</h6>${sourcesBox(r.sources)}</div>
      </div></div>`;
    $('#fcRetrain').onclick = retrain;
    status(job);
    $('#fcScen').onchange = e => { st.scen = e.target.value; simulate(); };
    el.querySelectorAll('#fcHz [data-h]').forEach(b => b.onclick = () => { st.hz = b.dataset.h; mark('#fcHz', 'h', st.hz); simulate(); });
    el.querySelectorAll('#fcTg [data-t]').forEach(b => b.onclick = () => {
      const t = +b.dataset.t; st.target = st.target === t ? null : t; $('#fcTgIn').value = ''; mark('#fcTg', 't', st.target); simulate();
    });
    $('#fcTgIn').onchange = e => { const t = parseFloat(e.target.value); st.target = t >= 1.01 && t <= 100 ? t : null; mark('#fcTg', 't', st.target); simulate(); };
    simulate();
    headlines();
  }
  function mark(sel, key, v) { el.querySelectorAll(`${sel} [data-${key}]`).forEach(b => b.classList.toggle('on', String(v) === b.dataset[key])); }

  function card(h, name) {
    const f = st.res.horizons[h];
    if (!f) return `<div class="fc-card"><div class="fc-k">${name}</div><div class="muted small">Not enough history for this horizon.</div></div>`;
    const [sk, cls, why] = SKILL[f.skill] || SKILL.none;
    const live = st.res.live[h] || {};
    const up = f.p_up >= 0.5;
    return `<div class="fc-card">
      <div class="fc-k">${name}</div>
      <div class="fc-p ${up ? 'up' : 'down'}">${pc(f.p_up)}<small>${up ? 'higher' : 'lower: ' + pc(1 - f.p_up)}</small></div>
      <div class="fc-meter"><i style="width:${Math.round(f.p_up * 100)}%"></i></div>
      <span class="fc-sk ${cls}" title="${esc(why)}">${sk}</span>
      <dl class="fc-dl">
        <dt>Right in testing</dt><dd>${pc1(f.hit)}</dd>
        <dt>History alone</dt><dd>${pc1(f.base)}</dd>
        <dt title="0.5 is a coin flip, 1 is never wrong">AUC</dt><dd>${f.auc == null ? '-' : f.auc.toFixed(3)}</dd>
        <dt>Tested on</dt><dd>${f.tested.toLocaleString()} days</dd>
        <dt>Live record</dt><dd>${live.checked ? `${live.hits} / ${live.checked} (${pc(live.rate)})` : `${live.waiting || 0} waiting`}</dd>
      </dl>
      ${f.drivers && f.drivers.length ? `<div class="fc-drv"><span class="muted">What it looked at most:</span> ${f.drivers.slice(0, 4).map(d => `<span>${esc(d.name)}</span>`).join('')}</div>` : ''}
    </div>`;
  }

  function newsNow(n) {
    if (!n) return '';
    const level = z => z == null ? ['No data', 'fc-z0'] : z >= 2 ? ['Very busy', 'fc-z3'] : z >= 1 ? ['Busy', 'fc-z2'] : ['Normal', 'fc-z1'];
    const chip = (name, z) => { const [l, c] = level(z); return `<span class="fc-chip ${c}" title="${z == null ? '' : 'z = ' + z}">${esc(name)}: ${l}</span>`; };
    return `<div class="fc-chips">${chip('The company', n.company)}${n.themes.map(t => chip(t.name, t.z)).join('')}</div>
      <div class="small muted mb-2">How much the world's news talks about each, against its last 90 days (GDELT).</div>`;
  }
  function sourcesBox(s) {
    return `<dl class="fc-dl fc-src">
      <dt>Daily prices</dt><dd>${s.prices.rows.toLocaleString()} days since ${esc(s.prices.from.slice(0, 4))} (Yahoo Finance)</dd>
      <dt>Company reports</dt><dd>${s.sec.us ? `${s.sec.quarters} quarters, last filed ${esc(s.sec.last || '-')} (SEC)` : 'None: not a US-listed company'}</dd>
      <dt>Company news</dt><dd>${s.news.days ? `${s.news.days.toLocaleString()} days (GDELT)` : 'Coming: GDELT is read slowly, in the background'}</dd>
      <dt>World themes</dt><dd>${s.themes.ok < s.themes.of ? `${s.themes.ok} of ${s.themes.of} (the rest are coming)` : `${s.themes.ok} of ${s.themes.of}`}</dd>
    </dl><div class="small muted">The manager trains again every 6 hours while you follow this stock, and checks each forecast when its time has passed.</div>`;
  }

  async function headlines() {
    let d;
    try { d = await q(`news/?s=${encodeURIComponent(st.symbol)}`); } catch (e) { $('#fcHeads').innerHTML = `<div class="small text-danger">${esc(e.message)}</div>`; return; }
    if (!$('#fcHeads')) return;
    const cls = m => m === 'Positive' ? 'up' : m === 'Negative' ? 'down' : '';
    $('#fcHeads').innerHTML = !d.items.length ? '<div class="muted small">No headlines found.</div>' :
      `<div class="small mb-1">Mood of the headlines: <b class="${cls(d.label)}">${esc(d.label)}</b> <span class="muted">(a word count, not a verdict)</span></div>` +
      d.items.slice(0, 12).map(it => `<a class="fc-head-i" href="${esc(it.link)}" target="_blank" rel="noopener noreferrer">
        <span class="fc-mood ${cls(it.mood)}">${esc(it.mood)}</span><span class="fc-t">${esc(it.title)}</span>
        <span class="muted small">${esc([it.source, it.t ? new Date(it.t * 1000).toLocaleDateString() : ''].filter(Boolean).join(' · '))}</span></a>`).join('');
  }

  // ---------------- scenarios ----------------
  async function simulate() {
    const my = (st.simSeq = (st.simSeq || 0) + 1);
    const box = $('#fcSim'); if (!box) return;
    // Loading… over the last chart (or alone the first time) while the new paths are built
    let wait = box.querySelector('.fc-loading');
    if (!wait) { wait = document.createElement('div'); wait.className = 'fc-loading'; box.appendChild(wait); }
    wait.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span><span>Loading…</span>';
    box.classList.toggle('fc-first', !box.querySelector('.fc-sim-grid, .fc-msg'));
    let d;
    try { d = await q(`simulate/?s=${encodeURIComponent(st.symbol)}&scenario=${st.scen}&horizon=${st.hz}${st.target ? '&target=' + st.target : ''}`); }
    catch (e) { if (my === st.simSeq && $('#fcSim')) { box.classList.remove('fc-first'); box.innerHTML = `<div class="fc-msg text-danger">${esc(e.message)}</div>`; } return; }
    if (my !== st.simSeq || !$('#fcSim')) return;
    box.classList.remove('fc-first');
    if (!d.enough && d.nodata) {
      box.innerHTML = `<div class="fc-msg muted">The news for this theme is still being downloaded (GDELT answers slowly): try again in a while.</div>`;
      return;
    }
    if (!d.enough) {
      box.innerHTML = `<div class="fc-msg muted">Not enough history for this scenario: it happened ${d.episodes} times since 2017 while ${esc(st.symbol)} traded (3 are needed).</div>`;
      return;
    }
    st.sim = d;
    const t = d.target, ho = d.history_odds;
    box.innerHTML = `<div class="fc-sim-grid">
      <div class="fc-fan-wrap"><svg class="fc-fan" id="fcFan" role="img" aria-label="Possible prices"></svg><div class="fc-tip" id="fcTip" hidden></div>
        <div class="fc-legend"><span><i class="l-hist"></i>Price</span><span><i class="l-med"></i>Middle outcome</span><span><i class="l-50"></i>Half of the outcomes</span><span><i class="l-90"></i>9 of 10 outcomes</span>${t ? '<span><i class="l-tg"></i>Target</span>' : ''}</div></div>
      <div class="fc-stats">
        <div><span>Ends higher</span><b>${pc(d.p_higher)}</b></div>
        <div><span>Middle outcome</span><b class="${d.median_return >= 0 ? 'up' : 'down'}">${sgn(d.median_return)}</b></div>
        <div><span>Bad case (1 in 20)</span><b class="down">${sgn(d.worst_5)}</b></div>
        <div><span>Good case (1 in 20)</span><b class="up">${sgn(d.best_5)}</b></div>
        ${t ? `<div class="fc-tgt"><span>Reaches ${t.x}x (${num(t.price)}) at some point</span><b>${pc1(t.p_touch)}</b></div>
               <div class="fc-tgt"><span>Ends at ${t.x}x or more</span><b>${pc1(t.p_end)}</b></div>
               ${ho ? `<div class="fc-tgt"><span>${esc(st.symbol)} really did ${t.x}x within this time</span><b>${pc1(ho.rate)}</b><small>of ${ho.starts.toLocaleString()} start days in its history</small></div>` : ''}` : ''}
      </div></div>
      <div class="small muted mt-1"><span>${d.paths.toLocaleString()} paths built from real ${esc(st.symbol)} days (its last 3 years of moves), trend ${sgn(d.drift_base * 252)} a year like the S&P 500, not its own past ${sgn(d.own_drift * 252)}.</span>${d.episodes ? ` <span>The first month replays the ${d.episodes} times this happened before.</span>` : ''}</div>
      ${d.past ? `<details class="fc-past"><summary>The month after each time (${d.past.length} latest)</summary><div>${d.past.map(p => `<span>${esc(p.d)} <b class="${p.ret >= 0 ? 'up' : 'down'}">${sgn(p.ret)}</b></span>`).join('')}</div></details>` : ''}`;
    fan(d);
  }

  function fan(d) {
    const svg = $('#fcFan'); if (!svg) return;
    const W = svg.clientWidth || 640, H = 260, L = 8, R = 62, T = 10, B = 22;
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    const hist = d.history, nh = hist.length, nf = d.days, n = nh + nf;
    const f = d.fan, all = [...hist, ...f['5'], ...f['95']].concat(d.target ? [d.target.price] : []);
    let lo = Math.max(1e-9, Math.min(...all)), hi = Math.max(...all);
    const logy = hi / lo > 4;                          // a wide range (years, 10x): a ratio scale, every doubling the same height
    const tf = v => logy ? Math.log(Math.max(v, 1e-9)) : v, inv = u => logy ? Math.exp(u) : u;
    let a = tf(lo), z = tf(hi);
    const pad = (z - a) * 0.06; a -= pad; z += pad;
    if (!logy) a = Math.max(0, a);
    lo = inv(a); hi = inv(z);
    const x = i => L + (W - L - R) * i / (n - 1), y = v => T + (H - T - B) * (1 - (tf(v) - a) / (z - a));
    const line = (vals, off) => vals.map((v, i) => `${i ? 'L' : 'M'}${x(i + off).toFixed(1)},${y(v).toFixed(1)}`).join('');
    const band = (a, b) => {
      const top = [d.start, ...f[b]], bot = [d.start, ...f[a]];
      return line(top, nh - 1) + bot.map((v, i) => `L${x(nh - 1 + bot.length - 1 - i).toFixed(1)},${y(bot[bot.length - 1 - i]).toFixed(1)}`).join('') + 'Z';
    };
    const ticks = [];
    for (let k = 0; k <= 4; k++) { const v = inv(a + (z - a) * k / 4); ticks.push(`<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="fc-grid"/><text x="${W - R + 6}" y="${y(v) + 4}" class="fc-ax">${num(v, v >= 100 ? 0 : 2)}</text>`); }
    svg.innerHTML = ticks.join('') +
      `<line x1="${x(nh - 1)}" x2="${x(nh - 1)}" y1="${T}" y2="${H - B}" class="fc-now"/>` +
      `<text x="${x(nh - 1) + 4}" y="${H - 6}" class="fc-ax">${esc(d.last_date)}</text><text x="${W - R}" y="${H - 6}" class="fc-ax" text-anchor="end">${esc(d.dates[d.dates.length - 1])}</text>` +
      `<path d="${band('5', '95')}" fill="rgba(${BAND},.16)"/><path d="${band('25', '75')}" fill="rgba(${BAND},.32)"/>` +
      `<path d="${line([d.start, ...f['50']], nh - 1)}" class="fc-med"/>` +
      `<path d="${line(hist, 0)}" class="fc-hist"/>` +
      (d.target ? `<line x1="${L}" x2="${W - R}" y1="${y(d.target.price)}" y2="${y(d.target.price)}" class="fc-tgl"/><text x="${L + 4}" y="${y(d.target.price) - 5}" class="fc-ax fc-tgt-t">${d.target.x}x</text>` : '') +
      `<line id="fcX" class="fc-cross" y1="${T}" y2="${H - B}" visibility="hidden"/><rect x="${L}" y="${T}" width="${W - L - R}" height="${H - T - B}" fill="transparent" id="fcHit"/>`;
    const tip = $('#fcTip'), cross = svg.querySelector('#fcX');
    svg.querySelector('#fcHit').onmousemove = e => {
      const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) * W / r.width;
      const i = Math.max(0, Math.min(n - 1, Math.round((px - L) / (W - L - R) * (n - 1))));
      cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('visibility', 'visible');
      if (i < nh) tip.innerHTML = `<b>${esc(d.history_dates[i])}</b><br>Price ${num(hist[i])}`;
      else { const j = i - nh; tip.innerHTML = `<b>${esc(d.dates[j])}</b><br>9 of 10: ${num(f['5'][j])} – ${num(f['95'][j])}<br>Half: ${num(f['25'][j])} – ${num(f['75'][j])}<br>Middle: ${num(f['50'][j])}`; }
      tip.hidden = false;
      tip.style.left = Math.min(r.width - 190, (e.clientX - r.left) + 12) + 'px'; tip.style.top = '8px';
    };
    svg.querySelector('#fcHit').onmouseleave = () => { tip.hidden = true; cross.setAttribute('visibility', 'hidden'); };
  }

  load();
  return {
    symbol(s) { if (s && s !== st.symbol) { st.symbol = s; st.res = null; st.sim = null; el.innerHTML = ''; load(); } },
    close() { st.alive = false; clearTimeout(st.poll); ticking(false); },
    resume() { st.alive = true; load(); },
  };
}
root.Forecast = {open};
})(typeof window !== 'undefined' ? window : globalThis);
