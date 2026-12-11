/* The Wallet window of the Markets tab: the paper account as a wallet. What it is worth, the cash and
   what is invested, split by kind of asset (stocks, crypto, currencies, commodities, indexes); each asset
   held or traded before, with every buy and sell; and the money put in. All paper money.
   Wallet.open(el, {api, esc, toast, chart}) fills el and refreshes it while it is shown. */
(function (root) {
'use strict';
// one colour per kind of asset, fixed (checked for colour blindness on the dark surface); cash is grey
const COLOR = {cash: '#8a8a93', stock: '#338ced', crypto: '#e76624', currency: '#00a888', commodity: '#d28e05', index: '#e24d8b'};
const ABOUT = {
  cash: 'Money not in any trade: what a new trade can use',
  stock: 'Shares of companies, and funds (ETFs) that hold many of them',
  crypto: 'Digital coins such as Bitcoin, priced in dollars',
  currency: 'The rate between two kinds of money, such as euros in dollars',
  commodity: 'Futures on goods such as gold, oil or wheat',
  index: 'A basket of stocks followed as one number, such as the S&P 500',
};
const KIND = {start: 'Starting money', deposit: 'Deposit', reset: 'Reset'};
const VIA = {panel: 'Panel', deck: 'Deck', bot: 'Bot'};
const REFRESH_S = 30;

const num = (x, d = 2) => x == null ? '-' : Number(x).toLocaleString(undefined, {minimumFractionDigits: d, maximumFractionDigits: d});
const money = x => x == null ? '-' : (x > 0 ? '+' : '') + num(x);
const pct = x => x == null ? '' : (x > 0 ? '+' : '') + num(x, 2) + '%';
const cls = x => x == null || Math.abs(x) < 0.005 ? '' : x > 0 ? 'up' : 'down';
const price = x => x == null ? '-' : num(x, Math.abs(x) >= 1 ? 2 : Math.abs(x) >= 0.01 ? 4 : 6);
const qty = x => Number(x).toLocaleString(undefined, {maximumFractionDigits: 6});
const when = t => new Date(t * 1000).toLocaleString(undefined, {dateStyle: 'short', timeStyle: 'short'});

function open(el, {api, esc, toast, chart}) {
  const st = {w: null, shown: new Set(), timer: 0, alive: true};
  const $ = s => el.querySelector(s);
  el.innerHTML = `<div class="wl"><div class="fc-msg"><span class="spinner-border spinner-border-sm me-2"></span>Loading…</div></div>`;

  async function load() {
    clearTimeout(st.timer);
    if (!st.alive) return;
    try { st.w = await api('/api/trading/wallet/'); render(); }
    catch (e) {
      if (!st.w) el.innerHTML = `<div class="wl"><div class="fc-msg text-danger"><i class="bi bi-exclamation-triangle me-1"></i>${esc(e.message)}</div></div>`;
      else toast(e.message, true);
    }
    const tick = () => { if (el.offsetParent !== null) load(); else st.timer = setTimeout(tick, REFRESH_S * 1000); };   // only while shown
    st.timer = setTimeout(tick, REFRESH_S * 1000);
  }

  function tile(name, value, tip, extra = '', c = '') {
    return `<div class="wl-tile" title="${esc(tip)}"><span>${name}</span><b class="${c}">${value}</b>${extra}</div>`;
  }

  function render() {
    const w = st.w;
    const held = w.classes.filter(c => c.value > 0);
    const parts = [{k: 'cash', name: 'Cash', value: Math.max(0, w.cash)}, ...held.map(c => ({k: c.k, name: c.name, value: c.value}))];
    const total = parts.reduce((s, p) => s + p.value, 0) || 1;
    const share = v => num(v / total * 100, 1) + '%';
    const any = w.classes.some(c => c.assets.length);
    el.innerHTML = `<div class="wl">
      <div class="wl-hero">
        <div class="wl-total" title="Cash plus what the open trades are worth now"><span>Total value</span>
          <b>${num(w.equity)}</b><small>${esc(w.currency)}</small></div>
        <div class="wl-tiles">
          ${tile('Cash', num(w.cash), ABOUT.cash)}
          ${tile('Invested', num(w.invested), 'What the open trades are worth now: what they cost plus their profit')}
          ${tile('Result', money(w.result), 'Total value minus the money put in', w.result_pct == null ? '' : `<small class="${cls(w.result)}">${pct(w.result_pct)}</small>`, cls(w.result))}
          ${tile('Realised', money(w.realized), 'The profit of the trades already closed: it is in the cash', '', cls(w.realized))}
          ${tile('Open profit', money(w.floating), 'The profit of the open trades if they were closed at the price now', '', cls(w.floating))}
        </div>
      </div>
      <div class="wl-alloc">
        <div class="wl-bar" role="img" aria-label="Where the money is">${parts.filter(p => p.value > 0).map(p =>
          `<i style="flex-grow:${p.value};background:${COLOR[p.k]}" title="${esc(p.name)}: ${num(p.value)} ${esc(w.currency)} (${share(p.value)})"></i>`).join('')}</div>
        <div class="wl-legend">${parts.map(p => `<span title="${esc(ABOUT[p.k])}"><i style="background:${COLOR[p.k]}"></i>${p.name}
          <b>${num(p.value)}</b><small>${share(p.value)}</small></span>`).join('')}</div>
      </div>
      ${check(w)}
      ${any ? w.classes.filter(c => c.assets.length).map(section).join('')
            : `<div class="wl-empty muted"><i class="bi bi-wallet2 me-1"></i>No trades yet. Buy or Sell in Markets: your assets and every buy and sell show here.</div>`}
      <h6 class="fc-h">Money put in</h6>
      <table class="wl-t wl-dep"><thead><tr><th>ID</th><th>Date</th><th></th><th class="r">Amount</th></tr></thead>
        <tbody>${w.deposits.map(d => `<tr><td>${uid(d.uid)}</td><td>${when(d.t)}</td><td>${KIND[d.kind] || esc(d.kind)}</td>
        <td class="r"><b>${num(d.amount)}</b> ${esc(w.currency)}</td></tr>`).join('')}</tbody>
        <tfoot><tr><td colspan="3">Total</td><td class="r"><b>${num(w.deposited)}</b> ${esc(w.currency)}</td></tr></tfoot></table>
      <div class="muted small mt-2"><span>Paper money: nothing here is real. Values in ${esc(w.currency)}; prices in each asset's own currency.</span>
        <span>Updated ${new Date().toLocaleTimeString(undefined, {timeStyle: 'short'})}</span></div>
    </div>`;
    el.querySelectorAll('[data-sym]').forEach(tr => tr.onclick = e => {
      if (e.target.closest('[data-chart]')) return;
      const s = tr.dataset.sym;
      if (st.shown.has(s)) st.shown.delete(s); else st.shown.add(s);
      render();
    });
    el.querySelectorAll('[data-chart]').forEach(b => b.onclick = () => chart(b.dataset.chart));
    el.querySelectorAll('[data-copy]').forEach(b => b.onclick = async e => {
      e.stopPropagation();
      try { await navigator.clipboard.writeText(b.dataset.copy); toast('Transaction ID copied'); } catch (_) { /* no clipboard: the ID is in the tooltip */ }
    });
  }

  // a transaction's UUID: the first 8 characters, the whole of it on hover, copied on click
  const uid = id => id ? `<button type="button" class="wl-id" data-copy="${esc(id)}" title="${esc(id)}">${esc(id.slice(0, 8))}</button>` : '';

  function check(w) {                                 // how the numbers add up, written out
    const c = w.check, cur = esc(w.currency);
    return `<div class="wl-check">
      <div><span>Money put in</span> <b>${num(c.deposited)}</b> <i>+</i> <span>Realised</span> <b class="${cls(c.realized)}">${money(c.realized)}</b>
        <i>+</i> <span>Open profit</span> <b class="${cls(c.floating)}">${money(c.floating)}</b> <i>=</i> <span>Total value</span> <b>${num(c.equity)}</b> <small>${cur}</small></div>
      <div><span>Cash</span> <b>${num(c.cash)}</b> <i>+</i> <span>Invested</span> <b>${num(c.invested)}</b> <i>=</i> <span>Total value</span> <b>${num(c.equity)}</b> <small>${cur}</small></div>
      ${c.ok ? '<div class="wl-ok up"><i class="bi bi-check-circle-fill me-1"></i><span>Every number adds up: the assets\' values make the invested amount, their profits make the result.</span></div>'
             : '<div class="wl-ok down"><i class="bi bi-exclamation-triangle-fill me-1"></i><span>The numbers do not add up right now: a price is missing. They will when it comes back.</span></div>'}
    </div>`;
  }

  function position(a) {
    if (!a.open_trades) return `<span class="muted" title="No open trades: only its history">Closed</span>`;
    if (!a.net) return `<span title="As much bought as sold: the trades cancel out">Even</span>`;
    return a.net > 0 ? `<span class="up" title="Bought: gains when the price rises">Long</span> <b>${qty(a.net)}</b>`
                     : `<span class="down" title="Sold first (short): gains when the price falls">Short</span> <b>${qty(-a.net)}</b>`;
  }

  function section(c) {
    const w = st.w;
    return `<div class="wl-sec">
      <div class="wl-sec-h" title="${esc(ABOUT[c.k])}"><i style="background:${COLOR[c.k]}"></i><b>${c.name}</b>
        <span class="ms-auto wl-sec-n"><span>Value</span> <b>${num(c.value)}</b> <span>Total profit</span> <b class="${cls(c.total)}">${money(c.total)}</b> <small>${esc(w.currency)}</small></span></div>
      <table class="wl-t"><thead><tr><th>Asset</th><th>Position</th>
        <th class="r" title="The average price paid in the open trades (in all its trades when none is open)">Average price</th><th class="r">Price now</th>
        <th class="r" title="What all of this asset's trades cost when they opened (US dollars)">Put in</th>
        <th class="r" title="What closing its trades brought back to the cash (US dollars)">Got back</th>
        <th class="r" title="What its open trades are worth now: their cost plus the open profit (US dollars)">Value now</th>
        <th class="r" title="The open trades' profit now">Open profit</th>
        <th class="r" title="The profit of this asset's closed trades">Realised</th>
        <th class="r" title="Got back plus value now minus put in: everything this asset made or lost">Total profit</th>
        <th class="r" title="Trades opened in this asset">Trades</th><th></th></tr></thead>
      <tbody>${c.assets.map(a => row(a)).join('')}</tbody>
      <tfoot><tr><td colspan="4">Total</td><td class="r">${num(c.put_in)}</td><td class="r">${num(c.got_back)}</td><td class="r">${num(c.value)}</td>
        <td class="r ${cls(c.profit)}">${money(c.profit)}</td><td class="r ${cls(c.realized)}">${money(c.realized)}</td>
        <td class="r ${cls(c.total)}">${money(c.total)}</td><td class="r">${c.assets.reduce((s, a) => s + a.trades, 0)}</td><td></td></tr></tfoot></table></div>`;
  }

  function row(a) {
    const open = st.shown.has(a.symbol), cur = a.cur && a.cur !== 'USD' ? ` <small class="muted">${esc(a.cur)}</small>` : '';
    return `<tr class="wl-row${a.open_trades ? '' : ' wl-past'}${open ? ' on' : ''}" data-sym="${esc(a.symbol)}" title="Show every buy and sell">
        <td><i class="bi bi-chevron-${open ? 'down' : 'right'} me-1 muted"></i><b>${esc(a.symbol)}</b></td>
        <td>${position(a)}</td>
        <td class="r">${a.open_trades ? price(a.avg) + cur : `<span class="muted" title="The average price of all its trades">${price(a.avg_all)}</span>${cur}`}</td><td class="r">${price(a.price)}${a.price == null ? '' : cur}</td>
        <td class="r">${num(a.put_in)}</td><td class="r">${num(a.got_back)}</td>
        <td class="r${a.open_trades ? '' : ' muted'}">${num(a.value)}</td>
        <td class="r ${cls(a.profit)}${a.open_trades ? '' : ' muted'}">${money(a.profit ?? 0)}${a.profit_pct == null ? '' : `<small> ${pct(a.profit_pct)}</small>`}</td>
        <td class="r ${cls(a.realized)}">${money(a.realized)}</td>
        <td class="r ${cls(a.total)}"><b>${money(a.total)}</b></td>
        <td class="r">${a.trades}</td>
        <td class="r"><button type="button" class="mkt-x" data-chart="${esc(a.symbol)}" title="Open its chart"><i class="bi bi-graph-up"></i></button></td></tr>
      ${open ? `<tr class="wl-hist"><td colspan="12">${history(a)}</td></tr>` : ''}`;
  }

  function history(a) {
    const cur = a.cur || 'USD';
    return `<div class="wl-hsum"><span>Bought</span> <b>${qty(a.bought)}</b> <span>Sold</span> <b>${qty(a.sold)}</b>
        <span>Closed trades</span> <b>${a.closed}</b> <span>Won</span> <b>${a.won}</b></div>
      <table class="wl-t"><thead><tr><th title="The transaction's own ID (UUID): click to copy">ID</th><th>Date</th><th>Action</th><th class="r">Volume</th>
        <th class="r">Price <small>${esc(cur)}</small></th>
        <th class="r" title="Opening: what it cost. Closing: what came back to the cash">Value <small>${esc(st.w.currency)}</small></th>
        <th class="r">Profit</th><th>From</th><th>Note</th></tr></thead>
      <tbody>${a.events.map(e => `<tr><td>${uid(e.uid)}</td><td>${when(e.t)}</td>
        <td><span class="wl-act ${e.act === 'Buy' ? 'up' : 'down'}">${e.act}</span> <small class="muted" title="${esc('Trade ' + e.trade)}">${e.open ? 'Opened' : 'Closed'}</small></td>
        <td class="r">${qty(e.qty)}</td><td class="r">${price(e.price)}</td><td class="r">${num(e.usd)}</td>
        <td class="r ${cls(e.profit)}">${e.open ? '' : money(e.profit)}</td>
        <td>${VIA[e.via] || esc(e.via || '')}</td>
        <td>${!e.open && e.why && e.why !== 'Closed' ? `<span class="mkt-tag">${esc(e.why)}</span>` : ''}</td></tr>`).join('')}</tbody>
      <tfoot><tr><td colspan="6">Realised</td><td class="r ${cls(a.realized)}">${money(a.realized)}</td><td colspan="2"></td></tr></tfoot></table>`;
  }

  load();
  return {
    resume() { load(); },
    close() { st.alive = false; clearTimeout(st.timer); },
  };
}
root.Wallet = {open};
})(typeof window !== 'undefined' ? window : globalThis);
