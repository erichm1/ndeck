/* Markets tab of the web panel: a chart window like MetaTrader's (Market Watch on the left, the
   chart with its timeframes and indicators in the middle, the signal and data window on the right).
   Candles come from the manager (deck/markets.py, Yahoo Finance); the chart is TradingView's
   Lightweight Charts (Apache 2.0), loaded the first time the tab opens.

   The indicators and the buy / sell summary are plain functions (MarketsMath), tested under node
   (deck/i18n/js_harness/markets_check.js). The summary is a vote of classic technical indicators,
   like a trading platform's "technical rating": not advice. */
(function (root) {
'use strict';

// ---------------- indicators: arrays as long as the input, null where there is not enough data ----------------
function sma(v, n) {
  const out = new Array(v.length).fill(null);
  let sum = 0;
  for (let i = 0; i < v.length; i++) {
    sum += v[i];
    if (i >= n) sum -= v[i - n];
    if (i >= n - 1) out[i] = sum / n;
  }
  return out;
}
function ema(v, n) {
  const out = new Array(v.length).fill(null);
  if (v.length < n) return out;
  const k = 2 / (n + 1);
  let e = v.slice(0, n).reduce((a, b) => a + b, 0) / n;     // starts at the first n values' average
  out[n - 1] = e;
  for (let i = n; i < v.length; i++) { e = v[i] * k + e * (1 - k); out[i] = e; }
  return out;
}
function rsi(c, n = 14) {                                    // Wilder's smoothing
  const out = new Array(c.length).fill(null);
  if (c.length <= n) return out;
  let gain = 0, loss = 0;
  for (let i = 1; i <= n; i++) { const d = c[i] - c[i - 1]; if (d > 0) gain += d; else loss -= d; }
  gain /= n; loss /= n;
  out[n] = loss === 0 ? 100 : 100 - 100 / (1 + gain / loss);
  for (let i = n + 1; i < c.length; i++) {
    const d = c[i] - c[i - 1];
    gain = (gain * (n - 1) + Math.max(d, 0)) / n;
    loss = (loss * (n - 1) + Math.max(-d, 0)) / n;
    out[i] = loss === 0 ? 100 : 100 - 100 / (1 + gain / loss);
  }
  return out;
}
function macd(c, fast = 12, slow = 26, sig = 9) {
  const f = ema(c, fast), s = ema(c, slow);
  const line = c.map((_, i) => f[i] == null || s[i] == null ? null : f[i] - s[i]);
  const first = line.findIndex(x => x != null);
  const signal = new Array(c.length).fill(null);
  if (first >= 0) ema(line.slice(first), sig).forEach((x, j) => { signal[first + j] = x; });
  const hist = line.map((x, i) => x == null || signal[i] == null ? null : x - signal[i]);
  return {macd: line, signal, hist};
}
function bollinger(c, n = 20, k = 2) {
  const mid = sma(c, n), upper = new Array(c.length).fill(null), lower = new Array(c.length).fill(null);
  for (let i = n - 1; i < c.length; i++) {
    let sq = 0;
    for (let j = i - n + 1; j <= i; j++) sq += (c[j] - mid[i]) ** 2;
    const sd = Math.sqrt(sq / n);
    upper[i] = mid[i] + k * sd; lower[i] = mid[i] - k * sd;
  }
  return {mid, upper, lower};
}
function stochastic(bars, n = 14, smoothK = 3, smoothD = 3) {
  const raw = bars.map((b, i) => {
    if (i < n - 1) return null;
    let hi = -Infinity, lo = Infinity;
    for (let j = i - n + 1; j <= i; j++) { hi = Math.max(hi, bars[j].h); lo = Math.min(lo, bars[j].l); }
    return hi === lo ? 50 : (b.c - lo) / (hi - lo) * 100;
  });
  const smooth = (v, m) => {
    const first = v.findIndex(x => x != null), out = new Array(v.length).fill(null);
    if (first >= 0) sma(v.slice(first), m).forEach((x, j) => { out[first + j] = x; });
    return out;
  };
  const k = smooth(raw, smoothK);
  return {k, d: smooth(k, smoothD)};
}
// where a crosses b: [{i, dir: 1 (up) | -1 (down)}]
function crosses(a, b) {
  const out = [];
  for (let i = 1; i < a.length; i++) {
    if ([a[i], b[i], a[i - 1], b[i - 1]].some(x => x == null)) continue;
    if (a[i - 1] <= b[i - 1] && a[i] > b[i]) out.push({i, dir: 1});
    else if (a[i - 1] >= b[i - 1] && a[i] < b[i]) out.push({i, dir: -1});
  }
  return out;
}

// ---------------- the summary: each indicator votes buy (1), sell (-1) or neutral (0) on the last bar ----------------
// the same distance from 0 gives the same strength either way: |score| >= 0.5 strong, >= 0.1 buy / sell
function rating(score) {
  const a = Math.abs(score), side = score > 0 ? 'buy' : 'sell';
  return a >= 0.5 ? 'Strong ' + side : a >= 0.1 ? side[0].toUpperCase() + side.slice(1) : 'Neutral';
}
function summary(bars) {
  const c = bars.map(b => b.c), i = c.length - 1, last = c[i];
  const at = v => (v && v[i] != null ? v[i] : null);
  const votes = [];
  const add = (name, value, vote, why) => votes.push({name, value, vote, why});
  const s20 = at(sma(c, 20)), s50 = at(sma(c, 50)), s200 = at(sma(c, 200));
  if (s20 != null && s50 != null)
    add('SMA 20 / 50', s20, s20 > s50 && last > s20 ? 1 : s20 < s50 && last < s20 ? -1 : 0,
        s20 > s50 ? 'fast above slow' : 'fast below slow');
  const e9 = at(ema(c, 9)), e21 = at(ema(c, 21));
  if (e9 != null && e21 != null) add('EMA 9 / 21', e9, e9 > e21 ? 1 : e9 < e21 ? -1 : 0, e9 > e21 ? 'fast above slow' : 'fast below slow');
  if (s200 != null) add('SMA 200', s200, last > s200 ? 1 : -1, last > s200 ? 'price above' : 'price below');
  const r = at(rsi(c));
  if (r != null) add('RSI (14)', r, r < 30 ? 1 : r > 70 ? -1 : 0, r < 30 ? 'oversold' : r > 70 ? 'overbought' : 'between 30 and 70');
  const m = macd(c), ml = at(m.macd), ms = at(m.signal);
  if (ml != null && ms != null) add('MACD (12, 26, 9)', ml, ml > ms ? 1 : ml < ms ? -1 : 0, ml > ms ? 'above its signal' : 'below its signal');
  const bb = bollinger(c), up = at(bb.upper), lo = at(bb.lower);
  if (up != null) add('Bollinger (20, 2)', last, last < lo ? 1 : last > up ? -1 : 0,
                      last < lo ? 'under the lower band' : last > up ? 'over the upper band' : 'inside the bands');
  const st = stochastic(bars), k = at(st.k), d = at(st.d);
  if (k != null && d != null) add('Stochastic (14, 3, 3)', k, k < 20 && k > d ? 1 : k > 80 && k < d ? -1 : 0,
                                  k < 20 ? 'oversold' : k > 80 ? 'overbought' : 'between 20 and 80');
  if (c.length > 10) {
    const mo = last - c[i - 10];
    add('Momentum (10)', mo, mo > 0 ? 1 : mo < 0 ? -1 : 0, mo > 0 ? 'rising' : mo < 0 ? 'falling' : 'flat');
  }
  const buy = votes.filter(v => v.vote > 0).length, sell = votes.filter(v => v.vote < 0).length;
  const score = votes.length ? (buy - sell) / votes.length : 0;
  return {score, rating: votes.length ? rating(score) : 'Neutral', buy, sell, neutral: votes.length - buy - sell, votes};
}

// ---------------- simulation tools: candle patterns, a range's numbers, look-alike shapes ----------------
// Candle patterns: i is the last bar of the pattern; dir is +1 bullish, -1 bearish, 0 indecision. Chart patterns
// (kind "chart") also give `from`, their first bar; i is the bar that confirms them.
function patterns(bars) {
  // candle patterns (one to three bars) and chart patterns (many bars), in bar order; each one is found
  // with the bars up to it only, so a replay sees what a trader would have seen then
  const out = [...candlePatterns(bars), ...chartPatterns(bars)];
  return out.sort((a, b) => a.i - b.i);
}
function candlePatterns(bars) {
  const out = [];
  const body = b => Math.abs(b.c - b.o), span = b => b.h - b.l, green = b => b.c > b.o, red = b => b.c < b.o;
  const upper = b => b.h - Math.max(b.o, b.c), lower = b => Math.min(b.o, b.c) - b.l, mid = b => (b.o + b.c) / 2;
  const trend = i => i >= 5 ? Math.sign(bars[i - 1].c - bars[i - 5].c) : 0;     // the 4 bars before
  const big = b => span(b) > 0 && body(b) > 0.6 * span(b);
  for (let i = 0; i < bars.length; i++) {
    const b = bars[i], p = bars[i - 1], q = bars[i - 2];
    const add = (name, dir) => out.push({i, name, dir, kind: 'candle'});
    // three bars
    if (q && p && red(q) && body(q) > 0.6 * span(q) && body(p) < 0.3 * body(q) && green(b) && b.c > (q.o + q.c) / 2) { add('Morning star', 1); continue; }
    if (q && p && green(q) && body(q) > 0.6 * span(q) && body(p) < 0.3 * body(q) && red(b) && b.c < (q.o + q.c) / 2) { add('Evening star', -1); continue; }
    if (q && p && [q, p, b].every(green) && p.c > q.c && b.c > p.c && p.o >= q.o && p.o <= q.c && b.o >= p.o && b.o <= p.c
        && [q, p, b].every(x => body(x) > 0.5 * span(x))) { add('Three white soldiers', 1); continue; }
    if (q && p && [q, p, b].every(red) && p.c < q.c && b.c < p.c && p.o <= q.o && p.o >= q.c && b.o <= p.o && b.o >= p.c
        && [q, p, b].every(x => body(x) > 0.5 * span(x))) { add('Three black crows', -1); continue; }
    // a harami, then a bar that closes beyond the first bar's opening: confirmed
    if (q && p && big(q) && red(q) && green(p) && p.o >= q.c && p.c <= q.o && body(p) < 0.6 * body(q) && green(b) && b.c > q.o) { add('Three inside up', 1); continue; }
    if (q && p && big(q) && green(q) && red(p) && p.o <= q.c && p.c >= q.o && body(p) < 0.6 * body(q) && red(b) && b.c < q.o) { add('Three inside down', -1); continue; }
    // two bars
    if (p && red(p) && green(b) && b.o <= p.c && b.c >= p.o && body(b) > body(p)) { add('Bullish engulfing', 1); continue; }
    if (p && green(p) && red(b) && b.o >= p.c && b.c <= p.o && body(b) > body(p)) { add('Bearish engulfing', -1); continue; }
    if (p && big(p) && red(p) && green(b) && b.o < p.c && b.c > mid(p) && b.c < p.o && trend(i) < 0) { add('Piercing line', 1); continue; }
    if (p && big(p) && green(p) && red(b) && b.o > p.c && b.c < mid(p) && b.c > p.o && trend(i) > 0) { add('Dark cloud cover', -1); continue; }
    if (p && big(p) && red(p) && green(b) && b.o > p.c && b.c < p.o && body(b) < 0.6 * body(p) && trend(i) < 0) { add('Bullish harami', 1); continue; }
    if (p && big(p) && green(p) && red(b) && b.o < p.c && b.c > p.o && body(b) < 0.6 * body(p) && trend(i) > 0) { add('Bearish harami', -1); continue; }
    const same = (x, y) => Math.abs(x - y) <= 0.002 * Math.max(Math.abs(x), Math.abs(y));
    if (p && red(p) && green(b) && same(p.l, b.l) && trend(i) < 0) { add('Tweezer bottom', 1); continue; }
    if (p && green(p) && red(b) && same(p.h, b.h) && trend(i) > 0) { add('Tweezer top', -1); continue; }
    // one bar
    if (!span(b)) continue;
    if (body(b) <= 0.1 * span(b)) {
      if (upper(b) <= 0.1 * span(b) && lower(b) >= 0.6 * span(b)) { add('Dragonfly doji', 1); continue; }
      if (lower(b) <= 0.1 * span(b) && upper(b) >= 0.6 * span(b)) { add('Gravestone doji', -1); continue; }
      add('Doji', 0); continue;
    }
    if (body(b) >= 0.95 * span(b) && i >= 10) {           // a big bar with almost no wicks
      const avg = bars.slice(i - 10, i).reduce((s, x) => s + body(x), 0) / 10;
      if (body(b) > 1.5 * avg) { add(green(b) ? 'Bullish marubozu' : 'Bearish marubozu', green(b) ? 1 : -1); continue; }
    }
    if (lower(b) >= 2 * body(b) && upper(b) <= body(b) * 0.5) {
      if (trend(i) < 0) { add('Hammer', 1); continue; }
      if (trend(i) > 0) { add('Hanging man', -1); continue; }
    }
    if (upper(b) >= 2 * body(b) && lower(b) <= body(b) * 0.5) {
      if (trend(i) > 0) { add('Shooting star', -1); continue; }
      if (trend(i) < 0) { add('Inverted hammer', 1); continue; }
    }
  }
  return out;
}
// Swing highs and lows: a bar higher (lower) than the k bars on each side. A swing is known k bars later.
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
function chartPatterns(bars, k = 3) {
  const out = [], n = bars.length, WAIT = 30;          // a pattern counts once the price breaks out, within 30 bars
  const add = (i, name, dir, from) => out.push({i, name, dir, kind: 'chart', from});
  const {hi, lo} = swings(bars, k);
  const maxH = (a, b) => { let m = -Infinity; for (let j = a; j <= b; j++) m = Math.max(m, bars[j].h); return m; };
  const minL = (a, b) => { let m = Infinity; for (let j = a; j <= b; j++) m = Math.min(m, bars[j].l); return m; };
  const breakAt = (from, test) => { for (let i = from; i < Math.min(n, from + WAIT); i++) if (test(i)) return i; return -1; };
  // double bottom / top: two swings at about the same price, then a close beyond the price between them
  for (let m = 1; m < lo.length; m++) {
    const a = lo[m - 1], b = lo[m], la = bars[a].l, lb = bars[b].l;
    if (b - a < 5 || Math.abs(la - lb) > 0.015 * Math.min(la, lb)) continue;
    const neck = maxH(a, b);
    if (neck < 1.03 * Math.max(la, lb)) continue;
    const i = breakAt(b + k, j => bars[j].c > neck && minL(b + 1, j) >= Math.min(la, lb));
    if (i >= 0) add(i, 'Double bottom', 1, a);
  }
  for (let m = 1; m < hi.length; m++) {
    const a = hi[m - 1], b = hi[m], ha = bars[a].h, hb = bars[b].h;
    if (b - a < 5 || Math.abs(ha - hb) > 0.015 * Math.min(ha, hb)) continue;
    const neck = minL(a, b);
    if (neck > 0.97 * Math.min(ha, hb)) continue;
    const i = breakAt(b + k, j => bars[j].c < neck && maxH(b + 1, j) <= Math.max(ha, hb));
    if (i >= 0) add(i, 'Double top', -1, a);
  }
  // head and shoulders: three swing highs, the middle one the highest, the shoulders alike; then a close
  // under the neckline (the line through the two lows between them). Upside down for the inverse.
  for (let m = 2; m < hi.length; m++) {
    const [l, h, r] = [hi[m - 2], hi[m - 1], hi[m]], [L, H, R] = [bars[l].h, bars[h].h, bars[r].h];
    if (!(H > 1.02 * L && H > 1.02 * R) || Math.abs(L - R) > 0.03 * Math.min(L, R)) continue;
    const t1 = minL(l, h), t2 = minL(h, r);
    const j1 = bars.findIndex((x, j) => j >= l && j <= h && x.l === t1), j2 = bars.findIndex((x, j) => j >= h && j <= r && x.l === t2);
    const neck = j => t1 + (t2 - t1) * (j - j1) / ((j2 - j1) || 1);
    const i = breakAt(r + k, j => bars[j].c < neck(j) && maxH(r + 1, j) < H);
    if (i >= 0) add(i, 'Head and shoulders', -1, l);
  }
  for (let m = 2; m < lo.length; m++) {
    const [l, h, r] = [lo[m - 2], lo[m - 1], lo[m]], [L, H, R] = [bars[l].l, bars[h].l, bars[r].l];
    if (!(H < 0.98 * L && H < 0.98 * R) || Math.abs(L - R) > 0.03 * Math.min(L, R)) continue;
    const t1 = maxH(l, h), t2 = maxH(h, r);
    const j1 = bars.findIndex((x, j) => j >= l && j <= h && x.h === t1), j2 = bars.findIndex((x, j) => j >= h && j <= r && x.h === t2);
    const neck = j => t1 + (t2 - t1) * (j - j1) / ((j2 - j1) || 1);
    const i = breakAt(r + k, j => bars[j].c > neck(j) && minL(r + 1, j) > H);
    if (i >= 0) add(i, 'Inverse head and shoulders', 1, l);
  }
  // a close beyond the last 20 bars' range on at least 1.5 times their volume (the first bar of a run)
  for (let i = 21; i < n; i++) {
    const b = bars[i], prev = bars.slice(i - 20, i), avgV = prev.reduce((s, x) => s + (x.v || 0), 0) / 20;
    if (!avgV || (b.v || 0) < 1.5 * avgV) continue;
    const top = Math.max(...prev.map(x => x.h)), bottom = Math.min(...prev.map(x => x.l));
    const before = bars.slice(i - 21, i - 1), pc = bars[i - 1].c;
    if (b.c > top && pc <= Math.max(...before.map(x => x.h))) add(i, 'Breakout', 1, i - 20);
    else if (b.c < bottom && pc >= Math.min(...before.map(x => x.l))) add(i, 'Breakdown', -1, i - 20);
  }
  // a gap: the bar trades wholly above (below) the bar before, by 1% or more
  for (let i = 1; i < n; i++) {
    const b = bars[i], p = bars[i - 1];
    if (b.l > p.h && b.l - p.h >= 0.01 * p.h) add(i, 'Gap up', 1, i - 1);
    else if (b.h < p.l && p.l - b.h >= 0.01 * p.l) add(i, 'Gap down', -1, i - 1);
  }
  return out;
}
// The numbers of bars a..b (inclusive): what a trader reads off a selected stretch of chart.
function rangeStats(bars, a, b) {
  if (a > b) [a, b] = [b, a];
  a = Math.max(0, a); b = Math.min(bars.length - 1, b);
  const s = bars.slice(a, b + 1);
  if (!s.length) return null;
  const high = Math.max(...s.map(x => x.h)), low = Math.min(...s.map(x => x.l));
  const open = s[0].o, close = s[s.length - 1].c;
  const rets = s.slice(1).map((x, i) => (x.c - s[i].c) / s[i].c);
  const mean = rets.length ? rets.reduce((x, y) => x + y, 0) / rets.length : 0;
  const vol = rets.length > 1 ? Math.sqrt(rets.reduce((x, r) => x + (r - mean) ** 2, 0) / (rets.length - 1)) : 0;
  let peak = s[0].c, dd = 0;
  for (const x of s) { peak = Math.max(peak, x.c); dd = Math.min(dd, (x.c - peak) / peak); }
  return {a, b, n: s.length, from: s[0].t, to: s[s.length - 1].t, open, close, change: close - open,
          changePct: open ? (close - open) / open * 100 : 0, high, low, rangePct: low ? (high - low) / low * 100 : 0,
          avgVol: s.reduce((x, y) => x + (y.v || 0), 0) / s.length, volatility: vol * 100, drawdown: dd * 100,
          up: s.filter(x => x.c > x.o).length, down: s.filter(x => x.c < x.o).length};
}
function correlation(x, y) {                    // Pearson; 0 when one of them is flat
  const n = Math.min(x.length, y.length);
  if (n < 2) return 0;
  const mx = x.slice(0, n).reduce((a, b) => a + b, 0) / n, my = y.slice(0, n).reduce((a, b) => a + b, 0) / n;
  let sxy = 0, sxx = 0, syy = 0;
  for (let i = 0; i < n; i++) { const dx = x[i] - mx, dy = y[i] - my; sxy += dx * dy; sxx += dx * dx; syy += dy * dy; }
  return sxx && syy ? sxy / Math.sqrt(sxx * syy) : 0;
}
function resample(v, m) {                       // m points along v (linear): two ranges of different lengths, side by side
  if (!v.length) return [];
  if (v.length === 1) return new Array(m).fill(v[0]);
  return Array.from({length: m}, (_, k) => {
    const x = k * (v.length - 1) / (m - 1), i = Math.floor(x), f = x - i;
    return i + 1 < v.length ? v[i] * (1 - f) + v[i + 1] * f : v[i];
  });
}
// Two selected ranges: each one's numbers, both indexed to 100 at their start, and how alike their shapes are.
function compareRanges(bars, A, B, points = 60) {
  const sa = rangeStats(bars, A[0], A[1]), sb = rangeStats(bars, B[0], B[1]);
  if (!sa || !sb) return null;
  const idx = s => bars.slice(s.a, s.b + 1).map(x => x.c / bars[s.a].c * 100);
  const la = resample(idx(sa), points), lb = resample(idx(sb), points);
  return {a: sa, b: sb, lineA: la, lineB: lb, similarity: correlation(la, lb)};
}
// Earlier stretches shaped like bars a..b (closing prices, correlation), not overlapping it or each
// other, best first, and what the price did in the `ahead` bars after each one.
function similar(bars, a, b, {top = 3, ahead = 0, min = 0.6} = {}) {
  if (a > b) [a, b] = [b, a];
  const n = b - a + 1, c = bars.map(x => x.c);
  if (n < 5) return [];
  ahead = ahead || Math.max(3, Math.round(n / 2));
  const shape = c.slice(a, b + 1), hits = [];
  for (let s = 0; s + n <= c.length; s++) {
    if (s + n > a && s < b + 1) continue;                     // overlaps the selection
    const r = correlation(shape, c.slice(s, s + n));
    if (r >= min) hits.push({a: s, b: s + n - 1, corr: r});
  }
  hits.sort((x, y) => y.corr - x.corr);
  const picked = [];
  for (const h of hits) {
    if (picked.some(p => h.a <= p.b && h.b >= p.a)) continue;
    const end = Math.min(c.length - 1, h.b + ahead);
    picked.push({...h, ahead: end - h.b, next: end > h.b ? (c[end] - c[h.b]) / c[h.b] * 100 : null});
    if (picked.length >= top) break;
  }
  return picked;
}
// A paper trade's profit at a price: side +1 buy, -1 sell.
const profit = (pos, price) => (price - pos.entry) * pos.side * pos.qty;
// Stop loss / take profit inside a bar's low..high: the price it closes at, or null.
function hitExit(pos, lo, hi) {
  if (pos.side > 0) { if (pos.sl && lo <= pos.sl) return pos.sl; if (pos.tp && hi >= pos.tp) return pos.tp; }
  else { if (pos.sl && hi >= pos.sl) return pos.sl; if (pos.tp && lo <= pos.tp) return pos.tp; }
  return null;
}

const MarketsMath = {sma, ema, rsi, macd, bollinger, stochastic, crosses, summary, rating,
                     patterns, swings, rangeStats, correlation, resample, compareRanges, similar, profit, hitExit};
root.MarketsMath = MarketsMath;
if (typeof module !== 'undefined' && module.exports) { module.exports = MarketsMath; return; }

// ---------------- the screen ----------------
const LWC_URL = 'https://cdn.jsdelivr.net/npm/lightweight-charts@5.0.9/dist/lightweight-charts.standalone.production.js';
const TFS = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1', 'W1', 'MN'];
const MORE_TFS = ['M2', 'M3', 'M10', 'M45', 'H2', 'H3', 'H6', 'H12', 'D2', 'W2'];   // built by the manager from smaller bars
const TF_UNITS = {M: ['minute', 'minutes'], H: ['hour', 'hours'], D: ['day', 'days'], W: ['week', 'weeks']};
const tfName = tf => { const m = /^([MHDW])(\d+)$/.exec(tf); return m ? `${m[2]} ${TF_UNITS[m[1]][+m[2] === 1 ? 0 : 1]}` : tf === 'MN' ? 'month' : tf; };
// the range buttons under the chart: [label, timeframe, seconds shown (0: from 1 January, -1: all)]
const RANGES = [['1D', 'M1', 86400], ['5D', 'M5', 5 * 86400], ['1M', 'M30', 31 * 86400], ['3M', 'H1', 92 * 86400],
                ['6M', 'H4', 183 * 86400], ['YTD', 'D1', 0], ['1Y', 'D1', 365 * 86400], ['5Y', 'W1', 5 * 365 * 86400], ['All', 'MN', -1]];
const CT = root.ChartTypes;                        // the chart types (market_charts.js)
const INDICATORS = [['sma20', 'SMA 20'], ['sma50', 'SMA 50'], ['ema', 'EMA 9 / 21'], ['bb', 'Bollinger'], ['vol', 'Volume'],
                    ['rsi', 'RSI'], ['macd', 'MACD'], ['marks', 'Cross signals']];
// What each indicator and pattern is, for someone new to markets (the hover cards), with references.
const INV = 'https://www.investopedia.com/terms/', WIKI = 'https://en.wikipedia.org/wiki/';
const IND_INFO = {
  sma20: {what: 'The average closing price of the last 20 bars, drawn as a line. It smooths the noise to show the short-term direction.',
          read: 'Price above the line: buyers are in control for now. Price below: sellers are. A rising line means a rising short-term trend.',
          tip: 'On D1, 20 bars is about one month of trading.',
          refs: [['Investopedia: simple moving average', INV + 's/sma.asp'], ['Wikipedia: moving average', WIKI + 'Moving_average']]},
  sma50: {what: 'The average closing price of the last 50 bars: a slower line that shows the medium-term trend.',
          read: 'Many traders treat it as support in an uptrend (the price bounces up from it) and as resistance in a downtrend.',
          tip: 'When SMA 20 crosses above SMA 50, the short-term trend turns up: see Cross signals.',
          refs: [['Investopedia: simple moving average', INV + 's/sma.asp'], ['Wikipedia: moving average', WIKI + 'Moving_average']]},
  ema: {what: 'Two exponential moving averages, of 9 and 21 bars. They weigh the latest prices more, so they turn faster than simple averages.',
        read: 'EMA 9 above EMA 21: momentum is up. When the fast one crosses under the slow one, momentum is fading.',
        tip: 'Fast lines react sooner but also give more false alarms.',
        refs: [['Investopedia: exponential moving average', INV + 'e/ema.asp'], ['Wikipedia: moving average', WIKI + 'Moving_average']]},
  bb: {what: 'Bollinger bands: a 20-bar average with a band 2 standard deviations above and below it. The bands widen when prices swing more and narrow when they calm down.',
       read: 'Touching the upper band means the price is high compared with its recent range, not that it must fall. Very narrow bands often come before a big move.',
       tip: 'In a strong trend the price can ride along one band for a long time.',
       refs: [['Investopedia: Bollinger bands', INV + 'b/bollingerbands.asp'], ['Wikipedia: Bollinger bands', WIKI + 'Bollinger_Bands']]},
  vol: {what: 'Volume: how many shares (or units) changed hands in each bar.',
        read: 'A move on high volume has more conviction than one on low volume. A breakout with no volume often fails.',
        tip: 'Compare a bar with the volume of the bars around it, not with a fixed number.',
        refs: [['Investopedia: volume', INV + 'v/volume.asp'], ['Wikipedia: volume (finance)', WIKI + 'Volume_(finance)']]},
  rsi: {what: 'The Relative Strength Index (14 bars): it compares the size of recent rises with recent falls, on a scale from 0 to 100.',
        read: 'Above 70 is called overbought (it rose fast), under 30 oversold (it fell fast). In a strong trend it can stay there for weeks.',
        tip: 'A price making a new high while the RSI makes a lower high (a divergence) warns that the move is tiring.',
        refs: [['Investopedia: RSI', INV + 'r/rsi.asp'], ['Wikipedia: relative strength index', WIKI + 'Relative_strength_index']]},
  macd: {what: 'MACD: the gap between a 12-bar and a 26-bar exponential average (the MACD line), its 9-bar average (the signal line), and the difference of the two as bars (the histogram).',
         read: 'MACD crossing above its signal line: momentum turns up. Histogram bars growing: the move is speeding up; shrinking: it is slowing.',
         tip: 'It follows the price, so it confirms trends rather than predicting them.',
         refs: [['Investopedia: MACD', INV + 'm/macd.asp'], ['Wikipedia: MACD', WIKI + 'MACD']]},
  marks: {what: 'Buy and Sell arrows where SMA 20 crosses SMA 50. Up: a short-term uptrend begins (on long averages this is called a golden cross). Down: a downtrend begins (a death cross).',
          read: 'Crosses work in clear trends and fail in sideways markets, where they flip back and forth.',
          tip: 'Check the longer timeframe first: a cross with the bigger trend is more reliable.',
          refs: [['Investopedia: golden cross', INV + 'g/goldencross.asp'], ['Investopedia: death cross', INV + 'd/deathcross.asp'],
                 ['Wikipedia: moving average crossover', WIKI + 'Moving_average_crossover']]},
};
const CANDLE_REF = ['Investopedia: candlesticks', INV + 'c/candlestick.asp'];
const PAT_INFO = {
  'Doji': {what: 'Opening and closing price almost the same: a thin body with wicks.',
           means: 'Buyers and sellers were balanced: indecision. After a long rise or fall it can warn that the move is pausing.',
           refs: [['Investopedia: doji', INV + 'd/doji.asp'], ['Wikipedia: doji', WIKI + 'Doji']]},
  'Hammer': {what: 'After a fall: a small body at the top and a long lower wick, at least twice the body.',
             means: 'Sellers pushed the price down, but buyers brought it back up before the close. A possible bottom, stronger if the next bar closes higher.',
             refs: [['Investopedia: hammer', INV + 'h/hammer.asp'], ['Wikipedia: candlestick pattern', WIKI + 'Candlestick_pattern']]},
  'Shooting star': {what: 'After a rise: a small body at the bottom and a long upper wick.',
                    means: 'Buyers pushed up, but sellers took over before the close. A possible top, stronger if the next bar closes lower.',
                    refs: [['Investopedia: shooting star', INV + 's/shootingstar.asp'], ['Wikipedia: candlestick pattern', WIKI + 'Candlestick_pattern']]},
  'Bullish engulfing': {what: 'A falling bar, then a rising bar whose body covers the whole body of the first.',
                        means: 'Buyers overpowered the sellers of the day before: a possible turn up, mostly after a fall.',
                        refs: [['Investopedia: bullish engulfing', INV + 'b/bullishengulfingpattern.asp'], CANDLE_REF]},
  'Bearish engulfing': {what: 'A rising bar, then a falling bar whose body covers the whole body of the first.',
                        means: 'Sellers overpowered the buyers of the day before: a possible turn down, mostly after a rise.',
                        refs: [['Investopedia: bearish engulfing', INV + 'b/bearishengulfingp.asp'], CANDLE_REF]},
  'Morning star': {what: 'Three bars: a big falling bar, a small bar, then a rising bar that closes above the middle of the first.',
                   means: 'Selling dried up and buyers came back: a classic bottom-reversal pattern.',
                   refs: [['Investopedia: morning star', INV + 'm/morningstar.asp'], ['Wikipedia: morning star', WIKI + 'Morning_star_(candlestick_pattern)']]},
  'Evening star': {what: 'Three bars: a big rising bar, a small bar, then a falling bar that closes below the middle of the first.',
                   means: 'Buying dried up and sellers came back: a classic top-reversal pattern.',
                   refs: [['Investopedia: evening star', INV + 'e/eveningstar.asp'], CANDLE_REF]},
  'Three white soldiers': {what: 'Three strong rising bars in a row, each opening inside the previous body and closing higher.',
                           means: 'Steady buying over three sessions: often the start of an uptrend, or its continuation.',
                           refs: [['Investopedia: three white soldiers', INV + 't/three_white_soldiers.asp'], ['Wikipedia: three white soldiers', WIKI + 'Three_white_soldiers']]},
  'Three black crows': {what: 'Three strong falling bars in a row, each opening inside the previous body and closing lower.',
                        means: 'Steady selling over three sessions: often the start of a downtrend.',
                        refs: [['Investopedia: three black crows', INV + 't/three_black_crows.asp'], ['Wikipedia: three black crows', WIKI + 'Three_black_crows']]},
  'Dragonfly doji': {what: 'A doji whose open and close sit at the top of the bar, with a long lower wick and almost no upper one.',
                     means: 'Sellers drove the price down, but buyers took it all back by the close. After a fall it can mark a bottom.',
                     refs: [['Investopedia: dragonfly doji', INV + 'd/dragonfly-doji.asp'], ['Wikipedia: doji', WIKI + 'Doji']]},
  'Gravestone doji': {what: 'A doji whose open and close sit at the bottom of the bar, with a long upper wick and almost no lower one.',
                      means: 'Buyers drove the price up, but sellers took it all back by the close. After a rise it can mark a top.',
                      refs: [['Investopedia: gravestone doji', INV + 'g/gravestone-doji.asp'], ['Wikipedia: doji', WIKI + 'Doji']]},
  'Hanging man': {what: 'After a rise: the shape of a hammer, a small body at the top and a long lower wick.',
                  means: 'Sellers managed a deep drop during the bar: buyers are losing their grip. A possible top, stronger if the next bar closes lower.',
                  refs: [['Investopedia: hanging man', INV + 'h/hangingman.asp'], ['Wikipedia: hanging man', WIKI + 'Hanging_man_(candlestick_pattern)']]},
  'Inverted hammer': {what: 'After a fall: a small body at the bottom and a long upper wick, at least twice the body.',
                      means: 'Buyers tried to push up for the first time in a while. A possible bottom, but only if the next bar closes higher.',
                      refs: [CANDLE_REF, ['Wikipedia: candlestick pattern', WIKI + 'Candlestick_pattern']]},
  'Bullish marubozu': {what: 'A big rising bar with almost no wicks: it opened at its low and closed at its high.',
                       means: 'Buyers were in control from the first trade to the last. Often the start or the continuation of a rise.',
                       refs: [['Investopedia: marubozu', INV + 'm/marubozo.asp'], ['Wikipedia: marubozu', WIKI + 'Marubozu']]},
  'Bearish marubozu': {what: 'A big falling bar with almost no wicks: it opened at its high and closed at its low.',
                       means: 'Sellers were in control from the first trade to the last. Often the start or the continuation of a fall.',
                       refs: [['Investopedia: marubozu', INV + 'm/marubozo.asp'], ['Wikipedia: marubozu', WIKI + 'Marubozu']]},
  'Bullish harami': {what: 'After a fall: a big falling bar, then a small rising bar whose body fits inside the first one.',
                     means: 'The selling lost its strength. A possible turn up, weaker than an engulfing: wait for a higher close.',
                     refs: [['Investopedia: bullish harami', INV + 'b/bullishharami.asp'], ['Wikipedia: harami', WIKI + 'Harami_(candlestick_pattern)']]},
  'Bearish harami': {what: 'After a rise: a big rising bar, then a small falling bar whose body fits inside the first one.',
                     means: 'The buying lost its strength. A possible turn down, weaker than an engulfing: wait for a lower close.',
                     refs: [['Investopedia: bearish harami', INV + 'b/bearishharami.asp'], ['Wikipedia: harami', WIKI + 'Harami_(candlestick_pattern)']]},
  'Piercing line': {what: 'After a fall: a big falling bar, then a rising bar that opens below its close and closes above its middle.',
                    means: 'Buyers erased more than half of the day before: a possible bottom.',
                    refs: [CANDLE_REF, ['Wikipedia: candlestick pattern', WIKI + 'Candlestick_pattern']]},
  'Dark cloud cover': {what: 'After a rise: a big rising bar, then a falling bar that opens above its close and closes below its middle.',
                       means: 'Sellers erased more than half of the day before: a possible top.',
                       refs: [['Investopedia: dark cloud cover', INV + 'd/darkcloud.asp'], CANDLE_REF]},
  'Tweezer bottom': {what: 'After a fall: a falling bar and a rising bar with the same low.',
                     means: 'The price was turned back at the same level twice: buyers defend it. A possible bottom.',
                     refs: [['Investopedia: tweezers', INV + 't/tweezer.asp'], CANDLE_REF]},
  'Tweezer top': {what: 'After a rise: a rising bar and a falling bar with the same high.',
                  means: 'The price was turned back at the same level twice: sellers defend it. A possible top.',
                  refs: [['Investopedia: tweezers', INV + 't/tweezer.asp'], CANDLE_REF]},
  'Three inside up': {what: 'A bullish harami (a big falling bar, then a small rising bar inside it), then a third bar that closes above the first one.',
                      means: 'The harami was confirmed: buyers took over. A turn up, more reliable than the harami alone.',
                      refs: [['Investopedia: three inside up/down', INV + 't/three-inside-updown.asp'], CANDLE_REF]},
  'Three inside down': {what: 'A bearish harami (a big rising bar, then a small falling bar inside it), then a third bar that closes below the first one.',
                        means: 'The harami was confirmed: sellers took over. A turn down, more reliable than the harami alone.',
                        refs: [['Investopedia: three inside up/down', INV + 't/three-inside-updown.asp'], CANDLE_REF]},
  // chart patterns: many bars, marked on the bar that confirms them
  'Double bottom': {what: 'Two lows at about the same price with a rise between them (the shape of a W), then a close above the top of that rise.',
                    means: 'Sellers failed twice at the same level and buyers broke through: a turn up. A common target is the height of the W, added above the breakout.',
                    refs: [['Investopedia: double bottom', INV + 'd/doublebottom.asp'], ['Wikipedia: double top and double bottom', WIKI + 'Double_top_and_double_bottom']]},
  'Double top': {what: 'Two highs at about the same price with a dip between them (the shape of an M), then a close below the bottom of that dip.',
                 means: 'Buyers failed twice at the same level and sellers broke through: a turn down. A common target is the height of the M, below the break.',
                 refs: [['Investopedia: double top', INV + 'd/doubletop.asp'], ['Wikipedia: double top and double bottom', WIKI + 'Double_top_and_double_bottom']]},
  'Head and shoulders': {what: 'Three highs, the middle one (the head) higher than the two around it (the shoulders), then a close below the neckline: the line through the two lows between them.',
                         means: 'The uptrend failed to make a new high and broke its support: one of the best-known top patterns.',
                         refs: [['Investopedia: head and shoulders', INV + 'h/head-shoulders.asp'], ['Wikipedia: head and shoulders', WIKI + 'Head_and_shoulders_(chart_pattern)']]},
  'Inverse head and shoulders': {what: 'Three lows, the middle one (the head) lower than the two around it (the shoulders), then a close above the neckline: the line through the two highs between them.',
                                 means: 'The downtrend failed to make a new low and broke its resistance: one of the best-known bottom patterns.',
                                 refs: [['Investopedia: inverse head and shoulders', INV + 'i/inverseheadandshoulders.asp'], ['Wikipedia: head and shoulders', WIKI + 'Head_and_shoulders_(chart_pattern)']]},
  'Breakout': {what: 'A close above the highest price of the last 20 bars, on at least 1.5 times their average volume.',
               means: 'The price left its recent range with strong buying behind it: often the start of a new leg up. Without the volume, many breakouts fail.',
               refs: [['Investopedia: breakout', INV + 'b/breakout.asp'], ['Wikipedia: breakout', WIKI + 'Breakout_(technical_analysis)']]},
  'Breakdown': {what: 'A close below the lowest price of the last 20 bars, on at least 1.5 times their average volume.',
                means: 'The price left its recent range with strong selling behind it: often the start of a new leg down.',
                refs: [['Investopedia: breakdown', INV + 'b/breakdown.asp'], ['Wikipedia: breakout', WIKI + 'Breakout_(technical_analysis)']]},
  'Gap up': {what: 'The whole bar traded above the high of the bar before, by 1% or more: no trades in between.',
             means: 'Surprise buying, often on news. Gaps sometimes fill (the price comes back to close them), but a gap on high volume at the start of a move often holds.',
             refs: [['Investopedia: gap', INV + 'g/gap.asp'], ['Wikipedia: gap', WIKI + 'Gap_(chart_pattern)']]},
  'Gap down': {what: 'The whole bar traded below the low of the bar before, by 1% or more: no trades in between.',
               means: 'Surprise selling, often on news. Gaps sometimes fill (the price comes back to close them), but a gap on high volume at the start of a move often holds.',
               refs: [['Investopedia: gap', INV + 'g/gap.asp'], ['Wikipedia: gap', WIKI + 'Gap_(chart_pattern)']]},
};
const PAT_NOTE = 'Patterns are clues, not signals: on their own they are right only a little more often than a coin. Look at the trend, the volume and the news.';
// the simulation tools: one drawing tool at a time; patterns is a switch of its own
const TOOLS = [['cursor', 'bi-cursor', 'Move the chart'], ['select', 'bi-bounding-box', 'Select a range'],
               ['compare', 'bi-layout-split', 'Compare two ranges'], ['similar', 'bi-intersect', 'Find similar shapes'],
               ['replay', 'bi-play-btn', 'Replay history']];
const DRAWING = ['select', 'compare', 'similar', 'replay'];
const HINTS = {select: 'Drag across the chart to select a range', compare: 'Drag range A, then range B',
               similar: 'Drag across a shape to find others like it', replay: 'Click the bar to start the replay from'};
const SPEEDS = [0.1, 0.25, 0.5, 1, 2, 3, 5, 7, 10];       // the replay's speeds
const MAX_WATCH = 40;                             // symbols in Market Watch (markets.MAX_WATCH)
const UP = '#26a69a', DOWN = '#ef5350', LIVE_MS = 2000, WATCH_MS = 4000, REPLAY_MS = 900;
const STORE = 'ndeck-markets', SIM_STORE = 'ndeck-markets-sim';
const RATING_COL = {'Strong buy': '#26c281', 'Buy': '#5fd39a', 'Neutral': '#9a9aa3', 'Sell': '#f07a78', 'Strong sell': '#ef5350'};
const ease = x => 1 - (1 - x) ** 3;
const calm = () => root.matchMedia && root.matchMedia('(prefers-reduced-motion: reduce)').matches;
const tr = s => (root.ndeckI18n ? root.ndeckI18n.t(s) : s);       // text drawn on the canvas (the page translates the rest)
const ask = (msg, opts) => (root.ndeckAsk ? root.ndeckAsk(msg, opts) : Promise.resolve(false));   // the page's modal (index.html)

function loadLib() {
  if (root.LightweightCharts) return Promise.resolve(root.LightweightCharts);
  return new Promise((ok, fail) => {
    const s = document.createElement('script');
    s.src = LWC_URL; s.onload = () => ok(root.LightweightCharts);
    s.onerror = () => fail(new Error('The chart library could not be loaded (no internet?)'));
    document.head.appendChild(s);
  });
}
function decimals(p, symbol) {
  if (/=X$/.test(symbol)) return p < 10 ? 5 : 3;               // currencies: pips
  return p >= 1 ? 2 : p >= 0.01 ? 4 : 6;
}
const tzShift = t => t - new Date(t * 1000).getTimezoneOffset() * 60;   // the chart shows the PC's local time

function mount(el, {api, esc, toast, defaults = [], forecast = null, wallet = null, portfolio = null, bot = null}) {
  const saved = JSON.parse(localStorage.getItem(STORE) || '{}');
  const st = {
    watch: saved.watch || [...new Set([...defaults, 'BTC-USD', 'EURUSD=X', 'GC=F'])].slice(0, 12),
    symbol: saved.symbol || defaults[0] || 'AAPL', tf: saved.tf || 'H1', type: saved.type || 'candles',
    ind: saved.ind || {sma20: 1, sma50: 1, vol: 1, rsi: 1, macd: 1, marks: 1}, pat: !!saved.pat,
    mode: saved.mode === 'watch' ? 'watch' : 'trade',      // watch: the live candles alone, nothing to trade
  };
  st.termH = saved.termH > 0 ? saved.termH : null;     // the trade panel's height, dragged (null: its own 240 px)
  const save = () => localStorage.setItem(STORE, JSON.stringify({watch: st.watch, symbol: st.symbol, tf: st.tf, type: st.type, ind: st.ind, pat: st.pat, mode: st.mode, termH: st.termH}));
  try { localStorage.removeItem(SIM_STORE); } catch (e) { /* the old in-browser account */ }
  let acct = null;                                   // the manager's paper account (loadAcct)
  const rpSim = {positions: [], history: [], seq: 1, result: 0};    // a replay's practice trades

  let L = null, chart = null, main = null, mainType = '', subSig = null, series = {}, bars = [], quote = null;
  let liveT = null, watchT = null, loading = 0, markersApi = null, plines = [];
  let tool = 'cursor', sel = {A: null, B: null, S: []}, drag = null, cmpNext = 'A', pats = [], ana = null;
  let rp = null;                                  // the replay: {i, playing, speed, timer}
  let studio = null, layout = null;               // layout: the other charts of the tab (market_layout.js)                              // the drawings, the analysis and the strategies (market_studio.js)
  let shown = null, anim = 0, animTo = null, introT = 0, lastDir = 1;
  const lastPx = {};
  const watching = () => st.mode === 'watch';
  const ind = () => watching() || CT.timeless(ctype()) ? {} : st.ind;   // the indicators drawn (none while watching, none on bricks or columns: they have no time)
  const patOn = () => st.pat && !watching() && CT.real(ctype());
  const ctype = () => watching() || !CT.known(st.type) ? 'candles' : st.type;      // the chart type drawn (Watch: candles)
  const typeOf = id => CT.TYPES.find(t => t[0] === id) || CT.TYPES[1];
  let rangeWant = null;                           // a range button: the span to show once its timeframe is loaded

  el.innerHTML = `
    <aside class="mkt-watch">
      <div class="mkt-h"><span>Market Watch</span><span class="mkt-live" title="Prices refresh every few seconds while this tab is open"><i></i>Live</span></div>
      <div class="mkt-add"><input class="form-control form-control-sm" id="mktQ" placeholder="Add a symbol or NVDA / AMD" aria-label="Add a symbol" title="A symbol, or a spread: a formula of symbols such as NVDA / AMD or BTC-USD - ETH-USD (spaces around a minus)">
        <button class="btn btn-sm btn-ghost" id="mktGo" title="Search"><i class="bi bi-search"></i></button>
        <button class="btn btn-sm btn-ghost" id="mktBrowse" title="All symbols: stocks, ETFs, currencies and crypto by network"><i class="bi bi-grid-3x3-gap"></i></button></div>
      <div id="mktHits"></div>
      <table class="mkt-tbl"><thead><tr><th>Symbol</th><th class="r">Last</th><th class="r">Change</th></tr></thead><tbody id="mktRows"></tbody></table>
    </aside>
    <section class="mkt-main">
      <div class="mkt-bar">
        <div class="mkt-title"><b id="mktSym"></b><span id="mktName" class="muted"></span></div>
        <div class="mkt-px"><b id="mktPx">-</b><span id="mktChg"></span></div>
        <div class="mkt-grp mkt-mode" id="mktMode">
          <button type="button" data-mode="watch" title="Only the live candles: no tools, nothing to trade"><i class="bi bi-eye me-1"></i>Watch</button>
          <button type="button" data-mode="trade" title="Indicators, tools, the signal and paper trades"><i class="bi bi-graph-up-arrow me-1"></i>Trade</button></div>
        <div class="mkt-grp" id="mktTf">${TFS.map(t => `<button type="button" data-tf="${t}">${t}</button>`).join('')}</div>
        <div class="mkt-dd" id="mktTfDd"><button type="button" class="mkt-chip" id="mktTfBtn" aria-haspopup="true" aria-expanded="false"
            title="More timeframes, or your own (M3, H2, D2…)"><i class="bi bi-clock-history"></i><span id="mktTfMore"></span><i class="bi bi-chevron-down ms-1 small"></i></button>
          <div class="mkt-menu" id="mktTfMenu" hidden>
            ${MORE_TFS.map(t => `<button type="button" data-tf="${t}"><b>${t}</b>${tfName(t)}</button>`).join('')}
            <form class="mkt-menu-f" id="mktTfForm"><input id="mktTfIn" maxlength="4" placeholder="M3, H2, D2…" aria-label="Your own timeframe"><button class="btn btn-sm btn-acc">Go</button></form>
            <div class="mkt-menu-n">Built from smaller bars. The shortest is a minute: Yahoo has no seconds.</div>
          </div></div>
        <div class="mkt-dd" id="mktTypeDd"><button type="button" class="mkt-chip" id="mktTypeBtn" aria-haspopup="true" aria-expanded="false" title="Chart type">
            <i class="bi" id="mktTypeIc"></i><span id="mktTypeName"></span><i class="bi bi-chevron-down ms-1 small"></i></button>
          <div class="mkt-menu mkt-menu-types" id="mktTypeMenu" hidden role="menu">
            ${CT.GROUPS.map(([g, gname]) => `<div class="mkt-menu-h">${gname}</div>` + CT.TYPES.filter(t => t[3] === g).map(([id, ic, name]) =>
              `<button type="button" role="menuitemradio" data-type="${id}" title="${esc(CT.INFO[id] || name)}"><i class="bi ${ic}"></i>${name}</button>`).join('')).join('')}
          </div></div>
        <div class="mkt-dd" id="mktLayDd"><button type="button" class="mkt-chip" id="mktLayBtn" aria-haspopup="true" aria-expanded="false"
            title="Layout: up to 16 charts in this tab, in sync"><i class="bi bi-grid-1x2"></i><span id="mktLayN"></span><i class="bi bi-chevron-down ms-1 small"></i></button>
          <div class="mkt-menu mkt-menu-lay" id="mktLayMenu" role="menu" hidden></div></div>
        <button type="button" class="mkt-chip mkt-al" id="mktAl" title="Price alerts: a window when a price falls to your buy level or rises to your sell level"><i class="bi bi-bell me-1"></i>Alerts <b id="mktAlN"></b></button>
        ${bot ? `<button type="button" class="mkt-chip mkt-al mkt-bot" id="mktBot" title="A bot that buys and sells on the paper account by itself, from the forecasts, until you turn it off"><i class="bi bi-robot me-1"></i>Bot</button>` : ''}
        ${wallet ? `<button type="button" class="mkt-chip mkt-wl" id="mktWl" title="Your paper account as a wallet: what you hold, by kind of asset, and every buy and sell"><i class="bi bi-wallet2 me-1"></i>Wallet</button>` : ''}
        ${portfolio ? `<button type="button" class="mkt-chip mkt-pf" id="mktPf" title="Paper portfolios for investing: target weights, monthly money, rebalancing, a benchmark and a backtest"><i class="bi bi-pie-chart me-1"></i>Portfolio</button>` : ''}
        ${forecast ? `<button type="button" class="mkt-chip mkt-fc" id="mktFc" title="Chance of a rise, scenarios and targets, from a model trained on this stock (on this PC)"><i class="bi bi-cpu me-1"></i>Forecast</button>` : ''}
      </div>
      <div class="mkt-inds" id="mktInds">${INDICATORS.map(([id, name]) => `<button type="button" data-ind="${id}">${name}</button>`).join('')}</div>
      <div class="mkt-tools">
        <div class="mkt-grp mkt-grp-l" id="mktToolGrp">${TOOLS.map(([id, ic, name]) => `<button type="button" data-tool="${id}" title="${name}"><i class="bi ${ic}"></i></button>`).join('')}</div>
        <button type="button" class="mkt-chip" id="mktPat" title="Mark the candle patterns on the chart"><i class="bi bi-stars me-1"></i>Patterns</button>
        <span class="mkt-studio-tools" id="mktStudioTools"></span>
        <div class="mkt-replay" id="mktReplay" hidden>
          <button type="button" data-rp="back" title="Previous bar"><i class="bi bi-skip-start-fill"></i></button>
          <button type="button" data-rp="play" title="Play / pause"><i class="bi bi-pause-fill"></i></button>
          <button type="button" data-rp="step" title="Next bar"><i class="bi bi-skip-end-fill"></i></button>
          <span class="mkt-grp mkt-grp-l">${SPEEDS.map(s => `<button type="button" data-speed="${s}">${s}x</button>`).join('')}</span>
          <span class="muted" id="mktRpAt"></span>
          <button type="button" class="mkt-rp-sell" data-rp="sell" title="Sell at the replay's price (practice)">Sell</button>
          <button type="button" class="mkt-rp-buy" data-rp="buy" title="Buy at the replay's price (practice)">Buy</button>
          <button type="button" data-rp="stop" title="End the replay"><i class="bi bi-stop-fill me-1"></i>End</button>
        </div>
        <span class="mkt-hint" id="mktHint"></span>
      </div>
      <div class="mkt-chart-row"><div class="mkt-dd mkt-dtb-w"><div class="mkt-dtb" id="mktDtb" role="toolbar" aria-orientation="vertical" aria-label="Drawing tools"></div>
        <div class="mkt-menu mkt-dtfly" id="mktDtFly" role="menu" hidden></div></div>
      <div class="mkt-grid" id="mktGrid"><div class="mkt-chart-wrap"><div class="mkt-chart" id="mktChart"></div>
        <div class="mkt-bands" id="mktBands"></div><svg class="mkt-studio" id="mktStudio" data-no-t aria-label="Drawings and analysis"></svg><div class="mkt-pulse" id="mktPulse" hidden></div>
        <div class="mkt-ohlc" id="mktOhlc"></div><div class="mkt-loading" id="mktLoading" hidden>Loading…</div>
        <div class="mkt-msg" id="mktMsg" hidden></div><div class="mkt-ptip" id="mktPTip" hidden></div>
        <div class="mkt-dtsel" id="mktDtSel" role="toolbar" aria-label="The selected drawing" hidden></div></div></div></div>
      <div class="mkt-ranges" id="mktRanges">${RANGES.map(([k]) => `<button type="button" data-range="${k}">${k}</button>`).join('')}
        <span class="mkt-ranges-n muted" id="mktRangeN"></span></div>
      <div class="mkt-split" id="mktSplit" role="separator" aria-orientation="horizontal" tabindex="0" aria-label="Resize the trade panel"
           title="Drag to resize the trade panel (double-click: back to its size)"></div>
      <div class="mkt-term">
        <div class="mkt-tabs">
          <button type="button" data-term="trade" class="on">Trade</button><button type="button" data-term="history">History</button>
          <button type="button" data-term="analysis">Analysis</button>
          <button type="button" data-term="strategies"><i class="bi bi-bezier2 me-1"></i>Strategies</button><button type="button" data-term="insights"><i class="bi bi-lightbulb me-1"></i>Insights</button>
          <span class="mkt-acct" id="mktAcct"></span>
        </div>
        <div class="mkt-pane" data-pane="trade">
          <div class="mkt-order">
            <label>Volume <input id="mktQty" type="number" min="0.01" step="0.01" value="1"></label>
            <label>Stop loss <input id="mktSl" type="number" step="any" placeholder="none"></label>
            <label>Take profit <input id="mktTp" type="number" step="any" placeholder="none"></label>
            <button type="button" class="btn btn-sm btn-ghost" id="mktRisk1" title="The volume that loses 1% of the equity if the stop loss is hit">1% risk</button>
            <button type="button" class="mkt-sell" id="mktSell" title="Sell at the price shown (paper money)">Sell <b id="mktSellPx">-</b></button>
            <button type="button" class="mkt-buy" id="mktBuy" title="Buy at the price shown (paper money)">Buy <b id="mktBuyPx">-</b></button>
            <span class="ms-auto"></span>
            <button type="button" class="btn btn-sm btn-ghost" id="mktCloseAll" title="Exit every open trade at its price now">Close all</button>
            <button type="button" class="btn btn-sm btn-ghost" id="mktDepBtn" title="Put test money into the paper account (admins)"><i class="bi bi-plus-circle me-1"></i>Deposit</button>
            <button type="button" class="btn btn-sm btn-ghost" id="mktReset" title="Start again with 10,000 of paper money">Reset</button>
          </div>
          <div class="mkt-risk" id="mktRiskNote"></div>
          <form class="mkt-dep" id="mktDep" hidden>
            <span>Test money (USD)</span><input id="mktDepIn" type="number" min="0.01" step="any" placeholder="Amount" aria-label="Amount">
            <button type="button" class="btn btn-sm btn-ghost" data-amt="10000">10K</button><button type="button" class="btn btn-sm btn-ghost" data-amt="1000000">1M</button>
            <button type="button" class="btn btn-sm btn-ghost" data-amt="25000000">25M</button>
            <button class="btn btn-sm btn-acc">Deposit</button>
          </form>
          ${bot ? '<div class="mkt-botbar" id="mktBotBar" hidden></div>' : ''}
          <table class="mkt-pos"><thead><tr><th>Symbol</th><th>Type</th><th class="r">Volume</th><th class="r">Entry price</th><th class="r">S/L</th>
            <th class="r">T/P</th><th class="r">Price</th><th class="r">Profit</th><th></th></tr></thead><tbody id="mktPos"></tbody></table>        </div>
        <div class="mkt-pane" data-pane="history" hidden>
          <table class="mkt-pos"><thead><tr><th>Symbol</th><th>Type</th><th class="r">Volume</th><th class="r">Entry price</th><th class="r">Exit</th>
            <th>Closed</th><th class="r">Profit</th></tr></thead><tbody id="mktHist"></tbody></table>
        </div>
        <div class="mkt-pane" data-pane="analysis" hidden><div id="mktAna"></div></div>
        <div class="mkt-pane" data-pane="strategies" hidden><div id="mktStrat"></div></div>
        <div class="mkt-pane" data-pane="insights" hidden><div id="mktInsights"></div></div>
      </div>
    </section>
    <aside class="mkt-side">
      <div class="mkt-card">
        <div class="mkt-h"><span>Signal</span><span class="muted" id="mktSigTf"></span></div>
        <div class="mkt-gauge"><div class="mkt-gauge-bar"><i id="mktNeedle"></i></div>
          <div class="mkt-gauge-lbl"><span>Strong sell</span><span>Neutral</span><span>Strong buy</span></div></div>
        <div class="mkt-rating" id="mktRating">-</div>
        <div class="mkt-counts" id="mktCounts"></div>
        <table class="mkt-votes" id="mktVotes"></table>
        <div class="mkt-note">Technical indicators only, not financial advice. Prices from Yahoo Finance, some markets are delayed.</div>
      </div>
      <div class="mkt-card">
        <div class="mkt-h"><span>Data window</span></div>
        <table class="mkt-data" id="mktData"></table>
      </div>
    </aside><div class="mkt-icard" id="mktICard" hidden></div>`;
  const $ = s => el.querySelector(s), $$ = s => [...el.querySelectorAll(s)];
  const fmt = (p, sym = st.symbol) => p == null ? '-' : Number(p).toLocaleString(undefined, {minimumFractionDigits: decimals(p, sym), maximumFractionDigits: decimals(p, sym)});
  const fmtVol = v => !v ? '-' : v >= 1e9 ? (v / 1e9).toFixed(2) + 'B' : v >= 1e6 ? (v / 1e6).toFixed(2) + 'M' : v >= 1e3 ? (v / 1e3).toFixed(1) + 'K' : String(Math.round(v));
  const pct = c => c == null ? '' : (c >= 0 ? '+' : '') + c.toFixed(2) + '%';
  const money = v => v == null ? '-' : (v > 0 ? '+' : v < 0 ? '-' : '') + Math.abs(v).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const cash = v => v.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const cls = v => v > 0 ? 'up' : v < 0 ? 'down' : '';
  const daily = () => /^(D\d+|W\d+|MN)$/.test(st.tf);
  const when = t => new Date(t * 1000).toLocaleString(undefined, daily() ? {dateStyle: 'medium'} : {dateStyle: 'short', timeStyle: 'short'});
  const raw = () => rp ? bars.slice(0, rp.i + 1) : bars;        // the market's bars (a replay: up to its bar)
  let memo = null;
  function shaped() {                                            // the bars the chart type draws (Renko: its bricks), and its box
    const r = raw(), type = ctype(), last = r[r.length - 1] || {};
    if (CT.real(type)) return {bars: r, box: null};
    if (memo && memo.type === type && memo.src === bars && memo.n === r.length && memo.t === last.t && memo.c === last.c && memo.h === last.h && memo.l === last.l) return memo.out;
    const out = CT.shape(type, r);
    memo = {type, src: bars, n: r.length, t: last.t, c: last.c, h: last.h, l: last.l, out};
    return out;
  }
  const view = () => shaped().bars;                              // what the chart shows

  // ---- Market Watch ----
  function renderWatch() {
    $('#mktRows').innerHTML = st.watch.map(s => `<tr data-sym="${esc(s)}" class="${s === st.symbol ? 'on' : ''}">
      <td><b>${esc(s)}</b><button type="button" class="mkt-x" data-del="${esc(s)}" title="Remove"><i class="bi bi-x"></i></button></td>
      <td class="r" data-px></td><td class="r" data-chg></td></tr>`).join('');
    $$('#mktRows tr').forEach(tr => tr.onclick = e => {
      if (e.target.closest('[data-del]')) {
        st.watch = st.watch.filter(s => s !== tr.dataset.sym); save(); renderWatch(); return;
      }
      if (layout && layout.openActive(tr.dataset.sym)) return;      // the layout's active chart, when it isn't this one
      open(tr.dataset.sym);
    });
    pollWatch();
  }
  // ---- price alerts (deck/alerts.py): a buy level below the price, a sell level above it ----
  // Checked with Market Watch's prices while Markets is on screen; the manager records that one fired,
  // so it fires once. A window says so, with a sound.
  let alerts = {active: [], fired: []}, alines = [], alertBox = null, alertsAt = 0;
  const ALERTS_MS = 30000;                              // the list is read again (another tab may have set one)
  const firing = new Set(), alertQueue = [];
  async function loadAlerts(res) {
    alertsAt = Date.now();
    try { alerts = res || await api('/api/trading/alerts/'); } catch (e) { return; }
    const n = alerts.active.length;
    $('#mktAlN').textContent = n ? String(n) : '';
    syncAlertLines();
    if (alertBox) renderAlertBox();
  }
  function syncAlertLines() {
    if (!main) return;
    alines.forEach(l => main.removePriceLine(l)); alines = [];
    for (const a of alerts.active.filter(x => x.symbol === st.symbol))
      alines.push(main.createPriceLine({price: a.price, color: '#f5b942', lineWidth: 1, lineStyle: 3, axisLabelVisible: true,
                                        title: tr(a.side === 'buy' ? 'Buy alert' : 'Sell alert')}));
  }
  function checkAlerts() {
    for (const a of alerts.active) {
      const p = lastPx[a.symbol];
      if (p == null || firing.has(a.uid) || (a.side === 'buy' ? p > a.price : p < a.price)) continue;
      firing.add(a.uid);
      api('/api/trading/alerts/fire/', {method: 'POST', json: {uid: a.uid, price: p}})
        .then(r => { if (r.show) { alertQueue.push(r.alert); nextAlert(); } loadAlerts(); })
        .catch(() => firing.delete(a.uid));                  // the next round tries again
    }
  }
  function beep() {                                     // two soft tones
    try {
      const ctx = new (root.AudioContext || root.webkitAudioContext)();
      [[880, 0], [1175, 0.18]].forEach(([f, at]) => {
        const o = ctx.createOscillator(), g = ctx.createGain();
        o.frequency.value = f; o.connect(g); g.connect(ctx.destination);
        g.gain.setValueAtTime(0.0001, ctx.currentTime + at);
        g.gain.exponentialRampToValueAtTime(0.18, ctx.currentTime + at + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + at + 0.16);
        o.start(ctx.currentTime + at); o.stop(ctx.currentTime + at + 0.18);
      });
      setTimeout(() => ctx.close(), 800);
    } catch (e) { /* no sound */ }
  }
  function overlay(cls, html, onClose) {               // a window over the whole panel
    const o = document.createElement('div');
    o.className = 'mkt-overlay';
    o.innerHTML = `<div class="mkt-dialog ${cls}" role="dialog" aria-modal="true">${html}</div>`;
    const close = () => { o.remove(); document.removeEventListener('keydown', key); if (onClose) onClose(); };
    const key = e => { if (e.key === 'Escape') close(); };
    o.addEventListener('mousedown', e => { if (e.target === o) close(); });
    document.addEventListener('keydown', key);
    document.body.appendChild(o);
    return {o, close};
  }
  function nextAlert() {
    if (document.querySelector('.mkt-overlay .mkt-fire') || !alertQueue.length) return;
    const a = alertQueue.shift(), buy = a.side === 'buy';
    const since = a.price_then ? (a.fired_price / a.price_then - 1) * 100 : null;
    const w = overlay(`mkt-fire ${buy ? 'buy' : 'sell'}`, `
      <div class="mkt-fire-h"><i class="bi bi-bell-fill"></i><div><small>Price alert</small><b>${esc(a.symbol)}</b></div>
        <button type="button" class="btn-close btn-close-white ms-auto" data-x aria-label="Close"></button></div>
      <div class="mkt-fire-big ${buy ? 'up' : 'down'}">${buy ? 'Good time to buy?' : 'Good time to sell?'}</div>
      <p>${esc(buy ? `${a.symbol} fell to ${fmt(a.fired_price, a.symbol)}: at or below your buy alert at ${fmt(a.price, a.symbol)}.`
                   : `${a.symbol} rose to ${fmt(a.fired_price, a.symbol)}: at or above your sell alert at ${fmt(a.price, a.symbol)}.`)}</p>
      ${a.price_then ? `<p class="muted">${esc(`Set when the price was ${fmt(a.price_then, a.symbol)}: ${pct(since)} since.`)}</p>` : ''}
      ${a.note ? `<p><span class="muted">Your note:</span> ${esc(a.note)}</p>` : ''}
      <p class="small muted">Your own level, not advice: look at the chart and the news before you trade.</p>
      <div class="mkt-fire-b">
        <button type="button" class="btn btn-sm btn-acc" data-chart><i class="bi bi-graph-up me-1"></i>Open the chart</button>
        <button type="button" class="btn btn-sm btn-ghost" data-again><i class="bi bi-arrow-repeat me-1"></i>Set it again</button>
        <button type="button" class="btn btn-sm btn-ghost" data-x>Close</button></div>`, () => setTimeout(nextAlert, 200));
    beep();
    w.o.querySelectorAll('[data-x]').forEach(b => b.onclick = w.close);
    w.o.querySelector('[data-chart]').onclick = () => { w.close(); if (st.mode === 'watch') { st.mode = 'trade'; save(); applyMode(); } open(a.symbol); };
    w.o.querySelector('[data-again]').onclick = async () => {
      try { await addAlert(a.symbol, a.side, a.price, a.note, null); toast('Alert set again'); w.close(); }
      catch (e) { toast(e.message, true); }
    };
  }
  async function addAlert(symbol, side, price, note, then) {
    const r = await api('/api/trading/alerts/', {method: 'POST', json: {symbol, side, price, note, price_then: then}});
    loadAlerts(r);
  }
  function suggestions() {                             // levels many traders watch, from the chart shown
    const v = view(), now = curPrice(st.symbol, false) ?? (v.length ? v[v.length - 1].c : null);
    if (now == null || v.length < 20) return {now, buy: [], sell: []};
    const last = v.slice(-20), c = v.map(b => b.c), bb = bollinger(c), i = c.length - 1;
    const buy = [['Lower Bollinger band', bb.lower[i]], ['Lowest of the last 20 bars', Math.min(...last.map(b => b.l))],
                 ['5% below the price now', now * 0.95], ['10% below the price now', now * 0.9]];
    const sell = [['Upper Bollinger band', bb.upper[i]], ['Highest of the last 20 bars', Math.max(...last.map(b => b.h))],
                  ['5% above the price now', now * 1.05], ['10% above the price now', now * 1.1]];
    return {now, buy: buy.filter(([, p]) => p != null && p < now), sell: sell.filter(([, p]) => p != null && p > now)};
  }
  function renderAlertBox() {
    const box = alertBox.o.querySelector('.mkt-dialog'), sg = suggestions(), sym = st.symbol;
    const away = a => lastPx[a.symbol] ? (a.price / lastPx[a.symbol] - 1) * 100 : null;
    const form = (side, label, list) => `<form class="mkt-al-f ${side === 'buy' ? 'up' : 'down'}" data-side="${side}">
        <label>${label}</label>
        <div class="mkt-al-row"><input type="number" step="any" min="0" required name="price" placeholder="${side === 'buy' ? 'Price' : 'Price'}" aria-label="Price">
          <input type="text" maxlength="80" name="note" placeholder="Note (optional)" aria-label="Note (optional)">
          <button class="btn btn-sm ${side === 'buy' ? 'btn-acc' : 'btn-ghost'}"><i class="bi bi-bell me-1"></i>Add</button></div>
        <div class="mkt-al-s">${list.map(([n, p]) => `<button type="button" class="mkt-chip" data-p="${p}" data-n="${esc(n)}" title="${esc(n)}"><span>${n}</span> <b>${fmt(p, sym)}</b></button>`).join('')}</div>
      </form>`;
    box.innerHTML = `<div class="mkt-fire-h"><i class="bi bi-bell"></i><div><small>Price alerts</small><b>${esc(sym)}</b></div>
        <span class="ms-3 muted">Price now</span> <b class="ms-1">${fmt(sg.now, sym)}</b>
        <button type="button" class="btn-close btn-close-white ms-auto" data-x aria-label="Close"></button></div>
      <div class="mkt-al-forms">${form('buy', 'Buy alert: when the price falls to', sg.buy)}${form('sell', 'Sell alert: when the price rises to', sg.sell)}</div>
      <p class="small muted mb-2">The suggestions come from the chart: levels many traders watch. They are not advice, and a price can go straight through them.</p>
      <h6 class="fc-h">Waiting <small>${alerts.active.length} / ${alerts.max || 50}</small></h6>
      ${alerts.active.length ? `<table class="wl-t"><thead><tr><th>Symbol</th><th>Alert</th><th class="r">Level</th><th class="r">Price now</th><th class="r" title="How far the price has to go">Distance</th><th>Note</th><th></th></tr></thead>
        <tbody>${alerts.active.map(a => `<tr><td><button type="button" class="mkt-al-sym" data-open="${esc(a.symbol)}">${esc(a.symbol)}</button></td>
          <td class="${a.side === 'buy' ? 'up' : 'down'}">${a.side === 'buy' ? 'Buy alert' : 'Sell alert'}</td>
          <td class="r"><b>${fmt(a.price, a.symbol)}</b></td><td class="r">${fmt(lastPx[a.symbol], a.symbol)}</td>
          <td class="r">${pct(away(a))}</td><td class="muted">${esc(a.note)}</td>
          <td class="r"><button type="button" class="mkt-x on" data-del="${esc(a.uid)}" title="Delete this alert"><i class="bi bi-x-lg"></i></button></td></tr>`).join('')}</tbody></table>`
        : '<div class="muted small">No alerts yet.</div>'}
      ${alerts.fired.length ? `<h6 class="fc-h">Fired</h6><table class="wl-t"><tbody>${alerts.fired.slice(0, 8).map(a => `<tr>
          <td><b>${esc(a.symbol)}</b></td><td class="${a.side === 'buy' ? 'up' : 'down'}">${a.side === 'buy' ? 'Buy alert' : 'Sell alert'}</td>
          <td class="r">${fmt(a.price, a.symbol)}</td><td class="r"><span class="muted">reached</span> ${fmt(a.fired_price, a.symbol)}</td>
          <td class="muted">${new Date(a.fired * 1000).toLocaleString(undefined, {dateStyle: 'short', timeStyle: 'short'})}</td></tr>`).join('')}</tbody></table>` : ''}
      <p class="small muted mt-2 mb-0">Alerts are checked while Markets is open on this PC, every few seconds. While Trading is locked, they wait.</p>`;
    box.querySelector('[data-x]').onclick = alertBox.close;
    box.querySelectorAll('.mkt-al-f').forEach(f => {
      f.querySelectorAll('[data-p]').forEach(b => b.onclick = () => {
        f.price.value = (+b.dataset.p).toFixed(decimals(+b.dataset.p, sym)); f.note.value = tr(b.dataset.n); f.price.focus();
      });
      f.onsubmit = async e => {
        e.preventDefault();
        try { await addAlert(sym, f.dataset.side, +f.price.value, f.note.value, sg.now); toast('Alert set'); }
        catch (err) { toast(err.message, true); }
      };
    });
    box.querySelectorAll('[data-del]').forEach(b => b.onclick = async () => {
      try { loadAlerts(await api('/api/trading/alerts/delete/', {method: 'POST', json: {uid: b.dataset.del}})); }
      catch (e) { toast(e.message, true); }
    });
    box.querySelectorAll('[data-open]').forEach(b => b.onclick = () => { alertBox.close(); open(b.dataset.open); });
  }
  function openAlerts() {
    if (alertBox) return;
    alertBox = overlay('mkt-alerts', '', () => { alertBox = null; });
    renderAlertBox();
    loadAlerts();
  }
  async function pollWatch() {
    clearTimeout(watchT);
    if (!visible()) return;
    const syms = [...new Set([...st.watch, ...alerts.active.map(a => a.symbol)])].slice(0, MAX_WATCH);   // and the alerts' symbols
    loadAcct();                                     // the account, valued at the prices now
    if (bot && Date.now() - botAt > BOT_MS) loadBot();   // and what the bot did
    if (Date.now() - alertsAt > ALERTS_MS) await loadAlerts();
    try {
      const rows = await api('/api/stocks/watch/?symbols=' + encodeURIComponent(syms.join(',')));
      rows.forEach(q => {
        if (q.error) return;
        const before = lastPx[q.symbol];
        lastPx[q.symbol] = q.price;
        const tr = $(`#mktRows tr[data-sym="${CSS.escape(q.symbol)}"]`);
        if (!tr) return;
        const pxEl = tr.querySelector('[data-px]'), chEl = tr.querySelector('[data-chg]');
        pxEl.textContent = fmt(q.price, q.symbol);
        chEl.textContent = pct(q.change_pct);
        chEl.className = 'r ' + cls(q.change_pct);
        tr.title = q.name + (q.exchange ? ' · ' + q.exchange : '');
        if (before != null && before !== q.price) flash(pxEl, q.price > before);   // a tick: flash like a trading platform
      });
      checkAlerts();
    } catch (e) { /* the next round tries again */ }
    watchT = setTimeout(pollWatch, WATCH_MS);
  }
  function flash(node, up) {
    node.classList.remove('tick-up', 'tick-down'); void node.offsetWidth;
    node.classList.add(up ? 'tick-up' : 'tick-down');
  }
  async function search() {
    const q = $('#mktQ').value.trim(); if (!q) return;
    if (/[/*+()]| - /.test(q)) {                       // a spread: a formula of symbols (NVDA / AMD, BTC-USD - ETH-USD)
      const sym = q.toUpperCase();
      if (!addWatch(sym)) return;
      $('#mktHits').innerHTML = ''; $('#mktQ').value = '';
      renderWatch(); open(sym); return;
    }
    $('#mktHits').innerHTML = '<div class="muted small p-1">Searching…</div>';
    try {
      const hits = await api('/api/stocks/search/?q=' + encodeURIComponent(q));
      $('#mktHits').innerHTML = hits.length ? hits.map(h => `<button type="button" class="mkt-hit" data-sym="${esc(h.symbol)}">
        <b>${esc(h.symbol)}</b><span>${esc(h.name)}</span><em>${esc(h.exchange)}</em></button>`).join('')
        : '<div class="muted small p-1">Nothing found.</div>';
      $$('#mktHits [data-sym]').forEach(b => b.onclick = () => {
        if (!st.watch.includes(b.dataset.sym)) st.watch.unshift(b.dataset.sym);
        st.watch = st.watch.slice(0, MAX_WATCH); save();
        $('#mktHits').innerHTML = ''; $('#mktQ').value = '';
        renderWatch();
        if (!(layout && layout.openActive(b.dataset.sym))) open(b.dataset.sym);
      });
    } catch (e) { $('#mktHits').innerHTML = ''; toast(e.message, true); }
  }
  // ---- All symbols: the catalog (deck/symbols.py) by kind and group, crypto by network ----
  let catalog = null, browseKind = 'stock';
  const KINDS = [['stock', 'Stocks'], ['fund', 'ETFs & indexes'], ['fx', 'Currencies & commodities'], ['crypto', 'Crypto']];
  function addWatch(sym) {                            // false: Market Watch is full
    if (st.watch.includes(sym)) return true;
    if (st.watch.length >= MAX_WATCH) { toast(`Market Watch is full (${MAX_WATCH} symbols): remove one first`, true); return false; }
    st.watch.push(sym); save(); renderWatch(); return true;
  }
  async function openBrowse() {
    const w = overlay('mkt-browse', `<div class="mkt-fire-h"><i class="bi bi-grid-3x3-gap"></i><div><small>Markets</small><b>All symbols</b></div>
        <button type="button" class="btn-close btn-close-white ms-auto" data-x aria-label="Close"></button></div>
      <div class="mkt-br-bar"><div class="mkt-br-tabs" role="tablist">${KINDS.map(([k, n]) =>
          `<button type="button" class="mkt-chip" data-kind="${k}" role="tab">${n}</button>`).join('')}</div>
        <input class="form-control form-control-sm" data-q placeholder="Filter by symbol or name" aria-label="Filter by symbol or name"></div>
      <div class="mkt-br-list"><div class="muted small p-2">Loading…</div></div>
      <p class="small muted mt-2 mb-0">Click a symbol to chart it; the + adds it to Market Watch (${MAX_WATCH} at most). For anything else on Yahoo Finance, use the search box.</p>`);
    const box = w.o.querySelector('.mkt-dialog'), q = box.querySelector('[data-q]'), list = box.querySelector('.mkt-br-list');
    box.querySelector('[data-x]').onclick = w.close;
    try { catalog = catalog || await api('/api/stocks/catalog/'); }
    catch (e) { list.innerHTML = `<div class="muted small p-2">${esc(e.message)}</div>`; return; }
    const draw = () => {
      const f = q.value.trim().toLowerCase();
      box.querySelectorAll('[data-kind]').forEach(b => b.classList.toggle('on', !f && b.dataset.kind === browseKind));
      const groups = catalog.filter(g => f || g.kind === browseKind).map(g => ({...g, items: f
        ? g.items.filter(i => i.symbol.toLowerCase().includes(f) || i.name.toLowerCase().includes(f)) : g.items}))
        .filter(g => g.items.length);
      list.innerHTML = groups.length ? groups.map(g => `<h6 class="fc-h">${esc(g.group)} <small>${g.items.length}</small></h6>
        <div class="mkt-br-grid">${g.items.map(i => { const on = st.watch.includes(i.symbol); return `<div class="mkt-br-i${i.symbol === st.symbol ? ' cur' : ''}">
          <button type="button" class="mkt-br-o" data-open="${esc(i.symbol)}" title="${esc(i.symbol)} - ${esc(i.name)}"><b>${esc(i.symbol)}</b><span>${esc(i.name)}</span></button>
          <button type="button" class="mkt-br-a${on ? ' on' : ''}" data-add="${esc(i.symbol)}" title="${on ? 'In Market Watch: click to remove' : 'Add to Market Watch'}"><i class="bi bi-${on ? 'check-lg' : 'plus-lg'}"></i></button></div>`; }).join('')}</div>`).join('')
        : '<div class="muted small p-2">Nothing found. Try the search box: it finds anything on Yahoo Finance.</div>';
    };
    box.querySelectorAll('[data-kind]').forEach(b => b.onclick = () => { browseKind = b.dataset.kind; q.value = ''; draw(); list.scrollTop = 0; });
    q.oninput = draw;
    list.onclick = e => {
      const a = e.target.closest('[data-add]'), o = e.target.closest('[data-open]');
      if (a) {
        const sym = a.dataset.add;
        if (st.watch.includes(sym)) { st.watch = st.watch.filter(s => s !== sym); save(); renderWatch(); } else addWatch(sym);
        draw();
      } else if (o) { if (st.watch.length < MAX_WATCH) addWatch(o.dataset.open); w.close(); open(o.dataset.open); }
    };
    draw(); q.focus();
  }
  $('#mktBrowse').onclick = openBrowse;
  $('#mktGo').onclick = search;
  $('#mktQ').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); search(); } };

  // ---- toolbar: every filter changes the chart in place (no new chart, no blink) ----
  function renderBar() {
    $$('#mktTf [data-tf]').forEach(b => b.classList.toggle('on', b.dataset.tf === st.tf));
    $$('#mktTfMenu [data-tf]').forEach(b => b.classList.toggle('on', b.dataset.tf === st.tf));
    $('#mktTfMore').textContent = TFS.includes(st.tf) ? '' : st.tf;
    $('#mktTfBtn').classList.toggle('on', !TFS.includes(st.tf));
    const ty = typeOf(ctype());
    $$('#mktTypeMenu [data-type]').forEach(b => { b.classList.toggle('on', b.dataset.type === ty[0]); b.setAttribute('aria-checked', String(b.dataset.type === ty[0])); });
    $('#mktTypeIc').className = 'bi ' + ty[1]; $('#mktTypeName').textContent = tr(ty[2]);
    const tl = CT.timeless(ctype());                      // no time axis: the range and replay tools need one
    $$('#mktToolGrp [data-tool]').forEach(b => { b.disabled = tl && b.dataset.tool !== 'cursor'; });
    $('#mktPat').disabled = !CT.real(ctype());
    $$('#mktInds [data-ind]').forEach(b => b.classList.toggle('on', !!st.ind[b.dataset.ind]));
    $$('#mktToolGrp [data-tool]').forEach(b => b.classList.toggle('on', b.dataset.tool === tool || (b.dataset.tool === 'replay' && !!rp)));
    $('#mktPat').classList.toggle('on', st.pat);
    $('#mktSigTf').textContent = st.tf;
    $('#mktHint').textContent = HINTS[tool] || '';
  }
  function applyMode() {                           // Watch hides every tool and trade, Trade shows them again
    el.classList.toggle('mkt-watching', watching());
    $$('#mktMode [data-mode]').forEach(b => b.classList.toggle('on', b.dataset.mode === st.mode));
    if (watching()) { if (rp) stopReplay(true); setTool('cursor'); if (ana) showAnalysis(null); }
    if (chart) { syncSeries(); draw(); fitColumns(); finishDraw(); }
  }
  if (forecast) $('#mktFc').onclick = () => forecast(st.symbol);
  if (wallet) $('#mktWl').onclick = () => wallet();
  if (portfolio) $('#mktPf').onclick = () => portfolio();
  if (bot) $('#mktBot').onclick = () => bot();
  $('#mktAl').onclick = openAlerts;
  $$('#mktMode [data-mode]').forEach(b => b.onclick = () => {
    if (st.mode === b.dataset.mode) return;
    st.mode = b.dataset.mode; save(); applyMode();
  });
  $$('#mktTf [data-tf]').forEach(b => b.onclick = () => { if (st.tf === b.dataset.tf) return; st.tf = b.dataset.tf; save(); renderBar(); load(); });
  // the drop-down menus of the bar: one open at a time, closed by a click outside or Esc
  function menu(btn, box, open) {
    const on = open ?? box.hidden;
    $$('.mkt-menu').forEach(m => { if (m !== box) { m.hidden = true; } });
    $$('.mkt-dd > button').forEach(b => b.setAttribute('aria-expanded', 'false'));
    box.hidden = !on; btn.setAttribute('aria-expanded', String(on));
    if (on) { const f = box.querySelector('input'); if (f) setTimeout(() => f.focus(), 0); }
  }
  document.addEventListener('pointerdown', e => { if (!e.target.closest('.mkt-dd')) $$('.mkt-menu').forEach(m => { m.hidden = true; }); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') $$('.mkt-menu').forEach(m => { m.hidden = true; }); });
  $('#mktTypeBtn').onclick = () => menu($('#mktTypeBtn'), $('#mktTypeMenu'));
  $('#mktTfBtn').onclick = () => menu($('#mktTfBtn'), $('#mktTfMenu'));
  function setType(id) {
    if (!CT.known(id)) return;
    if (CT.timeless(id)) { if (rp) stopReplay(true); if (tool !== 'cursor') setTool('cursor'); }
    if (!CT.real(id) && ana === 'patterns') showAnalysis(null);
    st.type = id; save(); renderBar();
    if (chart) { syncSeries(); draw(); fitColumns(); finishDraw(); }
    if (layout) layout.mainChanged();
  }
  // bricks and columns are few and have no time: the last 80 of them fill the chart
  function fitColumns() {
    if (!chart || !CT.timeless(ctype())) return;
    const n = view().length;
    chart.timeScale().setVisibleLogicalRange({from: Math.max(-0.5, n - 80), to: n + 3});
  }
  $$('#mktTypeMenu [data-type]').forEach(b => b.onclick = () => { menu($('#mktTypeBtn'), $('#mktTypeMenu'), false); setType(b.dataset.type); });
  function setTf(tf) {
    tf = String(tf || '').trim().toUpperCase();
    if (!/^(MN|[MHDW]\d{1,3})$/.test(tf)) { toast(tr('A timeframe is M, H, D or W and a number: M3, H2, D2'), true); return false; }
    if (st.tf === tf) return true;
    st.tf = tf; save(); renderBar(); load(); return true;
  }
  $$('#mktTfMenu [data-tf]').forEach(b => b.onclick = () => { menu($('#mktTfBtn'), $('#mktTfMenu'), false); setTf(b.dataset.tf); });
  $('#mktTfForm').onsubmit = e => { e.preventDefault(); if (setTf($('#mktTfIn').value)) { $('#mktTfIn').value = ''; menu($('#mktTfBtn'), $('#mktTfMenu'), false); } };
  $$('#mktRanges [data-range]').forEach(b => b.onclick = () => {
    const [k, tf, span] = RANGES.find(r => r[0] === b.dataset.range);
    rangeWant = {k, span};
    $$('#mktRanges [data-range]').forEach(x => x.classList.toggle('on', x === b));
    if (layout) layout.span(span);                      // the other charts of the layout too
    if (st.tf !== tf) { st.tf = tf; save(); renderBar(); load(); } else showRange();
  });
  function showRange() {                               // after the timeframe of a range button is loaded
    if (!rangeWant || !chart || !bars.length) return;
    const {span} = rangeWant, last = bars[bars.length - 1].t;
    rangeWant = null;
    if (span < 0) { chart.timeScale().fitContent(); return; }
    const from = span === 0 ? Date.UTC(new Date(last * 1000).getUTCFullYear(), 0, 1) / 1000 : last - span;
    const i = Math.max(0, view().findIndex(x => x.t >= from));
    chart.timeScale().setVisibleLogicalRange({from: i - 0.5, to: view().length - 1 + 4});
  }
  $$('#mktInds [data-ind]').forEach(b => b.onclick = () => {
    st.ind[b.dataset.ind] = st.ind[b.dataset.ind] ? 0 : 1; save(); renderBar();
    if (chart) { syncSeries(); draw(); refreshMarkers(); placeOverlays(); }
    if (layout) layout.refresh();                       // every chart of the layout shows the same indicators
  });
  $$('#mktToolGrp [data-tool]').forEach(b => b.onclick = () => setTool(b.dataset.tool));
  $('#mktPat').onclick = () => {
    st.pat = !st.pat; save(); renderBar();
    pats = st.pat ? patterns(view()) : [];
    refreshMarkers();
    if (layout) layout.refresh();
    if (st.pat) showAnalysis('patterns'); else if (ana === 'patterns') showAnalysis(null);
  };

  // ---- the chart ----
  const visible = () => !document.hidden && el.offsetParent !== null;
  function msg(text) { $('#mktMsg').textContent = text || ''; $('#mktMsg').hidden = !text; }
  async function open(symbol) {
    st.symbol = symbol; save();
    $$('#mktRows tr').forEach(tr => tr.classList.toggle('on', tr.dataset.sym === symbol));
    load();
  }
  async function load() {
    const my = ++loading;
    unpin();
    clearTimeout(liveT);
    if (rp) stopReplay(true);                          // another symbol or timeframe ends the replay
    $('#mktSym').textContent = st.symbol;
    $('#mktLoading').hidden = false;                   // the old chart stays until the new one is here
    try {
      L = L || await loadLib();
      const d = await api(`/api/stocks/candles/?symbol=${encodeURIComponent(st.symbol)}&tf=${st.tf}`);
      if (my !== loading) return;                      // another symbol / timeframe was chosen meanwhile
      quote = d; bars = d.bars;
      sel = {A: null, B: null, S: []}; cmpNext = 'A';
      if (ana && ana !== 'patterns') ana = null;
      msg(bars.length ? '' : 'No data for this timeframe');
      syncSeries();
      chart.timeScale().resetTimeScale();
      intro();
      if (layout) layout.mainChanged();
      if (rangeWant) setTimeout(showRange, 750);         // after the opening animation
      else $$('#mktRanges [data-range]').forEach(x => x.classList.remove('on'));
      loadAcct();                                     // the account, with this symbol's exchange rate
      liveT = setTimeout(live, LIVE_MS);
    } catch (e) {
      if (my !== loading) return;
      bars = []; if (chart) { syncSeries(); draw(); finishDraw(); }
      msg(e.message);
    } finally { if (my === loading) $('#mktLoading').hidden = true; }
  }
  async function live() {
    const my = loading;
    if (!visible()) { liveT = setTimeout(live, LIVE_MS); return; }
    try {
      const d = await api(`/api/stocks/candles/?symbol=${encodeURIComponent(st.symbol)}&tf=${st.tf}&live=1`);
      if (my !== loading || !main) return;
      const before = quote && quote.price;
      quote = {...quote, ...d, bars: undefined};
      let redraw = false, added = 0;
      for (const b of d.bars) {
        const k = bars.findIndex(x => x.t === b.t);
        if (k >= 0) { if (k < bars.length - 1 && JSON.stringify(bars[k]) !== JSON.stringify(b)) redraw = true; bars[k] = b; }
        else if (!bars.length || b.t > bars[bars.length - 1].t) { bars.push(b); added++; }
      }
      if (before != null && quote.price !== before) { lastDir = quote.price > before ? 1 : -1; if (!rp) flash($('#mktPx'), lastDir > 0); }
      if (!rp) {                                       // a replay shows the past: the new bars wait for it
        if (redraw || added > 1 || !CT.real(ctype())) { draw(); finishDraw(); }
        else {
          const b = bars[bars.length - 1];
          if (b) { tween(b, 600); if (series.vol) series.vol.update(volPoint(b)); }
          drawIndicators(view());
          if (patOn()) { pats = patterns(view()); if (added) refreshMarkers(); }
          analyse(); dataWindow(null);
        }
      }
      header(); renderTerminal();
    } catch (e) { /* keep the chart; try again */ }
    if (my === loading) liveT = setTimeout(live, LIVE_MS);
  }
  const point = (b, prev) => ({time: tzShift(b.t), ...CT.point(ctype(), b, prev)});
  const prevOf = b => { const v = view(), k = v.length - 1; return v[k] && v[k].t === b.t ? v[k - 1] : v[k]; };
  const volPoint = b => ({time: tzShift(b.t), value: b.v, color: b.c >= b.o ? 'rgba(38,166,154,.45)' : 'rgba(239,83,80,.45)'});
  const line = (pane, color, width = 1, extra = {}) => chart.addSeries(L.LineSeries, {color, lineWidth: width, priceLineVisible: false,
    lastValueVisible: false, crosshairMarkerVisible: false, ...extra}, pane);
  const precOf = () => bars.length ? decimals(bars[bars.length - 1].c, st.symbol) : 2;

  // ---- hover cards: what an indicator is; a pattern explained, with the market and the news of its day ----
  const refsHtml = refs => `<div class="mkt-refs"><span class="muted">Learn more:</span>${refs.map(([n, u]) =>
    `<a href="${u}" target="_blank" rel="noopener noreferrer"><i class="bi bi-box-arrow-up-right me-1"></i>${esc(n)}</a>`).join('')}</div>`;
  let cardT = 0, pin = null;
  const ctxCache = new Map();
  function showCard(btn, html) {
    const card = $('#mktICard');
    clearTimeout(cardT);
    card.innerHTML = html; card.hidden = false;
    const r = btn.getBoundingClientRect();
    card.style.left = Math.max(8, Math.min(innerWidth - 356, r.left)) + 'px'; card.style.top = (r.bottom + 6) + 'px';
  }
  const hideCard = () => { clearTimeout(cardT); cardT = setTimeout(() => { $('#mktICard').hidden = true; }, 250); };
  function patAt(time) {
    if (!pats.length || time == null) return null;
    const v = view();
    const at = pats.filter(p => v[p.i] && tzShift(v[p.i].t) === time);   // a chart pattern says more than a candle
    return at.find(p => p.kind === 'chart') || at[0] || null;
  }
  function unpin() { pin = null; const t = $('#mktPTip'); if (t) t.hidden = true; }
  function patTip(p) {
    if (pin) return;
    const hit = p.point ? patAt(p.time) : null;
    if (!hit) { $('#mktPTip').hidden = true; return; }
    fillTip(hit, p.point);
  }
  function ctxHtml(c) {
    if (c === undefined) return '<div class="muted">Loading the market and the news of that day…</div>';
    if (!c || c.error) return '';
    const m = c.market, out = [];
    if (m) out.push(`<div>${`S&P 500 that day: ${pct(m.sp_day * 100)}`}</div><div>${`S&P 500 over the week before: ${pct(m.sp_week * 100)}`}</div>`
                    + (m.vix != null ? `<div>${`Market mood: ${m.feel} (VIX ${m.vix})`}</div>` : ''));
    if (c.news && c.news.length) {
      out.push(`<div class="mkt-ptip-k">${c.mood ? `Headlines of those days: ${c.mood}` : 'Headlines of those days'}</div>` +
        c.news.slice(0, 4).map(n => `<a class="mkt-ptip-n" href="${esc(n.link)}" target="_blank" rel="noopener noreferrer"><span class="${n.mood === 'Positive' ? 'up' : n.mood === 'Negative' ? 'down' : 'muted'}">${esc(n.mood)}</span> ${esc(n.title)} <span class="muted">${esc(n.source)}</span></a>`).join(''));
    } else if (c.pending) out.push('<div class="muted">Loading the news of those days…</div>');
    else if (c.note === 'before') out.push('<div class="muted">The news archive starts in 2017.</div>');
    else if (c.busy) out.push('<div class="muted">The news archive is busy right now: try again in a moment.</div>');
    else if (c.news) out.push('<div class="muted">No news found for those days.</div>');
    out.push(`<a class="mkt-ptip-s" href="${esc(c.search)}" target="_blank" rel="noopener noreferrer"><i class="bi bi-search me-1"></i>Search those days on Google News</a>`);
    return out.join('');
  }
  function fillTip(hit, point) {
    const tip = $('#mktPTip'), v = view(), b = v[hit.i], info = PAT_INFO[hit.name] || {};
    const n = Math.min(5, v.length - 1 - hit.i), next = n > 0 ? (v[hit.i + n].c / b.c - 1) * 100 : null;
    const day = new Date(b.t * 1000).toISOString().slice(0, 10), key = st.symbol + ' ' + day;
    tip.dataset.key = key;
    tip.innerHTML = `<div class="mkt-ptip-h"><b class="${cls(hit.dir)}">${tr(hit.name)}</b><span class="muted">${when(b.t)}</span>
        ${pin ? '<button type="button" class="mkt-ptip-x" data-x aria-label="Close">&times;</button>' : ''}</div>
      ${hit.kind === 'chart' ? `<p class="muted">${`Formed over ${hit.i - hit.from + 1} bars, from ${when(v[hit.from].t)}`}</p>` : ''}
      <p>${info.what || ''}</p><div class="mkt-ptip-k">What it can mean</div><p>${info.means || ''}</p>
      ${next != null ? `<p class="${cls(next)}">${`What came next: ${pct(next)} in ${n} bars`}</p>` : ''}
      <div class="mkt-ptip-k">The market and the news</div><div id="mktPCtx">${ctxHtml(ctxCache.get(key))}</div>
      <p class="muted small mt-2">${PAT_NOTE}</p>
      ${pin ? refsHtml(info.refs || []) : '<div class="muted small">Click the bar to keep this open, with the news and the references.</div>'}`;
    tip.classList.toggle('pinned', !!pin);
    tip.hidden = false;
    const wrap = tip.parentElement, W = wrap.clientWidth, H = wrap.clientHeight;
    const x = point.x + 18 + tip.offsetWidth > W ? point.x - 18 - tip.offsetWidth : point.x + 18;
    tip.style.left = Math.max(4, x) + 'px';
    tip.style.top = Math.max(4, Math.min(H - tip.offsetHeight - 4, point.y - 30)) + 'px';
    loadCtx(tip, key, day);
  }
  function candleAt(time) {
    if (time == null) return -1;
    const v = view();
    for (let i = v.length - 1; i >= 0; i--) if (tzShift(v[i].t) === time) return i;
    return -1;
  }
  // a click on a candle: its numbers, the indicators on that bar, what came next and that day's market and news
  function candleTip(i, point) {
    const tip = $('#mktPTip'), v = view(), b = v[i], prev = v[i - 1];
    const range = b.h - b.l, body = Math.abs(b.c - b.o), share = range > 0 ? body / range : 0;
    const kind = range > 0 && share < 0.1 ? 'Doji' : b.c >= b.o ? 'Bullish candle' : 'Bearish candle';
    const closes = v.slice(0, i + 1).map(x => x.c), at = a => a[a.length - 1];
    const r = at(rsi(closes)), s20 = at(sma(closes, 20)), s50 = at(sma(closes, 50)), e9 = at(ema(closes, 9)), e21 = at(ema(closes, 21));
    const vols = v.slice(Math.max(0, i - 20), i).map(x => x.v).filter(x => x > 0);
    const avgV = vols.length ? vols.reduce((a, x) => a + x, 0) / vols.length : 0;
    const n = Math.min(5, v.length - 1 - i), next = n > 0 ? (v[i + n].c / b.c - 1) * 100 : null;
    const chg = b.o ? (b.c - b.o) / b.o * 100 : null, gap = prev && prev.c ? (b.c - prev.c) / prev.c * 100 : null;
    const dp = decimals(b.c, st.symbol), fd = x => Number(x).toLocaleString(undefined, {minimumFractionDigits: dp, maximumFractionDigits: dp});
    const row = (k, x, c = '', note = '') => `<tr><td>${k}</td><td class="r ${c}">${x}</td>${note ? `<td class="muted">${note}</td>` : '<td></td>'}</tr>`;
    const side = (ma, label) => ma == null ? '' : row(label, fmt(ma), '', b.c >= ma ? 'close above' : 'close below');
    const day = new Date(b.t * 1000).toISOString().slice(0, 10), key = st.symbol + ' ' + day, pat = patAt(tzShift(b.t));
    tip.dataset.key = key;
    tip.innerHTML = `<div class="mkt-ptip-h"><b class="${kind === 'Doji' ? '' : cls(b.c - b.o)}">${kind}</b><span class="muted">${when(b.t)}</span>
        <button type="button" class="mkt-ptip-x" data-x aria-label="Close">&times;</button></div>
      <table class="mkt-ctab"><tbody>
        ${row('Opening', fmt(b.o))}${row('High', fmt(b.h))}${row('Low', fmt(b.l))}${row('Closing', fmt(b.c), cls(b.c - b.o))}
        ${row('Change', pct(chg), cls(chg), 'open to close')}
        ${gap != null ? row('From the previous close', pct(gap), cls(gap)) : ''}
        ${row('Range', fd(range), '', b.o ? `${(range / b.o * 100).toFixed(2)}%` : '')}
        ${row('Body', `${Math.round(share * 100)}%`, '', 'of the range')}
        ${row('Upper wick', fd(b.h - Math.max(b.o, b.c)))}${row('Lower wick', fd(Math.min(b.o, b.c) - b.l))}
        ${row('Volume', fmtVol(b.v), '', avgV && b.v ? `${(b.v / avgV).toFixed(1)}× the 20-bar average` : '')}
      </tbody></table>
      ${r != null || s20 != null || e21 != null ? `<div class="mkt-ptip-k">Indicators on this bar</div><table class="mkt-ctab"><tbody>
        ${r != null ? row('RSI (14)', r.toFixed(1), '', r >= 70 ? 'overbought' : r <= 30 ? 'oversold' : 'between 30 and 70') : ''}
        ${side(s20, 'SMA 20')}${side(s50, 'SMA 50')}
        ${e9 != null && e21 != null ? row('EMA 9 / 21', `${fmt(e9)} / ${fmt(e21)}`, '', e9 >= e21 ? 'fast above slow' : 'fast below slow') : ''}
      </tbody></table>` : ''}
      ${pat ? `<p class="mt-1">${`Pattern on this bar: ${tr(pat.name)}`}</p>` : ''}
      ${next != null ? `<p class="${cls(next)}">${`What came next: ${pct(next)} in ${n} bars`}</p>` : '<p class="muted">The last bar: nothing came after it yet.</p>'}
      <div class="mkt-ptip-k">The market and the news</div><div id="mktPCtx">${ctxHtml(ctxCache.get(key))}</div>`;
    tip.classList.add('pinned');
    tip.hidden = false;
    const wrap = tip.parentElement, W = wrap.clientWidth, H = wrap.clientHeight;
    const x = point.x + 18 + tip.offsetWidth > W ? point.x - 18 - tip.offsetWidth : point.x + 18;
    tip.style.left = Math.max(4, x) + 'px';
    tip.style.top = Math.max(4, Math.min(H - tip.offsetHeight - 4, point.y - 30)) + 'px';
    loadCtx(tip, key, day);
  }
  function loadCtx(tip, key, day) {
    if (!ctxCache.has(key)) {                         // the market at once, the news (GDELT, slow) after
      ctxCache.set(key, undefined);
      const url = `/api/forecast/context/?s=${encodeURIComponent(st.symbol)}&d=${day}`;
      const show = c => { const box = $('#mktPCtx'); if (box && !tip.hidden && tip.dataset.key === key) box.innerHTML = ctxHtml(c); };
      api(url + '&news=0').catch(e => ({error: e.message})).then(c => {
        if (ctxCache.get(key) === undefined) { ctxCache.set(key, c); show(c); }
        if (!c || !c.pending) return;
        api(url).catch(() => ({...c, pending: false, busy: true})).then(full => {
          if (full.busy) ctxCache.delete(key); else ctxCache.set(key, full);   // busy: ask again next time
          show(full);
        });
      });
    }
  }
  $('#mktPTip').onclick = e => { if (e.target.closest('[data-x]')) unpin(); };

  // the trade panel under the chart: drag its top edge (or arrow keys on it) to give the chart or the panel more room.
  // The chart follows its box (autoSize); the bands, drawings and pulse are placed again when that box changes.
  const TERM_MIN = 120, CHART_MIN = 180;
  function termHeight(h, keep = true) {
    const term = el.querySelector('.mkt-term'), wrap = el.querySelector('.mkt-chart-wrap');
    if (!term || !wrap) return;
    if (h == null) { term.style.height = ''; st.termH = null; }
    else {
      const room = term.offsetHeight + wrap.clientHeight - CHART_MIN;   // what the chart can give away
      const v = Math.round(Math.max(TERM_MIN, Math.min(h, Math.max(TERM_MIN, room))));
      term.style.height = v + 'px';
      if (keep) st.termH = v;
    }
    $('#mktSplit').setAttribute('aria-valuenow', term.offsetHeight);
  }
  (() => {
    const bar = $('#mktSplit');
    let y0 = 0, h0 = 0, dragging = false;
    bar.addEventListener('pointerdown', e => {
      if (e.button !== 0) return;
      dragging = true; y0 = e.clientY; h0 = el.querySelector('.mkt-term').offsetHeight;
      bar.setPointerCapture(e.pointerId); bar.classList.add('on'); document.body.classList.add('mkt-resizing');
      e.preventDefault();
    });
    bar.addEventListener('pointermove', e => { if (dragging) termHeight(h0 - (e.clientY - y0)); });
    const end = () => { if (!dragging) return; dragging = false; bar.classList.remove('on'); document.body.classList.remove('mkt-resizing'); save(); };
    bar.addEventListener('pointerup', end);
    bar.addEventListener('pointercancel', end);
    bar.addEventListener('dblclick', () => { termHeight(null); save(); });
    bar.addEventListener('keydown', e => {
      const d = e.key === 'ArrowUp' ? 20 : e.key === 'ArrowDown' ? -20 : 0;
      if (!d) return;
      e.preventDefault(); termHeight(el.querySelector('.mkt-term').offsetHeight + d); save();
    });
    let raf = 0;
    new ResizeObserver(() => {                         // the chart's box changed: a drag, the window, a side panel
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => { if (st.termH) termHeight(st.termH, false); placeOverlays(); });
    }).observe(el.querySelector('.mkt-chart-wrap'));
    if (st.termH) requestAnimationFrame(() => termHeight(st.termH, false));
  })();
  $('#mktICard').onmouseenter = () => clearTimeout(cardT);
  $('#mktICard').onmouseleave = hideCard;
  el.querySelectorAll('#mktInds [data-ind]').forEach(b => {
    const i = IND_INFO[b.dataset.ind];
    if (!i) return;
    b.onmouseenter = () => showCard(b, `<h6>${esc(b.textContent)}</h6><p>${i.what}</p><div class="mkt-ptip-k">How to read it</div><p>${i.read}</p>
      <p class="muted">${i.tip}</p>${refsHtml(i.refs)}`);
    b.onmouseleave = hideCard;
  });
  $('#mktPat').onmouseenter = () => showCard($('#mktPat'), `<h6>${esc(tr('Patterns'))}</h6><p>Candle patterns are shapes of one to three bars that traders read as a hint of what buyers and sellers are doing. Hover a marked bar to see the pattern explained, what came next, and the market and the news of that day.</p>
    <p>Chart patterns (square marks) take many bars: double tops and bottoms, head and shoulders, breakouts and gaps. They are marked on the bar that confirms them, once the price breaks out.</p>
    <p class="muted">${PAT_NOTE}</p>${refsHtml([CANDLE_REF, ['Wikipedia: candlestick pattern', WIKI + 'Candlestick_pattern'], ['Wikipedia: chart pattern', WIKI + 'Chart_pattern']])}`);
  $('#mktPat').onmouseleave = hideCard;

  function ensureChart() {
    if (chart) return;
    chart = L.createChart($('#mktChart'), {
      autoSize: true,
      layout: {background: {type: 'solid', color: '#0b0b0c'}, textColor: '#a9a9b2', fontSize: 11,
               panes: {separatorColor: '#26262b', separatorHoverColor: '#3a3a41'}},
      grid: {vertLines: {color: '#16161a'}, horzLines: {color: '#16161a'}},
      crosshair: {mode: L.CrosshairMode.Normal},
      rightPriceScale: {borderColor: '#26262b'},
      timeScale: {borderColor: '#26262b', secondsVisible: false, rightOffset: 6},
    });
    chart.subscribeCrosshairMove(p => { dataWindow(p.time != null ? p.time : null); patTip(p); if (layout) layout.mainCross(p); });
    chart.timeScale().subscribeVisibleTimeRangeChange(r => { if (layout) layout.mainRange(r); });
    chart.subscribeClick(p => {                        // a click on a pattern keeps its tooltip open (links, news)
      if (tool !== 'cursor') return;
      const hit = patAt(p.time), i = p.point ? candleAt(p.time) : -1;
      if (hit && p.point) { pin = hit; fillTip(hit, p.point); }
      else if (i >= 0 && !(pin && pin.candle === i)) { pin = {candle: i}; candleTip(i, p.point); }   // a candle: its details
      else if (pin) unpin();                         // the same candle again, or off the bars: closed
    });
    chart.timeScale().subscribeVisibleLogicalRangeChange(placeOverlays);
    chart.timeScale().subscribeSizeChange(placeOverlays);
  }
  // the chart's series follow the filters: only what changed is added or taken away
  function syncSeries() {
    ensureChart();
    const prec = precOf(), priceFormat = {type: 'price', precision: prec, minMove: 1 / 10 ** prec};
    if (!main || mainType !== ctype()) {                // a new main series first, then the old one goes (pane 0 never empties)
      const old = main;
      main = CT.makeMain(L, chart, ctype(), priceFormat);
      if (old) { if (markersApi) markersApi.detach(); chart.removeSeries(old); }
      markersApi = null; plines = []; mainType = ctype(); shown = null;
    }
    main.applyOptions({priceFormat});
    chart.applyOptions({timeScale: {timeVisible: !daily()}});
    const make = {
      vol: () => { const s = chart.addSeries(L.HistogramSeries, {priceFormat: {type: 'volume'}, priceScaleId: 'vol', lastValueVisible: false, priceLineVisible: false}, 0);
                   s.priceScale().applyOptions({scaleMargins: {top: 0.82, bottom: 0}}); return s; },
      sma20: () => line(0, '#f5c542'), sma50: () => line(0, '#4ea1ff'), ema9: () => line(0, '#ff8a3d'), ema21: () => line(0, '#c77dff'),
      bbU: () => line(0, 'rgba(150,150,170,.8)', 1, {lineStyle: 2}), bbM: () => line(0, 'rgba(150,150,170,.5)'),
      bbL: () => line(0, 'rgba(150,150,170,.8)', 1, {lineStyle: 2}),
    };
    const want = {vol: ind().vol, sma20: ind().sma20, sma50: ind().sma50, ema9: ind().ema, ema21: ind().ema, bbU: ind().bb, bbM: ind().bb, bbL: ind().bb};
    for (const k in want) {
      if (want[k] && !series[k]) series[k] = make[k]();
      else if (!want[k] && series[k]) { chart.removeSeries(series[k]); delete series[k]; }
    }
    // RSI and MACD have their own panes under the price: set up again when that pair changes
    const sig = (ind().rsi ? 'r' : '') + (ind().macd ? 'm' : '');
    if (sig !== subSig) {
      ['rsi', 'macdH', 'macdL', 'macdS'].forEach(k => { if (series[k]) { chart.removeSeries(series[k]); delete series[k]; } });
      while (chart.panes().length > 1) chart.removePane(chart.panes().length - 1);
      let pane = 1;
      if (ind().rsi) {
        series.rsi = line(pane, '#b388ff', 1.5, {lastValueVisible: true, priceFormat: {type: 'price', precision: 1, minMove: 0.1}});
        [70, 30].forEach(p => series.rsi.createPriceLine({price: p, color: '#55555e', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: ''}));
        pane++;
      }
      if (ind().macd) {
        series.macdH = chart.addSeries(L.HistogramSeries, {priceLineVisible: false, lastValueVisible: false, priceFormat: {type: 'price', precision: prec + 1, minMove: 1 / 10 ** (prec + 1)}}, pane);
        series.macdL = line(pane, '#4ea1ff'); series.macdS = line(pane, '#ff8a3d');
      }
      subSig = sig;
    }
    chart.panes().forEach((p, i) => p.setStretchFactor(i ? 1 : 4));    // the price takes ~2/3, RSI and MACD share the rest
    syncPriceLines();
  }
  // all the data, or its first k bars (the opening animation)
  function draw(k) {
    if (!main) return;
    const v = view(), s = k == null ? v : v.slice(0, k);
    cancelAnimationFrame(anim); anim = 0; animTo = null;
    main.setData(s.map((b, i) => point(b, s[i - 1])));
    CT.afterData(ctype(), main, s, shaped().box);
    if (series.vol) series.vol.setData(s.map(volPoint));
    drawIndicators(s);
    shown = s.length ? {...s[s.length - 1]} : null;
  }
  function finishDraw() {
    pats = patOn() ? patterns(view()) : [];
    refreshMarkers(); placeOverlays(); header(); analyse(); dataWindow(null); renderTerminal(); renderAnalysis();
  }
  // a new symbol or timeframe: the series is drawn from left to right
  function intro() {
    cancelAnimationFrame(introT);
    if (markersApi) markersApi.setMarkers([]);    // the old markers' times aren't in the new bars: finishDraw sets them again
    draw();
    if (CT.timeless(ctype())) { fitColumns(); finishDraw(); return; }
    const n = view().length, range = chart.timeScale().getVisibleLogicalRange();
    if (n < 3 || calm() || !range) { finishDraw(); return; }
    const from = Math.max(1, Math.min(n - 1, Math.floor(range.from))), t0 = performance.now(), D = 700;
    const step = now => {
      const x = Math.min(1, (now - t0) / D);
      draw(from + Math.round((n - from) * ease(x)));
      chart.timeScale().setVisibleLogicalRange(range);
      placePulse();
      if (x < 1) introT = requestAnimationFrame(step); else finishDraw();
    };
    introT = requestAnimationFrame(step);
  }
  // the last bar moves to its new values instead of jumping (a new bar grows from its opening price)
  function tween(to, D) {
    if (!main) return;
    if (!CT.real(ctype())) { draw(); placePulse(); return; }    // Heikin-Ashi, bricks: worked out again from the bars
    if (anim) { cancelAnimationFrame(anim); if (animTo && animTo.t !== to.t) main.update(point(animTo, prevOf(animTo))); }
    const from = shown && shown.t === to.t ? {...shown} : {t: to.t, o: to.o, h: to.o, l: to.o, c: to.o, v: 0};
    if (to.c !== from.c) lastDir = to.c > from.c ? 1 : -1;
    animTo = to;
    if (calm() || D < 60) { main.update(point(to, prevOf(to))); shown = {...to}; anim = 0; placePulse(); return; }
    const t0 = performance.now();
    const step = now => {
      const x = ease(Math.min(1, (now - t0) / D)), m = k => from[k] + (to[k] - from[k]) * x;
      const b = {t: to.t, o: to.o, c: m('c'), v: to.v};
      b.h = Math.max(m('h'), b.c, b.o); b.l = Math.min(m('l'), b.c, b.o);
      main.update(point(x < 1 ? b : to, prevOf(to))); shown = x < 1 ? b : {...to};
      placePulse();
      anim = x < 1 ? requestAnimationFrame(step) : 0;
      if (!anim) animTo = null;
    };
    anim = requestAnimationFrame(step);
  }
  function drawIndicators(s) {
    if (!chart) return;
    const c = s.map(b => b.c), t = s.map(b => tzShift(b.t));
    const set = (ser, v) => ser && ser.setData(v.map((x, i) => x == null ? {time: t[i]} : {time: t[i], value: x}));
    if (series.sma20) set(series.sma20, sma(c, 20));
    if (series.sma50) set(series.sma50, sma(c, 50));
    if (series.ema9) { set(series.ema9, ema(c, 9)); set(series.ema21, ema(c, 21)); }
    if (series.bbU) { const b = bollinger(c); set(series.bbU, b.upper); set(series.bbM, b.mid); set(series.bbL, b.lower); }
    if (series.rsi) set(series.rsi, rsi(c));
    if (series.macdL) {
      const m = macd(c);
      set(series.macdL, m.macd); set(series.macdS, m.signal);
      series.macdH.setData(m.hist.map((x, i) => x == null ? {time: t[i]} : {time: t[i], value: x, color: x >= 0 ? 'rgba(38,166,154,.6)' : 'rgba(239,83,80,.6)'}));
    }
  }
  // the bar a moment falls in (a trade made on another timeframe still gets its arrow)
  function barAt(v, t) {
    let lo = 0, hi = v.length - 1, at = -1;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (v[m].t <= t) { at = m; lo = m + 1; } else hi = m - 1; }
    return at;
  }
  function refreshMarkers() {
    if (!main) return;
    const v = view(), list = [];
    if (v.length) {
      const c = v.map(b => b.c), t = v.map(b => tzShift(b.t));
      if (ind().marks)                                // where the fast average crosses the slow one: an expert advisor's arrows
        crosses(sma(c, 20), sma(c, 50)).forEach(({i, dir}) => list.push(dir > 0
          ? {time: t[i], position: 'belowBar', color: UP, shape: 'arrowUp', text: tr('Buy')}
          : {time: t[i], position: 'aboveBar', color: DOWN, shape: 'arrowDown', text: tr('Sell')}));
      pats.forEach(p => list.push({time: t[p.i], position: p.dir < 0 ? 'aboveBar' : 'belowBar', shape: p.kind === 'chart' ? 'square' : 'circle',
        size: p.kind === 'chart' ? 0.8 : 0.5,
        color: p.dir > 0 ? '#5fd39a' : p.dir < 0 ? '#f07a78' : '#9a9aa3', text: p.name === 'Doji' ? '' : tr(p.name)}));
      const end = v[v.length - 1].t;                    // a replay hides what was traded after its bar
      const mine = watching() ? [] : [...openTrades(), ...rpSim.history, ...(acct ? acct.history : [])].filter(p => p.symbol === st.symbol && p.t <= end);
      for (const p of mine) {
        const i = barAt(v, p.t);
        if (i >= 0 && !(p.exit == null && v[i].t < p.t - 86400 * 40))
          list.push({time: t[i], position: p.side > 0 ? 'belowBar' : 'aboveBar', color: p.side > 0 ? '#4ea1ff' : '#ff8a3d',
                     shape: p.side > 0 ? 'arrowUp' : 'arrowDown', text: `${p.via === 'bot' ? tr('Bot') + ' ' : ''}${tr(p.side > 0 ? 'Buy' : 'Sell')} ${p.qty}`});
        if (p.exit != null && p.tExit && p.tExit <= end) {
          const j = barAt(v, p.tExit);
          if (j >= 0) list.push({time: t[j], position: 'aboveBar', color: p.profit >= 0 ? UP : DOWN, shape: 'square', size: 0.7,
                                 text: `${tr('Exit')} ${money(p.profit)}`});
        }
      }
    }
    list.sort((a, b) => a.time - b.time);
    if (markersApi) markersApi.setMarkers(list); else markersApi = L.createSeriesMarkers(main, list);
  }
  function syncPriceLines() {                          // the open trades of this symbol: entry, stop loss, take profit
    syncAlertLines();                                  // and its alerts (in Watch too)
    if (watching()) { if (main) plines.forEach(l => main.removePriceLine(l)); plines = []; return; }
    if (!main) return;
    plines.forEach(l => main.removePriceLine(l)); plines = [];
    for (const p of openTrades().filter(x => x.symbol === st.symbol && (!x.replay || rp))) {
      const col = p.side > 0 ? '#4ea1ff' : '#ff8a3d';
      plines.push(main.createPriceLine({price: p.entry, color: col, lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: `${tr(p.side > 0 ? 'Buy' : 'Sell')} ${p.qty}`}));
      if (p.sl) plines.push(main.createPriceLine({price: p.sl, color: DOWN, lineWidth: 1, lineStyle: 1, axisLabelVisible: true, title: 'SL'}));
      if (p.tp) plines.push(main.createPriceLine({price: p.tp, color: UP, lineWidth: 1, lineStyle: 1, axisLabelVisible: true, title: 'TP'}));
    }
  }

  // ---- overlays: the pulse on the last price, the selected ranges ----
  function placePulse() {
    const p = $('#mktPulse');
    if (!chart || !main || !shown) { p.hidden = true; return; }
    const x = chart.timeScale().timeToCoordinate(tzShift(shown.t)), y = main.priceToCoordinate(shown.c);
    if (x == null || y == null) { p.hidden = true; return; }
    p.hidden = false;
    p.style.transform = `translate(${x}px, ${y}px)`;
    p.classList.toggle('down', lastDir < 0);
  }
  function placeOverlays() {
    placePulse();
    if (studio) studio.redraw();
    const box = $('#mktBands');
    if (!chart) { box.innerHTML = ''; return; }
    try { box.style.height = chart.panes()[0].getHeight() + 'px'; } catch (e) { /* the whole chart */ }
    const ts = chart.timeScale(), list = [];
    // whole bars only: the library answers 0 for a fractional logical index; the edges are half a bar out
    const half = Math.max(1, ((ts.logicalToCoordinate(1) ?? 0) - (ts.logicalToCoordinate(0) ?? 0)) / 2);
    const add = (a, b, kind, label) => {
      let x1 = ts.logicalToCoordinate(Math.min(a, b)), x2 = ts.logicalToCoordinate(Math.max(a, b));
      if (x1 == null || x2 == null) return;
      x1 -= half; x2 += half;
      list.push(`<div class="mkt-band b-${kind}" style="left:${x1}px;width:${Math.max(2, x2 - x1)}px"><span>${label}</span></div>`);
    };
    if (sel.A) add(sel.A[0], sel.A[1], 'A', sel.B || tool === 'compare' ? 'A' : '');
    if (sel.B) add(sel.B[0], sel.B[1], 'B', 'B');
    sel.S.forEach(h => add(h.a, h.b, 'S', `≈ ${Math.round(h.corr * 100)}%`));
    if (drag) add(drag.a, drag.b, drag.key, '');
    box.innerHTML = list.join('');
  }

  // ---- the tools: select, compare, similar shapes, replay ----
  const chartEl = $('#mktChart');
  function setTool(t) {
    if (studio) studio.cancel();
    if (t === 'replay' && rp) { stopReplay(); t = 'cursor'; }
    if (CT.timeless(ctype()) && t !== 'cursor') t = 'cursor';      // no time axis: no ranges and no replay
    if (t !== tool && DRAWING.includes(t)) {            // another tool starts afresh
      sel = {A: null, B: null, S: []};
      if (ana && ana !== 'patterns') showAnalysis(null);
    }
    tool = t;
    const drawing = DRAWING.includes(t);
    if (chart) chart.applyOptions({handleScroll: !drawing, handleScale: !drawing});
    chartEl.classList.toggle('drawing', drawing);
    if (t === 'compare') cmpNext = 'A';
    renderBar(); placeOverlays();
  }
  function logicalAt(e) {
    const r = chartEl.getBoundingClientRect(), l = chart.timeScale().coordinateToLogical(e.clientX - r.left), n = view().length;
    return l == null || !n ? null : Math.max(0, Math.min(n - 1, Math.round(l)));
  }
  chartEl.addEventListener('pointerdown', e => {
    if (!chart || !DRAWING.includes(tool) || e.button !== 0) return;
    const i = logicalAt(e); if (i == null) return;
    if (tool === 'replay') { startReplay(i); return; }
    drag = {key: tool === 'compare' ? cmpNext : 'A', a: i, b: i};
    chartEl.setPointerCapture(e.pointerId);
    placeOverlays();
  }, true);
  chartEl.addEventListener('pointermove', e => {
    if (!drag) return;
    const i = logicalAt(e); if (i != null && i !== drag.b) { drag.b = i; placeOverlays(); }
  });
  chartEl.addEventListener('pointerup', () => {
    if (!drag) return;
    const d = drag; drag = null;
    const r = [Math.min(d.a, d.b), Math.max(d.a, d.b)];
    if (r[1] - r[0] < 1) { placeOverlays(); return; }                   // a click, not a range
    if (tool === 'compare') {
      sel[d.key] = r; sel.S = [];
      if (d.key === 'A') sel.B = null;
      cmpNext = d.key === 'A' ? 'B' : 'A';
      showAnalysis('compare');
    } else if (tool === 'similar') {
      sel = {A: r, B: null, S: similar(view(), r[0], r[1])};
      showAnalysis('similar');
    } else {
      sel = {A: r, B: null, S: []};
      showAnalysis('select');
    }
    placeOverlays();
  });

  function startReplay(i) {
    const n = bars.length;
    if (n < 10) { toast('Not enough bars to replay', true); return; }
    i = Math.max(5, Math.min(n - 2, i));
    rp = {i, playing: true, speed: rp ? rp.speed : 1, timer: 0};
    rpSim.result = 0; rpSim.history = rpSim.history.filter(h => !h.replay);
    sel = {A: null, B: null, S: []};
    tool = 'cursor';
    if (chart) chart.applyOptions({handleScroll: true, handleScale: true});
    chartEl.classList.remove('drawing');
    $('#mktReplay').hidden = false;
    draw(); finishDraw(); syncPriceLines();
    chart.timeScale().setVisibleLogicalRange({from: i - 90, to: i + 12});
    renderBar(); rpSchedule();
  }
  function rpSchedule() {
    if (!rp) return;
    clearTimeout(rp.timer);
    if (rp.playing && visible()) rp.timer = setTimeout(rpStep, REPLAY_MS / rp.speed);
    renderReplay();
  }
  function rpStep() {
    if (!rp) return;
    if (rp.i >= bars.length - 1) { rp.playing = false; renderReplay(); toast('The replay reached the latest bar'); return; }
    rp.i++;
    const b = bars[rp.i];
    tween(b, Math.min(600, REPLAY_MS / rp.speed * 0.8));           // the new bar grows into place
    if (series.vol) series.vol.update(volPoint(b));
    const v = view();
    drawIndicators(v);
    rpSim.positions.filter(p => p.symbol === st.symbol)
      .forEach(p => { const x = hitExit(p, b.l, b.h); if (x != null) closeReplayTrade(p, x, x === p.sl ? 'Stop loss' : 'Take profit'); });
    if (patOn()) pats = patterns(v);
    refreshMarkers(); header(); analyse(); dataWindow(null); renderTerminal();
    const r = chart.timeScale().getVisibleLogicalRange();            // keep the new bar in sight
    if (r && rp.i > r.to - 3) chart.timeScale().setVisibleLogicalRange({from: r.from + 1, to: r.to + 1});
    rpSchedule();
  }
  function stopReplay(quiet) {
    if (!rp) return;
    clearTimeout(rp.timer);
    const px = bars[rp.i] ? bars[rp.i].c : null;
    const open = [...rpSim.positions];
    open.forEach(p => closeReplayTrade(p, p.symbol === st.symbol && px != null ? px : p.entry, 'Replay ended'));
    const result = rpSim.result;
    rp = null;
    $('#mktReplay').hidden = true;
    if (!quiet) { draw(); finishDraw(); syncPriceLines(); chart.timeScale().scrollToRealTime(); renderBar(); }
    if (rpSim.history.some(h => h.replay) && !quiet)
      toast(`Replay result: ${money(result)} (practice, the balance does not change)`, result < 0);
  }
  function renderReplay() {
    if (!rp) return;
    $('[data-rp="play"] i').className = 'bi ' + (rp.playing ? 'bi-pause-fill' : 'bi-play-fill');
    $$('#mktReplay [data-speed]').forEach(b => b.classList.toggle('on', +b.dataset.speed === rp.speed));
    $('[data-rp="back"]').disabled = rp.i <= 5;
    $('#mktRpAt').textContent = `${when(bars[rp.i].t)} · ${rp.i + 1} / ${bars.length}`;
  }
  $$('#mktReplay [data-rp]').forEach(b => b.onclick = () => {
    if (!rp) return;
    const a = b.dataset.rp;
    if (a === 'stop') { stopReplay(); return; }
    if (a === 'play') { rp.playing = !rp.playing; if (rp.playing && rp.i >= bars.length - 1) rp.playing = false; rpSchedule(); }
    if (a === 'step') { rp.playing = false; clearTimeout(rp.timer); rpStep(); }
    if (a === 'back' && rp.i > 5) { rp.playing = false; clearTimeout(rp.timer); rp.i--; draw(); finishDraw(); renderReplay(); }
    if (a === 'buy' || a === 'sell') order(a === 'buy' ? 1 : -1);
  });
  $$('#mktReplay [data-speed]').forEach(b => b.onclick = () => { if (rp) { rp.speed = +b.dataset.speed; rpSchedule(); } });

  // ---- the terminal: trades (paper money), history, analysis ----
  function showTerm(id) {
    $$('.mkt-tabs [data-term]').forEach(b => b.classList.toggle('on', b.dataset.term === id));
    $$('.mkt-term [data-pane]').forEach(p => p.hidden = p.dataset.pane !== id);
  }
  $$('.mkt-tabs [data-term]').forEach(b => b.onclick = () => showTerm(b.dataset.term));
  // The account lives in the manager (deck/paper.py, US dollars, shared with the deck); a replay's trades
  // are practice in this page only and never touch the balance.
  function curPrice(sym, replay = !!rp) {           // a replay's trades use its bar, the others the live price
    if (sym === st.symbol) {
      if (replay) return rp && bars[rp.i] ? bars[rp.i].c : null;
      return quote && quote.price != null ? quote.price : bars.length ? bars[bars.length - 1].c : null;
    }
    if (replay) return null;
    const a = acct && acct.prices[sym];
    return a ? a.price : lastPx[sym] != null ? lastPx[sym] : null;
  }
  const rateOf = sym => acct && acct.prices[sym] ? acct.prices[sym].fx : sym === st.symbol && quote && quote.currency === 'USD' ? 1 : null;
  const openTrades = () => [...(acct ? acct.open : []), ...rpSim.positions];
  let acctBusy = false, acctSig = '';
  // ---- the bot (deck/bot.py) in the Trade tab: is it on, and its latest buy and sell orders ----
  let botSt = null, botAt = 0;
  const BOT_MS = 15000;
  async function loadBot() {
    if (!bot) return;
    botAt = Date.now();
    try { botSt = await api('/api/trading/bot/'); } catch (e) { return; }
    const bb = $('#mktBot'); if (bb) bb.classList.toggle('on', botSt.on);
    renderBot();
  }
  function renderBot() {
    const bar = $('#mktBotBar');                         // its orders and closed trades: in the bot's window
    if (!bar || !botSt) return;
    const at = t => t ? new Date(t * 1000).toLocaleString(undefined, {dateStyle: 'short', timeStyle: 'short'}) : '-';
    bar.hidden = !botSt.on && !botSt.open.length && !(botSt.history || []).length;
    bar.classList.toggle('is-on', botSt.on);
    bar.innerHTML = `<span class="bot-dot"></span><b>${botSt.on ? 'The bot is trading' : 'The bot is off'}</b>
      ${botSt.on ? `<span class="muted">${`Next round: ${at(botSt.next_run)}`}</span><span class="muted">${`Its open trades: ${botSt.open.length}`}</span>` : ''}
      <span class="${cls(botSt.result.total)}">${`Bot result: ${money(botSt.result.total)} USD`}</span>
      <button type="button" class="btn btn-sm btn-ghost ms-auto" data-botopen><i class="bi bi-robot me-1"></i>Open the bot</button>`;
    bar.querySelector('[data-botopen]').onclick = () => bot();
  }
  async function loadAcct() {
    if (acctBusy) return;
    acctBusy = true;
    try { setAcct(await api('/api/trading/account/?symbol=' + encodeURIComponent(st.symbol))); }
    catch (e) { /* the gate shows when Trading locked */ }
    finally { acctBusy = false; }
  }
  function setAcct(a) {
    if (acct && a.history.length && (!acct.history.length || a.history[0].id !== acct.history[0].id)) {
      const known = new Set(acct.history.map(h => h.id));     // closed by the manager: stop loss, take profit, stop out
      a.history.filter(h => !known.has(h.id) && h.why !== 'Closed')
        .forEach(h => toast(`${h.why}: ${h.symbol} ${money(h.profit)} USD`, h.profit < 0));
    }
    acct = a;
    const sig = a.open.map(t => t.id).join() + '|' + a.history.map(t => t.id).join();
    if (sig !== acctSig) { acctSig = sig; syncPriceLines(); refreshMarkers(); }
    renderTerminal();
  }
  async function order(side) {
    if (watching()) return;                           // Watch: nothing to trade
    const px = curPrice(st.symbol);
    if (px == null) { toast('No price yet', true); return; }
    const qty = +$('#mktQty').value, sl = +$('#mktSl').value || 0, tp = +$('#mktTp').value || 0;
    if (!(qty > 0)) { toast('Enter a volume', true); return; }
    if (side > 0 ? (sl && sl >= px) || (tp && tp <= px) : (sl && sl <= px) || (tp && tp >= px)) {
      toast(side > 0 ? 'A buy needs its stop loss below the price and its take profit above it'
                     : 'A sell needs its stop loss above the price and its take profit below it', true);
      return;
    }
    if (rp) {                                         // practice on the past: this page only
      rpSim.positions.push({id: 'r' + rpSim.seq++, symbol: st.symbol, side, qty, entry: px, sl, tp, t: bars[rp.i].t, replay: true});
      syncPriceLines(); refreshMarkers(); renderTerminal(); showTerm('trade');
      toast(`${side > 0 ? 'Bought' : 'Sold'} ${qty} ${st.symbol} @ ${fmt(px)}`);
      return;
    }
    try {
      const r = await api('/api/trading/order/', {method: 'POST', json: {symbol: st.symbol, side, qty, sl: sl || null, tp: tp || null}});
      setAcct(r.account); showTerm('trade');
      toast(`${side > 0 ? 'Bought' : 'Sold'} ${qty} ${st.symbol} @ ${fmt(r.entry)}`);
    } catch (e) { toast(e.message, true); }
  }
  function closeReplayTrade(pos, price, why) {
    const p = profit(pos, price);
    rpSim.positions = rpSim.positions.filter(x => x.id !== pos.id);
    rpSim.result += p;
    rpSim.history.unshift({...pos, exit: price, closed: Math.floor(Date.now() / 1000), tExit: rp ? bars[rp.i].t : pos.t, profit: p, why});
    syncPriceLines(); refreshMarkers(); renderTerminal();
    if (why === 'Stop loss' || why === 'Take profit') toast(`${why}: ${pos.symbol} ${money(p)}`, p < 0);
  }
  async function closeTrade(id) {
    const r = rpSim.positions.find(x => x.id === id);
    if (r) { const px = curPrice(r.symbol, true); closeReplayTrade(r, px != null ? px : r.entry, 'Closed'); return; }
    try { const res = await api('/api/trading/close/', {method: 'POST', json: {id}}); setAcct(res.account);
          toast(`Closed ${money(res.profit)} USD`, res.profit < 0); }
    catch (e) { toast(e.message, true); }
  }
  $('#mktBuy').onclick = () => order(1);
  $('#mktSell').onclick = () => order(-1);
  $('#mktCloseAll').onclick = async () => {
    [...rpSim.positions].forEach(p => { const px = curPrice(p.symbol, true); closeReplayTrade(p, px != null ? px : p.entry, 'Closed'); });
    if (acct && acct.open.length) {
      try { const r = await api('/api/trading/close/', {method: 'POST', json: {all: true}}); setAcct(r.account);
            toast(`Every trade was closed: ${money(r.profit)} USD`, r.profit < 0); }
      catch (e) { toast(e.message, true); }
    }
  };
  $('#mktReset').onclick = async () => {
    if (!await ask('Start again with 10,000 of paper money? Open trades and the history are cleared.', {ok: 'Start again', danger: true})) return;
    try { setAcct((await api('/api/trading/reset/', {method: 'POST', json: {}})).account); toast('The account starts again with 10,000 USD'); }
    catch (e) { toast(e.message, true); }
  };
  $('#mktDepBtn').onclick = () => { $('#mktDep').hidden = !$('#mktDep').hidden; if (!$('#mktDep').hidden) $('#mktDepIn').focus(); };
  $$('#mktDep [data-amt]').forEach(b => b.onclick = () => { $('#mktDepIn').value = b.dataset.amt; });
  $('#mktDep').onsubmit = async e => {
    e.preventDefault();
    const amount = +$('#mktDepIn').value;
    if (!(amount > 0)) { toast('Enter an amount', true); return; }
    try { setAcct((await api('/api/trading/deposit/', {method: 'POST', json: {amount}})).account);
          toast(`Deposited ${cash(amount)} USD of test money`); $('#mktDep').hidden = true; $('#mktDepIn').value = ''; }
    catch (err) { toast(err.message, true); }
  };
  $('#mktRisk1').onclick = () => {                  // the volume that risks 1 % of the equity at the stop loss
    const px = curPrice(st.symbol), sl = +$('#mktSl').value, rate = rateOf(st.symbol);
    if (!sl || px == null || sl === px) { toast('Set a stop loss first: the volume comes from the distance to it', true); return; }
    if (!acct || !rate) { toast('No price yet', true); return; }
    let qty = acct.equity * 0.01 / (Math.abs(px - sl) * rate);
    qty = Math.min(qty, Math.max(0, acct.free) / (px * rate));            // and never more than the free margin
    $('#mktQty').value = qty >= 10 ? Math.floor(qty) : Math.floor(qty * 100) / 100;
    riskNote();
  };
  ['#mktQty', '#mktSl', '#mktTp'].forEach(s => $(s).addEventListener('input', () => riskNote()));
  function riskNote() {                              // what the order costs and risks, before it is sent
    const box = $('#mktRiskNote'), px = curPrice(st.symbol), rate = rp ? 1 : rateOf(st.symbol);
    const qty = +$('#mktQty').value, sl = +$('#mktSl').value, tp = +$('#mktTp').value;
    if (px == null || !rate || !(qty > 0) || !acct) { box.innerHTML = ''; return; }
    const cost = px * qty * rate, parts = [`<span>Cost <b>${cash(cost)} USD</b></span>`];
    if (!rp && cost > acct.free) parts.push('<span class="down"><i class="bi bi-exclamation-triangle me-1"></i>More than the free margin</span>');
    if (sl) {
      const risk = Math.abs(px - sl) * qty * rate, share = acct.equity > 0 ? risk / acct.equity * 100 : 0;
      parts.push(`<span>Risk <b class="${share > 2 ? 'down' : ''}">${cash(risk)} USD (${share.toFixed(2)}%)</b></span>`);
      if (tp) parts.push(`<span>Reward / risk <b class="${Math.abs(tp - px) / Math.abs(px - sl) < 1.5 ? 'down' : 'up'}">${(Math.abs(tp - px) / Math.abs(px - sl)).toFixed(1)}</b></span>`);
      if (share > 2) parts.push('<span class="down">Over 2% of the equity on one trade</span>');
    } else parts.push('<span class="muted">No stop loss: the risk has no limit</span>');
    box.innerHTML = parts.join('');
  }
  $('#mktPos').onclick = e => {
    const b = e.target.closest('[data-close]'); if (!b) return;
    closeTrade(/^r/.test(b.dataset.close) ? b.dataset.close : +b.dataset.close);
  };
  function renderTerminal() {
    const trades = openTrades();
    $('#mktPos').innerHTML = trades.map(p => {
      const live = !p.replay, px = live ? p.price : curPrice(p.symbol, true), pr = live ? p.profit : px == null ? null : profit(p, px);
      return `<tr><td><b>${esc(p.symbol)}</b>${p.replay ? ' <span class="mkt-tag">Replay</span>' : p.via === 'deck' ? ' <span class="mkt-tag">Deck</span>' : p.via === 'bot' ? ' <span class="mkt-tag">Bot</span>' : ''}</td>
        <td class="${p.side > 0 ? 'up' : 'down'}">${p.side > 0 ? 'Buy' : 'Sell'}</td><td class="r">${p.qty}</td>
        <td class="r">${fmt(p.entry, p.symbol)}</td><td class="r">${p.sl ? fmt(p.sl, p.symbol) : '-'}</td><td class="r">${p.tp ? fmt(p.tp, p.symbol) : '-'}</td>
        <td class="r">${fmt(px, p.symbol)}</td><td class="r ${cls(pr)}">${money(pr)}</td>
        <td class="r"><button type="button" class="mkt-x on" data-close="${p.id}" title="Exit this trade at the price now"><i class="bi bi-x-lg"></i></button></td></tr>`;
    }).join('') || '<tr><td colspan="9" class="muted">No open trades. Buy or Sell at the price shown: it is paper money, nothing is really traded.</td></tr>';
    const hist = [...rpSim.history, ...(acct ? acct.history : [])];
    $('#mktHist').innerHTML = hist.map(p => `<tr><td><b>${esc(p.symbol)}</b>${p.replay ? ' <span class="mkt-tag">Replay</span>' : ''}${p.why && p.why !== 'Closed' ? ` <span class="mkt-tag">${p.why}</span>` : ''}</td>
        <td class="${p.side > 0 ? 'up' : 'down'}">${p.side > 0 ? 'Buy' : 'Sell'}</td><td class="r">${p.qty}</td>
        <td class="r">${fmt(p.entry, p.symbol)}</td><td class="r">${fmt(p.exit, p.symbol)}</td>
        <td>${new Date(p.closed * 1000).toLocaleString(undefined, {dateStyle: 'short', timeStyle: 'short'})}</td>
        <td class="r ${cls(p.profit)}">${money(p.profit)}</td></tr>`).join('')
      || '<tr><td colspan="7" class="muted">No closed trades yet.</td></tr>';
    if (acct) {
      const a = acct;
      $('#mktAcct').innerHTML = `<span title="Money put in plus the profit of closed trades">Balance <b>${cash(a.balance)} USD</b></span>
        <span title="The balance plus the open trades' profit now">Equity <b>${cash(a.equity)}</b></span>
        <span title="What the open trades hold (no leverage)">Margin <b>${cash(a.margin)}</b></span>
        <span title="What a new trade can use">Free margin <b class="${a.free < 0 ? 'down' : ''}">${cash(a.free)}</b></span>
        <span title="Equity / margin: under ${a.stop_out}% the worst trade is closed (stop out)">Margin level <b class="${a.level != null && a.level < 100 ? 'down' : ''}">${a.level == null ? '-' : a.level.toLocaleString() + '%'}</b></span>
        <span title="The open trades' profit now">Profit <b class="${cls(a.floating)}">${money(a.floating)}</b></span>
        ${a.closed_count ? `<span title="Closed trades with a profit">Won <b>${a.won} / ${a.closed_count}</b></span>` : ''}
        ${rp ? `<span title="The replay's trades: practice, not in the balance">Replay <b class="${cls(rpSim.result)}">${money(rpSim.result)}</b></span>` : ''}`;
    }
    const px = curPrice(st.symbol);
    $('#mktBuyPx').textContent = fmt(px); $('#mktSellPx').textContent = fmt(px);
    riskNote();
  }

  // ---- analysis: what the tools found ----
  function showAnalysis(kind) { ana = kind; renderAnalysis(); if (kind) showTerm('analysis'); }
  const statRows = s => [['From', when(s.from)], ['To', when(s.to)], ['Bars', s.n], ['Opening', fmt(s.open)], ['Closing', fmt(s.close)],
    ['Change', `<span class="${cls(s.change)}">${pct(s.changePct)}</span>`], ['High', fmt(s.high)], ['Low', fmt(s.low)],
    ['High to low', s.rangePct.toFixed(2) + '%'], ['Volatility per bar', s.volatility.toFixed(2) + '%'],
    ['Biggest drop', `<span class="${s.drawdown < 0 ? 'down' : ''}">${s.drawdown.toFixed(2)}%</span>`],
    ['Up / down bars', `${s.up} / ${s.down}`], ['Average volume', fmtVol(s.avgVol)]];
  function spark(a, b) {                              // both ranges indexed to 100 at their start
    const all = [...a, ...b, 100], lo = Math.min(...all), hi = Math.max(...all), W = 300, H = 90;
    const y = v => (H - 6 - (v - lo) / ((hi - lo) || 1) * (H - 12)).toFixed(1);
    const pts = v => v.map((x, i) => `${(i / (v.length - 1) * W).toFixed(1)},${y(x)}`).join(' ');
    return `<svg class="mkt-spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Range A and range B, both starting at 100">
      <line x1="0" x2="${W}" y1="${y(100)}" y2="${y(100)}" stroke="#3a3a41" stroke-dasharray="3 3"/>
      <polyline points="${pts(a)}" fill="none" stroke="#4ea1ff" stroke-width="2"/>
      <polyline points="${pts(b)}" fill="none" stroke="#ff8a3d" stroke-width="2"/></svg>`;
  }
  function renderAnalysis() {
    const box = $('#mktAna'), v = view();
    const empty = '<div class="muted p-2">Pick a tool above the chart: select a range to read its numbers, compare two ranges, find similar shapes, mark the candle patterns or replay the history bar by bar.</div>';
    if (ana === 'select' && sel.A) {
      const s = rangeStats(v, sel.A[0], sel.A[1]);
      box.innerHTML = s ? `<div class="mkt-ana-h"><b>Selected range</b><button type="button" class="btn btn-sm btn-ghost" data-clear>Clear</button></div>
        <table class="mkt-stats">${statRows(s).map(([k, x]) => `<tr><td>${k}</td><td class="r">${x}</td></tr>`).join('')}</table>` : empty;
    } else if (ana === 'compare' && sel.A) {
      const c = sel.B ? compareRanges(v, sel.A, sel.B) : null;
      const a = c ? c.a : rangeStats(v, sel.A[0], sel.A[1]);
      const rows = statRows(a).map(([k], i) => `<tr><td>${k}</td><td class="r">${statRows(a)[i][1]}</td><td class="r">${c ? statRows(c.b)[i][1] : '-'}</td></tr>`).join('');
      box.innerHTML = `<div class="mkt-ana-h"><b>Compare ranges</b>${c ? `<span>Shape similarity <b>${Math.round(c.similarity * 100)}%</b></span>` : '<span class="muted">Now drag range B</span>'}
          <button type="button" class="btn btn-sm btn-ghost" data-clear>Clear</button></div>
        <div class="mkt-cmp"><table class="mkt-stats"><thead><tr><th></th><th class="r"><i class="mkt-key b-A"></i>A</th><th class="r"><i class="mkt-key b-B"></i>B</th></tr></thead>${rows}</table>
        ${c ? spark(c.lineA, c.lineB) : ''}</div>`;
    } else if (ana === 'similar' && sel.A) {
      const hits = sel.S, ok = hits.filter(h => h.next != null);
      const avg = ok.length ? ok.reduce((x, h) => x + h.next, 0) / ok.length : null;
      box.innerHTML = `<div class="mkt-ana-h"><b>Shapes like the selection</b>${avg != null ? `<span>Afterwards, on average <b class="${cls(avg)}">${pct(avg)}</b></span>` : ''}
          <button type="button" class="btn btn-sm btn-ghost" data-clear>Clear</button></div>
        ${hits.length ? `<table class="mkt-stats mkt-click"><thead><tr><th>From</th><th>To</th><th class="r">Similarity</th><th class="r">Next bars</th></tr></thead>
          ${hits.map((h, k) => `<tr data-go="${k}"><td>${when(v[h.a].t)}</td><td>${when(v[h.b].t)}</td><td class="r">${Math.round(h.corr * 100)}%</td>
            <td class="r ${cls(h.next)}">${h.next == null ? '-' : `${pct(h.next)} (${h.ahead})`}</td></tr>`).join('')}</table>
          <div class="mkt-note px-1">What happened after a similar shape is not a forecast.</div>`
          : '<div class="muted p-2">No earlier stretch looks like it. Try a longer selection or a longer timeframe.</div>'}`;
    } else if (ana === 'patterns' && st.pat) {
      const bull = pats.filter(p => p.dir > 0).length, bear = pats.filter(p => p.dir < 0).length;
      const charts = pats.filter(p => p.kind === 'chart').length, recent = pats.slice(-60).reverse();
      box.innerHTML = `<div class="mkt-ana-h"><b>Patterns</b><span><span class="up">Bullish ${bull}</span> · <span class="down">Bearish ${bear}</span> · <span>Doji ${pats.length - bull - bear}</span> · <span>Chart patterns ${charts}</span></span></div>
        ${recent.length ? `<table class="mkt-stats mkt-click"><thead><tr><th>Bar</th><th>Pattern</th><th>Type</th><th class="r">Reads</th></tr></thead>
          ${recent.map(p => `<tr data-bar="${p.i}"><td>${when(v[p.i].t)}</td><td>${p.name}</td><td class="muted">${p.kind === 'chart' ? 'Chart' : 'Candle'}</td>
            <td class="r ${cls(p.dir)}">${p.dir > 0 ? 'Bullish' : p.dir < 0 ? 'Bearish' : 'Indecision'}</td></tr>`).join('')}</table>`
          : '<div class="muted p-2">No patterns in these bars.</div>'}`;
    } else box.innerHTML = empty;
  }
  $('#mktAna').onclick = e => {
    if (e.target.closest('[data-clear]')) { sel = {A: null, B: null, S: []}; cmpNext = 'A'; showAnalysis(null); placeOverlays(); return; }
    const go = e.target.closest('[data-go]'), at = e.target.closest('[data-bar]');
    if (go) { const h = sel.S[+go.dataset.go]; chart.timeScale().setVisibleLogicalRange({from: h.a - 30, to: h.b + h.ahead + 30}); }
    if (at) { const i = +at.dataset.bar; chart.timeScale().setVisibleLogicalRange({from: i - 50, to: i + 20}); }
  };

  function header() {
    if (!quote) return;
    $('#mktSym').textContent = quote.symbol || st.symbol;
    $('#mktName').textContent = [quote.name, quote.exchange, quote.currency].filter(Boolean).join(' · ');
    $('#mktPx').textContent = fmt(curPrice(st.symbol));
    if (rp) { $('#mktChg').textContent = tr('Replay'); $('#mktChg').className = 'mkt-tag'; return; }
    $('#mktChg').textContent = pct(quote.change_pct);
    $('#mktChg').className = cls(quote.change_pct);
  }
  function analyse() {
    const v = raw(), s = v.length >= 30 ? summary(v) : null;
    const col = s ? RATING_COL[s.rating] : '#9a9aa3';
    $('#mktRating').textContent = s ? s.rating : 'Not enough data';
    $('#mktRating').style.color = col;
    $('#mktNeedle').style.left = ((s ? s.score : 0) + 1) * 50 + '%';
    $('#mktCounts').innerHTML = s ? `<span class="up">Buy ${s.buy}</span><span>Neutral ${s.neutral}</span><span class="down">Sell ${s.sell}</span>` : '';
    $('#mktVotes').innerHTML = s ? s.votes.map(x => `<tr><td>${x.name}<div class="muted">${x.why}</div></td>
      <td class="r ${cls(x.vote)}">${x.vote > 0 ? 'Buy' : x.vote < 0 ? 'Sell' : 'Neutral'}</td></tr>`).join('') : '';
    if (studio) studio.data();
  }
  function dataWindow(time) {
    const v = view(), raw = time != null ? v.find(x => tzShift(x.t) === time) : v[v.length - 1];
    if (!raw) { $('#mktData').innerHTML = ''; $('#mktOhlc').innerHTML = ''; return; }
    const rows = [['Date', when(raw.t)], ['Opening', fmt(raw.o)], ['High', fmt(raw.h)], ['Low', fmt(raw.l)], ['Closing', fmt(raw.c)],
                  ['Volume', fmtVol(raw.v)], ['Change', pct(raw.o ? (raw.c - raw.o) / raw.o * 100 : null)]];
    $('#mktData').innerHTML = rows.map(([k, x]) => `<tr><td>${k}</td><td class="r">${x}</td></tr>`).join('');
    const ty = typeOf(ctype()), box = shaped().box;
    $('#mktOhlc').innerHTML = `<b>${esc(st.symbol)}, ${st.tf}</b>${ty[0] !== 'candles' ? ` <em>${esc(tr(ty[2]))}${box ? ' · ' + tr('box') + ' ' + fmt(box) : ''}</em>` : ''} O <span>${fmt(raw.o)}</span> H <span>${fmt(raw.h)}</span> L <span>${fmt(raw.l)}</span> C <span class="${raw.c >= raw.o ? 'up' : 'down'}">${fmt(raw.c)}</span>`;
  }

  if (root.MarketStudio) studio = root.MarketStudio.attach({
    $, esc, api, toast, overlay, beep, fmt: p => fmt(p), prec: () => precOf(), visible, showTerm,
    chart: () => chart, main: () => main, bars: () => view(), raw: () => raw(), symbol: () => st.symbol, tf: () => st.tf, timeless: () => CT.timeless(ctype()),
    setCursor: () => { if (tool !== 'cursor') setTool('cursor'); },
    open: (symbol, tf) => { if (tf && tf !== st.tf) { st.tf = tf; save(); renderBar(); } if (symbol !== st.symbol) open(symbol); else load(); },
    refresh: () => loadAcct(),
    analysisChanged: () => { if (layout) layout.refresh(); },
  });
  if (root.MarketLayout) layout = root.MarketLayout.attach({
    $, esc, api, toast, CT, tzShift, decimals, visible, lib: () => (L ? Promise.resolve(L) : loadLib().then(x => (L = L || x))),
    chart: () => chart, series: () => main, bars: () => view(), times: () => view().map(b => tzShift(b.t)),
    symbol: () => st.symbol, tf: () => st.tf, type: () => ctype(), watch: () => st.watch.slice(), tfs: () => [...TFS, ...MORE_TFS],
    open: (symbol, tf) => { if (tf && tf !== st.tf) { st.tf = tf; save(); renderBar(); } if (symbol !== st.symbol) open(symbol); else load(); },
    // the main chart's indicators, patterns and analysis tools, drawn on every chart of the layout too
    ind: () => st.ind, pat: () => st.pat, an: () => (studio ? studio.analysis() : {}), tr, up: UP, down: DOWN,
    calc: {sma, ema, rsi, macd, bollinger, crosses, patterns}, math: root.StudioMath,
  });
  renderBar(); renderWatch(); renderTerminal(); renderAnalysis(); applyMode(); load(); loadAlerts();
  return {
    resume() { pollWatch(); clearTimeout(liveT); if (main) liveT = setTimeout(live, 100); else load(); if (rp) rpSchedule(); if (studio) studio.resume(); if (layout) layout.resume(); },
    pause() { clearTimeout(liveT); clearTimeout(watchT); if (rp) clearTimeout(rp.timer); if (studio) studio.pause(); if (layout) layout.pause(); },
    open(symbol) { if (symbol && symbol !== st.symbol) open(symbol); },     // the wallet's "Chart"
    watchList() { return st.watch.slice(); },
    botNow() { if (visible()) loadBot(); },
    botState(on) { const b = $('#mktBot'); if (b) { b.classList.toggle('on', !!on); b.title = on ? tr('The bot is trading: click to see what it does') : tr('A bot that buys and sells on the paper account by itself, from the forecasts, until you turn it off'); } },                                  // the news feed follows Market Watch
  };
}
root.Markets = {mount};
})(typeof window !== 'undefined' ? window : globalThis);
