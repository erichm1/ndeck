/* Markets studio: the chart's automatic analysis and the strategies you draw on it.

   Analysis (StudioMath, plain functions tested under node: deck/i18n/js_harness/studio_check.js):
   - key levels: prices the market turned at several times, ranked by touches and how recent they are;
   - emerging patterns: triangles, wedges, channels, rectangles and flags, fitted through the last swing highs
     and lows while they form, with the breakout's target zone (the pattern's height, measured from the line it
     breaks) and how often such breakouts reached their target earlier on this chart;
   - Fibonacci: the retracement levels of the last swing, and an ABCD projection;
   - expected range: the likely high and low of the next bars, from recent volatility (one standard deviation,
     about two times in three).
   Drawing: trendlines and levels, and strategies: an entry line (breakout or pullback), a stop loss and a take
   profit, each a level or a trendline. A strategy can be backtested on the chart's bars and saved: the manager
   then trades it on the paper account (deck/strategies.py), with the same rule for where a trendline is at a
   bar (valueAt), so the backtest, the chart and the manager agree. Clues and paper money, not advice. */
(function (root) {
'use strict';

// ---------------- maths ----------------
function swings(bars, k = 3) {
  const hi = [], lo = [];
  for (let j = k; j < bars.length - k; j++) {
    let isHi = true, isLo = true;
    for (let d = 1; d <= k; d++) {
      if (!(bars[j].h > bars[j - d].h && bars[j].h >= bars[j + d].h)) isHi = false;
      if (!(bars[j].l < bars[j - d].l && bars[j].l <= bars[j + d].l)) isLo = false;
    }
    if (isHi) hi.push(j);
    if (isLo) lo.push(j);
  }
  return {hi, lo};
}
function atr(bars, n = 14) {
  if (bars.length < 2) return bars.length ? bars[0].h - bars[0].l : 0;
  const from = Math.max(1, bars.length - n);
  let s = 0;
  for (let i = from; i < bars.length; i++) {
    const b = bars[i], pc = bars[i - 1].c;
    s += Math.max(b.h - b.l, Math.abs(b.h - pc), Math.abs(b.l - pc));
  }
  return s / (bars.length - from);
}

// where a time is among the bars, as a fractional bar index (deck/strategies.py index_of: the same rule)
function indexOf(times, t, tfS) {
  const n = times.length;
  if (!n) return 0;
  if (t <= times[0]) return (t - times[0]) / tfS;
  if (t >= times[n - 1]) return n - 1 + (t - times[n - 1]) / tfS;
  let lo = 0, hi = n - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (times[m] <= t) lo = m; else hi = m; }
  const span = times[lo + 1] - times[lo];
  return lo + (span ? (t - times[lo]) / span : 0);
}
function timeAt(times, L, tfS) {                              // the other way: a fractional index to a time
  const n = times.length;
  if (!n) return 0;
  if (L <= 0) return Math.round(times[0] + L * tfS);
  if (L >= n - 1) return Math.round(times[n - 1] + (L - (n - 1)) * tfS);
  const i = Math.floor(L);
  return Math.round(times[i] + (times[i + 1] - times[i]) * (L - i));
}
function valueAt(line, times, i, tfS) {
  if (!line) return null;
  if (line.kind === 'level') return line.price;
  const ia = indexOf(times, line.a.t, tfS), ib = indexOf(times, line.b.t, tfS);
  if (ia === ib) return line.b.p;
  return line.a.p + (line.b.p - line.a.p) * (i - ia) / (ib - ia);
}
function crossed(side, trigger, before, now, level) {
  if (before == null || now == null || level == null) return false;
  const up = before < level && level <= now, down = before > level && level >= now;
  if (trigger === 'pullback') return side > 0 ? down : up;
  return side > 0 ? up : down;
}

// Key levels: swing highs and lows within about half an ATR of each other make one level
function keyLevels(bars, {k = 3, max = 5} = {}) {
  const n = bars.length;
  if (n < 2 * k + 3) return [];
  const {hi, lo} = swings(bars, k), tol = Math.max(atr(bars) * 0.6, bars[n - 1].c * 0.002);
  const pts = [...hi.map(i => ({i, p: bars[i].h})), ...lo.map(i => ({i, p: bars[i].l}))].sort((a, b) => a.p - b.p);
  const groups = [];
  for (const pt of pts) {
    const g = groups[groups.length - 1];
    if (g && pt.p - g.sum / g.pts.length <= tol) { g.pts.push(pt); g.sum += pt.p; } else groups.push({pts: [pt], sum: pt.p});
  }
  const last = bars[n - 1].c;
  return groups.filter(g => g.pts.length >= 2).map(g => {
    const price = g.sum / g.pts.length, idx = g.pts.map(x => x.i);
    const lastI = Math.max(...idx);
    return {price, touches: g.pts.length, first: Math.min(...idx), last: lastI, kind: price <= last ? 'support' : 'resistance',
            dist: (price / last - 1) * 100, strength: g.pts.length + lastI / n};
  }).sort((a, b) => b.strength - a.strength).reduce((kept, l) => {     // the strongest first; one level per ATR
    if (kept.length < max && kept.every(x => Math.abs(x.price - l.price) > atr(bars))) kept.push(l);
    return kept;
  }, []).sort((a, b) => b.price - a.price);
}

// least squares through [{i, p}]
function fit(pts) {
  const m = pts.length, sx = pts.reduce((s, q) => s + q.i, 0), sy = pts.reduce((s, q) => s + q.p, 0);
  const sxx = pts.reduce((s, q) => s + q.i * q.i, 0), sxy = pts.reduce((s, q) => s + q.i * q.p, 0);
  const d = m * sxx - sx * sx;
  const slope = d ? (m * sxy - sx * sy) / d : 0;
  return {slope, icept: (sy - slope * sx) / m, at(i) { return this.icept + this.slope * i; }};
}

const PATTERN_INFO = {
  'Ascending triangle': [1, 'A flat top and rising lows: buyers keep paying more while sellers hold one price. It usually breaks upwards.'],
  'Descending triangle': [-1, 'A flat bottom and falling highs: sellers keep asking less while buyers hold one price. It usually breaks downwards.'],
  'Symmetrical triangle': [0, 'Lower highs and higher lows meeting at a point: a pause before a move either way, more often the way the trend went before.'],
  'Rising wedge': [-1, 'Both lines rise and come together: the rise is losing strength. It usually breaks downwards.'],
  'Falling wedge': [1, 'Both lines fall and come together: the fall is losing strength. It usually breaks upwards.'],
  'Channel up': [1, 'The price rises between two parallel lines. Traders buy near the lower line while it holds.'],
  'Channel down': [-1, 'The price falls between two parallel lines. Traders sell near the upper line while it holds.'],
  'Rectangle': [0, 'The price moves between a flat top and a flat bottom: a range, until it breaks out of it.'],
  'Bull flag': [1, 'A short, gentle drift down or sideways right after a steep rise (the pole): often a pause before the rise goes on.'],
  'Bear flag': [-1, 'A short, gentle drift up or sideways right after a steep fall (the pole): often a pause before the fall goes on.'],
  'Broadening': [0, 'The swings grow wider: higher highs and lower lows, a nervous market.'],
};

// The pattern forming at bar `end` (or just broken out of): fitted through the last swings before it
function patternAt(bars, end, {k = 3, window = 120} = {}) {
  const start = Math.max(0, end - window), part = bars.slice(start, end + 1);
  const {hi, lo} = swings(part, k);
  const H = hi.slice(-4).map(j => ({i: j + start, p: part[j].h})), Lo = lo.slice(-4).map(j => ({i: j + start, p: part[j].l}));
  if (H.length < 2 || Lo.length < 2) return null;
  const from = Math.min(H[0].i, Lo[0].i), last = Math.max(H[H.length - 1].i, Lo[Lo.length - 1].i);
  if (last - from < 8) return null;
  const U = fit(H), D = fit(Lo);
  const h0 = U.at(from) - D.at(from), h1 = U.at(last) - D.at(last);
  if (!(h0 > 0) || !(h1 > 0)) return null;
  const err = [...H.map(q => Math.abs(q.p - U.at(q.i))), ...Lo.map(q => Math.abs(q.p - D.at(q.i)))];
  const quality = 1 - Math.min(1, (err.reduce((s, x) => s + x, 0) / err.length) / (0.25 * Math.max(h0, h1)));
  if (quality < 0.35) return null;
  const S = last - from, du = U.slope * S, dl = D.slope * S, flat = d => Math.abs(d) < 0.2 * h0;
  let name;
  if (h1 < 0.72 * h0) {                                       // the lines come together
    name = flat(du) && dl > 0 ? 'Ascending triangle' : flat(dl) && du < 0 ? 'Descending triangle'
      : du < 0 && dl > 0 ? 'Symmetrical triangle' : du > 0 && dl > 0 ? 'Rising wedge' : du < 0 && dl < 0 ? 'Falling wedge' : null;
  } else if (Math.abs(h1 - h0) <= 0.3 * h0) {                 // parallel
    name = flat(du) && flat(dl) ? 'Rectangle' : du > 0 && dl > 0 ? 'Channel up' : du < 0 && dl < 0 ? 'Channel down' : null;
    const p0 = Math.max(0, from - 12), pole = bars[from].c - bars[p0].c;   // a steep move just before: a flag
    if (name && S <= 40 && Math.abs(pole) > 2 * h0) {
      if (pole > 0 && du <= 0.1 * h0) name = 'Bull flag';
      else if (pole < 0 && dl >= -0.1 * h0) name = 'Bear flag';
    }
  } else if (h1 > 1.4 * h0) name = 'Broadening';
  if (!name) return null;
  const c = bars[end].c, up = U.at(end), dn = D.at(end);
  const status = c > up ? 'up' : c < dn ? 'down' : 'forming';
  const height = Math.max(h0, h1);
  const [bias, about] = PATTERN_INFO[name];
  return {name, bias, about, from, last, end, quality: Math.round(quality * 100) / 100,
          upper: {i1: from, p1: U.at(from), i2: end, p2: up}, lower: {i1: from, p1: D.at(from), i2: end, p2: dn},
          status, height, targetUp: [up + 0.8 * height, up + height], targetDown: [dn - height, dn - 0.8 * height]};
}

// How often a breakout of this pattern reached its target on this chart: each breakout once, then the next
// `ahead` bars (the pattern's own length, at least 10) tell whether the target was reached.
function patternStats(bars, opts = {}) {
  const out = {}, n = bars.length;
  let skip = -1;
  for (let e = 40; e < n - 5; e++) {
    if (e < skip) continue;
    const p = patternAt(bars, e, opts);
    if (!p || p.status === 'forming') continue;
    const prev = patternAt(bars, e - 1, opts);
    if (prev && prev.status !== 'forming') continue;           // broke out earlier: counted then
    const ahead = Math.max(10, p.last - p.from), dir = p.status === 'up' ? 1 : -1;
    const target = dir > 0 ? p.targetUp[0] : p.targetDown[1];
    let hit = false;
    for (let j = e + 1; j < Math.min(n, e + 1 + ahead); j++) if (dir > 0 ? bars[j].h >= target : bars[j].l <= target) { hit = true; break; }
    if (e + ahead >= n && !hit) continue;                      // not decided yet
    const s = out[p.name] || (out[p.name] = {seen: 0, reached: 0});
    s.seen++; if (hit) s.reached++;
    skip = e + 5;
  }
  return out;
}
function emergingPatterns(bars, opts = {}) {
  const n = bars.length;
  if (n < 40) return [];
  const p = patternAt(bars, n - 1, opts);
  if (!p) return [];
  if (p.status !== 'forming') {                                 // a breakout counts while it is fresh
    let first = n - 1;
    while (first > n - 8) { const q = patternAt(bars, first - 1, opts); if (!q || q.status === 'forming') break; first--; }
    if (first <= n - 8) return [];
    p.breakAt = first;
  }
  return [p];
}

// Fibonacci: the retracement levels of the last move (not of a pullback inside it), and an ABCD projection (CD as long as AB, or 1.272 of it)
const FIB = [0.236, 0.382, 0.5, 0.618, 0.786];
function pivots(bars, k = 3) {                                 // swing highs and lows, alternating
  const {hi, lo} = swings(bars, k);
  const all = [...hi.map(i => ({i, p: bars[i].h, hi: true})), ...lo.map(i => ({i, p: bars[i].l, hi: false}))].sort((a, b) => a.i - b.i);
  const out = [];
  for (const q of all) {
    const l = out[out.length - 1];
    if (l && l.hi === q.hi) { if (q.hi ? q.p > l.p : q.p < l.p) out[out.length - 1] = q; } else out.push(q);
  }
  return out;
}
function fibPatterns(bars, {k = 3} = {}) {
  const P = pivots(bars, k), n = bars.length;
  if (P.length < 2 || !n) return null;
  let A = P[P.length - 2], B = P[P.length - 1];
  if (P.length >= 3) {                                        // the last swing only pulls back the move before it:
    const Z = P[P.length - 3];                                // measure that move, the pullback is in its levels
    if (Math.abs(B.p - A.p) < 0.786 * Math.abs(A.p - Z.p)) { B = A; A = Z; }
  }
  const move = B.p - A.p, c = bars[n - 1].c;
  const out = {retracement: {a: A, b: B, up: move > 0, levels: FIB.map(r => ({r, price: B.p - move * r}))}, abcd: null};
  if (P.length >= 3) {
    const [a, b, cc] = P.slice(-3), ab = b.p - a.p, r = (b.p - cc.p) / ab;
    if (r >= 0.382 && r <= 0.886) {
      const d1 = cc.p + ab, d2 = cc.p + ab * 1.272, lo = Math.min(d1, d2), hiD = Math.max(d1, d2);
      out.abcd = {a, b, c: cc, ratio: r, dir: ab > 0 ? 1 : -1, d: [lo, hiD],
                  status: (ab > 0 ? c >= lo : c <= hiD) ? 'reached' : 'forming'};
    }
  }
  return out;
}

// The likely range of the next bars: one standard deviation of the closes' log returns, growing with the
// square root of the bars ahead
function expectedRange(bars, ahead = 10, look = 100) {
  const n = bars.length;
  if (n < 20) return null;
  const r = [];
  for (let i = Math.max(1, n - look); i < n; i++) if (bars[i - 1].c > 0 && bars[i].c > 0) r.push(Math.log(bars[i].c / bars[i - 1].c));
  const m = r.reduce((s, x) => s + x, 0) / r.length;
  const sd = Math.sqrt(r.reduce((s, x) => s + (x - m) ** 2, 0) / Math.max(1, r.length - 1));
  const c = bars[n - 1].c;
  return {sigma: sd, ahead, price: c,
          points: Array.from({length: ahead}, (_, j) => ({h: j + 1, hi: c * Math.exp(sd * Math.sqrt(j + 1)), lo: c * Math.exp(-sd * Math.sqrt(j + 1))}))};
}

// The strategy on these bars, bar by bar: the entry fills at the line (at the open when the bar gapped past
// it), the stop loss and take profit from the next bar, the stop first when a bar reaches both.
function backtest(bars, s, tfS, from = 1) {
  const times = bars.map(b => b.t), side = s.side > 0 ? 1 : -1, qty = s.qty || 1, trades = [];
  let pos = null;
  for (let i = Math.max(1, from); i < bars.length; i++) {
    const b = bars[i], prev = bars[i - 1];
    if (pos && i > pos.i) {
      const S = valueAt(s.stop, times, i, tfS), T = valueAt(s.take, times, i, tfS);
      let exit = null, why = '';
      if (side > 0) {
        if (S != null && b.l <= S) { exit = b.o <= S ? b.o : S; why = 'Stop loss'; }
        else if (T != null && b.h >= T) { exit = b.o >= T ? b.o : T; why = 'Take profit'; }
      } else {
        if (S != null && b.h >= S) { exit = b.o >= S ? b.o : S; why = 'Stop loss'; }
        else if (T != null && b.l <= T) { exit = b.o <= T ? b.o : T; why = 'Take profit'; }
      }
      if (exit != null) {
        trades.push({...pos, exitI: i, exit, why, profit: (exit - pos.entry) * side * qty, pct: (exit / pos.entry - 1) * side * 100});
        pos = null;
        if (!s.repeat) break;
        continue;
      }
    }
    if (!pos) {
      const E = valueAt(s.entry, times, i, tfS), Ep = valueAt(s.entry, times, i - 1, tfS);
      let fill = null;
      const breakout = s.trigger !== 'pullback';
      if (side > 0 && breakout && prev.c <= Ep && b.h >= E) fill = Math.max(b.o, E);
      else if (side > 0 && !breakout && prev.c > Ep && b.l <= E) fill = Math.min(b.o, E);
      else if (side < 0 && breakout && prev.c >= Ep && b.l <= E) fill = Math.min(b.o, E);
      else if (side < 0 && !breakout && prev.c < Ep && b.h >= E) fill = Math.max(b.o, E);
      if (fill != null) pos = {i, entry: fill, risk: s.stop ? Math.abs(fill - valueAt(s.stop, times, i, tfS)) : null};
    }
  }
  const last = bars[bars.length - 1];
  const open = pos ? {...pos, exitI: null, exit: last.c, why: 'Open', profit: (last.c - pos.entry) * side * qty, pct: (last.c / pos.entry - 1) * side * 100} : null;
  let eq = 0, peak = 0, dd = 0, win = 0, loss = 0;
  const curve = trades.map(t => { eq += t.profit; peak = Math.max(peak, eq); dd = Math.max(dd, peak - eq); return eq; });
  trades.forEach(t => { if (t.profit > 0) win += t.profit; else loss -= t.profit; });
  const wins = trades.filter(t => t.profit > 0).length, rs = trades.filter(t => t.risk).map(t => (t.exit - t.entry) * side / t.risk);
  return {trades, open, curve, count: trades.length, wins, winRate: trades.length ? wins / trades.length : null,
          net: eq, profitFactor: loss ? win / loss : (win ? Infinity : null), maxDrawdown: dd,
          avgR: rs.length ? rs.reduce((a, x) => a + x, 0) / rs.length : null};
}

const StudioMath = {swings, atr, indexOf, timeAt, valueAt, crossed, keyLevels, patternAt, patternStats, emergingPatterns,
                    pivots, fibPatterns, expectedRange, backtest, PATTERN_INFO};
root.StudioMath = StudioMath;
if (typeof module !== 'undefined' && module.exports) { module.exports = StudioMath; return; }

// ---------------- the chart layer ----------------
// attach(ctx) draws on an SVG over the chart's price pane (markets.js gives it the chart, the bars shown and
// its helpers). A point is kept as a time and a price, so it stays on its bar when the chart scrolls, zooms
// or changes its timeframe; x comes from the bar index (indexOf), the same rule as the backtest and the
// manager's strategies.py.
const TF_S = {M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800, MN: 2592000};
const DRAW_STORE = 'ndeck-markets-draw', AN_STORE = 'ndeck-markets-analysis', POLL_MS = 5000;
const COL = {entry: '#4f8cff', stop: '#ef5350', take: '#26c281', draw: '#f5b942', level: '#c77dff', fib: '#e0a3ff', shape: '#5fd3e6'};
const SLOTS = [['entry', 'Entry'], ['stop', 'Stop loss'], ['take', 'Take profit']];
const ANALYSES = [['levels', 'bi-distribute-vertical', 'Key levels'], ['shapes', 'bi-triangle', 'Chart shapes'],
                  ['fib', 'bi-percent', 'Fibonacci'], ['range', 'bi-arrows-expand', 'Expected range']];
const AN_INFO = {
  levels: 'Prices the market turned at several times. Many traders watch them: the price often pauses or turns there again, and moves fast once it breaks through.',
  shapes: 'Triangles, wedges, channels, rectangles and flags drawn through the last swing highs and lows while they form. The shaded box is where a breakout usually goes: the shape\'s height, from the line it breaks.',
  fib: 'After a move, prices often pull back about 38.2%, 50% or 61.8% of it before going on. An ABCD repeats a move AB from C: D is where CD would be as long as AB.',
  range: 'Where the price will likely be in the next 10 bars, from how much it moved lately: inside the band about two times in three.',
};
const STATE = {waiting: ['Waiting for its entry', 'st-w'], open: ['In a trade', 'st-o'], done: ['Done', 'st-d'], off: ['Off', 'st-x']};
const tr = s => (root.ndeckI18n ? root.ndeckI18n.t(s) : s);
const uid = () => Math.random().toString(36).slice(2, 10);

function attach(c) {
  const {$, esc, api, toast} = c;
  const svg = $('#mktStudio'), pane = $('#mktStrat'), ins = $('#mktInsights');
  let an = {levels: 1, shapes: 1};
  try { an = JSON.parse(localStorage.getItem(AN_STORE)) || an; } catch (e) { /* the defaults */ }
  let drawings = {};
  try { drawings = JSON.parse(localStorage.getItem(DRAW_STORE)) || {}; } catch (e) { /* none */ }
  let tool = null, drag = null, pending = null, selId = null, res = null, resKey = '', stats = null;
  let list = {strategies: [], events: []}, bt = null, pollT = 0, insHtml = '';
  const announced = new Set();
  const key = () => c.symbol() + '|' + c.tf();
  const blank = () => ({uid: null, symbol: c.symbol(), tf: c.tf(), side: 1, trigger: 'breakout', entry: null, stop: null, take: null, qty: 1, repeat: false, name: ''});
  let draft = blank();
  const mine = () => drawings[key()] || (drawings[key()] = []);
  const saveDrawings = () => { for (const k in drawings) if (!drawings[k].length) delete drawings[k]; localStorage.setItem(DRAW_STORE, JSON.stringify(drawings)); };

  // ---- where things are on the chart ----
  function geo() {
    const chart = c.chart(), main = c.main(), bars = c.bars();
    if (!chart || !main || !bars.length) return null;
    const ts = chart.timeScale(), x0 = ts.logicalToCoordinate(0), x1 = ts.logicalToCoordinate(1);
    if (x0 == null || x1 == null) return null;
    let h = 300;
    try { h = chart.panes()[0].getHeight(); } catch (e) { /* one pane */ }
    const times = bars.map(b => b.t), tfS = TF_S[c.tf()] || 3600, sp = x1 - x0 || 1;
    return {bars, times, tfS, w: ts.width(), h, n: bars.length,
            xL: L => x0 + L * sp, xT: t => x0 + indexOf(times, t, tfS) * sp, y: p => main.priceToCoordinate(p),
            p: y => main.coordinateToPrice(y), L: x => (x - x0) / sp, t: x => timeAt(times, (x - x0) / sp, tfS)};
  }
  function pointAt(e, g, snap = true) {                   // a click as {t, p}, pulled to the bar's high / low / close nearby
    const r = svg.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    let p = g.p(y);
    const i = Math.round(g.L(x));
    if (snap && !e.altKey && g.bars[i]) {
      const b = g.bars[i];
      let best = null;
      for (const v of [b.h, b.l, b.c, b.o]) { const d = Math.abs(g.y(v) - y); if (d < 8 && (!best || d < best.d)) best = {v, d}; }
      if (best) p = best.v;
    }
    return {t: g.t(x), p: p == null ? null : +p.toFixed(c.prec ? c.prec() : 6)};
  }

  // ---- drawing ----
  const line = (x1, y1, x2, y2, col, extra = '') => `<line x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="${col}" ${extra}/>`;
  const label = (x, y, text, col, anchor = 'start') => `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" fill="${col}" text-anchor="${anchor}">${esc(text)}</text>`;
  const tag = (g, y, text, col) => {                       // a price tag at the right edge
    const w = text.length * 6 + 10;
    return `<rect x="${g.w - w - 2}" y="${(y - 8).toFixed(1)}" width="${w}" height="16" rx="3" fill="${col}"/>` +
           `<text x="${g.w - w / 2 - 2}" y="${(y + 4).toFixed(1)}" fill="#0b0b0c" text-anchor="middle">${esc(text)}</text>`;
  };
  const handle = (x, y, ref, col) => `<circle class="hd" data-h="${ref}" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="5" fill="#0b0b0c" stroke="${col}" stroke-width="2"/>`;
  // a strategy's line: a level across the chart, a trendline from its first point on to the right edge
  function stratLine(g, ln, col, text, refs, dim) {
    if (!ln) return '';
    const op = dim ? ' opacity=".55"' : '', out = [];
    if (ln.kind === 'level') {
      const y = g.y(ln.price); if (y == null) return '';
      out.push(line(0, y, g.w, y, col, `stroke-width="1.5" stroke-dasharray="6 4"${op}`));
      out.push(`<g${op}>${label(6, y - 4, text, col)}${tag(g, y, c.fmt(ln.price), col)}</g>`);
      if (refs) out.push(handle(g.w * 0.6, y, refs + ':p', col));
    } else {
      const xa = g.xT(ln.a.t), xb = g.xT(ln.b.t), ya = g.y(ln.a.p), yb = g.y(ln.b.p);
      if ([xa, xb, ya, yb].some(v => v == null)) return '';
      const L1 = g.L(g.w), v1 = valueAt(ln, g.times, L1, g.tfS), y1 = g.y(v1);
      out.push(line(xa, ya, g.w, y1 == null ? yb : y1, col, `stroke-width="1.5" stroke-dasharray="6 4"${op}`));
      const vNow = valueAt(ln, g.times, g.n - 1, g.tfS), yNow = g.y(vNow);
      out.push(`<g${op}>${label(xa + 4, ya - 6, text, col)}${yNow != null ? tag(g, yNow, c.fmt(vNow), col) : ''}</g>`);
      if (refs) out.push(handle(xa, ya, refs + ':a', col), handle(xb, yb, refs + ':b', col));
    }
    return out.join('');
  }
  function analysisLayer(g) {
    if (!res) return '';
    const out = [];
    if (an.range && res.range) {
      const r = res.range, top = r.points.map(q => `${g.xL(g.n - 1 + q.h).toFixed(1)},${g.y(q.hi).toFixed(1)}`);
      const bot = r.points.slice().reverse().map(q => `${g.xL(g.n - 1 + q.h).toFixed(1)},${g.y(q.lo).toFixed(1)}`);
      const x0 = g.xL(g.n - 1), y0 = g.y(r.price);
      if (y0 != null) {
        out.push(`<polygon points="${x0.toFixed(1)},${y0.toFixed(1)} ${top.join(' ')} ${bot.join(' ')}" fill="rgba(79,140,255,.12)" stroke="rgba(79,140,255,.5)" stroke-dasharray="3 3"/>`);
        const e = r.points[r.points.length - 1];
        out.push(label(g.xL(g.n - 1 + e.h) + 3, g.y(e.hi) - 3, c.fmt(e.hi), '#8bb8ff'), label(g.xL(g.n - 1 + e.h) + 3, g.y(e.lo) + 11, c.fmt(e.lo), '#8bb8ff'));
      }
    }
    const used = [];                                       // label heights taken (left edge)
    const free = y => { if (used.some(u => Math.abs(u - y) < 12)) return false; used.push(y); return true; };
    if (an.levels) res.levels.forEach(l => {
      const y = g.y(l.price); if (y == null) return;
      const op = Math.min(0.95, 0.35 + l.touches * 0.12).toFixed(2);
      out.push(line(g.xL(l.first), y, g.w, y, COL.level, `stroke-width="${l.touches >= 4 ? 2 : 1.2}" opacity="${op}"`));
      if (free(y - 4)) out.push(label(Math.max(4, g.xL(l.first)), y - 4, `${tr(l.kind === 'support' ? 'Support' : 'Resistance')} ×${l.touches}`, COL.level));
    });
    if (an.fib && res.fib) {
      const f = res.fib.retracement, xa = g.xL(f.a.i), xb = g.xL(f.b.i);
      out.push(line(xa, g.y(f.a.p), xb, g.y(f.b.p), COL.fib, 'stroke-width="1" stroke-dasharray="2 3" opacity=".7"'));
      [{r: 0, price: f.b.p}, ...f.levels, {r: 1, price: f.a.p}].forEach(l => {
        const y = g.y(l.price); if (y == null) return;
        out.push(line(Math.min(xa, xb), y, g.w, y, COL.fib, `stroke-width="1" opacity="${l.r === 0.5 || l.r === 0.618 ? .85 : .45}"`));
        out.push(label(Math.min(xa, xb) + 2, y - 3, `${(l.r * 100).toFixed(1)}%`, COL.fib));
      });
      const d = res.fib.abcd;
      if (d) {
        const pts = [d.a, d.b, d.c].map(q => `${g.xL(q.i).toFixed(1)},${g.y(q.p).toFixed(1)}`).join(' ');
        out.push(`<polyline points="${pts}" fill="none" stroke="${COL.fib}" stroke-width="1.5"/>`);
        const x1 = g.xL(d.c.i), x2 = g.xL(d.c.i + Math.max(3, d.b.i - d.a.i)), y1 = g.y(d.d[1]), y2 = g.y(d.d[0]);
        out.push(`<rect x="${x1.toFixed(1)}" y="${Math.min(y1, y2).toFixed(1)}" width="${Math.max(2, x2 - x1).toFixed(1)}" height="${Math.max(2, Math.abs(y2 - y1)).toFixed(1)}" fill="rgba(224,163,255,.14)" stroke="${COL.fib}" stroke-dasharray="3 3"/>`);
        ['A', 'B', 'C'].forEach((k, j) => { const q = [d.a, d.b, d.c][j]; out.push(label(g.xL(q.i), g.y(q.p) + (q.p >= d.b.p === (j === 1) ? -6 : 12), k, COL.fib, 'middle')); });
        out.push(label(x2 + 3, Math.min(y1, y2) + 10, 'D', COL.fib));
      }
    }
    if (an.shapes) res.shapes.forEach(p => {
      const u = p.upper, l = p.lower, X = g.xL;
      out.push(`<polygon points="${X(u.i1)},${g.y(u.p1)} ${X(u.i2)},${g.y(u.p2)} ${X(l.i2)},${g.y(l.p2)} ${X(l.i1)},${g.y(l.p1)}" fill="rgba(95,211,230,.07)"/>`);
      out.push(line(X(u.i1), g.y(u.p1), X(u.i2), g.y(u.p2), COL.shape, 'stroke-width="2"'), line(X(l.i1), g.y(l.p1), X(l.i2), g.y(l.p2), COL.shape, 'stroke-width="2"'));
      out.push(label(X(u.i1), g.y(Math.max(u.p1, l.p1)) - 6, tr(p.name), COL.shape));
      const ahead = Math.max(10, p.last - p.from), xa = X(p.end), xb = X(p.end + ahead);
      const zone = (z, col) => { const y1 = g.y(z[1]), y2 = g.y(z[0]); if (y1 == null || y2 == null) return '';
        return `<rect x="${xa.toFixed(1)}" y="${Math.min(y1, y2).toFixed(1)}" width="${(xb - xa).toFixed(1)}" height="${Math.max(2, Math.abs(y2 - y1)).toFixed(1)}" fill="${col}" stroke="${col.replace(/[\d.]+\)$/, '.6)')}" stroke-dasharray="3 3"/>`; };
      const upZ = 'rgba(38,194,129,.13)', dnZ = 'rgba(239,83,80,.13)';
      if (p.status === 'up' || (p.status === 'forming' && p.bias >= 0)) out.push(zone(p.targetUp, upZ));
      if (p.status === 'down' || (p.status === 'forming' && p.bias <= 0)) out.push(zone(p.targetDown, dnZ));
    });
    return out.join('');
  }
  function backtestLayer(g) {
    if (!bt || bt.key !== key()) return '';
    const out = [], side = bt.side;
    [...bt.r.trades, ...(bt.r.open ? [bt.r.open] : [])].forEach(t => {
      const xa = g.xL(t.i), ya = g.y(t.entry), xb = g.xL(t.exitI == null ? g.n - 1 : t.exitI), yb = g.y(t.exit);
      if ([ya, yb].some(v => v == null)) return;
      const col = t.profit >= 0 ? COL.take : COL.stop;
      out.push(line(xa, ya, xb, yb, col, 'stroke-width="1.5" stroke-dasharray="2 2"'));
      const tri = side > 0 ? `${xa - 5},${ya + 9} ${xa + 5},${ya + 9} ${xa},${ya + 1}` : `${xa - 5},${ya - 9} ${xa + 5},${ya - 9} ${xa},${ya - 1}`;
      out.push(`<polygon points="${tri}" fill="${COL.entry}"/>`);
      if (t.exitI != null) out.push(`<circle cx="${xb}" cy="${yb}" r="4" fill="${col}"/>`);
    });
    return out.join('');
  }
  function redraw() {
    const g = geo();
    if (!g) { svg.innerHTML = ''; return; }
    svg.setAttribute('width', g.w); svg.setAttribute('height', g.h);
    svg.style.width = g.w + 'px'; svg.style.height = g.h + 'px';
    const out = [analysisLayer(g)];
    mine().forEach(d => {
      const on = d.id === selId, col = COL.draw, w = on ? 2.5 : 1.5;
      if (d.kind === 'hline') {
        const y = g.y(d.p); if (y == null) return;
        out.push(line(0, y, g.w, y, 'transparent', `class="hit" data-sel="${d.id}" stroke-width="9"`), line(0, y, g.w, y, col, `stroke-width="${w}"`), tag(g, y, c.fmt(d.p), col));
        if (on) out.push(handle(g.w * 0.4, y, `d:${d.id}:p`, col), `<g class="hd" data-del="${d.id}"><circle cx="${g.w * 0.4 + 18}" cy="${y}" r="7" fill="#2a1416" stroke="${COL.stop}"/>${label(g.w * 0.4 + 18, y + 3.5, '×', COL.stop, 'middle')}</g>`);
      } else {
        const xa = g.xT(d.a.t), ya = g.y(d.a.p), xb = g.xT(d.b.t), yb = g.y(d.b.p);
        if ([ya, yb].some(v => v == null)) return;
        out.push(line(xa, ya, xb, yb, 'transparent', `class="hit" data-sel="${d.id}" stroke-width="9"`), line(xa, ya, xb, yb, col, `stroke-width="${w}"`));
        out.push(handle(xa, ya, `d:${d.id}:a`, col), handle(xb, yb, `d:${d.id}:b`, col));
        if (on) { const mx = (xa + xb) / 2, my = (ya + yb) / 2 - 14; out.push(`<g class="hd" data-del="${d.id}"><circle cx="${mx}" cy="${my}" r="7" fill="#2a1416" stroke="${COL.stop}"/>${label(mx, my + 3.5, '×', COL.stop, 'middle')}</g>`); }
      }
    });
    list.strategies.filter(s => s.symbol === c.symbol() && s.tf === c.tf() && s.uid !== draft.uid).forEach(s => {
      const name = s.name || tr(s.side > 0 ? 'Buy' : 'Sell');
      SLOTS.forEach(([k, n]) => out.push(stratLine(g, s[k], COL[k], `${name} · ${tr(n)}`, null, true)));
    });
    const sideName = tr(draft.side > 0 ? 'Buy' : 'Sell');
    SLOTS.forEach(([k, n]) => out.push(stratLine(g, draft[k], COL[k], k === 'entry' ? `${sideName} · ${tr(draft.trigger === 'pullback' ? 'Pullback' : 'Breakout')}` : tr(n), 's:' + k)));
    out.push(backtestLayer(g));
    if (drag && drag.mode === 'new' && drag.b) {
      const col = drag.slot ? COL[drag.slot] : COL.draw;
      out.push(line(g.xT(drag.a.t), g.y(drag.a.p), g.xT(drag.b.t), g.y(drag.b.p), col, 'stroke-width="1.5"'));
    }
    svg.innerHTML = out.join('');
  }

  // ---- the tools: a trendline, a level, or a strategy's line ----
  const toolsEl = $('#mktStudioTools');
  toolsEl.innerHTML = `<div class="mkt-grp mkt-grp-l" id="mktDrawGrp">
      <button type="button" data-dt="trend" title="Draw a trendline: drag along the chart"><i class="bi bi-slash-lg"></i></button>
      <button type="button" data-dt="hline" title="Draw a level: click the chart at the price"><i class="bi bi-dash-lg"></i></button>
      <button type="button" data-dt="clear" title="Delete the drawings of this chart"><i class="bi bi-eraser"></i></button></div>
    ${ANALYSES.map(([id, ic, name]) => `<button type="button" class="mkt-chip" data-an="${id}" title="${esc(AN_INFO[id])}"><i class="bi ${ic} me-1"></i>${name}</button>`).join('')}`;
  function renderTools() {
    toolsEl.querySelectorAll('[data-dt]').forEach(b => b.classList.toggle('on', !!tool && !tool.slot && tool.kind === b.dataset.dt));
    toolsEl.querySelectorAll('[data-an]').forEach(b => b.classList.toggle('on', !!an[b.dataset.an]));
    pane.querySelectorAll('[data-draw]').forEach(b => b.classList.toggle('on', !!tool && tool.slot === b.closest('[data-slot]').dataset.slot && tool.kind === b.dataset.draw));
  }
  const HINT = {trend: 'Drag along the chart, or click its two points', hline: 'Click the chart at the price',
                line: 'Drag along the chart, or click its two points', level: 'Click the chart at the price'};
  function setTool(t) {
    if (t) c.setCursor();                                 // markets.js's own tools stop
    tool = t; pending = null; drag = null;
    svg.classList.toggle('active', !!t);
    const h = $('#mktHint'); if (h) h.textContent = t ? tr(HINT[t.kind]) + ' · ' + tr('Esc to stop') : '';
    renderTools(); redraw();
  }
  toolsEl.addEventListener('click', e => {
    const d = e.target.closest('[data-dt]'), a = e.target.closest('[data-an]');
    if (d) {
      if (d.dataset.dt === 'clear') { drawings[key()] = []; selId = null; saveDrawings(); redraw(); return; }
      setTool(tool && !tool.slot && tool.kind === d.dataset.dt ? null : {kind: d.dataset.dt});
    } else if (a) {
      an[a.dataset.an] = an[a.dataset.an] ? 0 : 1;
      localStorage.setItem(AN_STORE, JSON.stringify(an));
      renderTools(); redraw(); renderInsights(true);
    }
  });
  document.addEventListener('keydown', e => {
    if (!c.visible()) return;
    if (e.key === 'Escape' && tool) setTool(null);
    if ((e.key === 'Delete' || e.key === 'Backspace') && selId && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || '')) {
      drawings[key()] = mine().filter(d => d.id !== selId); selId = null; saveDrawings(); redraw();
    }
  });

  function finish(a, b) {                                 // a drawing or a strategy line is done
    const t = tool;
    if (t.slot) {
      draft[t.slot] = t.kind === 'level' ? {kind: 'level', price: a.p} : {kind: 'line', a: a.t <= b.t ? a : b, b: a.t <= b.t ? b : a};
      bt = null; setTool(null); renderForm();
    } else {
      const d = t.kind === 'hline' ? {id: uid(), kind: 'hline', p: a.p} : {id: uid(), kind: 'trend', a, b};
      mine().push(d); saveDrawings(); selId = d.id; setTool(null);
    }
  }
  svg.addEventListener('pointerdown', e => {
    if (e.button !== 0) return;
    const g = geo(); if (!g) return;
    const del = e.target.closest('[data-del]');
    if (del) { drawings[key()] = mine().filter(d => d.id !== del.dataset.del); selId = null; saveDrawings(); redraw(); return; }
    const h = e.target.closest('[data-h]');
    if (h) {                                             // move a point
      const [k, id, part] = h.dataset.h.split(':');
      drag = {mode: 'move', k, id, part};
      svg.setPointerCapture(e.pointerId); e.preventDefault(); return;
    }
    const s = e.target.closest('[data-sel]');
    if (s && !tool) { selId = s.dataset.sel; redraw(); return; }
    if (!tool) { if (selId) { selId = null; redraw(); } return; }
    const pt = pointAt(e, g); if (pt.p == null) return;
    if (tool.kind === 'hline' || tool.kind === 'level') { finish(pt); return; }
    if (pending) { const a = pending; pending = null; if (a.t !== pt.t) finish(a, pt); return; }
    drag = {mode: 'new', a: pt, b: pt, slot: tool.slot, x: e.clientX, y: e.clientY};
    svg.setPointerCapture(e.pointerId);
  });
  svg.addEventListener('pointermove', e => {
    if (!drag) return;
    const g = geo(); if (!g) return;
    const pt = pointAt(e, g); if (pt.p == null) return;
    if (drag.mode === 'new') { drag.b = pt; redraw(); return; }
    if (drag.k === 'd') {
      const d = mine().find(x => x.id === drag.id); if (!d) return;
      if (drag.part === 'p') d.p = pt.p; else d[drag.part] = pt;
    } else {
      const ln = draft[drag.id]; if (!ln) return;
      if (drag.part === 'p') ln.price = pt.p; else ln[drag.part] = pt;
      bt = null;
    }
    redraw();
  });
  svg.addEventListener('pointerup', e => {
    if (!drag) return;
    const d = drag; drag = null;
    if (d.mode === 'move') {
      if (d.k === 'd') saveDrawings();
      else { const ln = draft[d.id]; if (ln && ln.kind === 'line' && ln.a.t > ln.b.t) [ln.a, ln.b] = [ln.b, ln.a]; renderForm(); }
      redraw(); return;
    }
    if (Math.hypot(e.clientX - d.x, e.clientY - d.y) < 5) { pending = d.a; redraw(); return; }   // a click: wait for the second point
    if (d.a.t === d.b.t) { redraw(); return; }
    finish(d.a, d.b);
  });

  // ---- the analysis ----
  function compute() {
    const bars = c.bars();
    if (bars.length < 20) { res = null; return; }
    const k = key() + ':' + bars.length + ':' + bars[0].t;
    res = {levels: keyLevels(bars), shapes: emergingPatterns(bars), fib: fibPatterns(bars), range: expectedRange(bars, 10)};
    if (k !== resKey) { resKey = k; stats = null; setTimeout(() => { if (resKey === k) { stats = patternStats(c.bars()); renderInsights(true); } }, 30); }
  }
  function renderInsights(force) {
    if (!ins) return;
    const fmt = c.fmt;
    if (!res) { ins.innerHTML = '<div class="muted small p-2">Not enough bars on this chart.</div>'; return; }
    const sec = (id, title, body) => `<div class="mkt-ins ${an[id] ? '' : 'off'}"><h6><i class="bi ${ANALYSES.find(a => a[0] === id)[1]} me-1"></i>${title}
      <button type="button" class="mkt-chip ${an[id] ? 'on' : ''}" data-an2="${id}">${an[id] ? 'On the chart' : 'Show on the chart'}</button></h6>
      <p class="muted">${AN_INFO[id]}</p>${body}</div>`;
    const lv = res.levels.length ? `<table class="mkt-pos"><thead><tr><th>Level</th><th class="r">Price</th><th class="r">From the price</th><th class="r">Touches</th></tr></thead><tbody>${
      res.levels.map(l => `<tr><td class="${l.kind === 'support' ? 'up' : 'down'}">${l.kind === 'support' ? 'Support' : 'Resistance'}</td><td class="r">${fmt(l.price)}</td><td class="r">${(l.dist >= 0 ? '+' : '') + l.dist.toFixed(2)}%</td><td class="r">${l.touches}</td></tr>`).join('')}</tbody></table>`
      : '<div class="muted small">No price was turned at twice on this chart.</div>';
    const sh = res.shapes.length ? res.shapes.map(p => {
      const s = stats && stats[p.name], st = p.status === 'forming' ? 'Forming' : p.status === 'up' ? 'Broke out upwards' : 'Broke out downwards';
      const tz = p.status === 'down' || (p.status === 'forming' && p.bias < 0) ? p.targetDown : p.targetUp;
      return `<div class="mkt-ins-p"><b>${esc(p.name)}</b> <span class="mkt-tag">${st}</span> <span class="muted small">Quality ${Math.round(p.quality * 100)}%</span>
        <div class="small">${esc(p.about)}</div>
        <div class="small"><span>Target zone ${fmt(tz[0])} – ${fmt(tz[1])}</span> · <span>${s ? `On this chart it reached its target ${s.reached} of ${s.seen} times` : stats ? 'Not seen before on this chart' : 'Counting its past breakouts…'}</span></div></div>`;
    }).join('') : '<div class="muted small">No shape is forming now.</div>';
    const f = res.fib, fb = f ? `<div class="small"><span>${f.retracement.up ? 'Last move up' : 'Last move down'}: ${fmt(f.retracement.a.p)} → ${fmt(f.retracement.b.p)}</span> <span data-no-t>${
      f.retracement.levels.map(l => `<span class="mkt-tag">${(l.r * 100).toFixed(1)}% ${fmt(l.price)}</span>`).join(' ')}</span></div>` +
      (f.abcd ? `<div class="small mt-1"><span>${f.abcd.dir > 0 ? 'ABCD up' : 'ABCD down'}: BC pulled back ${Math.round(f.abcd.ratio * 100)}% of AB, D zone ${fmt(f.abcd.d[0])} – ${fmt(f.abcd.d[1])}</span> · <span>${f.abcd.status === 'reached' ? 'Reached' : 'Not reached yet'}</span></div>` : '')
      : '<div class="muted small">No swing yet.</div>';
    const r = res.range, e = r && r.points[r.points.length - 1];
    const rg = r ? `<div class="small">Next bar: ${fmt(r.points[0].lo)} – ${fmt(r.points[0].hi)} · in 10 bars: ${fmt(e.lo)} – ${fmt(e.hi)} (±${(r.sigma * Math.sqrt(10) * 100).toFixed(2)}%)</div>` : '';
    const html = `<div class="mkt-ins-grid">${sec('shapes', 'Chart shapes', sh)}${sec('levels', 'Key levels', lv)}${sec('fib', 'Fibonacci', fb)}${sec('range', 'Expected range', rg)}</div>
      <div class="mkt-note px-2">Found by the browser from this chart's bars. Clues, not signals: not financial advice.</div>`;
    if (force || html !== insHtml) { insHtml = html; ins.innerHTML = html; }
  }
  if (ins) ins.addEventListener('click', e => {
    const b = e.target.closest('[data-an2]'); if (!b) return;
    an[b.dataset.an2] = an[b.dataset.an2] ? 0 : 1; localStorage.setItem(AN_STORE, JSON.stringify(an));
    renderTools(); redraw(); renderInsights(true);
  });

  // ---- the strategy form and list ----
  const lineText = ln => !ln ? '' : ln.kind === 'level' ? c.fmt(ln.price) : `${tr('Trendline')} ${c.fmt(ln.a.p)} → ${c.fmt(ln.b.p)}`;
  pane.innerHTML = `<div class="st-wrap">
    <form class="st-form" id="stForm" autocomplete="off">
      <div class="st-row"><div class="mkt-grp mkt-grp-l" id="stSide"><button type="button" data-side="1">Buy</button><button type="button" data-side="-1">Sell</button></div>
        <div class="mkt-grp mkt-grp-l" id="stTrig"><button type="button" data-trig="breakout" title="Enter when the price crosses the entry line in the trade's direction">Breakout</button><button type="button" data-trig="pullback" title="Enter when the price comes back to the entry line against the trade's direction">Pullback</button></div>
        <span class="muted small ms-auto" id="stWhere"></span></div>
      ${SLOTS.map(([k, n]) => `<div class="st-slot" data-slot="${k}"><i class="st-dot" style="background:${COL[k]}"></i><b>${n}</b>
        <span class="st-val" id="stVal-${k}"></span>
        <button type="button" class="mkt-chip" data-draw="level" title="Click the chart at the price">Level</button>
        <button type="button" class="mkt-chip" data-draw="line" title="Drag along the chart: a trendline">Trendline</button>
        <input type="number" step="any" placeholder="price" aria-label="${n}: a price" data-px>
        <button type="button" class="btn btn-sm btn-ghost st-x" data-clr title="Remove"><i class="bi bi-x"></i></button></div>`).join('')}
      <div class="st-row"><label>Volume <input type="number" min="0.0001" step="any" id="stQty" value="1"></label>
        <label class="st-chk"><input type="checkbox" id="stRep"> Again after each trade</label>
        <label class="st-name">Name <input id="stName" maxlength="60" placeholder="optional"></label></div>
      <div class="st-row"><button type="button" class="btn btn-sm btn-ghost" id="stTest" title="Run it on this chart's bars"><i class="bi bi-clock-history me-1"></i>Backtest</button>
        <button type="submit" class="btn btn-sm btn-acc" id="stSave"><i class="bi bi-play-fill me-1"></i><span>Save and run</span></button>
        <button type="button" class="btn btn-sm btn-ghost" id="stNew">New</button>
        <span class="small text-danger" id="stErr"></span></div>
      <div class="mkt-note">The manager trades it on the paper account, also with this page closed, and the deck shows each entry and exit. Paper money only.</div>
    </form>
    <div class="st-side"><div id="stBt"></div><div id="stList"></div></div></div>`;
  const form = pane.querySelector('#stForm'), q = s => pane.querySelector(s);
  function renderForm() {
    if (draft.symbol !== c.symbol() || draft.tf !== c.tf()) draft = blank();
    pane.querySelectorAll('#stSide [data-side]').forEach(b => b.classList.toggle('on', +b.dataset.side === draft.side));
    pane.querySelectorAll('#stTrig [data-trig]').forEach(b => b.classList.toggle('on', b.dataset.trig === draft.trigger));
    q('#stWhere').textContent = `${draft.symbol} · ${draft.tf}${draft.uid ? ' · ' + tr('editing') : ''}`;
    SLOTS.forEach(([k]) => {
      q('#stVal-' + k).textContent = lineText(draft[k]) || (k === 'entry' ? tr('draw it') : tr('none'));
      const inp = q(`[data-slot="${k}"] [data-px]`);
      if (document.activeElement !== inp) inp.value = draft[k] && draft[k].kind === 'level' ? draft[k].price : '';
    });
    if (document.activeElement !== q('#stQty')) q('#stQty').value = draft.qty;
    q('#stRep').checked = draft.repeat;
    if (document.activeElement !== q('#stName')) q('#stName').value = draft.name;
    q('#stSave span').textContent = draft.uid ? 'Save changes' : 'Save and run';
    renderTools(); renderBt(); redraw();
  }
  pane.addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.side) { draft.side = +b.dataset.side; bt = null; renderForm(); }
    else if (b.dataset.trig) { draft.trigger = b.dataset.trig; bt = null; renderForm(); }
    else if (b.dataset.draw) { const slot = b.closest('[data-slot]').dataset.slot; setTool(tool && tool.slot === slot && tool.kind === b.dataset.draw ? null : {slot, kind: b.dataset.draw}); }
    else if (b.hasAttribute('data-clr')) { draft[b.closest('[data-slot]').dataset.slot] = null; bt = null; renderForm(); }
  });
  pane.addEventListener('change', e => {
    const inp = e.target;
    if (inp.hasAttribute('data-px')) { const v = parseFloat(inp.value), slot = inp.closest('[data-slot]').dataset.slot; draft[slot] = v > 0 ? {kind: 'level', price: v} : null; bt = null; renderForm(); }
    else if (inp.id === 'stQty') { const v = parseFloat(inp.value); if (v > 0) draft.qty = v; bt = null; renderBt(); }
    else if (inp.id === 'stRep') { draft.repeat = inp.checked; bt = null; renderBt(); }
    else if (inp.id === 'stName') draft.name = inp.value.trim();
  });
  q('#stNew').onclick = () => { draft = blank(); bt = null; q('#stErr').textContent = ''; renderForm(); };
  q('#stTest').onclick = () => runBacktest(draft);
  form.onsubmit = async e => {
    e.preventDefault();
    q('#stErr').textContent = '';
    if (!draft.entry) { q('#stErr').textContent = tr('Draw the entry line first'); return; }
    const body = {symbol: draft.symbol, tf: draft.tf, side: draft.side, trigger: draft.trigger, entry: draft.entry, stop: draft.stop,
                  take: draft.take, qty: draft.qty, repeat: draft.repeat, name: draft.name};
    try {
      setList(draft.uid ? await api('/api/trading/strategies/edit/', {method: 'POST', json: {uid: draft.uid, ...body}})
                        : await api('/api/trading/strategies/', {method: 'POST', json: body}));
      toast(draft.uid ? 'Strategy saved' : 'Strategy saved: the manager watches it now');
      draft = blank(); bt = null; renderForm();
    } catch (err) { q('#stErr').textContent = err.message; }
  };

  function runBacktest(s) {
    if (!s.entry) { q('#stErr').textContent = tr('Draw the entry line first'); return; }
    const bars = c.bars(), tfS = TF_S[c.tf()] || 3600, times = bars.map(b => b.t);
    const from = s.entry.kind === 'line' ? Math.max(1, Math.ceil(indexOf(times, s.entry.a.t, tfS))) : 1;
    bt = {key: key(), side: s.side > 0 ? 1 : -1, name: s.name || '', from, r: backtest(bars, s, tfS, from)};
    q('#stErr').textContent = '';
    renderBt(); redraw();
  }
  function renderBt() {
    const box = q('#stBt');
    if (!bt || bt.key !== key()) { box.innerHTML = ''; return; }
    const r = bt.r, m = v => (v >= 0 ? '+' : '') + v.toLocaleString(undefined, {maximumFractionDigits: 2});
    const bars = c.bars(), when = i => bars[i] ? new Date(bars[i].t * 1000).toLocaleString(undefined, {dateStyle: 'short', timeStyle: /^(D1|W1|MN)$/.test(c.tf()) ? undefined : 'short'}) : '';
    const rows = [...r.trades, ...(r.open ? [r.open] : [])];
    box.innerHTML = `<div class="st-bt"><h6><span>Backtest</span>${bt.name ? `<span data-no-t>· ${esc(bt.name)}</span>` : ''} <span class="muted small fw-normal">${bars.length - bt.from} bars of this chart</span>
        <button type="button" class="btn btn-sm btn-ghost ms-auto" data-btx title="Hide"><i class="bi bi-x"></i></button></h6>
      <div class="st-kpi"><div><span>Trades</span><b>${r.count}</b></div><div><span>Won</span><b>${r.winRate == null ? '-' : Math.round(r.winRate * 100) + '%'}</b></div>
        <div><span>Profit</span><b class="${r.net >= 0 ? 'up' : 'down'}">${m(r.net)}</b></div>
        <div><span>Profit factor</span><b>${r.profitFactor == null ? '-' : r.profitFactor === Infinity ? '∞' : r.profitFactor.toFixed(2)}</b></div>
        <div><span>Worst drawdown</span><b class="down">${r.maxDrawdown ? '-' + r.maxDrawdown.toLocaleString(undefined, {maximumFractionDigits: 2}) : '0'}</b></div>
        <div><span>Average R</span><b>${r.avgR == null ? '-' : r.avgR.toFixed(2)}</b></div></div>
      ${rows.length ? `<table class="mkt-pos"><thead><tr><th>In</th><th class="r">Entry</th><th>Out</th><th class="r">Exit</th><th>Why</th><th class="r">Profit</th></tr></thead><tbody>${
        rows.map(t => `<tr><td>${when(t.i)}</td><td class="r">${c.fmt(t.entry)}</td><td>${t.exitI == null ? '' : when(t.exitI)}</td><td class="r">${c.fmt(t.exit)}</td>
          <td>${t.why === 'Open' ? '<span class="mkt-tag">Open</span>' : esc(t.why)}</td><td class="r ${t.profit >= 0 ? 'up' : 'down'}">${m(t.profit)}</td></tr>`).join('')}</tbody></table>`
        : '<div class="muted small">Its entry was never reached on these bars.</div>'}
      <div class="mkt-note">In the price's currency, for the volume set. Past bars only: it fills at the line (or the bar's opening when it gapped past it), the stop loss first when a bar reaches both.</div></div>`;
  }
  q('#stBt').addEventListener('click', e => { if (e.target.closest('[data-btx]')) { bt = null; renderBt(); redraw(); } });

  function renderList() {
    const box = q('#stList'), ss = list.strategies;
    if (!ss.length) { box.innerHTML = '<div class="muted small p-2">No strategy yet. Draw an entry line (and a stop loss and take profit if you like), then Save and run.</div>'; return; }
    box.innerHTML = `<table class="mkt-pos"><thead><tr><th>Strategy</th><th>Chart</th><th>Entry</th><th>State</th><th></th></tr></thead><tbody>${ss.map(s => {
      const [stt, cls] = STATE[s.state] || [s.state, ''];
      return `<tr data-uid="${s.uid}"><td><b class="${s.side > 0 ? 'up' : 'down'}">${s.side > 0 ? 'Buy' : 'Sell'}</b> <span data-no-t>${esc(s.name || '')}</span>${s.repeat ? ' <span class="mkt-tag" title="Waits for its next entry after each trade">↻</span>' : ''}</td>
        <td data-no-t>${esc(s.symbol)} · ${esc(s.tf)}</td><td><span>${s.trigger === 'pullback' ? 'Pullback' : 'Breakout'}</span> <span data-no-t>${esc(lineText(s.entry))}</span></td>
        <td><span class="st-state ${cls}">${stt}</span>${s.error ? ` <i class="bi bi-exclamation-triangle text-warning" title="${esc(s.error)}"></i>` : ''}</td>
        <td class="r st-acts"><span class="form-check form-switch d-inline-block m-0 align-middle" title="${s.on ? 'Turn it off' : 'Turn it on'}"><input class="form-check-input" type="checkbox" role="switch" aria-label="On" data-on ${s.on ? 'checked' : ''}></span>
          <button type="button" class="btn btn-sm btn-ghost" data-act="show" title="Open its chart and edit it"><i class="bi bi-pencil"></i></button>
          <button type="button" class="btn btn-sm btn-ghost" data-act="test" title="Backtest it on its chart"><i class="bi bi-clock-history"></i></button>
          <button type="button" class="btn btn-sm btn-ghost" data-act="del" title="Delete"><i class="bi bi-trash"></i></button></td></tr>`;
    }).join('')}</tbody></table>`;
  }
  const byUid = u => list.strategies.find(s => s.uid === u);
  function edit(s) {
    draft = {uid: s.uid, symbol: s.symbol, tf: s.tf, side: s.side, trigger: s.trigger, entry: JSON.parse(JSON.stringify(s.entry)),
             stop: s.stop && JSON.parse(JSON.stringify(s.stop)), take: s.take && JSON.parse(JSON.stringify(s.take)), qty: s.qty, repeat: s.repeat, name: s.name};
  }
  q('#stList').addEventListener('click', async e => {
    const tr_ = e.target.closest('[data-uid]'); if (!tr_) return;
    const s = byUid(tr_.dataset.uid); if (!s) return;
    const act = e.target.closest('[data-act]');
    if (!act) return;
    if (act.dataset.act === 'del') {
      if (!confirm(tr('Delete this strategy?') + (s.state === 'open' ? '\n' + tr('Its open trade stays on the paper account.') : ''))) return;
      try { setList(await api('/api/trading/strategies/edit/', {method: 'POST', json: {uid: s.uid, delete: true}})); if (draft.uid === s.uid) draft = blank(); renderForm(); }
      catch (err) { toast(err.message, true); }
      return;
    }
    const here = s.symbol === c.symbol() && s.tf === c.tf();
    edit(s);
    if (!here) { c.open(s.symbol, s.tf); afterLoad = act.dataset.act; return; }
    renderForm();
    if (act.dataset.act === 'test') runBacktest(draft);
  });
  q('#stList').addEventListener('change', async e => {
    if (!e.target.hasAttribute('data-on')) return;
    const s = byUid(e.target.closest('[data-uid]').dataset.uid); if (!s) return;
    try { setList(await api('/api/trading/strategies/edit/', {method: 'POST', json: {uid: s.uid, on: e.target.checked}})); }
    catch (err) { toast(err.message, true); e.target.checked = !e.target.checked; }
  });
  let afterLoad = null;                                    // after opening a strategy's chart: show it, or backtest it

  function setList(d) {
    if (!d || !d.strategies) return;
    list = d;
    renderList(); redraw();
  }

  // ---- what the strategies did: a window and a sound, once (the first tab to see it) ----
  async function poll() {
    clearTimeout(pollT);
    if (c.visible()) {
      try { setList(await api('/api/trading/strategies/')); await announce(); } catch (e) { /* locked or offline: try again */ }
    }
    pollT = setTimeout(poll, POLL_MS);
  }
  async function announce() {
    const fresh = list.events.filter(e => !e.seen && !announced.has(e.id)).reverse();
    if (!fresh.length) return;
    fresh.forEach(e => announced.add(e.id));
    const r = await api('/api/trading/strategies/seen/', {method: 'POST', json: {ids: fresh.map(e => e.id)}});
    if (!r || !r.marked) return;
    c.beep();
    if (c.refresh) c.refresh();
    const icon = e => e.kind === 'error' ? 'bi-exclamation-triangle text-warning' : e.kind === 'entry' ? 'bi-box-arrow-in-right' : 'bi-box-arrow-right';
    const w = c.overlay('mkt-st-win', `<h5><i class="bi bi-bezier2 me-2"></i>${fresh.length === 1 ? 'A strategy traded' : 'Your strategies traded'}</h5>
      ${fresh.map(e => `<div class="st-ev"><i class="bi ${icon(e)}"></i><div><div data-no-t>${esc(e.text)}</div>
        <div class="muted small" data-no-t>${new Date(e.at).toLocaleString()}${e.profit != null ? ` · <b class="${e.profit >= 0 ? 'up' : 'down'}">${(e.profit >= 0 ? '+' : '') + e.profit.toFixed(2)} USD</b>` : ''}</div></div>
        <button type="button" class="btn btn-sm btn-ghost ms-auto" data-go="${e.uid}">Open the chart</button></div>`).join('')}
      <div class="text-end mt-2"><button type="button" class="btn btn-sm btn-acc" data-ok>OK</button></div>`);
    w.o.addEventListener('click', e => {
      const go = e.target.closest('[data-go]');
      if (go) { const s = byUid(go.dataset.go); w.close(); if (s) { c.open(s.symbol, s.tf); c.showTerm('trade'); } }
      else if (e.target.closest('[data-ok]')) w.close();
    });
  }

  renderForm(); renderList(); renderInsights(true); poll();
  return {
    redraw,                                              // the chart scrolled, zoomed or resized
    data() {                                             // new bars (a load, a live update, a replay step)
      compute(); renderInsights(); renderForm();
      if (afterLoad) { const a = afterLoad; afterLoad = null; if (a === 'test') runBacktest(draft); }
    },
    cancel() { if (tool) setTool(null); },                // markets.js chose one of its own tools
    resume() { poll(); },
    pause() { clearTimeout(pollT); },
  };
}
root.MarketStudio = {math: StudioMath, attach};
})(typeof window !== 'undefined' ? window : globalThis);
