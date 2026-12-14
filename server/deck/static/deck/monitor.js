/* Monitor tab: this PC, the deck and the phones, live (deck/monitor.py, GET /api/monitor/).
   Monitor.mount(el, {api, esc, toast, locale, timeOpts, device}) -> {show(), hide()}.
   Gauges for now, indicator chips, and line charts over 5 min, 30 min or 1 h: one axis per chart
   (units never share a chart), a legend for two series, the last value named at the line's end, and a
   crosshair with the values under the pointer. Status colours always come with an icon and a word. */
(function (root) {
'use strict';
const BLUE = '#338ced', ORANGE = '#e76624';           // validated on the panel (#121214): CVD and contrast pass
const SURFACE = '#121214', GRID = '#232329', AXIS = '#3a3a42', INK = '#8a8a93', TEXT = '#c9c9d0';
const ST = {good: ['#0aac23', 'bi-check-circle-fill'], warning: ['#fbb315', 'bi-exclamation-triangle-fill'],
            serious: ['#f18a59', 'bi-exclamation-octagon-fill'], critical: ['#dc3c3d', 'bi-x-octagon-fill'],
            none: ['#8a8a93', 'bi-dash-circle']};
const EVERY_MS = 3000, GAP_S = 45;

function mount(el, {api, esc, toast, locale, timeOpts, device}) {
  let win = +(localStorage.getItem('mnWin') || 300), src = localStorage.getItem('mnSrc') || 'all', timer = null, shown = false, last = null, busy = false, chipSrc = 'pc';
  el.innerHTML = `
  <div class="panel mb-3"><div class="panel-b cl-head">
    <i class="bi bi-speedometer2 fs-4 mn-ico"></i>
    <div><div class="fw-bold fs-5">Monitor</div><div class="muted small" data-mn="updated">Loading…</div></div>
    <div class="ms-auto d-flex flex-wrap gap-2 align-items-center">
      <div class="btn-group btn-group-sm" role="group" aria-label="Source">
        <button type="button" class="btn btn-ghost" data-src="all"><i class="bi bi-grid me-1"></i>All</button>
        <button type="button" class="btn btn-ghost" data-src="pc"><i class="bi bi-pc-display me-1"></i>This PC</button>
        <button type="button" class="btn btn-ghost" data-src="deck"><i class="bi bi-grid-3x3-gap me-1"></i>NDeck</button>
        <button type="button" class="btn btn-ghost" data-src="phone"><i class="bi bi-phone me-1"></i>Phone</button>
      </div>
      <div class="btn-group btn-group-sm" role="group" aria-label="Time shown">
        <button type="button" class="btn btn-ghost" data-win="300">5 min</button>
        <button type="button" class="btn btn-ghost" data-win="1800">30 min</button>
        <button type="button" class="btn btn-ghost" data-win="3600">1 h</button>
      </div>
      <button type="button" class="btn btn-acc" data-mn="show"><i class="bi bi-display me-1"></i>Show on the deck</button>
    </div></div></div>
  <div class="mn-chips mb-3" data-mn="chips"></div>
  <div class="mn-gauges mb-3" data-mn="gauges"></div>
  <div class="row g-3">
    ${card('cpu', 'bi-cpu', 'This PC: CPU and memory', 'pc')}
    ${card('net', 'bi-arrow-down-up', 'This PC: network', 'pc')}
    ${card('heap', 'bi-memory', 'Deck: memory in use', 'deck')}
    ${card('rssi', 'bi-wifi', 'Deck: WiFi signal', 'deck')}
    ${card('bat', 'bi-phone', 'Phone: battery', 'phone')}
  </div>`;
  function card(k, icon, title, from) {
    return `<div class="col-xl-6" data-from="${from}"><div class="panel h-100"><div class="panel-h"><i class="bi ${icon}"></i>${title}<span class="mn-leg" data-leg="${k}"></span></div>
      <div class="panel-b"><div class="mn-chart" data-chart="${k}"></div>
      <details class="mn-tbl"><summary>Table</summary><div data-tbl="${k}"></div></details></div></div></div>`;
  }
  const q = s => el.querySelector(s);
  const charts = {};
  el.querySelectorAll('[data-chart]').forEach(c => { charts[c.dataset.chart] = c; bindHover(c); });
  el.querySelectorAll('details.mn-tbl').forEach(d => d.addEventListener('toggle', () => d.open && draw()));
  el.querySelectorAll('[data-win]').forEach(b => b.onclick = () => {
    win = +b.dataset.win; localStorage.setItem('mnWin', win); markWin(); load();
  });
  function markWin() { el.querySelectorAll('[data-win]').forEach(b => b.classList.toggle('active', +b.dataset.win === win)); }
  markWin();
  // which source is shown: all of them, this PC, the deck or the phone (each part carries data-from)
  el.querySelectorAll('[data-src]').forEach(b => b.onclick = () => { src = b.dataset.src; localStorage.setItem('mnSrc', src); filter(); draw(); });
  function filter() {
    el.querySelectorAll('[data-src]').forEach(b => b.classList.toggle('active', b.dataset.src === src));
    el.querySelectorAll('[data-from]').forEach(n => n.classList.toggle('d-none', src !== 'all' && n.dataset.from !== src));
  }
  const from = (f, html) => html.replace('<div class="', `<div data-from="${f}" class="`);
  q('[data-mn="show"]').onclick = async () => {
    const d = device();
    if (!d) { toast('Add your deck first', true); return; }
    try { await api(`/api/devices/${d.id}/show-monitor/`, {method: 'POST'}); toast('The deck shows the Monitor'); }
    catch (e) { toast(e.message, true); }
  };
  new ResizeObserver(() => draw()).observe(q('.row'));

  // ---------- formatting ----------
  const pct = v => v == null ? '—' : Math.round(v) + ' %';
  const gb = b => (b / 1073741824).toFixed(b >= 10737418240 ? 0 : 1) + ' GB';
  const kbs = v => v == null ? '—' : v >= 1024 ? (v / 1024).toFixed(1) + ' MB/s' : Math.round(v) + ' KB/s';
  const dbm = v => v == null ? '—' : Math.round(v) + ' dBm';
  const hm = t => new Date(t * 1000).toLocaleTimeString(locale(), {...timeOpts(), hour: '2-digit', minute: '2-digit'});
  const hms = t => new Date(t * 1000).toLocaleTimeString(locale(), {...timeOpts(), hour: '2-digit', minute: '2-digit', second: '2-digit'});
  function dur(s) {
    if (s == null) return '—';
    const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
    return d ? `${d} d ${h} h` : h ? `${h} h ${m} min` : m ? `${m} min` : `${s} s`;
  }
  function stTag(kind, label) {
    const [c, i] = ST[kind];
    return `<span class="mn-st" style="--s:${c}"><i class="bi ${i}"></i><span>${esc(label)}</span></span>`;
  }
  const use = v => v == null ? ['none', 'No data'] : v < 70 ? ['good', 'Normal'] : v < 90 ? ['warning', 'High'] : ['critical', 'Very high'];
  const heapSt = free => free == null ? ['none', 'No data'] : free >= 40000 ? ['good', 'Normal'] : free >= 20000 ? ['warning', 'Low'] : ['critical', 'Very low'];
  const batSt = (v, ch) => v == null ? ['none', 'Unknown'] : ch ? ['good', 'Charging'] : v > 30 ? ['good', 'OK'] : v > 15 ? ['warning', 'Low'] : ['critical', 'Very low'];
  const wifiSt = r => r == null ? ['none', 'No data'] : r >= -60 ? ['good', 'Strong'] : r >= -70 ? ['warning', 'Fair'] : r >= -80 ? ['serious', 'Weak'] : ['critical', 'Very weak'];

  // ---------- gauges ----------
  function arc(cx, cy, r, a0, a1) {                 // degrees, 0 = bottom, clockwise
    const pt = a => [cx - r * Math.sin(a * Math.PI / 180), cy + r * Math.cos(a * Math.PI / 180)];
    const [x0, y0] = pt(a0), [x1, y1] = pt(a1);
    return `M${x0.toFixed(1)} ${y0.toFixed(1)} A${r} ${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${x1.toFixed(1)} ${y1.toFixed(1)}`;
  }
  function gauge(label, v, sub, st) {
    const a0 = 50, a1 = 310, on = v != null, p = on ? Math.min(100, Math.max(0, v)) : 0;
    const fill = p > 0 ? `<path d="${arc(75, 68, 54, a0, a0 + Math.max(2, (a1 - a0) * p / 100))}" stroke="${BLUE}" stroke-width="10" fill="none" stroke-linecap="round"/>` : '';
    return `<div class="mn-gauge"><svg viewBox="0 0 150 116" role="img" aria-label="${esc(label)}: ${on ? Math.round(v) + ' %' : 'no data'}">
        <path d="${arc(75, 68, 54, a0, a1)}" stroke="#2a2a30" stroke-width="10" fill="none" stroke-linecap="round"/>${fill}
        <text x="75" y="74" text-anchor="middle" fill="#fff" font-size="26" font-weight="700">${on ? Math.round(v) : '—'}</text>
        <text x="75" y="92" text-anchor="middle" fill="${INK}" font-size="11">%</text></svg>
      <div class="lbl">${esc(label)}</div>
      <div class="muted small mn-sub">${sub}</div>${stTag(...st)}</div>`;
  }
  function phoneNow(s) { return (s.phones || []).find(p => !p.away) || null; }
  function gauges(s) {
    const pc = s.pc || {}, d = s.deck, ph = phoneNow(s);
    const out = [
      ...[gauge('CPU', pc.cpu, `${pc.cores || '—'} cores${pc.mhz ? ' · ' + (pc.mhz / 1000).toFixed(1) + ' GHz' : ''}`, use(pc.cpu)),
      gauge('Memory', pc.ram, pc.ram_total ? `${gb(pc.ram_used || 0)} of ${gb(pc.ram_total)}` : '—', use(pc.ram)),
      gauge('Disk', pc.disk, pc.disk_total ? `${gb(pc.disk_total * (pc.disk || 0) / 100)} of ${gb(pc.disk_total)}` : '—', use(pc.disk))].map(g => from('pc', g)),
      from('deck', d && d.age < 60
        ? gauge('Deck memory', d.heap, `${Math.round(d.heap_free / 1024)} KB free of ${Math.round(d.heap_size / 1024)} KB`, heapSt(d.heap_free))
        : gauge('Deck memory', null, d ? `last heard ${dur(d.age)} ago` : 'The deck sends it from firmware 8.7', ['none', 'No data'])),
      from('deck', d && d.age < 60 ? gauge('Deck WiFi', d.rssi == null ? null : Math.max(0, Math.min(100, 2 * (d.rssi + 100))), dbm(d.rssi), wifiSt(d.rssi))
                                   : gauge('Deck WiFi', null, '—', ['none', 'No data'])),
      from('phone', ph ? gauge('Phone battery', ph.battery, ph.battery == null ? 'This browser keeps the battery private' : esc(ph.name) + (ph.type || ph.net ? ' · ' + esc(ph.type || ph.net) : ''), batSt(ph.battery, ph.charging))
         : gauge('Phone battery', null, 'Open NUI.os or the phone remote on your phone', ['none', 'No phone'])),
    ];
    q('[data-mn="gauges"]').innerHTML = out.join('');
  }

  // ---------- indicator chips ----------
  function chip(icon, key, val, st) {
    return `<div class="mn-chip" data-from="${chipSrc}"><i class="bi ${icon} mn-ci"></i><span class="mn-k">${key}</span>${val === '' ? '' : `<b>${val}</b>`}${st ? stTag(...st) : ''}</div>`;
  }
  function chips(s) {
    const pc = s.pc || {}, d = s.deck, out = [];
    chipSrc = 'pc';
    out.push(chip('bi-pc-display', esc(pc.name || 'This PC'), esc(pc.os || ''), null));
    out.push(chip('bi-clock-history', 'Up', dur(pc.uptime), null));
    if (pc.battery != null) out.push(chip(pc.plugged ? 'bi-battery-charging' : 'bi-battery-half', 'Battery', pct(pc.battery),
      pc.plugged ? ['good', 'Plugged in'] : batSt(pc.battery, false)));
    if (pc.procs) out.push(chip('bi-list-task', 'Processes', pc.procs, null));
    const online = d && d.age < 60;
    chipSrc = 'deck';
    out.push(chip('bi-grid-3x3-gap', 'Deck', online ? '' : d ? `heard ${dur(d.age)} ago` : '', online ? ['good', 'Online'] : ['critical', 'Offline']));
    if (d) {
      out.push(chip('bi-wifi', 'WiFi', dbm(d.rssi), wifiSt(online ? d.rssi : null)));
      out.push(chip('bi-bluetooth', 'Bluetooth', d.ble ? 'connected' : 'not connected', null));
      if (d.temp != null) out.push(chip('bi-thermometer-half', 'Chip', `${Math.round(d.temp)} °C`, null));
      if (d.uptime != null) out.push(chip('bi-hourglass-split', 'Deck up', dur(d.uptime), null));
      if (d.firmware) out.push(chip('bi-cpu', 'Firmware', esc(d.firmware), null));
    }
    chipSrc = 'phone';
    (s.phones || []).forEach(p => out.push(chip('bi-phone', esc(p.name), p.battery != null ? pct(p.battery) : esc(p.type || p.net || '—'),
      p.away ? ['none', `Away ${dur(p.age)}`] : batSt(p.battery, p.charging))));
    q('[data-mn="chips"]').innerHTML = out.join('');
  }

  // ---------- line charts ----------
  function niceMax(v) {
    if (v <= 0) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v))), m = v / p;
    return ([1, 1.2, 1.6, 2, 2.4, 3, 4, 5, 6, 8, 10].find(x => m <= x) || 10) * p;
  }
  function specs(s) {
    const pc = s.pc && s.pc.series, d = s.deck && s.deck.series;
    const phones = (s.phones || []).slice(0, 2);
    return {
      cpu: {series: pc ? [{name: 'CPU', t: pc.t, v: pc.cpu}, {name: 'Memory', t: pc.t, v: pc.ram}] : [], min: 0, max: 100, fmt: pct, empty: 'Collecting this PC…'},
      net: {series: pc ? [{name: 'Download', t: pc.t, v: pc.down}, {name: 'Upload', t: pc.t, v: pc.up}] : [], min: 0, floor: 4, fmt: kbs, empty: 'Collecting this PC…'},
      heap: {series: d ? [{name: 'In use', t: d.t, v: d.heap}] : [], min: 0, max: 100, fmt: pct,
             empty: 'No numbers from the deck yet: it sends them with its lock check, from firmware 8.7.'},
      rssi: {series: d ? [{name: 'Signal', t: d.t, v: d.rssi}] : [], min: -100, max: -20, fmt: dbm,
             empty: 'No numbers from the deck yet: it sends them with its lock check, from firmware 8.7.'},
      bat: {series: phones.map(p => ({name: p.name, t: p.series.t, v: p.series.battery})), min: 0, max: 100, fmt: pct,
            empty: 'Open NUI.os or the phone remote (/m/) on your phone: its battery shows here every 15 s.'},
    };
  }
  function draw() {
    if (!last) return;
    const sp = specs(last);
    Object.entries(charts).forEach(([k, c]) => { c._spec = sp[k]; c._t1 = last.t; c._win = last.window; chart(c); });
  }
  function chart(c) {
    const o = c._spec, W = c.clientWidth;
    if (!o || !W) return;
    const leg = el.querySelector(`[data-leg="${c.dataset.chart}"]`), tbl = el.querySelector(`[data-tbl="${c.dataset.chart}"]`);
    const series = o.series.filter(x => x.v.some(v => v != null));
    leg.innerHTML = series.length > 1 ? series.map((x, i) => `<span><i style="background:${[BLUE, ORANGE][i]}"></i>${esc(x.name)}</span>`).join('') : '';
    if (!series.length || series.every(x => x.t.length < 2)) {
      c.innerHTML = `<div class="mn-empty">${esc(o.empty)}</div>`; if (tbl) tbl.innerHTML = ''; return;
    }
    const t1 = c._t1, t0 = t1 - c._win;
    const all = series.flatMap(x => x.v.filter(v => v != null));
    const lo = o.min, hi = o.max != null ? o.max : niceMax(Math.max(Math.max(...all) * 1.1, o.floor || 1));
    const endText = x => (series.length > 1 ? x.name + ' ' : '') + o.fmt(lastVal(x));
    const R = 24 + Math.max(...series.map(x => endText(x).length)) * 6.4;    // room for the names at the line ends
    const H = 190, L = 58, T = 10, B = 24, pw = W - L - R, ph = H - T - B;
    const X = t => L + pw * (t - t0) / (t1 - t0), Y = v => T + ph - ph * (Math.min(hi, Math.max(lo, v)) - lo) / (hi - lo);
    c._geo = {L, R, T, B, pw, ph, H, t0, t1, X, Y, series};
    let s = `<svg width="${W}" height="${H}" role="img" aria-label="${esc(series.map(x => x.name + ' now ' + o.fmt(lastVal(x))).join(', '))}">`;
    for (let k = 0; k <= 4; k++) {
      const v = lo + (hi - lo) * k / 4, y = Y(v);
      s += `<line x1="${L}" x2="${L + pw}" y1="${y}" y2="${y}" stroke="${k ? GRID : AXIS}"/>`
        + `<text x="${L - 6}" y="${y + 4}" text-anchor="end" fill="${INK}" font-size="11">${o.fmt(v)}</text>`;
    }
    const step = [30, 60, 120, 300, 600, 900, 1800].find(x => (t1 - t0) / x <= 5 && pw * x / (t1 - t0) >= 72) || 1800;   // labels never touch
    for (let t = Math.ceil(t0 / step) * step; t <= t1; t += step) {
      const x = X(t);
      if (x < L + 18 || x > L + pw - 18) continue;
      s += `<line x1="${x}" x2="${x}" y1="${T + ph}" y2="${T + ph + 4}" stroke="${AXIS}"/>`
        + `<text x="${x}" y="${H - 6}" text-anchor="middle" fill="${INK}" font-size="11">${hm(t)}</text>`;
    }
    const ends = [];
    series.forEach((x, i) => {
      let d = '', prev = null;
      x.t.forEach((t, j) => {
        const v = x.v[j];
        if (v == null || t < t0) { prev = null; return; }
        d += (prev == null || t - prev > GAP_S ? 'M' : 'L') + X(t).toFixed(1) + ' ' + Y(v).toFixed(1);
        prev = t;
      });
      s += `<path d="${d}" stroke="${[BLUE, ORANGE][i]}" stroke-width="2" fill="none" stroke-linejoin="round" stroke-linecap="round"/>`;
      const lv = lastVal(x), lt = lastT(x);
      if (lv != null) ends.push({y: Y(lv), x: X(lt), text: endText(x), c: [BLUE, ORANGE][i]});
    });
    ends.sort((a, b) => a.y - b.y);                      // end labels never overlap
    for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 14) ends[i].y = ends[i - 1].y + 14;
    ends.forEach(e => {
      s += `<line x1="${L + pw + 6}" x2="${L + pw + 14}" y1="${e.y}" y2="${e.y}" stroke="${e.c}" stroke-width="2"/>`
        + `<text x="${L + pw + 18}" y="${e.y + 4}" fill="${TEXT}" font-size="11">${esc(e.text)}</text>`;
    });
    s += `<g class="mn-x" style="display:none"><line y1="${T}" y2="${T + ph}" stroke="#e6e6ea" stroke-opacity=".5"/>`
      + series.map((x, i) => `<circle r="4" fill="${[BLUE, ORANGE][i]}" stroke="${SURFACE}" stroke-width="2"/>`).join('') + '</g>'
      + `<rect class="mn-hit" x="${L}" y="${T}" width="${pw}" height="${ph}" fill="transparent"/></svg><div class="cl-tip"></div>`;
    c.innerHTML = s;
    if (c._hx != null) hover(c, c._hx);
    if (tbl && tbl.closest('details').open) table(tbl, series, o);
  }
  const lastIdx = x => { for (let j = x.v.length - 1; j >= 0; j--) if (x.v[j] != null) return j; return -1; };
  const lastVal = x => { const j = lastIdx(x); return j < 0 ? null : x.v[j]; };
  const lastT = x => { const j = lastIdx(x); return j < 0 ? null : x.t[j]; };
  function nearest(x, t) {
    let best = -1, bd = Infinity;
    x.t.forEach((tt, j) => { const dd = Math.abs(tt - t); if (x.v[j] != null && dd < bd) { bd = dd; best = j; } });
    return bd <= GAP_S ? best : -1;
  }
  function hover(c, px) {
    const g = c._geo, gx = c.querySelector('.mn-x'), tip = c.querySelector('.cl-tip');
    if (!g || !gx) return;
    const t = g.t0 + (px - g.L) / g.pw * (g.t1 - g.t0);
    const hits = g.series.map(x => nearest(x, t));
    const j0 = hits.findIndex(j => j >= 0);
    if (j0 < 0) { gx.style.display = 'none'; tip.style.display = 'none'; return; }
    const tt = g.series[j0].t[hits[j0]], x = g.X(tt);
    gx.style.display = '';
    gx.querySelector('line').setAttribute('x1', x); gx.querySelector('line').setAttribute('x2', x);
    const dots = gx.querySelectorAll('circle');
    let rows = '', ys = [];
    g.series.forEach((sr, i) => {
      const j = hits[i];
      if (j < 0) { dots[i].style.display = 'none'; return; }
      const y = g.Y(sr.v[j]); ys.push(y);
      dots[i].style.display = ''; dots[i].setAttribute('cx', g.X(sr.t[j])); dots[i].setAttribute('cy', y);
      rows += `<div><i class="mn-sw" style="background:${[BLUE, ORANGE][i]}"></i>${esc(sr.name)} <b>${c._spec.fmt(sr.v[j])}</b></div>`;
    });
    tip.innerHTML = `<div class="muted">${hms(tt)}</div>${rows}`;
    tip.style.left = Math.min(Math.max(x, 80), c.clientWidth - 80) + 'px';
    tip.style.top = Math.max(Math.min(...ys) - 10, 56) + 'px';
    tip.style.display = 'block';
  }
  function bindHover(c) {
    c.addEventListener('pointermove', e => {
      if (!e.target.classList || !e.target.classList.contains('mn-hit')) return;
      c._hx = e.clientX - c.getBoundingClientRect().left; hover(c, c._hx);
    });
    c.addEventListener('pointerleave', () => {
      c._hx = null;
      const gx = c.querySelector('.mn-x'), tip = c.querySelector('.cl-tip');
      if (gx) gx.style.display = 'none'; if (tip) tip.style.display = 'none';
    });
  }
  function table(box, series, o) {
    const base = series[0], n = base.t.length, rows = [];
    for (let j = n - 1; j >= Math.max(0, n - 12); j--) {
      const t = base.t[j];
      rows.push(`<tr><td>${hms(t)}</td>${series.map(x => { const k = nearest(x, t); return `<td>${k < 0 ? '—' : o.fmt(x.v[k])}</td>`; }).join('')}</tr>`);
    }
    box.innerHTML = `<table class="table table-sm mn-table mb-0"><thead><tr><th>Time</th>${series.map(x => `<th>${esc(x.name)}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table>`;
  }

  // ---------- data ----------
  async function load() {
    if (busy || document.hidden) return;
    busy = true;
    try {
      const d = device();
      last = await api(`/api/monitor/?window=${win}${d ? '&device=' + d.id : ''}`);
      q('[data-mn="updated"]').textContent = `updated ${hms(last.t)} · every ${EVERY_MS / 1000} s`;
      gauges(last); chips(last); filter(); draw();
    } catch (e) {
      q('[data-mn="updated"]').textContent = e.message;
    } finally { busy = false; }
  }
  return {
    show() { shown = true; clearInterval(timer); load(); timer = setInterval(load, EVERY_MS); },
    hide() { shown = false; clearInterval(timer); timer = null; },
    get shown() { return shown; },
  };
}

root.Monitor = {mount};
})(window);
