/* Markets layouts: up to 16 charts in one tab, like a trading desk's screen.
   The first chart is the main one (markets.js, with every tool); the others are smaller charts, each with its own
   symbol, timeframe and type, kept in sync with it: the crosshair (the same moment on every chart), the time shown
   (scrolling or zooming one moves the others: the same dates on the same timeframe, the same last moment with
   their own zoom on another), and if you like the symbol (one market on several timeframes) or the timeframe:
   the main chart's timeframe buttons, and the 1D…All spans, then apply to every chart, while each chart's own
   menu still changes it alone. The chart the mouse is over leads; the others follow it.
   Each chart's symbol: its own picker (search, or Market Watch), or click a chart to make it the active one and
   click a symbol in Market Watch: it opens there.
   attach(ctx) is called by markets.js; the layout and its charts are kept in localStorage. */
(function (root) {
'use strict';

// id, charts, columns, rows (3l: the main chart takes the left column)
const LAYOUTS = [['1', 1, 1, 1], ['2', 2, 2, 1], ['2h', 2, 1, 2], ['3', 3, 3, 1], ['3l', 3, 2, 2], ['4', 4, 2, 2],
                 ['6', 6, 3, 2], ['8', 8, 4, 2], ['9', 9, 3, 3], ['12', 12, 4, 3], ['16', 16, 4, 4]];
const SYNC = [['symbol', 'Symbol', 'Every chart shows the main chart\'s symbol: one market on several timeframes'],
              ['tf', 'Timeframe', 'The main chart\'s timeframe and its 1D…All buttons change every chart; each chart\'s own menu changes only it'],
              ['cross', 'Crosshair', 'The crosshair shows the same moment on every chart'],
              ['time', 'Time', 'Scrolling or zooming one chart moves the others to the same dates']];
const STORE = 'ndeck-markets-layout', POLL_MS = 20000;
const FALLBACK = ['MSFT', 'NVDA', 'BTC-USD', 'EURUSD=X', 'GC=F', 'AMZN', 'GOOGL', 'TSLA', 'META', 'ETH-USD', '^GSPC', 'CL=F', 'AMD', 'NFLX', 'SPY'];
const UP = '#26a69a', DOWN = '#ef5350';

function attach(c) {
  const {$, esc, api, CT, tzShift, decimals} = c;
  const grid = $('#mktGrid'), btn = $('#mktLayBtn'), menuEl = $('#mktLayMenu'), mainWrap = grid.querySelector('.mkt-chart-wrap');
  let lay = {id: '1', cells: [], sync: {symbol: 0, tf: 1, cross: 1, time: 1}};
  try {
    const s = JSON.parse(localStorage.getItem(STORE));
    if (s && s.id) lay = {...lay, ...s, sync: {...lay.sync, ...(s.sync || {}), ...(s.v === 2 ? {} : {tf: 1})}};   // v1 locked the menus instead
  } catch (e) { /* the default */ }
  const save = () => localStorage.setItem(STORE, JSON.stringify({v: 2, id: lay.id, cells: lay.cells.map(x => x && {symbol: x.symbol, tf: x.tf, type: x.type}), sync: lay.sync}));
  let mainTf = c.tf();                                 // to see the main chart's timeframe change
  let active = 0;                                      // the chart Market Watch opens a symbol in (0: the main one)
  const views = [];                  // the small charts: {el, chart, series, type, bars, times, quote, timer, loading}
  let driver = 0, syncing = false;
  const info = () => LAYOUTS.find(l => l[0] === lay.id) || LAYOUTS[0];
  const symOf = i => lay.sync.symbol ? c.symbol() : lay.cells[i].symbol;
  const tfOf = i => lay.cells[i].tf;
  const daily = tf => /^(D\d+|W\d+|MN)$/.test(tf);

  // ---- the layout menu ----
  const tile = l => {                                  // a small picture of the layout
    const [id, n, cols, rows] = l;
    const cells = Array.from({length: n}, (_, i) => `<i${id === '3l' && !i ? ' style="grid-row: span 2"' : ''}></i>`).join('');
    return `<button type="button" class="mkt-lay-t${id === lay.id ? ' on' : ''}" data-lay="${id}" title="${n === 1 ? 'One chart' : n + ' charts'}" aria-label="${n === 1 ? 'One chart' : n + ' charts'}">
      <span class="mkt-lay-p" style="grid-template-columns: repeat(${cols}, 1fr); grid-template-rows: repeat(${rows}, 1fr)">${cells}</span><b>${n}</b></button>`;
  };
  function renderMenu() {
    menuEl.innerHTML = `<div class="mkt-menu-h">Charts in this tab</div><div class="mkt-lay-g">${LAYOUTS.map(tile).join('')}</div>
      <div class="mkt-menu-h">Keep in sync</div>
      ${SYNC.map(([k, name, about]) => `<button type="button" role="menuitemcheckbox" aria-checked="${!!lay.sync[k]}" data-sync="${k}" title="${esc(about)}">
        <i class="bi ${lay.sync[k] ? 'bi-check-square-fill' : 'bi-square'}"></i>${name}</button>`).join('')}
      <div class="mkt-menu-n">The first chart has every tool. Bring another one there with its button at the top right.</div>`;
    $('#mktLayN').textContent = info()[1] > 1 ? info()[1] : '';
    btn.classList.toggle('on', info()[1] > 1);
  }
  btn.addEventListener('click', () => {
    const open = menuEl.hidden;
    document.querySelectorAll('.mkt-menu').forEach(m => { m.hidden = true; });
    if (open) renderMenu();
    menuEl.hidden = !open; btn.setAttribute('aria-expanded', String(open));
  });
  menuEl.addEventListener('click', e => {
    const t = e.target.closest('[data-lay]'), s = e.target.closest('[data-sync]');
    if (t) { setLayout(t.dataset.lay); menuEl.hidden = true; }
    else if (s) {
      lay.sync[s.dataset.sync] = lay.sync[s.dataset.sync] ? 0 : 1; save(); renderMenu();
      if (s.dataset.sync === 'tf' && lay.sync.tf) { lay.cells.forEach(x => { if (x) x.tf = c.tf(); }); save(); }
      if (s.dataset.sync === 'symbol' || s.dataset.sync === 'tf') views.forEach((v, i) => { if (v) load(i); });
      if (s.dataset.sync === 'time') pushRange();
    }
  });

  // ---- the grid and its charts ----
  function setLayout(id) {
    if (!LAYOUTS.some(l => l[0] === id)) return;
    lay.id = id;
    const n = info()[1], have = new Set([c.symbol(), ...lay.cells.slice(1, n).map(x => x && x.symbol)]);
    const pool = [...c.watch(), ...FALLBACK].filter(s => !have.has(s));
    for (let i = 1; i < n; i++) {
      if (!lay.cells[i]) { const s = pool.shift() || FALLBACK[i - 1]; lay.cells[i] = {symbol: s, tf: c.tf(), type: 'candles'}; have.add(s); }
    }
    save(); build();
  }
  function build() {
    const [id, n, cols, rows] = info();
    grid.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;
    grid.style.gridTemplateRows = `repeat(${rows}, minmax(0, 1fr))`;
    grid.classList.toggle('multi', n > 1);
    mainWrap.style.gridRow = id === '3l' ? 'span 2' : '';
    for (let i = views.length - 1; i >= 1; i--) if (i >= n && views[i]) drop(i);
    for (let i = 1; i < n; i++) if (!views[i]) make(i);
    setActive(active < n ? active : 0);
    renderMenu();
  }
  function drop(i) {
    const v = views[i];
    clearTimeout(v.timer);
    try { v.chart && v.chart.remove(); } catch (e) { /* gone */ }
    v.el.remove(); views[i] = null;
  }
  const tfOptions = cur => [...new Set([...c.tfs(), cur])].map(t => `<option value="${t}"${t === cur ? ' selected' : ''}>${t}</option>`).join('');
  const typeOptions = cur => CT.TYPES.map(([id, , name]) => `<option value="${id}"${id === cur ? ' selected' : ''}>${name}</option>`).join('');
  function header(i) {
    const v = views[i], cell = lay.cells[i];
    v.el.querySelector('.mkt-cell-symn').textContent = symOf(i);
    v.el.querySelector('.mkt-cell-tf').innerHTML = tfOptions(tfOf(i));
    v.el.querySelector('.mkt-cell-ty').value = cell.type;
  }
  // a chart's own symbol: picked, searched, or from Market Watch
  function setSymbol(i, sym) {
    sym = String(sym || '').trim().toUpperCase();
    if (!sym || !views[i]) return;
    if (lay.sync.symbol) { lay.sync.symbol = 0; c.toast('Symbol sync is off: each chart shows its own symbol'); renderMenu(); }
    lay.cells[i].symbol = sym; save(); load(i);
  }
  function setActive(i) {
    active = info()[1] > 1 && views[i] ? i : 0;
    mainWrap.classList.toggle('act', active === 0 && info()[1] > 1);
    views.forEach((v, k) => { if (v) v.el.classList.toggle('act', k === active); });
  }
  let pickFor = -1, searchT = 0;
  const pick = document.createElement('div');
  pick.className = 'mkt-menu mkt-cell-menu'; pick.hidden = true; pick.setAttribute('role', 'menu');
  pick.innerHTML = `<div class="mkt-dd"><form class="mkt-menu-f"><input class="mkt-cell-q" maxlength="60" placeholder="Search: NVDA, Petrobras, BTC…" aria-label="Search a symbol" data-no-t>
      <button class="btn btn-sm btn-acc">Open</button></form>
    <div class="mkt-cell-hits"></div><div class="mkt-menu-h">Market Watch</div><div class="mkt-cell-watch"></div></div>`;   // .mkt-dd: markets.js keeps it open on a click inside
  document.body.appendChild(pick);
  const pickBtn = (s, name) => `<button type="button" data-pick="${esc(s)}"${s === (pickFor > 0 ? symOf(pickFor) : '') ? ' class="on"' : ''}><b data-no-t>${esc(s)}</b>${name ? `<span class="muted small text-truncate" data-no-t>${esc(name)}</span>` : ''}</button>`;
  function openPick(i, btnEl) {
    if (!pick.hidden && pickFor === i) { pick.hidden = true; return; }
    document.querySelectorAll('.mkt-menu').forEach(m => { m.hidden = true; });
    pickFor = i;
    pick.querySelector('.mkt-cell-watch').innerHTML = c.watch().map(s => pickBtn(s)).join('') || '<div class="mkt-menu-n">Empty</div>';
    pick.querySelector('.mkt-cell-hits').innerHTML = '';
    const r = btnEl.getBoundingClientRect();
    pick.style.left = Math.max(4, Math.min(r.left, innerWidth - 270)) + 'px';
    pick.style.top = Math.min(r.bottom + 4, innerHeight - 320) + 'px';
    pick.hidden = false;
    const q = pick.querySelector('.mkt-cell-q'); q.value = ''; q.focus();
  }
  pick.addEventListener('click', e => {
    const b = e.target.closest('[data-pick]');
    if (b) { pick.hidden = true; setSymbol(pickFor, b.dataset.pick); }
  });
  pick.querySelector('form').addEventListener('submit', e => {              // Enter: the symbol typed (or a spread)
    e.preventDefault();
    const q = pick.querySelector('.mkt-cell-q').value.trim();
    if (q) { pick.hidden = true; setSymbol(pickFor, q); }
  });
  pick.querySelector('.mkt-cell-q').addEventListener('input', e => {
    clearTimeout(searchT);
    const q = e.target.value.trim(), box = pick.querySelector('.mkt-cell-hits');
    if (q.length < 2 || /[/*+()]| - /.test(q)) { box.innerHTML = ''; return; }
    searchT = setTimeout(async () => {
      try {
        const hits = await api('/api/stocks/search/?q=' + encodeURIComponent(q));
        if (pick.querySelector('.mkt-cell-q').value.trim() !== q) return;
        box.innerHTML = hits.length ? hits.slice(0, 8).map(h => pickBtn(h.symbol, h.name)).join('') : '<div class="mkt-menu-n">Nothing found.</div>';
      } catch (err) { box.innerHTML = ''; }
    }, 300);
  });
  pick.addEventListener('keydown', e => { if (e.key === 'Escape') { pick.hidden = true; e.stopPropagation(); } });
  document.addEventListener('pointerdown', e => { if (!pick.hidden && !pick.contains(e.target) && !e.target.closest('.mkt-cell-symb')) pick.hidden = true; });
  function make(i) {
    const el = document.createElement('div');
    el.className = 'mkt-cell'; el.dataset.cell = i;
    el.innerHTML = `<div class="mkt-cell-h">
        <button type="button" class="mkt-cell-symb" aria-haspopup="true" title="Choose this chart's symbol"><b class="mkt-cell-symn" data-no-t></b><i class="bi bi-chevron-down"></i></button>
        <select class="mkt-cell-tf" aria-label="Timeframe" title="Timeframe" data-no-t></select>
        <select class="mkt-cell-ty" aria-label="Chart type" title="Chart type">${typeOptions(lay.cells[i].type)}</select>
        <span class="mkt-cell-px" data-no-t></span>
        <button type="button" class="mkt-cell-go" title="Bring to the main chart, with every tool" aria-label="Bring to the main chart"><i class="bi bi-arrows-angle-expand"></i></button></div>
      <div class="mkt-cell-c"></div><div class="mkt-cell-msg" hidden></div>`;
    grid.appendChild(el);
    views[i] = {el, chart: null, series: null, type: null, bars: [], times: [], quote: null, timer: 0, loading: 0,
                ind: {}, sub: '', mk: null, pl: [], shp: []};
    header(i);
    el.querySelector('.mkt-cell-symb').addEventListener('click', e => { setActive(i); openPick(i, e.currentTarget); });
    el.querySelector('.mkt-cell-tf').addEventListener('change', e => { lay.cells[i].tf = e.target.value; save(); load(i); });
    el.querySelector('.mkt-cell-ty').addEventListener('change', e => { lay.cells[i].type = e.target.value; save(); draw(i, true); });
    el.querySelector('.mkt-cell-go').addEventListener('click', () => swap(i));
    el.addEventListener('pointerenter', () => { driver = i; });
    el.addEventListener('pointerdown', () => { driver = i; if (active !== i) setActive(i); });
    setTimeout(() => load(i), 120 * (i - 1));            // a little apart: not all at once
  }
  async function ensure(i) {
    const v = views[i];
    if (v.chart) return v;
    const L = await c.lib();
    if (!views[i] || views[i] !== v) return null;
    v.L = L;
    v.chart = L.createChart(v.el.querySelector('.mkt-cell-c'), {
      autoSize: true,
      layout: {background: {type: 'solid', color: '#0b0b0c'}, textColor: '#a9a9b2', fontSize: 10},
      grid: {vertLines: {color: '#141418'}, horzLines: {color: '#141418'}},
      crosshair: {mode: L.CrosshairMode.Normal},
      rightPriceScale: {borderColor: '#26262b'},
      timeScale: {borderColor: '#26262b', secondsVisible: false, rightOffset: 4},
    });
    v.chart.subscribeCrosshairMove(p => cross(i, p));
    v.chart.timeScale().subscribeVisibleTimeRangeChange(r => range(i, r));
    return v;
  }
  async function load(i) {
    const v = views[i]; if (!v) return;
    const my = ++v.loading, sym = symOf(i), tf = tfOf(i);
    header(i);
    msg(i, '');
    try {
      const d = await api(`/api/stocks/candles/?symbol=${encodeURIComponent(sym)}&tf=${encodeURIComponent(tf)}`);
      if (!views[i] || my !== v.loading) return;
      v.quote = d; v.bars = d.bars || []; v.sym = sym; v.tf = tf;
      if (!await ensure(i)) return;
      draw(i, true);
      if (!v.bars.length) msg(i, 'No data for this timeframe');
      if (span && Date.now() - span.at < 15000) showSpan(i, span.span);   // a 1D…All button
      else if (lay.sync.time) pushRange([i]);
    } catch (e) {
      if (!views[i] || my !== v.loading) return;
      msg(i, e.message);
    }
    schedule(i);
  }
  function msg(i, text) { const m = views[i].el.querySelector('.mkt-cell-msg'); m.textContent = text || ''; m.hidden = !text; }
  function draw(i, full) {
    const v = views[i]; if (!v || !v.chart) return;
    const type = lay.cells[i].type, sh = CT.shape(type, v.bars), prec = v.bars.length ? decimals(v.bars[v.bars.length - 1].c, v.sym || '') : 2;
    const priceFormat = {type: 'price', precision: prec, minMove: 1 / 10 ** prec};
    if (!v.series || v.type !== type) {
      const old = v.series;
      v.series = CT.makeMain(v.L, v.chart, type, priceFormat); v.type = type;
      if (v.mk) { v.mk.detach(); v.mk = null; }
      v.pl = [];                                       // the price lines went with the old series
      if (old) v.chart.removeSeries(old);
      full = true;
    }
    v.series.applyOptions({priceFormat});
    v.chart.applyOptions({timeScale: {timeVisible: !daily(v.tf || '')}});
    const pts = sh.bars.map((b, k) => ({time: tzShift(b.t), ...CT.point(type, b, sh.bars[k - 1])}));
    v.times = pts.map(p => p.time); v.shown = sh.bars;
    if (full) v.series.setData(pts); else if (pts.length) v.series.update(pts[pts.length - 1]);
    CT.afterData(type, v.series, sh.bars, sh.box);
    if (full && CT.timeless(type)) v.chart.timeScale().setVisibleLogicalRange({from: Math.max(-0.5, pts.length - 60), to: pts.length + 2});
    extras(i);
    price(i);
  }

  // ---- the main chart's indicators, patterns and analysis tools, on this chart too ----
  const COL = {level: '#c77dff', fib: '#e0a3ff', shape: '#5fd3e6'};
  function extras(i) {
    const v = views[i]; if (!v || !v.series || !c.ind) return;
    const L = v.L, ch = v.chart, tl = CT.timeless(lay.cells[i].type);
    const on = tl ? {} : c.ind(), bars = tl ? [] : v.bars, prec = bars.length ? decimals(bars[bars.length - 1].c, v.sym || '') : 2;
    const line = (pane, color, width = 1, extra = {}) => ch.addSeries(L.LineSeries, {color, lineWidth: width, priceLineVisible: false,
      lastValueVisible: false, crosshairMarkerVisible: false, ...extra}, pane);
    const make = {
      vol: () => { const s = ch.addSeries(L.HistogramSeries, {priceFormat: {type: 'volume'}, priceScaleId: 'vol', lastValueVisible: false, priceLineVisible: false}, 0);
                   s.priceScale().applyOptions({scaleMargins: {top: 0.82, bottom: 0}}); return s; },
      sma20: () => line(0, '#f5c542'), sma50: () => line(0, '#4ea1ff'), ema9: () => line(0, '#ff8a3d'), ema21: () => line(0, '#c77dff'),
      bbU: () => line(0, 'rgba(150,150,170,.8)', 1, {lineStyle: 2}), bbM: () => line(0, 'rgba(150,150,170,.5)'),
      bbL: () => line(0, 'rgba(150,150,170,.8)', 1, {lineStyle: 2}),
    };
    const want = {vol: on.vol, sma20: on.sma20, sma50: on.sma50, ema9: on.ema, ema21: on.ema, bbU: on.bb, bbM: on.bb, bbL: on.bb};
    for (const k in want) {
      if (want[k] && !v.ind[k]) v.ind[k] = make[k]();
      else if (!want[k] && v.ind[k]) { ch.removeSeries(v.ind[k]); delete v.ind[k]; }
    }
    const sig = (on.rsi ? 'r' : '') + (on.macd ? 'm' : '');
    if (sig !== v.sub) {                               // RSI and MACD in their own panes under the price
      ['rsi', 'macdH', 'macdL', 'macdS'].forEach(k => { if (v.ind[k]) { ch.removeSeries(v.ind[k]); delete v.ind[k]; } });
      while (ch.panes().length > 1) ch.removePane(ch.panes().length - 1);
      let pane = 1;
      if (on.rsi) {
        v.ind.rsi = line(pane, '#b388ff', 1.2, {priceFormat: {type: 'price', precision: 1, minMove: 0.1}});
        [70, 30].forEach(p => v.ind.rsi.createPriceLine({price: p, color: '#55555e', lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: ''}));
        pane++;
      }
      if (on.macd) {
        v.ind.macdH = ch.addSeries(L.HistogramSeries, {priceLineVisible: false, lastValueVisible: false,
          priceFormat: {type: 'price', precision: prec + 1, minMove: 1 / 10 ** (prec + 1)}}, pane);
        v.ind.macdL = line(pane, '#4ea1ff'); v.ind.macdS = line(pane, '#ff8a3d');
      }
      v.sub = sig;
      ch.panes().forEach((p, k) => p.setStretchFactor(k ? 1 : 3));
    }
    const cl = bars.map(b => b.c), t = bars.map(b => tzShift(b.t)), f = c.calc;
    const set = (s, xs) => s && s.setData(xs.map((x, k) => x == null ? {time: t[k]} : {time: t[k], value: x}));
    if (v.ind.vol) v.ind.vol.setData(bars.map(b => ({time: tzShift(b.t), value: b.v, color: b.c >= b.o ? 'rgba(38,166,154,.45)' : 'rgba(239,83,80,.45)'})));
    if (v.ind.sma20) set(v.ind.sma20, f.sma(cl, 20));
    if (v.ind.sma50) set(v.ind.sma50, f.sma(cl, 50));
    if (v.ind.ema9) { set(v.ind.ema9, f.ema(cl, 9)); set(v.ind.ema21, f.ema(cl, 21)); }
    if (v.ind.bbU) { const b = f.bollinger(cl); set(v.ind.bbU, b.upper); set(v.ind.bbM, b.mid); set(v.ind.bbL, b.lower); }
    if (v.ind.rsi) set(v.ind.rsi, f.rsi(cl));
    if (v.ind.macdL) {
      const m = f.macd(cl);
      set(v.ind.macdL, m.macd); set(v.ind.macdS, m.signal);
      v.ind.macdH.setData(m.hist.map((x, k) => x == null ? {time: t[k]} : {time: t[k], value: x, color: x >= 0 ? 'rgba(38,166,154,.6)' : 'rgba(239,83,80,.6)'}));
    }
    // markers: the cross signals and the patterns
    const tr = c.tr, marks = [];
    if (on.marks && bars.length)
      f.crosses(f.sma(cl, 20), f.sma(cl, 50)).forEach(({i: k, dir}) => marks.push(dir > 0
        ? {time: t[k], position: 'belowBar', color: c.up, shape: 'arrowUp', text: tr('Buy')}
        : {time: t[k], position: 'aboveBar', color: c.down, shape: 'arrowDown', text: tr('Sell')}));
    if (c.pat() && CT.real(lay.cells[i].type) && bars.length)
      f.patterns(bars).forEach(p => marks.push({time: t[p.i], position: p.dir < 0 ? 'aboveBar' : 'belowBar', shape: p.kind === 'chart' ? 'square' : 'circle',
        size: p.kind === 'chart' ? 0.8 : 0.5, color: p.dir > 0 ? '#5fd39a' : p.dir < 0 ? '#f07a78' : '#9a9aa3', text: p.name === 'Doji' ? '' : tr(p.name)}));
    marks.sort((a, b) => a.time - b.time);
    if (v.mk) v.mk.setMarkers(marks); else if (marks.length) v.mk = L.createSeriesMarkers(v.series, marks);
    analysis(i, bars, t, tl);
  }
  function analysis(i, bars, t, tl) {                  // Key levels, Fibonacci and Expected range as price lines, Chart shapes as lines
    const v = views[i], an = tl || bars.length < 20 || !c.math ? {} : c.an(), M = c.math, tr = c.tr;
    v.pl.forEach(p => { try { v.series.removePriceLine(p); } catch (e) { /* gone with its series */ } });
    v.pl = [];
    v.shp.forEach(s => v.chart.removeSeries(s)); v.shp = [];
    const pl = (price, color, title, extra = {}) => v.pl.push(v.series.createPriceLine({price, color, lineWidth: 1, lineStyle: 0,
      axisLabelVisible: false, title, ...extra}));
    if (an.levels) M.keyLevels(bars).forEach(l => pl(l.price, COL.level, `${tr(l.kind === 'support' ? 'Support' : 'Resistance')} ×${l.touches}`,
      {lineWidth: l.touches >= 4 ? 2 : 1}));
    if (an.fib) {
      const r = M.fibPatterns(bars);
      if (r) { const f = r.retracement; [{r: 0, price: f.b.p}, ...f.levels, {r: 1, price: f.a.p}]
        .forEach(l => pl(l.price, COL.fib, `${(l.r * 100).toFixed(1)}%`, {lineStyle: l.r === 0.5 || l.r === 0.618 ? 0 : 1})); }
    }
    if (an.range) {
      const r = M.expectedRange(bars, 10);
      if (r && r.points.length) { const e = r.points[r.points.length - 1];
        pl(e.hi, '#8bb8ff', tr('Expected range'), {lineStyle: 2}); pl(e.lo, '#8bb8ff', '', {lineStyle: 2}); }
    }
    if (an.shapes) M.emergingPatterns(bars).forEach(p => {
      [p.upper, p.lower].forEach(s => {
        if (t[s.i1] == null || t[s.i2] == null || t[s.i1] >= t[s.i2]) return;
        const ser = v.chart.addSeries(v.L.LineSeries, {color: COL.shape, lineWidth: 2, priceLineVisible: false, lastValueVisible: false,
          crosshairMarkerVisible: false, title: s === p.upper ? tr(p.name) : ''}, 0);
        ser.setData([{time: t[s.i1], value: s.p1}, {time: t[s.i2], value: s.p2}]);
        v.shp.push(ser);
      });
    });
  }
  function price(i) {
    const v = views[i], b = v.bars[v.bars.length - 1], q = v.quote;
    const el = v.el.querySelector('.mkt-cell-px');
    if (!b) { el.innerHTML = ''; return; }
    const prev = q && q.prev_close ? q.prev_close : (v.bars[v.bars.length - 2] || b).c, ch = prev ? (b.c / prev - 1) * 100 : 0;
    const prec = decimals(b.c, v.sym || '');
    el.innerHTML = `<b>${b.c.toLocaleString(undefined, {minimumFractionDigits: prec, maximumFractionDigits: prec})}</b> <span class="${ch >= 0 ? 'up' : 'down'}">${ch >= 0 ? '▲ +' : '▼ '}${ch.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})}%</span>`;
  }
  function schedule(i) {
    const v = views[i]; if (!v) return;
    clearTimeout(v.timer);
    v.timer = setTimeout(() => live(i), POLL_MS + i * 300);
  }
  async function live(i) {
    const v = views[i]; if (!v) return;
    if (!c.visible() || !v.bars.length) { schedule(i); return; }
    const my = v.loading;
    try {
      const d = await api(`/api/stocks/candles/?symbol=${encodeURIComponent(v.sym)}&tf=${encodeURIComponent(v.tf)}&live=1`);
      if (!views[i] || my !== v.loading || !d.bars || !d.bars.length) { schedule(i); return; }
      const byT = new Map(v.bars.map((b, k) => [b.t, k]));
      let added = false;
      for (const b of d.bars) { if (byT.has(b.t)) v.bars[byT.get(b.t)] = b; else if (b.t > v.bars[v.bars.length - 1].t) { v.bars.push(b); added = true; } }
      v.quote = {...v.quote, ...d, bars: undefined};
      draw(i, added || !CT.real(lay.cells[i].type));
    } catch (e) { /* the next time */ }
    schedule(i);
  }
  function swap(i) {                                   // this chart to the main one, the main one here
    const cell = lay.cells[i], m = {symbol: c.symbol(), tf: c.tf()}, to = {symbol: views[i].sym || symOf(i), tf: views[i].tf || tfOf(i)};
    if (!lay.sync.symbol) cell.symbol = m.symbol;
    cell.tf = m.tf;
    save();
    c.open(to.symbol, to.tf);
    load(i);
  }

  // ---- in sync: the chart the mouse is over leads ----
  const chartOf = k => (k === 0 ? c.chart() : views[k] && views[k].chart);
  const timelessAt = k => (k === 0 ? CT.timeless(c.type()) : CT.timeless(lay.cells[k].type));
  function atTime(k, t) {                              // the bar at or before a time: {time, value} on chart k
    let times, value;
    if (k === 0) {
      const b = c.bars(); if (!b.length) return null;
      times = c.times(); value = j => b[j].c;
    } else {
      const v = views[k]; if (!v || !v.times.length) return null;
      times = v.times; value = j => v.shown[j].c;
    }
    if (t < times[0]) return null;
    let lo = 0, hi = times.length - 1;
    while (lo < hi) { const m = (lo + hi + 1) >> 1; if (times[m] <= t) lo = m; else hi = m - 1; }
    return {time: times[lo], value: value(lo)};
  }
  function others(from, fn) {
    const n = info()[1];
    if (n < 2 || syncing) return;
    syncing = true;
    try { for (let k = 0; k < n; k++) if (k !== from && chartOf(k)) fn(k, chartOf(k)); }
    finally { syncing = false; }
  }
  function cross(from, p) {
    if (from !== driver || !lay.sync.cross || timelessAt(from)) return;
    others(from, (k, ch) => {
      const series = k === 0 ? c.series() : views[k].series;
      if (!series) return;
      const at = p && p.time != null && !timelessAt(k) ? atTime(k, p.time) : null;
      try { if (at) ch.setCrosshairPosition(at.value, at.time, series); else ch.clearCrosshairPosition(); } catch (e) { /* not ready */ }
    });
  }
  const tfAt = k => (k === 0 ? c.tf() : views[k] && views[k].tf);
  const timesAt = k => (k === 0 ? c.times() : (views[k] && views[k].times) || []);
  // chart k follows the dates r of a chart on timeframe tf: the same dates on the same timeframe; on another one
  // the same last moment, with its own zoom (M1 next to H1 still shows minutes)
  function follow(k, ch, r, tf) {
    if (timelessAt(k)) return;
    const ts = ch.timeScale();
    try {
      if (tfAt(k) === tf) { ts.setVisibleRange(r); return; }
      const times = timesAt(k); if (!times.length) return;
      let lo = 0, hi = times.length - 1;
      if (r.to < times[0]) return;
      while (lo < hi) { const m = (lo + hi + 1) >> 1; if (times[m] <= r.to) lo = m; else hi = m - 1; }
      const v = k ? views[k] : null, fresh = v && v.spanW && Date.now() - v.spanAt < 2000;   // a span just set: not drawn yet
      const cur = ts.getVisibleLogicalRange(), width = fresh ? v.spanW : cur ? Math.max(20, cur.to - cur.from) : 120;
      const to = lo + (lo === times.length - 1 ? 4 : 0.5);
      ts.setVisibleLogicalRange({from: to - width, to});
    } catch (e) { /* no data there */ }
  }
  function range(from, r) {
    if (from !== driver || !lay.sync.time || !r || timelessAt(from)) return;
    const tf = tfAt(from);
    others(from, (k, ch) => follow(k, ch, r, tf));
  }
  function pushRange(only) {                           // the main chart's dates to the others (a load, sync turned on)
    if (!lay.sync.time || info()[1] < 2 || timelessAt(0) || !c.chart()) return;
    let r = null;
    try { r = c.chart().timeScale().getVisibleRange(); } catch (e) { /* none yet */ }
    if (!r) return;
    syncing = true;
    try { (only || views.map((_, k) => k)).forEach(k => { const v = views[k]; if (v && v.chart) follow(k, v.chart, r, c.tf()); }); }
    finally { syncing = false; }
  }
  // a 1D…All button: that much history on every chart (span in seconds; 0: this year; -1: all)
  let span = null;
  function showSpan(k, sp) {
    const v = views[k]; if (!v || !v.chart || !v.bars.length || timelessAt(k)) return;
    const ts = v.chart.timeScale(), last = v.bars[v.bars.length - 1].t;
    if (sp < 0) { ts.fitContent(); return; }
    const from = sp === 0 ? Date.UTC(new Date(last * 1000).getUTCFullYear(), 0, 1) / 1000 : last - sp;
    const i = Math.max(0, v.bars.findIndex(b => b.t >= from));
    v.spanW = v.times.length + 3.5 - i; v.spanAt = Date.now();
    syncing = true;
    try { ts.setVisibleLogicalRange({from: i - 0.5, to: v.times.length - 1 + 4}); } finally { syncing = false; }
  }
  mainWrap.addEventListener('pointerenter', () => { driver = 0; });
  mainWrap.addEventListener('pointerdown', () => { driver = 0; if (active) setActive(0); });

  build();
  return {
    mainCross: p => cross(0, p),                       // markets.js's crosshair and dates
    mainRange: r => range(0, r),
    mainChanged() {                                    // a new symbol, timeframe or type on the main chart
      const tfMoved = c.tf() !== mainTf;
      mainTf = c.tf();
      if (tfMoved && lay.sync.tf) { lay.cells.forEach(x => { if (x) x.tf = mainTf; }); save(); }
      views.forEach((v, i) => { if (v && ((lay.sync.symbol && v.sym !== c.symbol()) || v.tf !== tfOf(i))) load(i); });
      setTimeout(() => { if (!span || Date.now() - span.at > 15000) pushRange(); }, 800);   // after its opening animation
    },
    openActive(sym) {                                 // Market Watch: in the active chart, when it isn't the main one
      if (!active || info()[1] < 2 || !views[active]) return false;
      setSymbol(active, sym); return true;
    },
    span(sp) {                                         // a 1D…All button on the main chart
      span = {span: sp, at: Date.now()};
      views.forEach((v, i) => { if (v) showSpan(i, sp); });   // a chart that changes timeframe shows it after its load
    },
    refresh() { views.forEach((v, i) => { if (v) extras(i); }); },   // the main chart's indicators or analysis changed
    resume() { views.forEach((v, i) => { if (v) schedule(i); }); },
    pause() { views.forEach(v => { if (v) clearTimeout(v.timer); }); },
    count: () => info()[1],
  };
}
root.MarketLayout = {attach, LAYOUTS};
})(typeof window !== 'undefined' ? window : globalThis);
