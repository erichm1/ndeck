/* The News section of the Markets tab, under the chart window: the headlines of the symbols in Market
   Watch, newest first. Each headline is tagged with the stocks it is about and how much each one moved
   after it: since it came out, by the close of that session, or against the S&P 500 (what the whole
   market did taken out). What came after the news, not proof the news caused it.
   NewsFeed.mount(el, {api, esc, symbols, open}): symbols() is Market Watch's list, open(sym) charts one. */
(function (root) {
'use strict';
const STORE = 'ndeck-news';
const REFRESH_S = 120;
const MEASURES = [
  ['session', 'That session', 'How much the stock moved from the headline to the close of the session it came out in (the next one if the market was closed)'],
  ['since', 'Since then', 'How much the stock moved from the headline to now'],
  ['vs_market', 'Vs S&P 500', 'The move since the headline minus the S&P 500\'s in the same time: what the whole market did is taken out'],
];
const MOODS = [['all', 'All'], ['Positive', 'Positive'], ['Negative', 'Negative']];
const num = (x, d = 2) => Number(x).toLocaleString(undefined, {minimumFractionDigits: d, maximumFractionDigits: d});
const pct = x => x == null ? '-' : (x > 0 ? '+' : '') + num(x) + '%';

function ago(t) {
  const s = Math.max(0, Date.now() / 1000 - t);
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))} min`;
  if (s < 86400) return `${Math.round(s / 3600)} h`;
  return `${Math.round(s / 86400)} d`;
}

function mount(el, {api, esc, symbols, open}) {
  const saved = JSON.parse(localStorage.getItem(STORE) || '{}');
  const st = {data: null, sym: 'all', mood: 'all', measure: saved.measure || 'session', named: saved.named !== false,   // on at first: a stock's feed also carries general market news
              list: '', timer: 0, watchT: 0, busy: false, err: ''};
  const save = () => localStorage.setItem(STORE, JSON.stringify({measure: st.measure, named: st.named}));
  const $ = s => el.querySelector(s), $$ = s => el.querySelectorAll(s);
  const visible = () => !document.hidden && el.offsetParent !== null;

  el.innerHTML = `<div class="nf-h">
      <div class="nf-title"><i class="bi bi-newspaper me-2"></i><b>News</b>
        <span class="muted small ms-2">The headlines of your Market Watch, and how each stock moved after them</span></div>
      <div class="nf-tools">
        <div class="mkt-grp" id="nfMeasure">${MEASURES.map(([k, n, tip]) => `<button type="button" data-m="${k}" title="${esc(tip)}">${n}</button>`).join('')}</div>
        <div class="mkt-grp" id="nfMood">${MOODS.map(([k, n]) => `<button type="button" data-mood="${k}">${n}</button>`).join('')}</div>
        <label class="nf-check" title="Hide headlines that come from a stock's news feed but do not name it"><input type="checkbox" id="nfNamed"> Only headlines that name the stock</label>
        <button type="button" class="btn btn-sm btn-ghost" id="nfRefresh" title="Read the news again"><i class="bi bi-arrow-repeat"></i></button>
      </div></div>
    <div class="nf-syms" id="nfSyms"></div>
    <div class="nf-list" id="nfList"><div class="muted p-3"><span class="spinner-border spinner-border-sm me-2"></span>Loading…</div></div>
    <div class="nf-foot muted small"><span>What came after the news, not proof the news caused it: prices also move with the market, other news and chance.</span>
      <span id="nfAt"></span></div>`;

  $('#nfMeasure').onclick = e => { const b = e.target.closest('[data-m]'); if (b) { st.measure = b.dataset.m; save(); render(); } };
  $('#nfMood').onclick = e => { const b = e.target.closest('[data-mood]'); if (b) { st.mood = b.dataset.mood; render(); } };
  $('#nfNamed').checked = st.named;
  $('#nfNamed').onchange = () => { st.named = $('#nfNamed').checked; save(); render(); };
  $('#nfRefresh').onclick = () => load(true);
  $('#nfSyms').onclick = e => { const b = e.target.closest('[data-s]'); if (b) { st.sym = b.dataset.s; render(); } };
  $('#nfList').onclick = e => { const b = e.target.closest('[data-open]'); if (b) open(b.dataset.open); };

  async function load(force = false) {
    clearTimeout(st.timer);
    const list = symbols().slice(0, 12);
    st.list = list.join(',');
    if (!list.length) { st.data = null; st.err = ''; render(); return; }
    if (!force && !visible()) { st.timer = setTimeout(load, 5000); return; }
    st.busy = true; $('#nfRefresh').disabled = true;
    try { st.data = await api(`/api/forecast/feed/?symbols=${encodeURIComponent(st.list)}`); st.err = ''; }
    catch (e) { st.err = e.message; }
    st.busy = false; $('#nfRefresh').disabled = false;
    if (st.sym !== 'all' && !list.includes(st.sym)) st.sym = 'all';
    render();
    st.timer = setTimeout(load, REFRESH_S * 1000);
  }

  function chip(t, item) {
    const v = t[st.measure];
    const dir = v == null || Math.abs(v) < 0.005 ? 'flat' : v > 0 ? 'up' : 'down';
    const icon = dir === 'up' ? 'bi-caret-up-fill' : dir === 'down' ? 'bi-caret-down-fill' : 'bi-dash';
    const lines = [`${t.symbol} since then: ${pct(t.since)}`,
                   t.session == null ? 'No trading since it came out' : `${t.symbol} by the close of that session: ${pct(t.session)}`,
                   t.vs_market == null ? '' : `Against the S&P 500: ${pct(t.vs_market)}`,
                   t.named ? '' : `From ${t.symbol}'s news feed: the headline does not name it`,
                   'Click to open its chart'].filter(Boolean);
    return `<button type="button" class="nf-tag ${dir}${t.named ? '' : ' feed'}" data-open="${esc(t.symbol)}">
      <i class="bi ${icon}"></i><b>${esc(t.symbol)}</b><span>${v == null ? '-' : pct(v)}</span>
      <span class="nf-pop">${lines.map(l => `<span>${esc(l)}</span>`).join('')}</span></button>`;
  }

  function render() {
    $$('#nfMeasure [data-m]').forEach(b => b.classList.toggle('on', b.dataset.m === st.measure));
    $$('#nfMood [data-mood]').forEach(b => b.classList.toggle('on', b.dataset.mood === st.mood));
    const d = st.data;
    if (!st.list) { $('#nfSyms').innerHTML = ''; $('#nfList').innerHTML = '<div class="muted p-3">Add symbols to Market Watch to see their news here.</div>'; return; }
    if (!d) { if (st.err) $('#nfList').innerHTML = `<div class="text-danger p-3"><i class="bi bi-exclamation-triangle me-1"></i>${esc(st.err)}</div>`; return; }
    const shown = it => it.tags.filter(t => !st.named || t.named);          // the counts follow the switch
    const total = d.items.filter(it => shown(it).length).length;
    const count = sym => d.items.filter(it => shown(it).some(t => t.symbol === sym)).length;
    $('#nfSyms').innerHTML = `<button type="button" data-s="all" class="mkt-chip${st.sym === 'all' ? ' on' : ''}">All <small>${total}</small></button>` +
      d.symbols.map(s => `<button type="button" data-s="${esc(s.symbol)}" class="mkt-chip${st.sym === s.symbol ? ' on' : ''}" title="${esc(s.name)}">
        ${esc(s.symbol)} <small>${count(s.symbol)}</small>${s.mood && s.mood !== 'Neutral' ? ` <span class="nf-dot ${s.mood === 'Positive' ? 'up' : 'down'}" title="${s.mood}"></span>` : ''}</button>`).join('');
    const items = d.items.filter(it => {
      const tags = shown(it);
      if (!tags.length) return false;
      if (st.sym !== 'all' && !tags.some(t => t.symbol === st.sym)) return false;
      return st.mood === 'all' || it.mood === st.mood;
    });
    $('#nfList').innerHTML = items.map(it => {
      const tags = shown(it);
      const when = it.t ? new Date(it.t * 1000).toLocaleString(undefined, {dateStyle: 'medium', timeStyle: 'short'}) : '';
      return `<div class="nf-item">
        <div class="nf-when" title="${esc(when)}">${it.t ? ago(it.t) : ''}</div>
        <div class="nf-body">
          <a href="${esc(it.link)}" target="_blank" rel="noopener noreferrer" class="nf-link">${esc(it.title)}</a>
          <div class="nf-meta"><span class="nf-mood ${it.mood === 'Positive' ? 'up' : it.mood === 'Negative' ? 'down' : ''}" title="The tone of the headline's words: a hint, not a verdict">${it.mood}</span>
            ${it.source ? `<span class="muted">${esc(it.source)}</span>` : ''}</div>
        </div>
        <div class="nf-tags">${tags.map(t => chip(t, it)).join('')}</div></div>`;
    }).join('') || '<div class="muted p-3">No headlines match.</div>';
    $('#nfAt').innerHTML = d.at ? `Updated ${new Date(d.at * 1000).toLocaleTimeString(undefined, {timeStyle: 'short'})}` : '';
  }

  function follow() {                                 // Market Watch changed: read the news of the new list
    clearTimeout(st.watchT);
    if (symbols().slice(0, 12).join(',') !== st.list && visible()) load(true);
    st.watchT = setTimeout(follow, 3000);
  }
  load(true); st.watchT = setTimeout(follow, 3000);
  return {
    resume() { if (!st.data || Date.now() / 1000 - st.data.at > REFRESH_S) load(true); },
  };
}
root.NewsFeed = {mount};
})(typeof window !== 'undefined' ? window : globalThis);
