/* The Portfolio window of the Markets tab: paper portfolios for investing (deck/portfolio.py), apart from the
   trading account. Build one from target weights and an amount, add money every month, rebalance back to the
   weights, compare it with the same money in a benchmark, and backtest the mix on up to 10 years of weekly
   closes. Play money, not advice.
   Portfolio.open(el, {api, esc, toast, chart}) fills el and refreshes it while it is shown. */
(function (root) {
const ask = (msg, opts) => (root.ndeckAsk ? root.ndeckAsk(msg, opts) : Promise.resolve(false));   // the page's modal (index.html)
'use strict';
const PRESETS = [
  ['Classic 60/40', [['VTI', 60], ['BND', 40]]],
  ['Three funds', [['VTI', 50], ['VXUS', 30], ['BND', 20]]],
  ['All weather', [['VTI', 30], ['TLT', 40], ['IEF', 15], ['GLD', 7.5], ['DBC', 7.5]]],
  ['Growth', [['QQQ', 50], ['VTI', 40], ['BTC-USD', 10]]],
  ['Dividends', [['SCHD', 60], ['VYM', 20], ['BND', 20]]],
];
// the chart's lines: the portfolio, the same money in the benchmark, the money put in (a dashed step)
const LINE = {v: '#4f8cff', b: '#e0a03a', c: '#8a8a93'};
const REFRESH_MS = 30000;
const usd = x => x == null ? '-' : x.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2});
const sgn = x => x == null ? '-' : (x > 0 ? '+' : x < 0 ? '-' : '') + Math.abs(x).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2});
const pct = x => x == null ? '-' : (x > 0 ? '+' : '') + x.toFixed(2) + '%';
const cls = x => x > 0 ? 'up' : x < 0 ? 'down' : '';
const qtyFmt = q => q == null ? '-' : q.toLocaleString(undefined, {maximumFractionDigits: q < 1 ? 6 : 4});

// A line chart in an SVG: one y axis, a crosshair and a tooltip on hover, each line named at its end.
function lineChart(svg, tip, lines, {esc, money = usd} = {}) {
  // the y axis on the left, the lines' names on the right, so neither covers the other
  const W = svg.clientWidth || 700, H = 240, L = 70, R = 70, T = 12, B = 22;
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  const n = Math.max(...lines.map(l => l.pts.length));
  if (n < 2) { svg.innerHTML = `<text x="${W / 2}" y="${H / 2}" text-anchor="middle" class="pf-ax">${esc('The chart starts tomorrow: the value is written down once a day.')}</text>`; return; }
  const all = lines.flatMap(l => l.pts.map(p => p.v)).filter(v => v != null);
  let lo = Math.min(...all), hi = Math.max(...all);
  const pad = (hi - lo || hi || 1) * 0.08; lo -= pad; hi += pad;
  const x = i => L + (W - L - R) * i / (n - 1), y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const ticks = [], axis = v => v.toLocaleString(undefined, {maximumFractionDigits: hi - lo > 100 ? 0 : 2});
  for (let k = 0; k <= 4; k++) { const v = lo + (hi - lo) * k / 4; ticks.push(`<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="pf-grid"/><text x="${L - 6}" y="${y(v) + 4}" class="pf-ax" text-anchor="end">${axis(v)}</text>`); }
  const dates = lines[0].pts.map(p => p.d);
  const path = l => l.pts.map((p, i) => p.v == null ? '' : `${i && l.pts[i - 1].v != null ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.v).toFixed(1)}`).join('');
  const ends = [];                                     // names at the line ends, pushed apart so they never overlap
  lines.forEach(l => { const p = l.pts[l.pts.length - 1]; if (p && p.v != null) ends.push({l, y: y(p.v)}); });
  ends.sort((a, b) => a.y - b.y);
  for (let k = 1; k < ends.length; k++) ends[k].y = Math.max(ends[k].y, ends[k - 1].y + 13);
  svg.innerHTML = ticks.join('') +
    `<text x="${L}" y="${H - 6}" class="pf-ax">${esc(dates[0])}</text><text x="${W - R}" y="${H - 6}" class="pf-ax" text-anchor="end">${esc(dates[dates.length - 1])}</text>` +
    lines.map(l => `<path d="${path(l)}" fill="none" stroke="${l.color}" stroke-width="2" ${l.dash ? 'stroke-dasharray="4 4" stroke-width="1.5"' : ''} stroke-linejoin="round"/>`).join('') +
    ends.map(e => `<text x="${W - R + 6}" y="${e.y + 4}" class="pf-end">${esc(e.l.short)}</text>`).join('') +
    `<line class="pf-cross" y1="${T}" y2="${H - B}" visibility="hidden"/><g class="pf-dots"></g><rect x="${L}" y="${T}" width="${W - L - R}" height="${H - T - B}" fill="transparent" class="pf-hit"/>`;
  const cross = svg.querySelector('.pf-cross'), dots = svg.querySelector('.pf-dots'), hit = svg.querySelector('.pf-hit');
  hit.onmousemove = e => {
    const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) * W / r.width;
    const i = Math.max(0, Math.min(n - 1, Math.round((px - L) / (W - L - R) * (n - 1))));
    cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('visibility', 'visible');
    dots.innerHTML = lines.map(l => l.pts[i] && l.pts[i].v != null ? `<circle cx="${x(i)}" cy="${y(l.pts[i].v)}" r="4" fill="${l.color}" stroke="#0b0b0c" stroke-width="2"/>` : '').join('');
    tip.innerHTML = `<b data-no-t>${esc(dates[i] || '')}</b>` + lines.map(l => l.pts[i] && l.pts[i].v != null ?
      `<div><i style="background:${l.color}"></i><span>${esc(l.name)}</span> <b data-no-t>${money(l.pts[i].v)}</b></div>` : '').join('');
    tip.hidden = false;
    tip.style.left = Math.min(r.width - 220, (e.clientX - r.left) + 14) + 'px'; tip.style.top = '6px';
  };
  hit.onmouseleave = () => { tip.hidden = true; cross.setAttribute('visibility', 'hidden'); dots.innerHTML = ''; };
}
const legend = lines => `<div class="pf-legend">${lines.map(l => `<span><i style="background:${l.color}${l.dash ? ';height:2px' : ''}"></i>${l.name}</span>`).join('')}</div>`;

