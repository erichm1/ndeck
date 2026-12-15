/* The Bot window of the Markets tab (deck/bot.py): a bot that buys and sells on the paper account by itself,
   from the stocks' forecasts confirmed by the trend, until it is turned off. Its switch, what it thinks of
   each symbol now, its open trades and result, its settings and its log. All paper money.
   TradingBot.open(el, {api, esc, toast, ask, symbols, chart}) fills el and refreshes it while it is shown. */
(function (root) {
'use strict';
const REFRESH_S = 15;
const ACT = {buy: 'Buy', sell: 'Sell', close: 'Close', hold: 'Hold', wait: 'Wait', on: 'Turned on', off: 'Turned off', skip: 'Skipped'};
const NOTE = {
  forecast_trend_up: 'The forecast gives a rise a good chance and the trend is up',
  forecast_trend_down: 'The forecast gives a fall a good chance and the trend is down',
  leans_up: 'Always in the market: the forecast leans up',
  leans_down: 'Always in the market: the forecast leans down',
  still_good: 'Its reasons still hold',
  forecast_turned: 'The forecast turned against it',
  trend_turned: 'The trend turned against it',
  time_out: "The forecast's horizon has passed",
  stop_loss: 'Stop loss reached',
  take_profit: 'Take profit reached',
  stop_out: 'Stop out: the margin ran low',
  no_forecast: 'No forecast for this horizon',
  building: 'Building the forecast (a minute or two)',
  forecast_error: 'The forecast failed: open it in Forecast to see why',
  no_prices: 'No prices right now',
  low_skill: "The forecast's skill is under the one you chose",
  trend_not_up: 'A rise is likely, but the trend is not up',
  trend_not_down: 'A fall is likely, but the trend is not down',
  overbought: 'Overbought (RSI over 75): waiting for a dip',
  oversold: 'Oversold (RSI under 25): waiting for a bounce',
  no_short: 'A fall is likely, but selling short is off',
  no_edge: 'No clear edge: the chance is close to 50%',
  yours: 'You hold it yourself: the bot leaves it alone',
  market_closed: 'The market is closed: waiting for it to open',
  cooldown: 'A trade here closed a few hours ago: waiting',
  max_positions: 'The most positions allowed are open',
  no_money: 'Not enough free money for a trade',
  refused: 'The order was refused',
  by_you: 'Turned off by you',
  loss_limit: 'Loss limit reached: turned off and closed its trades',
  learned_skip: 'What it learned gives this trade too small a chance to win',
};
const SKILL = {none: 'None', weak: 'Weak', some: 'Some'};
const TREND = {'1': 'Up', '-1': 'Down', '0': 'Sideways'};
const HORIZONS = [['1w', '1 week'], ['1m', '1 month'], ['3m', '3 months']];
const SKILLS = [['none', 'Any forecast'], ['weak', 'Weak skill or better'], ['some', 'Some skill']];
const PACES = [['careful', 'Careful: the daily trend'], ['active', 'Active: the hourly trend, more trades'], ['always', 'Always in the market']];
const ROUNDS = [[1, 'Every minute'], [5, 'Every 5 minutes'], [15, 'Every 15 minutes']];

const num = (x, d = 2) => x == null ? '-' : Number(x).toLocaleString(undefined, {minimumFractionDigits: d, maximumFractionDigits: d});
const money = x => x == null ? '-' : (x > 0 ? '+' : '') + num(x);
const cls = x => x == null || Math.abs(x) < 0.005 ? '' : x > 0 ? 'up' : 'down';
const price = x => x == null ? '-' : num(x, Math.abs(x) >= 1 ? 2 : Math.abs(x) >= 0.01 ? 4 : 6);
const qty = x => Number(x).toLocaleString(undefined, {maximumFractionDigits: 6});
const when = t => t ? new Date(t * 1000).toLocaleString(undefined, {dateStyle: 'short', timeStyle: 'short'}) : '-';
const actCls = a => a === 'buy' ? 'up' : a === 'sell' ? 'down' : a === 'close' || a === 'off' ? 'bot-warn' : a === 'on' ? 'up' : 'muted';

function open(el, {api, esc, toast, ask, symbols, chart}) {
  const st = {b: null, timer: 0, alive: true, editing: false};
  const $ = s => el.querySelector(s);
  el.innerHTML = `<div class="bot"><div class="fc-msg"><span class="spinner-border spinner-border-sm me-2"></span>Loading…</div></div>`;

  async function load() {
    clearTimeout(st.timer);
    if (!st.alive) return;
    try { st.b = await api('/api/trading/bot/'); render(); }
    catch (e) {
      if (!st.b) el.innerHTML = `<div class="bot"><div class="fc-msg text-danger"><i class="bi bi-exclamation-triangle me-1"></i>${esc(e.message)}</div></div>`;
      else toast(e.message, true);
    }
    st.timer = setTimeout(load, REFRESH_S * 1000);
  }

  function reasonHtml(note, data) {
    let extra = '';
    if (data && data.error) extra = ` <span class="muted">${esc(data.error)}</span>`;
    return `<span>${NOTE[note] || esc(note || '')}</span>${extra}`;
  }

  function stateRows(b) {
    const syms = b.symbols.length ? b.symbols : [];
    if (!syms.length) return '<div class="muted small">Choose the symbols the bot may trade, in the settings below.</div>';
    return `<table class="wl-t"><thead><tr><th>Symbol</th><th class="r" title="The forecast's chance that the price is higher at the end of the horizon">Chance of a rise</th>
        <th title="How well the model did in its walk-forward test">Skill</th><th title="The price and SMA 20 against SMA 50, daily">Trend</th><th class="r">RSI</th>
        <th>Decision</th><th>Why</th></tr></thead><tbody>
      ${syms.map(s => {
        const x = b.state[s] || {};
        return `<tr><td><button type="button" class="mkt-al-sym" data-open="${esc(s)}">${esc(s)}</button></td>
          <td class="r ${x.p_up == null ? '' : x.p_up >= 0.5 ? 'up' : 'down'}">${x.p_up == null ? '-' : num(x.p_up * 100, 1) + '%'}</td>
          <td>${x.skill ? SKILL[x.skill] || esc(x.skill) : '-'}</td>
          <td class="${x.trend > 0 ? 'up' : x.trend < 0 ? 'down' : ''}">${x.trend == null ? '-' : TREND[String(x.trend)]} <small class="muted">${esc(x.chart || '')}</small></td>
          <td class="r">${x.rsi == null ? '-' : num(x.rsi, 0)}</td>
          <td class="${actCls(x.act)}"><b>${x.act ? ACT[x.act] || esc(x.act) : '-'}</b></td>
          <td class="small">${x.note ? reasonHtml(x.note, x) : '<span class="muted">Waiting for the first round</span>'}${
            x.p_win != null ? ` · <span class="muted">${`Learned chance to win: ${num(x.p_win * 100, 0)}%`}</span>` : ''}</td></tr>`;
      }).join('')}</tbody></table>`;
  }

  function openRows(b) {
    if (!b.open.length) return '<div class="muted small">No open trades.</div>';
    return `<table class="wl-t"><thead><tr><th>Symbol</th><th>Side</th><th class="r">Volume</th><th class="r">Entry</th>
        <th class="r">Stop loss</th><th class="r">Take profit</th><th class="r">Price now</th><th class="r">Profit</th><th>Opened</th></tr></thead><tbody>
      ${b.open.map(t => `<tr><td><button type="button" class="mkt-al-sym" data-open="${esc(t.symbol)}">${esc(t.symbol)}</button></td>
        <td class="${t.side > 0 ? 'up' : 'down'}">${t.side > 0 ? 'Buy' : 'Sell'}</td><td class="r">${qty(t.qty)}</td>
        <td class="r">${price(t.entry)}</td><td class="r">${price(t.sl)}</td><td class="r">${price(t.tp)}</td>
        <td class="r">${price(t.price)}</td><td class="r ${cls(t.profit)}">${money(t.profit)}</td><td class="muted">${when(t.t)}</td></tr>`).join('')}
      </tbody></table>`;
  }

  // every trade the bot opened and closed, newest first (deck/bot.py status: history)
  const CLOSED_BY = {'Bot signal': 'The forecast or the trend turned against it', 'Bot time out': "The forecast's horizon has passed",
                     'Bot stopped': 'Closed when the bot was turned off', 'Loss limit': 'Loss limit reached: turned off and closed its trades',
                     'Stop loss': 'Stop loss reached', 'Take profit': 'Take profit reached', 'Stop out': 'Stop out: the margin ran low',
                     'Closed': 'Closed by you', 'Reset': 'The account was reset'};
  function historyRows(b) {
    const h = b.history || [];
    if (!h.length) return '<div class="muted small">No closed trades yet.</div>';
    return `<div class="bot-hist"><table class="wl-t"><thead><tr><th>Opened</th><th>Closed</th><th>Symbol</th><th>Side</th><th class="r">Volume</th>
        <th class="r">Entry</th><th class="r">Exit</th><th class="r">Profit</th><th>Why it closed</th></tr></thead><tbody>
      ${h.map(t => `<tr><td class="muted">${when(t.opened)}</td><td class="muted">${when(t.closed)}</td>
        <td><button type="button" class="mkt-al-sym" data-open="${esc(t.symbol)}">${esc(t.symbol)}</button></td>
        <td class="${t.side > 0 ? 'up' : 'down'}">${t.side > 0 ? 'Buy' : 'Sell'}</td><td class="r">${qty(t.qty)}</td>
        <td class="r">${price(t.entry)}</td><td class="r">${price(t.exit)}</td><td class="r ${cls(t.profit)}">${money(t.profit)}</td>
        <td class="small"><span>${CLOSED_BY[t.why] || esc(t.why || '')}</span></td></tr>`).join('')}
      </tbody></table></div>`;
  }

  // what it learned from the forecasts' own test days (forecast/learn.py): the filter against the rule, judged on
  // days it never saw, what weighs most, and each symbol's calibration
  function learnedHtml(b) {
    const L = b.learned || {}, F = L.filter;
    const pct = x => x == null ? '-' : `${num(x * 100, 1)}%`, r = x => x == null ? '-' : (x > 0 ? '+' : '') + num(x, 3);
    const row = (name, s) => `<tr><td>${name}</td><td class="r">${s.trades}</td><td class="r">${pct(s.won)}</td>
      <td class="r ${cls(s.avg_r)}">${r(s.avg_r)}</td><td class="r ${cls(s.total_r)}">${s.total_r == null ? '-' : num(s.total_r, 1)}</td>
      <td class="r">${s.profit_factor == null ? '-' : num(s.profit_factor, 2)}</td></tr>`;
    let html = '';
    if (!F) html = '<div class="muted small">Nothing learned yet: it learns from the forecasts of the stocks you open in Forecast, after their next build.</div>';
    else {
      html = `<p class="small mb-1">${F.use
          ? `<span class="up"><b>It did better than the rule on days it never saw.</b></span> <span>${`With the switch on, a trade needs a learned chance to win of ${num(F.threshold * 100, 0)}% or more.`}</span>`
          : '<b>It did not do better than the rule on days it never saw:</b> <span>the bot ignores it, even with the switch on.</span>'}</p>
        <table class="wl-t bot-learn"><thead><tr><th><span>${`Test: ${F.cut} to ${F.to}`}</span></th><th class="r">Trades</th><th class="r">Won</th>
          <th class="r" title="The average result of a trade, in units of its risk (the distance to its stop loss)">Average (R)</th><th class="r">Total (R)</th>
          <th class="r" title="What the winners made over what the losers lost">Profit factor</th></tr></thead><tbody>
          ${row('The bot\'s rule', F.test.rule)}${row('The rule with what it learned', F.test.filtered)}</tbody></table>
        <p class="muted small mt-1"><span>${`Learned from ${F.train_rows} replayed trades of ${F.stocks} stocks, ${F.from} to ${F.cut}; judged on ${F.test_rows} more it never saw.`}</span>
          ${L.daily ? '' : ' <span class="bot-warn">The Active pace trades hourly charts: the filter is not used there.</span>'}</p>
        <div class="bot-weights"><span class="muted small">What weighs most:</span> ${F.weights.slice(0, 5).map(w =>
          `<span class="bot-w ${w.w > 0 ? 'up' : 'down'}" title="${w.w > 0 ? 'More of it: more often a win' : 'More of it: less often a win'}"><span>${esc(w.name)}</span> ${w.w > 0 ? '+' : '−'}</span>`).join('')}</div>`;
    }
    const cal = L.calibration || [];
    if (cal.length) html += `<div class="mkt-ptip-k mt-2">The forecasts' chances, calibrated</div>
      <table class="wl-t"><thead><tr><th>Symbol</th><th>Calibration</th><th class="r" title="Brier score on the days it never saw: lower is better">Raw</th>
        <th class="r">History's rate</th><th class="r">Calibrated</th></tr></thead><tbody>
      ${cal.map(c => `<tr><td><b>${esc(c.symbol)}</b></td><td>${c.reversed ? '<span class="bot-warn">Used, reversed</span>'
          : c.use ? '<span class="up">Used</span>' : '<span class="muted">Not used: no better</span>'}</td>
        <td class="r">${num(c.brier.raw, 4)}</td><td class="r">${num(c.brier.base, 4)}</td><td class="r ${c.use ? 'up' : ''}">${num(c.brier.calibrated, 4)}</td></tr>`).join('')}
      </tbody></table>
      <p class="muted small mt-1">Reversed: the forecast was right less often than a coin, steadily, so its chance is turned around. A calibration is used only when it beat both the raw chance and history's own rate on the last 40% of the test days.</p>`;
    return html + '<p class="muted small">Past results, on paper: they say how it would have done, not how it will.</p>';
  }

  function logRows(b) {
    if (!b.log.length) return '<div class="muted small">Nothing yet.</div>';
    const detail = x => {
      const d = x.data || {};
      if (x.act === 'buy' || x.act === 'sell')
        return `${qty(d.qty)} @ ${price(d.price)} · SL ${price(d.sl)} · TP ${price(d.tp)} · <span>${`Chance of a rise: ${num(d.p_up * 100, 1)}%`}</span>`;
      if (x.act === 'close' || (x.act === 'off' && d.closed)) return `<span class="${cls(d.profit)}">${money(d.profit)} USD</span>`;
      if (x.act === 'on') return `<span>${`Equity: ${num(d.equity)} USD`}</span>`;
      return d.error ? esc(d.error) : '';
    };
    return `<table class="wl-t"><thead><tr><th>When</th><th>Symbol</th><th>Action</th><th>Why</th><th>Details</th></tr></thead><tbody>
      ${b.log.map(x => `<tr><td class="muted">${when(x.at)}</td><td><b>${esc(x.symbol || '')}</b></td>
        <td class="${actCls(x.act)}"><b>${ACT[x.act] || esc(x.act)}</b></td><td class="small"><span>${NOTE[x.note] || esc(x.note || '')}</span></td>
        <td class="small">${detail(x)}</td></tr>`).join('')}</tbody></table>`;
  }

  function settingsHtml(b) {
    const pool = [...new Set([...b.symbols, ...(symbols() || [])])];
    const lim = b.limits;
    const numIn = (name, val, [lo, hi], step, label, help) => `<label class="bot-f"><span>${label}</span>
        <input type="number" class="form-control form-control-sm" name="${name}" value="${val}" min="${lo}" max="${hi}" step="${step}" required>
        <small class="muted">${help}</small></label>`;
    const sel = (name, list, val, label, help) => `<label class="bot-f"><span>${label}</span><select class="form-select form-select-sm" name="${name}">
        ${list.map(([v, n]) => `<option value="${v}" ${String(val) === String(v) ? 'selected' : ''}>${n}</option>`).join('')}</select>
        <small class="muted">${help}</small></label>`;
    return `<form class="bot-set" id="botSet">
      <div class="bot-f bot-syms"><span>Symbols it may trade <small class="muted">(${b.max_symbols} at most, from Market Watch)</small></span>
        <div>${pool.map(s => `<label class="bot-sym"><input type="checkbox" name="sym" value="${esc(s)}" ${b.symbols.includes(s) ? 'checked' : ''}> ${esc(s)}</label>`).join('') || '<span class="muted small">Add symbols to Market Watch first.</span>'}</div></div>
      ${sel('pace', PACES, b.pace, 'Pace', 'Careful waits for the forecast and the daily trend to agree. Active reads the hourly chart: closer stops, more and shorter trades. Always in the market follows the forecast alone, with no trend filter: the most trades, on weaker signals.')}
      ${sel('round_min', ROUNDS, b.round_min, 'Check every', 'How often it looks at the prices. The forecasts themselves train again every 6 hours.')}
      <label class="bot-f"><span>Forecast horizon</span><select class="form-select form-select-sm" name="horizon">
        ${HORIZONS.map(([v, n]) => `<option value="${v}" ${b.horizon === v ? 'selected' : ''}>${n}</option>`).join('')}</select>
        <small class="muted">Which forecast it follows; a trade is closed once this time has passed.</small></label>
      ${numIn('min_chance', Math.round(b.min_chance * 100), [Math.round(lim.min_chance[0] * 100), Math.round(lim.min_chance[1] * 100)], 1, 'Chance needed (%)', 'Buy when the chance of a rise is at least this; sell short when the chance of a fall is.')}
      <label class="bot-f"><span>Forecast skill needed</span><select class="form-select form-select-sm" name="min_skill">
        ${SKILLS.map(([v, n]) => `<option value="${v}" ${b.min_skill === v ? 'selected' : ''}>${n}</option>`).join('')}</select>
        <small class="muted">A forecast with no skill gives history's own rate of rises.</small></label>
      ${numIn('risk_pct', b.risk_pct, lim.risk_pct, 0.1, 'Risk per trade (% of equity)', 'What a trade loses if its stop loss is hit.')}
      ${numIn('max_alloc_pct', b.max_alloc_pct, lim.max_alloc_pct, 1, 'Most in one symbol (% of equity)', 'A cap on the size of each trade.')}
      ${numIn('max_positions', b.max_positions, lim.max_positions, 1, 'Open positions at most', 'The strongest signals go first.')}
      ${numIn('loss_limit_pct', b.loss_limit_pct, lim.loss_limit_pct, 1, 'Loss limit (% of equity)', 'It turns itself off and closes its trades after losing this much since it was turned on.')}
      <label class="bot-f bot-chk"><input type="checkbox" name="allow_short" ${b.allow_short ? 'checked' : ''}> <span>Sell short when a fall is likely</span></label>
      <label class="bot-f bot-chk"><input type="checkbox" name="learn" ${b.learn ? 'checked' : ''}> <span>Use what it learned</span>
        <small class="muted">A buy or sell waits when the chance to win it learned from past forecasts is under its threshold. Daily charts only (Careful, Always in the market), and only while it did better than the rule on days it never saw.</small></label>
      <div class="bot-actions"><button class="btn btn-sm btn-ghost" type="submit"><i class="bi bi-check2 me-1"></i>Save settings</button></div>
    </form>`;
  }

  function render() {
    const b = st.b, r = b.result, since = b.on && b.start_equity != null && b.equity != null ? b.equity - b.start_equity : null;
    const keepForm = st.editing && $('#botSet');
    const formHtml = keepForm ? null : settingsHtml(b);
    const old = keepForm ? $('#botSet') : null;
    el.innerHTML = `<div class="bot">
      <div class="bot-head ${b.on ? 'is-on' : ''}">
        <div class="bot-state"><span class="bot-dot"></span><div><b>${b.on ? 'The bot is trading' : 'The bot is off'}</b>
          <small class="muted">${b.on ? `<span>${`On since ${when(b.started)}`}</span> · <span>${`Next round: ${when(b.next_run)}`}</span>` : '<span>Turn it on to let it buy and sell by itself.</span>'}</small></div></div>
        <div class="bot-switch">${b.on
          ? `<button type="button" class="btn btn-sm btn-ghost" data-off="0"><i class="bi bi-pause-circle me-1"></i>Turn off</button>
             <button type="button" class="btn btn-sm btn-ghost text-danger" data-off="1"><i class="bi bi-stop-circle me-1"></i>Turn off and close its trades</button>`
          : `<button type="button" class="btn btn-sm btn-acc" data-on><i class="bi bi-robot me-1"></i>Turn on</button>`}</div>
      </div>
      ${b.error ? `<div class="bot-err"><i class="bi bi-exclamation-triangle me-1"></i><span>The last round failed:</span> ${esc(b.error)}</div>` : ''}
      <div class="wl-hero bot-hero">
        <div><small>Bot result</small><b class="${cls(r.total)}">${money(r.total)}</b><span class="muted">USD</span>
          <span class="bot-split">All its trades, every time it ran</span></div>
        <div><small>Realised</small><b class="${cls(r.realized)}">${money(r.realized)}</b></div>
        <div><small>Open profit</small><b class="${cls(r.floating)}">${money(r.floating)}</b></div>
        <div><small>Closed trades</small><b>${r.closed}</b><span class="muted">${`Won ${r.won}`}</span></div>
        <div><small>Account since it was turned on</small><b class="${cls(since)}">${since == null ? '-' : money(since)}</b>
          ${b.since ? `<span class="bot-split"><span>${`The bot: ${money(b.since.bot)}`}</span> · <span>${`Your trades: ${money(b.since.you)}`}</span>${
            b.since.deposits ? ` · <span>${`Deposits: ${money(b.since.deposits)}`}</span>` : ''}</span>` : ''}</div>
      </div>
      <h6 class="fc-h">What it thinks now <small class="muted">${b.last_run ? `<span>${`Last round: ${when(b.last_run)}`}</span>` : ''}</small></h6>
      ${stateRows(b)}
      <h6 class="fc-h">Its open trades</h6>
      ${openRows(b)}
      <h6 class="fc-h">Its trade history <small class="muted">${(b.history || []).length ? `<span>${`Closed trades: ${r.closed}`}</span> · <span>${`Won ${r.won}`}</span> · <span class="${cls(r.realized)}">${`Realised: ${money(r.realized)} USD`}</span>` : ''}</small></h6>
      ${historyRows(b)}
      <h6 class="fc-h">What it learned <small class="muted">from the forecasts' test days</small></h6>
      ${learnedHtml(b)}
      <h6 class="fc-h">Settings <small class="muted">You can change them while it runs.</small></h6>
      <div id="botSetHost">${formHtml || ''}</div>
      <details class="bot-how"><summary>How it decides</summary>
        <p>It starts as soon as it is turned on. Then, every round (every minute at first), it reads each symbol's forecast (the chance that the price is higher at the end of the horizon) and the chart of its pace.</p>
        <ul><li>Careful: it buys when the chance of a rise is at least the chance you set, the trend is up (the price and SMA 20 above SMA 50, daily) and the RSI is under 75. It sells short (if allowed) when the chance of a fall is that high and the trend is down.</li>
          <li>Active: the same on the hourly chart, with closer stops: more and shorter trades.</li>
          <li>Always in the market: it buys whenever the chance of a rise is over 50%, and sells short (if allowed) when it is under, with no trend filter.</li>
          <li>Each trade gets a stop loss 2 ATR away and a take profit 3 ATR away. Its size risks the share of the equity you set.</li>
          <li>It closes a trade when the forecast or the trend turns against it (always in the market: when the forecast crosses 50%), or when the horizon has passed.</li>
          <li>No new trades while a market is closed. Symbols you trade yourself are left alone.</li></ul>
        <p class="muted">The forecasts are right only a little more often than a coin, and sometimes not even that: the skill column says how they did in their test. It is paper money: nothing is really bought or sold.</p>
      </details>
      <h6 class="fc-h">Log</h6>
      ${logRows(b)}
    </div>`;
    if (old) $('#botSetHost').append(old);
    wire();
  }

  function formData() {
    const f = $('#botSet');
    return {symbols: [...f.querySelectorAll('[name=sym]:checked')].map(x => x.value), horizon: f.horizon.value,
            min_chance: +f.min_chance.value / 100, min_skill: f.min_skill.value, risk_pct: +f.risk_pct.value,
            max_alloc_pct: +f.max_alloc_pct.value, max_positions: +f.max_positions.value, loss_limit_pct: +f.loss_limit_pct.value,
            allow_short: f.allow_short.checked, pace: f.pace.value, round_min: +f.round_min.value, learn: f.learn.checked};
  }

  function wire() {
    const f = $('#botSet');
    if (f) {
      f.oninput = () => { st.editing = true; };
      f.onsubmit = async e => {
        e.preventDefault();
        try { st.b = await api('/api/trading/bot/', {method: 'POST', json: formData()}); st.editing = false; render(); toast('Settings saved'); }
        catch (err) { toast(err.message, true); }
      };
    }
    const on = $('[data-on]');
    if (on) on.onclick = async () => {
      if (!$('#botSet').querySelector('[name=sym]:checked')) { toast('Choose the symbols the bot may trade', true); return; }
      const ok = await ask('Turn the bot on?\n\nIt starts now and keeps buying and selling on the paper account by itself until you turn it off. It keeps trading while this page is closed, as long as NUI.os runs.\n\nIt is paper money: nothing is really bought or sold.', {ok: 'Turn on'});
      if (!ok) return;
      on.disabled = true;                              // the first round runs now: prices and forecasts take a few seconds
      on.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span><span>Starting: the first round…</span>';
      try {
        st.b = await api('/api/trading/bot/', {method: 'POST', json: {...formData(), on: true}}); st.editing = false; render();
        const n = st.b.open.length;
        toast(n ? `The bot is on: ${n} open trades` : 'The bot is on: no trade yet, see why in What it thinks now');
        root.dispatchEvent(new CustomEvent('ndeck-bot'));
      } catch (err) { toast(err.message, true); render(); }
    };
    el.querySelectorAll('[data-off]').forEach(btn => btn.onclick = async () => {
      const closeAll = btn.dataset.off === '1';
      if (closeAll && !await ask('Turn the bot off and close its open trades at the price now?', {ok: 'Turn off and close', danger: true})) return;
      try {
        await api('/api/trading/bot/stop/', {method: 'POST', json: {close: closeAll}});
        toast(closeAll ? 'The bot is off and its trades are closed' : 'The bot is off: its trades stay open with their stops');
        root.dispatchEvent(new CustomEvent('ndeck-bot'));
        load();
      } catch (err) { toast(err.message, true); }
    });
    el.querySelectorAll('[data-open]').forEach(b => b.onclick = () => chart(b.dataset.open));
  }

  load();
  return {
    close() { st.alive = false; clearTimeout(st.timer); },
    resume() { st.alive = true; load(); },
  };
}

root.TradingBot = {open, NOTE, ACT};   // the words, for the Trade tab's Bot orders (markets.js)
})(window);