function open(el, {api, esc, toast, chart}) {
  const st = {list: null, sel: null, det: null, view: 'list', form: null, bt: null, timer: 0, alive: true};
  const $ = s => el.querySelector(s);
  const q = (p, opts) => api('/api/trading/portfolios/' + p, opts);
  el.innerHTML = '<div class="pf-msg"><span class="spinner-border spinner-border-sm me-2"></span>Loading…</div>';

  // quiet: a refresh (errors are not shown over the page); fresh: st.det was just returned by an action
  async function load(quiet, fresh) {
    clearTimeout(st.timer);
    if (!st.alive) return;
    try {
      st.list = await q('');
      if (st.sel && !st.list.portfolios.some(p => p.uid === st.sel)) st.sel = null;
      if (!st.sel && st.view === 'list' && st.list.portfolios.length) st.sel = st.list.portfolios[0].uid;
      if (st.sel && st.view === 'list' && !fresh) st.det = await q('detail/?uid=' + encodeURIComponent(st.sel));
      if (!st.list.portfolios.length && st.view === 'list') { st.view = 'new'; st.form = blankForm(); }
      if (!quiet || st.view === 'list') render();
    } catch (e) { if (!quiet) el.innerHTML = `<div class="pf-msg text-danger">${esc(e.message)}</div>`; }
    st.timer = setTimeout(() => load(true), REFRESH_MS);
  }
  const blankForm = (p) => p ? {uid: p.uid, name: p.name, rows: p.targets.map(t => [t.symbol, t.weight]), amount: 0, monthly: p.monthly,
                                day: p.monthly_day, bench: p.benchmark}
                             : {uid: null, name: '', rows: PRESETS[0][1].map(r => [...r]), amount: 10000, monthly: 0, day: 1, bench: '^GSPC'};

  function tabs() {
    const ps = st.list ? st.list.portfolios : [];
    return `<div class="pf-tabs">${ps.map(p => `<button type="button" class="mkt-chip ${st.view === 'list' && p.uid === st.sel ? 'on' : ''}" data-pick="${p.uid}"><span data-no-t>${esc(p.name)}</span>${p.value != null ? ` <b class="${cls(p.profit)}" data-no-t>${pct(p.return_pct)}</b>` : ''}</button>`).join('')}
      ${ps.length < (st.list ? st.list.max : 10) ? '<button type="button" class="mkt-chip" data-new><i class="bi bi-plus-lg me-1"></i>New portfolio</button>' : ''}
      <span class="ms-auto small muted">Paper money, apart from the trading account. Not advice.</span></div>`;
  }
  function render() {
    // a refresh redraws the page: keep what is being typed in the deposit box, and where the cursor is
    const dep = $('#pfDepIn'), inv = $('#pfDepInv'), focus = document.activeElement && el.contains(document.activeElement) ? document.activeElement.id : '';
    const keep = dep ? {v: dep.value, inv: inv.checked} : null;
    const body =st.view === 'list' && st.det ? detail(st.det) : st.view === 'new' || st.view === 'edit' ? formView() : '<div class="pf-msg muted">No portfolio yet.</div>';
    el.innerHTML = tabs() + (st.list && st.list.error ? `<div class="small text-warning mb-2"><i class="bi bi-exclamation-triangle me-1"></i>${esc(st.list.error)}</div>` : '') + body;
    if (keep && $('#pfDepIn')) { $('#pfDepIn').value = keep.v; $('#pfDepInv').checked = keep.inv; }
    if (focus && el.querySelector('#' + focus)) el.querySelector('#' + focus).focus();
    if (st.view === 'list' && st.det) drawHistory();
    if (st.bt) drawBacktest();
  }

  // ---------------- one portfolio ----------------
  function detail(d) {
    const b = d.bench, s = d.stats, bs = b && b.stats, beat = b && b.value != null ? d.value - b.value : null;
    const kpi = (k, v, extra = '') => `<div><span>${k}</span><b ${extra}>${v}</b></div>`;
    const plan = d.plan || [];
    return `<div class="pf-kpis">
        ${kpi('Value', usd(d.value) + ' <small>USD</small>')}${kpi('Put in', usd(d.contributed))}
        ${kpi('Profit', `${sgn(d.profit)} <small class="${cls(d.profit)}">${pct(d.return_pct)}</small>`, `class="${cls(d.profit)}"`)}
        ${kpi('Cash', usd(d.cash))}
        ${b && b.value != null ? kpi(`Same money in <span data-no-t>${esc(b.symbol)}</span>`, `${usd(b.value)} <small class="${cls(beat)}">${beat >= 0 ? 'Ahead by' : 'Behind by'} ${usd(Math.abs(beat))}</small>`) : ''}
      </div>
      ${d.error ? `<div class="small text-warning mb-2"><i class="bi bi-exclamation-triangle me-1"></i>${esc(d.error)}</div>` : ''}
      <div class="pf-acts">
        <form class="pf-dep" id="pfDep"><input type="number" min="0.01" step="any" id="pfDepIn" placeholder="Amount (USD)" aria-label="Amount (USD)">
          <label class="small"><input type="checkbox" id="pfDepInv" checked> invest it now</label><button class="btn btn-sm btn-acc"><i class="bi bi-plus-circle me-1"></i>Deposit</button></form>
        ${d.cash >= 0.01 ? '<button type="button" class="btn btn-sm btn-ghost" data-act="invest"><i class="bi bi-cart-plus me-1"></i>Invest the cash</button>' : ''}
        <button type="button" class="btn btn-sm btn-ghost" data-act="edit"><i class="bi bi-sliders me-1"></i>Weights and settings</button>
        <button type="button" class="btn btn-sm btn-ghost" data-act="test"><i class="bi bi-clock-history me-1"></i>Backtest the mix</button>
        <button type="button" class="btn btn-sm btn-ghost ms-auto" data-act="del" title="Delete this portfolio"><i class="bi bi-trash"></i></button>
      </div>
      <div class="pf-grid2">
        <div class="pf-card"><h6>Value over time <span class="muted small fw-normal">${d.monthly ? `<span>+${usd(d.monthly)} USD on day ${d.monthly_day} of each month</span>` : '<span>No monthly money</span>'}</span></h6>
          ${legend([{name: 'This portfolio', color: LINE.v}, {name: b ? `Same money in ${b.symbol}` : 'Benchmark', color: LINE.b}, {name: 'Money put in', color: LINE.c, dash: 1}])}
          <div class="pf-chart"><svg id="pfHist" role="img" aria-label="Value over time"></svg><div class="pf-tip" id="pfHistTip" hidden></div></div>
          ${statsTable(s, bs, b ? b.symbol : '', 'Since it started')}</div>
        <div class="pf-card"><h6>Rebalance <span class="muted small fw-normal">${plan.length ? `<span>Largest drift ${d.max_drift.toFixed(2)} points</span>` : ''}</span></h6>
          ${plan.length ? `<table class="pf-tbl"><thead><tr><th></th><th>Asset</th><th class="r">Now</th><th class="r">Target</th><th class="r">USD</th></tr></thead><tbody>${plan.map(t =>
            `<tr><td><b class="${t.side === 'buy' ? 'up' : 'down'}">${t.side === 'buy' ? 'Buy' : 'Sell'}</b></td><td data-no-t>${esc(t.symbol)}</td><td class="r">${t.now.toFixed(1)}%</td><td class="r">${t.target}%</td><td class="r">${usd(t.usd)}</td></tr>`).join('')}</tbody></table>
            <button type="button" class="btn btn-sm btn-acc mt-2" data-act="rebalance"><i class="bi bi-arrow-left-right me-1"></i>Rebalance now</button>`
          : '<div class="small muted"><i class="bi bi-check2-circle me-1 up"></i>On target: every asset is within a dollar of its weight.</div>'}
          <div class="pf-note">Prices drift the weights apart. Rebalancing sells what grew past its weight and buys what fell under it: it keeps the risk you chose. Many investors do it once a year.</div></div>
      </div>
      <div class="pf-card"><h6>Holdings</h6>${holdings(d)}</div>
      <details class="pf-card pf-txns"><summary>Transactions <span class="muted small">(${d.txns.length}${d.txns.length >= 100 ? '+' : ''})</span></summary>${txns(d.txns)}</details>
      ${st.bt ? backtestBox() : ''}`;
  }
  function holdings(d) {
    if (!d.holdings.length) return '<div class="small muted">Nothing held yet: deposit money to invest it by the weights.</div>';
    return `<table class="pf-tbl"><thead><tr><th>Asset</th><th class="r">Quantity</th><th class="r">Price</th><th class="r">Value (USD)</th><th class="r">Profit</th><th>Weight now · target</th></tr></thead><tbody>${d.holdings.map(h => `<tr>
      <td><a href="#" data-chart="${esc(h.symbol)}" data-no-t><b>${esc(h.symbol)}</b></a> <span class="muted small" data-no-t>${esc(h.name)}</span></td>
      <td class="r" data-no-t>${qtyFmt(h.qty)}</td><td class="r" data-no-t>${h.price == null ? '-' : h.price.toLocaleString(undefined, {maximumFractionDigits: 4})} <span class="muted small">${esc(h.currency)}</span></td>
      <td class="r" data-no-t>${usd(h.value)}</td><td class="r ${cls(h.profit)}" data-no-t>${sgn(h.profit)}${h.profit_pct != null ? ` <small>${pct(h.profit_pct)}</small>` : ''}</td>
      <td><div class="pf-w" title="${h.weight.toFixed(1)}% now, ${h.target}% target"><i style="width:${Math.min(100, h.weight)}%"></i><b style="left:${Math.min(100, h.target)}%"></b></div>
        <span class="small" data-no-t>${h.weight.toFixed(1)}% · ${h.target}%</span>${Math.abs(h.drift) >= 1 ? ` <span class="small ${h.drift > 0 ? 'down' : 'up'}" data-no-t>${h.drift > 0 ? '+' : ''}${h.drift.toFixed(1)}</span>` : ''}</td></tr>`).join('')}
      <tr class="pf-tot"><td>Cash</td><td></td><td></td><td class="r" data-no-t>${usd(d.cash)}</td><td></td><td></td></tr>
      <tr class="pf-tot"><td><b>Total</b></td><td></td><td></td><td class="r" data-no-t><b>${usd(d.value)}</b></td><td class="r ${cls(d.unrealized)}" data-no-t>${sgn(d.unrealized)}</td><td class="small muted">${d.realized ? `<span>Realized</span> <span data-no-t class="${cls(d.realized)}">${sgn(d.realized)}</span>` : ''}</td></tr></tbody></table>`;
  }
  const KIND = {deposit: 'Deposit', monthly: 'Monthly money', buy: 'Buy', sell: 'Sell'};
  function txns(list) {
    if (!list.length) return '';
    return `<table class="pf-tbl"><thead><tr><th>Date</th><th>What</th><th>Asset</th><th class="r">Quantity</th><th class="r">Price</th><th class="r">USD</th><th>ID</th></tr></thead><tbody>${list.map(t => `<tr>
      <td data-no-t>${new Date(t.at).toLocaleString(undefined, {dateStyle: 'short', timeStyle: 'short'})}</td><td>${KIND[t.kind] || esc(t.kind)}${t.why === 'rebalance' ? ' <span class="mkt-tag">Rebalance</span>' : t.why === 'monthly' && t.kind === 'buy' ? ' <span class="mkt-tag">Monthly</span>' : ''}</td>
      <td data-no-t>${esc(t.symbol || '')}</td><td class="r" data-no-t>${t.qty == null ? '' : qtyFmt(t.qty)}</td><td class="r" data-no-t>${t.price == null ? '' : t.price.toLocaleString(undefined, {maximumFractionDigits: 4})}</td>
      <td class="r ${cls(t.amount)}" data-no-t>${sgn(t.amount)}</td><td><code class="pf-id" title="${esc(t.uid)}" data-copy="${esc(t.uid)}" data-no-t>${esc(t.uid.slice(0, 8))}</code></td></tr>`).join('')}</tbody></table>`;
  }
  function statsTable(a, b, bname, title) {
    if (!a) return '';
    const row = (k, f, key) => `<tr><td>${k}</td><td class="r" data-no-t>${f(a[key])}</td>${b ? `<td class="r" data-no-t>${f(b[key])}</td>` : ''}</tr>`;
    const p = v => v == null ? '-' : pct(v), p0 = v => v == null ? '-' : v.toFixed(2) + '%';
    return `<table class="pf-tbl pf-stats mt-2"><thead><tr><th>${title}</th><th class="r">This portfolio</th>${b ? `<th class="r" data-no-t>${esc(bname)}</th>` : ''}</tr></thead><tbody>
      ${row('Profit (USD)', sgn, 'profit')}${row('Return on the money put in', p, 'return_pct')}
      ${row('Growth, new money taken out', p, 'twr_pct')}${a.cagr_pct != null ? row('A year, on average', p, 'cagr_pct') : ''}
      ${row('Volatility (a year)', p0, 'vol_pct')}${row('Worst drop', v => v == null ? '-' : '-' + v.toFixed(2) + '%', 'max_dd_pct')}
      </tbody></table>${a.points < 30 ? `<div class="pf-note">Measured on ${a.points} day(s): these numbers settle after a few weeks.</div>` : ''}`;
  }
  function drawHistory() {
    const d = st.det, svg = $('#pfHist'); if (!svg) return;
    const bh = d.bench && d.bench.history ? Object.fromEntries(d.bench.history.map(p => [p.d, p.v])) : {};
    const pts = d.history.map(p => ({d: p.d, v: p.v}));
    lineChart(svg, $('#pfHistTip'), [
      {name: 'This portfolio', short: 'Portfolio', color: LINE.v, pts},
      {name: d.bench ? 'Same money in ' + d.bench.symbol : 'Benchmark', short: d.bench ? d.bench.symbol : '', color: LINE.b, pts: d.history.map(p => ({d: p.d, v: bh[p.d] ?? null}))},
      {name: 'Money put in', short: 'Put in', color: LINE.c, dash: true, pts: d.history.map(p => ({d: p.d, v: p.c}))},
    ], {esc});
  }

  // ---------------- a new portfolio, or its weights and settings ----------------
  function formView() {
    const f = st.form, total = f.rows.reduce((s, r) => s + (+r[1] || 0), 0), ok = Math.abs(total - 100) <= 0.01;
    return `<form class="pf-form" id="pfForm" autocomplete="off">
      <div class="pf-card"><h6>${f.uid ? 'Weights and settings' : 'New portfolio'}</h6>
        <div class="pf-row"><label>Name <input id="pfName" maxlength="60" value="${esc(f.name)}" placeholder="My portfolio"></label>
          <label>Benchmark <input id="pfBench" maxlength="20" value="${esc(f.bench)}" title="The symbol it is compared with: the same money in it, at the same dates"></label></div>
        ${f.uid ? '' : `<div class="pf-row"><span class="small muted">Examples:</span>${PRESETS.map(([n], i) => `<button type="button" class="mkt-chip" data-preset="${i}">${n}</button>`).join('')}
          <span class="small muted">(well-known mixes of ETFs, not advice)</span></div>`}
        <table class="pf-tbl pf-rows"><thead><tr><th>Asset (Yahoo Finance symbol)</th><th class="r">Weight %</th><th></th></tr></thead><tbody>${f.rows.map((r, i) => `<tr>
          <td><input data-sym="${i}" value="${esc(r[0])}" placeholder="VTI, BND, GLD, BTC-USD…" aria-label="Symbol"></td>
          <td class="r"><input type="number" min="0" max="100" step="any" data-w="${i}" value="${r[1]}" aria-label="Weight %"></td>
          <td><button type="button" class="btn btn-sm btn-ghost" data-rm="${i}" title="Remove"><i class="bi bi-x"></i></button></td></tr>`).join('')}
          <tr><td><button type="button" class="btn btn-sm btn-ghost" data-add><i class="bi bi-plus-lg me-1"></i>Add an asset</button>
            <button type="button" class="btn btn-sm btn-ghost" data-even title="The same weight for each asset">Equal weights</button></td>
            <td class="r"><b class="${ok ? 'up' : 'down'}" data-no-t>${+total.toFixed(2)}%</b></td><td></td></tr></tbody></table>
        ${ok ? '' : '<div class="small down">The weights must add up to 100%.</div>'}
        <div class="pf-row">${f.uid ? '' : `<label>Invest now (USD) <input type="number" min="0" step="any" id="pfAmt" value="${f.amount}"></label>`}
          <label>Every month (USD) <input type="number" min="0" step="any" id="pfMon" value="${f.monthly}"></label>
          <label>on day <input type="number" min="1" max="28" step="1" id="pfDay" value="${f.day}"></label>
          <span class="small muted">The monthly money is added and invested by the weights by itself, also with the panel closed.</span></div>
        ${f.uid ? '<div class="pf-note">Changing the weights trades nothing: press Rebalance afterwards to follow them.</div>' : ''}
        <div class="pf-row">
          <button type="button" class="btn btn-sm btn-ghost" data-act="test" ${ok ? '' : 'disabled'}><i class="bi bi-clock-history me-1"></i>Backtest the mix</button>
          <button class="btn btn-sm btn-acc" ${ok ? '' : 'disabled'}><i class="bi bi-check2 me-1"></i>${f.uid ? 'Save' : 'Create and invest'}</button>
          ${st.list && st.list.portfolios.length ? '<button type="button" class="btn btn-sm btn-ghost" data-cancel>Cancel</button>' : ''}
          <span class="small text-danger" id="pfErr"></span></div></div>
      ${st.bt ? backtestBox() : ''}</form>`;
  }
  function readForm() {
    const f = st.form;
    el.querySelectorAll('[data-sym]').forEach(i => { f.rows[+i.dataset.sym][0] = i.value.trim().toUpperCase(); });
    el.querySelectorAll('[data-w]').forEach(i => { f.rows[+i.dataset.w][1] = parseFloat(i.value) || 0; });
    if ($('#pfName')) f.name = $('#pfName').value.trim();
    if ($('#pfBench')) f.bench = $('#pfBench').value.trim().toUpperCase() || '^GSPC';
    if ($('#pfAmt')) f.amount = parseFloat($('#pfAmt').value) || 0;
    if ($('#pfMon')) f.monthly = parseFloat($('#pfMon').value) || 0;
    if ($('#pfDay')) f.day = Math.min(28, Math.max(1, parseInt($('#pfDay').value, 10) || 1));
  }
  const targetsOf = rows => rows.filter(r => r[0] && r[1] > 0).map(([symbol, weight]) => ({symbol, weight}));

  // ---------------- the backtest ----------------
  async function runBacktest(targets, bench, amount, monthly) {
    st.bt = {loading: true, targets, bench, amount: amount || 10000, monthly: monthly || 0, years: st.bt ? st.bt.years : 5, rebalance: st.bt ? st.bt.rebalance : 'yearly'};
    render(); scrollBt();
    await fetchBt();
  }
  async function fetchBt() {
    const b = st.bt;
    b.loading = true; b.error = ''; render();
    try { b.r = await q('backtest/', {method: 'POST', json: {targets: b.targets, years: b.years, amount: b.amount, monthly: b.monthly, rebalance: b.rebalance, benchmark: b.bench}}); }
    catch (e) { b.error = e.message; b.r = null; }
    b.loading = false;
    if (st.bt === b) render();
  }
  const scrollBt = () => { const x = $('#pfBt'); if (x) x.scrollIntoView({behavior: 'smooth', block: 'nearest'}); };
  function backtestBox() {
    const b = st.bt, r = b.r;
    const ctl = `<div class="pf-row"><div class="mkt-grp mkt-grp-l">${[1, 3, 5, 10].map(y => `<button type="button" data-years="${y}" class="${y === b.years ? 'on' : ''}">${y === 1 ? '1 year' : y + ' years'}</button>`).join('')}</div>
      <label>Rebalance <select class="form-select form-select-sm d-inline-block w-auto" id="pfReb">${[['yearly', 'Once a year'], ['quarterly', 'Every 3 months'], ['never', 'Never']].map(([k, n]) => `<option value="${k}" ${k === b.rebalance ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
      <span class="small muted" data-no-t>${b.targets.map(t => `${esc(t.symbol)} ${t.weight}%`).join(' · ')}</span>
      <button type="button" class="btn btn-sm btn-ghost ms-auto" data-btx title="Close"><i class="bi bi-x"></i></button></div>`;
    let body = '';
    if (b.loading) body = '<div class="pf-msg"><span class="spinner-border spinner-border-sm me-2"></span>Loading…</div>';
    else if (b.error) body = `<div class="small text-danger">${esc(b.error)}</div>`;
    else if (r) {
      const m = r.mix, x = r.bench, last = r.series[r.series.length - 1];
      const tr2 = (k, f, key) => `<tr><td>${k}</td><td class="r" data-no-t>${f(m[key], last.v)}</td><td class="r" data-no-t>${f(x[key], last.b)}</td></tr>`;
      const best = s => s.years.length ? s.years.reduce((a, y) => y.pct > a.pct ? y : a) : null, worst = s => s.years.length ? s.years.reduce((a, y) => y.pct < a.pct ? y : a) : null;
      const yr = y => y ? `${pct(y.pct)} <small class="muted">${y.y}</small>` : '-';
      body = `${legend([{name: 'This mix', color: LINE.v}, {name: r.benchmark, color: LINE.b}, {name: 'Money put in', color: LINE.c, dash: 1}])}
        <div class="pf-chart"><svg id="pfBtSvg" role="img" aria-label="Backtest"></svg><div class="pf-tip" id="pfBtTip" hidden></div></div>
        <table class="pf-tbl pf-stats mt-2"><thead><tr><th><span>From</span> <span data-no-t>${esc(r.from)}</span></th><th class="r">This mix</th><th class="r" data-no-t>${esc(r.benchmark)}</th></tr></thead><tbody>
          ${tr2('Worth at the end (in the assets’ currencies)', (_, v) => usd(v), 'profit')}
          <tr><td>Put in</td><td class="r" data-no-t>${usd(r.put)}</td><td class="r" data-no-t>${usd(r.put)}</td></tr>
          ${tr2('Growth, new money taken out', v => pct(v), 'twr_pct')}${tr2('A year, on average', v => pct(v), 'cagr_pct')}
          ${tr2('Volatility (a year)', v => v == null ? '-' : v.toFixed(2) + '%', 'vol_pct')}${tr2('Worst drop', v => v == null ? '-' : '-' + v.toFixed(2) + '%', 'max_dd_pct')}
          <tr><td>Best year</td><td class="r">${yr(best(m))}</td><td class="r">${yr(best(x))}</td></tr>
          <tr><td>Worst year</td><td class="r">${yr(worst(m))}</td><td class="r">${yr(worst(x))}</td></tr></tbody></table>
        <div class="pf-note">Weekly closes from Yahoo Finance, each asset in its own currency (no exchange rates), no fees or taxes; it starts when every asset has prices. The past does not promise the future.</div>`;
    }
    return `<div class="pf-card" id="pfBt"><h6><i class="bi bi-clock-history me-1"></i>Backtest the mix <span class="muted small fw-normal">${usd(b.amount)} USD${b.monthly ? ` <span>+${usd(b.monthly)} a month</span>` : ''}</span></h6>${ctl}${body}</div>`;
  }
  function drawBacktest() {
    const r = st.bt && st.bt.r, svg = $('#pfBtSvg'); if (!r || !svg) return;
    lineChart(svg, $('#pfBtTip'), [
      {name: 'This mix', short: 'Mix', color: LINE.v, pts: r.series.map(p => ({d: p.d, v: p.v}))},
      {name: r.benchmark, short: r.benchmark, color: LINE.b, pts: r.series.map(p => ({d: p.d, v: p.b}))},
      {name: 'Money put in', short: 'Put in', color: LINE.c, dash: true, pts: r.series.map(p => ({d: p.d, v: p.c}))},
    ], {esc});
  }

  // ---------------- clicks ----------------
  async function act(action, extra = {}) {
    try {
      const d = await q('action/', {method: 'POST', json: {uid: st.sel, action, ...extra}});
      if (action === 'delete') { st.sel = null; st.det = null; st.bt = null; await load(); return d; }
      st.det = d; await load(true, true);
      return d;
    } catch (e) { toast(e.message, true); return null; }
  }
  el.addEventListener('click', async e => {
    const t = e.target.closest('button, a, code'); if (!t) return;
    if (t.dataset.pick) { st.sel = t.dataset.pick; st.view = 'list'; st.bt = null; st.det = null; render(); load(); }
    else if (t.hasAttribute('data-new')) { st.view = 'new'; st.form = blankForm(); st.bt = null; render(); }
    else if (t.hasAttribute('data-cancel')) { st.view = 'list'; st.bt = null; render(); load(); }
    else if (t.dataset.preset) { readForm(); st.form.rows = PRESETS[+t.dataset.preset][1].map(r => [...r]); if (!st.form.name) st.form.name = PRESETS[+t.dataset.preset][0]; render(); }
    else if (t.hasAttribute('data-add')) { readForm(); st.form.rows.push(['', 0]); render(); const i = el.querySelector(`[data-sym="${st.form.rows.length - 1}"]`); if (i) i.focus(); }
    else if (t.dataset.rm) { readForm(); st.form.rows.splice(+t.dataset.rm, 1); render(); }
    else if (t.hasAttribute('data-even')) { readForm(); const n = st.form.rows.length; st.form.rows.forEach((r, i) => { r[1] = i < n - 1 ? Math.floor(10000 / n) / 100 : +(100 - Math.floor(10000 / n) / 100 * (n - 1)).toFixed(2); }); render(); }
    else if (t.dataset.years) { st.bt.years = +t.dataset.years; fetchBt(); }
    else if (t.hasAttribute('data-btx')) { st.bt = null; render(); }
    else if (t.dataset.chart) { e.preventDefault(); chart(t.dataset.chart); }
    else if (t.dataset.copy) { try { await navigator.clipboard.writeText(t.dataset.copy); toast('ID copied'); } catch (err) { /* no clipboard */ } }
    else if (t.dataset.act === 'invest') act('invest').then(d => d && toast('Cash invested by the weights'));
    else if (t.dataset.act === 'rebalance') {
      if (!await ask('Sell and buy to get back to the target weights?', {ok: 'Rebalance'})) return;
      act('rebalance').then(d => d && toast('Rebalanced'));
    }
    else if (t.dataset.act === 'edit') { const p = st.list.portfolios.find(x => x.uid === st.sel); st.form = blankForm(p); st.view = 'edit'; st.bt = null; render(); }
    else if (t.dataset.act === 'del') { if (await ask('Delete this portfolio and its history?', {ok: 'Delete', danger: true})) act('delete'); }
    else if (t.dataset.act === 'test') {
      if (st.view === 'list' && st.det) runBacktest(st.det.targets, st.det.benchmark, st.det.contributed || 10000, st.det.monthly);
      else { readForm(); runBacktest(targetsOf(st.form.rows), st.form.bench, st.form.amount, st.form.monthly); }
    }
  });
  el.addEventListener('change', e => {
    if (e.target.id === 'pfReb') { st.bt.rebalance = e.target.value; fetchBt(); }
    else if (e.target.matches('[data-w]')) { readForm(); render(); }
  });
  el.addEventListener('submit', async e => {
    e.preventDefault();
    if (e.target.id === 'pfDep') {
      const v = parseFloat($('#pfDepIn').value);
      if (!(v > 0)) { $('#pfDepIn').focus(); return; }
      const invest = $('#pfDepInv').checked;
      const d = await act('deposit', {amount: v, invest});
      if (d) { if ($('#pfDepIn')) $('#pfDepIn').value = ''; toast(invest ? 'Deposited and invested' : 'Deposited'); }
      return;
    }
    if (e.target.id !== 'pfForm') return;
    readForm();
    const f = st.form, body = {name: f.name, targets: targetsOf(f.rows), monthly: f.monthly, monthly_day: f.day, benchmark: f.bench};
    try {
      if (f.uid) {
        st.det = await q('action/', {method: 'POST', json: {uid: f.uid, action: 'settings', ...body}});
        toast('Saved');
      } else {
        const r = await q('', {method: 'POST', json: {...body, amount: f.amount}});
        st.sel = r.uid; toast(f.amount ? 'Portfolio created and invested' : 'Portfolio created');
      }
      st.view = 'list'; st.bt = null; st.form = null; load();
    } catch (err) { const x = $('#pfErr'); if (x) x.textContent = err.message; else toast(err.message, true); }
  });
  const tr = s => (root.ndeckI18n ? root.ndeckI18n.t(s) : s);

  load();
  return {
    close() { st.alive = false; clearTimeout(st.timer); },
    resume() { st.alive = true; load(true); },
  };
}
root.Portfolio = {open};
})(typeof window !== 'undefined' ? window : globalThis);
