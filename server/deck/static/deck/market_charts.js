/* Markets chart types (markets.js draws them).

   Time-based types draw each bar of the timeframe: bars, candles, hollow candles, volume candles (a candle as wide
   as its volume), Heikin-Ashi (averaged candles: the trend is easier to see, the prices are not the market's),
   line, line with markers, step line, area, HLC area (the high-low band around the close), baseline, columns and
   high-low.
   Types without a time axis draw a new box only when the price moved enough, so quiet periods take no room:
   Renko (bricks of a box size), line break (a new line when the close passes the last 3 lines), Kagi (a line that
   turns after a reversal, thick above the last shoulder, thin below the last waist), point & figure (columns of
   X rising and O falling, a box each; a new column after a 3-box reversal) and range bars (a bar each time the
   price covered a range). Their box is the ATR (14) rounded to a round number.

   ChartMath (plain functions) is tested under node: deck/i18n/js_harness/charts_check.js. The custom series
   (customView) draws what Lightweight Charts has no series for: HLC area, volume candles, high-low, Kagi and
   point & figure, through its custom series API. */
(function (root) {
'use strict';

// ---------------- maths ----------------
function atr(bars, n = 14) {
  if (!bars.length) return 0;
  if (bars.length < 2) return bars[0].h - bars[0].l;
  let s = 0, k = 0;
  for (let i = Math.max(1, bars.length - n); i < bars.length; i++) {
    const b = bars[i], p = bars[i - 1].c;
    s += Math.max(b.h - b.l, Math.abs(b.h - p), Math.abs(b.l - p)); k++;
  }
  return k ? s / k : 0;
}
// a round box size near x: 1, 2, 2.5 or 5 times a power of ten
function niceBox(x) {
  if (!(x > 0) || !isFinite(x)) return 1;
  const e = 10 ** Math.floor(Math.log10(x)), m = x / e;
  return +((m < 1.5 ? 1 : m < 2.25 ? 2 : m < 3.75 ? 2.5 : m < 7.5 ? 5 : 10) * e).toPrecision(6);
}
// times for boxes made from bars: a bar's time, one second later for each more box it made (the chart needs
// each time once, in order)
function clock() {
  let last = -Infinity;
  return t => (last = Math.max(t, last + 1));
}
const EPS = 1e-9;

function heikinAshi(bars) {
  const out = [];
  let po = 0, pc = 0;
  for (const b of bars) {
    const c = (b.o + b.h + b.l + b.c) / 4, o = out.length ? (po + pc) / 2 : (b.o + b.c) / 2;
    out.push({t: b.t, o, h: Math.max(b.h, o, c), l: Math.min(b.l, o, c), c, v: b.v});
    po = o; pc = c;
  }
  return out;
}

// Renko: a brick each time the close moves a box past the last brick; two boxes to turn.
function renko(bars, box) {
  const out = [];
  if (!bars.length || !(box > 0)) return out;
  const tOf = clock();
  let base = Math.floor(bars[0].c / box + EPS) * box, dir = 0;
  const brick = (t, o, c, v) => out.push({t: tOf(t), o, c, h: Math.max(o, c), l: Math.min(o, c), v});
  for (const b of bars) {
    let v = b.v;
    for (let guard = 0; guard < 10000; guard++) {
      if (dir >= 0 && b.c >= base + box - EPS) { brick(b.t, base, base + box, v); base += box; dir = 1; }
      else if (dir <= 0 && b.c <= base - box + EPS) { brick(b.t, base, base - box, v); base -= box; dir = -1; }
      else if (dir > 0 && b.c <= base - 2 * box + EPS) { brick(b.t, base - box, base - 2 * box, v); base -= 2 * box; dir = -1; }
      else if (dir < 0 && b.c >= base + 2 * box - EPS) { brick(b.t, base + box, base + 2 * box, v); base += 2 * box; dir = 1; }
      else break;
      v = 0;
    }
  }
  return out;
}

// Line break: a new line when the close goes past the last line; the other way only past the last n lines.
function lineBreak(bars, n = 3) {
  const out = [];
  if (bars.length < 2) return out;
  const tOf = clock(), start = bars[0].c;
  const add = (t, o, c, v) => out.push({t: tOf(t), o, c, h: Math.max(o, c), l: Math.min(o, c), v});
  for (const b of bars.slice(1)) {
    const c = b.c;
    if (!out.length) { if (c !== start) add(b.t, start, c, b.v); continue; }
    const last = out[out.length - 1], up = last.c > last.o, recent = out.slice(-n);
    const hi = Math.max(...recent.map(x => x.h)), lo = Math.min(...recent.map(x => x.l));
    if (up ? c > last.c : c < last.c) add(b.t, last.c, c, b.v);
    else if (up ? c < lo : c > hi) add(b.t, last.o, c, b.v);
  }
  return out;
}

// Kagi: the line goes on while the close does, and turns once it went back `rev`. It is thick (yang) from where
// it passes the last shoulder (the top of the last rising line) and thin (yin) from where it falls under the
// last waist (the bottom of the last falling line). A column: o (start), c (end), th (thick at its start),
// sw (the price where its thickness changes, or null) and te (thick at its end).
function kagi(bars, rev) {
  const out = [];
  if (!bars.length || !(rev > 0)) return out;
  const tOf = clock();
  let cur = {t: tOf(bars[0].t), o: bars[0].c, c: bars[0].c, dir: 0, th: true, sw: null, te: true, v: bars[0].v};
  let shoulder = null, waist = null;
  const thick = col => {
    if (col.dir > 0 && !col.te && shoulder != null && col.c > shoulder && col.sw == null) { col.sw = shoulder; col.te = true; }
    if (col.dir < 0 && col.te && waist != null && col.c < waist && col.sw == null) { col.sw = waist; col.te = false; }
  };
  for (const b of bars.slice(1)) {
    const c = b.c;
    if (cur.dir === 0) {
      if (Math.abs(c - cur.o) >= rev - EPS) { cur.c = c; cur.dir = c > cur.o ? 1 : -1; cur.th = cur.te = cur.dir > 0; }
      cur.v += b.v; continue;
    }
    if (cur.dir > 0 ? c > cur.c : c < cur.c) { cur.c = c; cur.v += b.v; thick(cur); continue; }
    if (cur.dir > 0 ? cur.c - c >= rev - EPS : c - cur.c >= rev - EPS) {
      out.push(cur);
      if (cur.dir > 0) shoulder = cur.c; else waist = cur.c;
      cur = {t: tOf(b.t), o: cur.c, c, dir: -cur.dir, th: cur.te, sw: null, te: cur.te, v: b.v};
      thick(cur);
    } else cur.v += b.v;
  }
  if (cur.dir !== 0) out.push(cur);
  return out.map(k => ({t: k.t, o: k.o, c: k.c, h: Math.max(k.o, k.c), l: Math.min(k.o, k.c), th: k.th, sw: k.sw, te: k.te, v: k.v}));
}

// Point & figure: on a grid of `box`, a column of X while the close rises, of O while it falls; a new column once
// it turned `rev` boxes. A column: x (rising), l and h (its lowest and highest box).
function pointFigure(bars, box, rev = 3) {
  const out = [];
  if (!bars.length || !(box > 0)) return out;
  const tOf = clock(), down = p => Math.floor(p / box + EPS) * box, up = p => Math.ceil(p / box - EPS) * box;
  const base = down(bars[0].c);
  let col = null;
  for (const b of bars) {
    const c = b.c;
    if (!col) {
      if (c >= base + box - EPS) col = {t: tOf(b.t), x: true, l: base, h: down(c), v: b.v};
      else if (c <= base - box + EPS) col = {t: tOf(b.t), x: false, h: base, l: up(c), v: b.v};
      continue;
    }
    if (col.x) {
      if (down(c) > col.h + EPS) col.h = down(c);
      else if (c <= col.h - rev * box + EPS) { out.push(col); col = {t: tOf(b.t), x: false, h: col.h - box, l: up(c), v: 0}; }
    } else {
      if (up(c) < col.l - EPS) col.l = up(c);
      else if (c >= col.l + rev * box - EPS) { out.push(col); col = {t: tOf(b.t), x: true, l: col.l + box, h: down(c), v: 0}; }
    }
    col.v += b.v;
  }
  if (col) out.push(col);
  return out.map(k => ({t: k.t, o: k.x ? k.l : k.h, c: k.x ? k.h : k.l, h: k.h, l: k.l, x: k.x, v: k.v}));
}

// Range bars: a bar ends when its high minus its low reaches `range`; the next opens there. A bar of the timeframe
// is walked open, low, high, close (rising) or open, high, low, close (falling).
function rangeBars(bars, range) {
  const out = [];
  if (!bars.length || !(range > 0)) return out;
  const tOf = clock();
  let cur = null;
  for (const b of bars) {
    const path = b.c >= b.o ? [b.o, b.l, b.h, b.c] : [b.o, b.h, b.l, b.c];
    for (const x of path) {
      if (!cur) { cur = {t: tOf(b.t), o: x, h: x, l: x, c: x, v: 0}; continue; }
      for (let guard = 0; guard < 10000; guard++) {
        if (Math.max(cur.h, x) - Math.min(cur.l, x) < range - EPS) { cur.h = Math.max(cur.h, x); cur.l = Math.min(cur.l, x); cur.c = x; break; }
        const end = x > cur.c ? cur.l + range : cur.h - range;
        cur.h = Math.max(cur.h, end); cur.l = Math.min(cur.l, end); cur.c = end;
        out.push(cur);
        cur = {t: tOf(b.t), o: end, h: end, l: end, c: end, v: 0};
      }
    }
    cur.v += b.v;
  }
  if (cur) out.push(cur);
  return out;
}

// ---------------- the types ----------------
// [id, icon, name, group]; groups: candles (bars and candles), lines (lines and areas), timeless (no time axis)
const TYPES = [
  ['bars', 'bi-distribute-vertical', 'Bars', 'candles'], ['candles', 'bi-bar-chart-steps', 'Candles', 'candles'],
  ['hollow', 'bi-bar-chart', 'Hollow candles', 'candles'], ['volcandles', 'bi-bar-chart-line', 'Volume candles', 'candles'],
  ['heikin', 'bi-bar-chart-steps', 'Heikin-Ashi', 'candles'],
  ['line', 'bi-graph-up', 'Line', 'lines'], ['linemarkers', 'bi-activity', 'Line with markers', 'lines'],
  ['step', 'bi-reception-4', 'Step line', 'lines'], ['area', 'bi-graph-up-arrow', 'Area', 'lines'],
  ['hlcarea', 'bi-layers', 'HLC area', 'lines'], ['baseline', 'bi-align-middle', 'Baseline', 'lines'],
  ['columns', 'bi-bar-chart-fill', 'Columns', 'lines'], ['highlow', 'bi-arrows-vertical', 'High-low', 'lines'],
  ['renko', 'bi-bricks', 'Renko', 'timeless'], ['linebreak', 'bi-stack', 'Line break', 'timeless'],
  ['kagi', 'bi-signpost-split', 'Kagi', 'timeless'], ['pnf', 'bi-x-lg', 'Point & figure', 'timeless'],
  ['range', 'bi-arrows-expand', 'Range', 'timeless'],
];
const GROUPS = [['candles', 'Bars and candles'], ['lines', 'Lines and areas'], ['timeless', 'No time axis: a box when the price moves']];
const INFO = {
  hollow: 'Hollow when it closed above its open, filled when below; green or red against the last close',
  volcandles: 'Each candle as wide as its volume: the busy bars stand out',
  heikin: 'Averaged candles: the trend is easier to see, but the prices are not the market\'s',
  hlcarea: 'The band from the low to the high of each bar, around the closing line',
  baseline: 'The closing line, green above the middle of its range and red below',
  columns: 'A column at each close, green when it rose and red when it fell',
  highlow: 'Each bar\'s range from its low to its high',
  renko: 'A brick each time the price moves a box: two boxes back to turn',
  linebreak: 'A new line when the close passes the last one; back only past the last 3 lines',
  kagi: 'A line that turns after a reversal: thick above the last top, thin below the last bottom',
  pnf: 'Columns of X while the price rises and O while it falls, a box each; a new column after a 3-box reversal',
  range: 'A new bar each time the price covers the same range',
};
const byId = Object.fromEntries(TYPES.map(t => [t[0], t]));
const known = id => !!byId[id];
const timeless = id => (byId[id] || [])[3] === 'timeless';
const real = id => !timeless(id) && id !== 'heikin';               // its bars are the market's own
const CUSTOM = {hlcarea: 'hlc', volcandles: 'vol', highlow: 'hl', kagi: 'kagi', pnf: 'pnf'};
const BOXED = {renko: 1, kagi: 1, pnf: 1, range: 1};
const MAX_BOXES = 4000;

// The bars the chart draws for a type, and its box size (null: none).
function shape(id, bars) {
  if (id === 'heikin') return {bars: heikinAshi(bars), box: null};
  if (!timeless(id)) return {bars, box: null};
  if (id === 'linebreak') return {bars: lineBreak(bars, 3), box: null};
  let box = niceBox(atr(bars, 14));
  const make = b => id === 'renko' ? renko(bars, b) : id === 'kagi' ? kagi(bars, b) : id === 'pnf' ? pointFigure(bars, b, 3) : rangeBars(bars, b);
  let out = make(box);
  for (let k = 0; k < 8 && out.length > MAX_BOXES; k++) { box = niceBox(box * 2.2); out = make(box); }
  return {bars: out, box};
}

// ---------------- drawing ----------------
const UP = '#26a69a', DOWN = '#ef5350';
const hex = (c, a) => { const n = parseInt(c.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; };

// A point of the main series for a bar (prev: the bar before it), without its time.
function point(id, b, prev) {
  switch (id) {
    case 'line': case 'linemarkers': case 'step': case 'area': case 'baseline': return {value: b.c};
    case 'columns': return {value: b.c, color: prev && b.c < prev.c ? hex(DOWN, 0.8) : hex(UP, 0.8)};
    case 'hollow': {
      const col = prev && b.c < prev.c ? DOWN : UP;
      return {open: b.o, high: b.h, low: b.l, close: b.c, color: b.c >= b.o ? 'rgba(0,0,0,0)' : col, borderColor: col, wickColor: col};
    }
    case 'volcandles': case 'hlcarea': case 'highlow': return {o: b.o, h: b.h, l: b.l, c: b.c, v: b.v || 0};
    case 'kagi': return {o: b.o, c: b.c, h: b.h, l: b.l, th: b.th, sw: b.sw, te: b.te};
    case 'pnf': return {o: b.o, c: b.c, h: b.h, l: b.l, x: b.x};
    default: return {open: b.o, high: b.h, low: b.l, close: b.c};
  }
}

// What Lightweight Charts has no series for, drawn on the chart's canvas.
class Renderer {
  constructor(mode) { this.mode = mode; this.data = null; this.opt = null; }
  update(data, opt) { this.data = data; this.opt = opt; }
  draw(target, y) {
    const d = this.data, o = this.opt;
    if (!d || !d.visibleRange || !d.bars.length) return;
    target.useBitmapCoordinateSpace(({context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr}) => {
      const from = Math.max(0, d.visibleRange.from - 1), to = Math.min(d.bars.length, d.visibleRange.to + 1);
      const sp = d.barSpacing * hr, Y = p => { const v = y(p); return v == null ? null : v * vr; };
      const vis = d.bars.slice(from, to);
      const up = o.upColor || UP, dn = o.downColor || DOWN;
      if (this.mode === 'hlc') {
        const pts = vis.map(b => ({x: b.x * hr, h: Y(b.originalData.h), l: Y(b.originalData.l), c: Y(b.originalData.c)})).filter(p => p.h != null && p.l != null && p.c != null);
        if (!pts.length) return;
        const band = (a, b, col) => {
          ctx.beginPath(); pts.forEach((p, i) => i ? ctx.lineTo(p.x, p[a]) : ctx.moveTo(p.x, p[a]));
          for (let i = pts.length - 1; i >= 0; i--) ctx.lineTo(pts[i].x, pts[i][b]);
          ctx.closePath(); ctx.fillStyle = col; ctx.fill();
        };
        band('h', 'c', hex(up, 0.22)); band('c', 'l', hex(dn, 0.22));
        ctx.beginPath(); pts.forEach((p, i) => i ? ctx.lineTo(p.x, p.c) : ctx.moveTo(p.x, p.c));
        ctx.strokeStyle = '#4ea1ff'; ctx.lineWidth = 2 * hr; ctx.stroke();
        return;
      }
      if (this.mode === 'vol') {
        const vmax = Math.max(1, ...vis.map(b => b.originalData.v || 0));
        for (const b of vis) {
          const k = b.originalData, yh = Y(k.h), yl = Y(k.l), yo = Y(k.o), yc = Y(k.c);
          if ([yh, yl, yo, yc].some(v => v == null)) continue;
          const col = k.c >= k.o ? up : dn, w = Math.max(1, sp * (0.12 + 0.78 * Math.sqrt((k.v || 0) / vmax))), x = b.x * hr;
          ctx.fillStyle = col;
          ctx.fillRect(Math.round(x - hr / 2), Math.min(yh, yl), Math.max(1, Math.round(hr)), Math.abs(yl - yh));
          ctx.fillRect(Math.round(x - w / 2), Math.min(yo, yc), Math.round(w), Math.max(1, Math.abs(yc - yo)));
        }
        return;
      }
      if (this.mode === 'hl') {
        for (const b of vis) {
          const k = b.originalData, yh = Y(k.h), yl = Y(k.l);
          if (yh == null || yl == null) continue;
          const w = Math.max(1, sp * 0.5);
          ctx.fillStyle = k.c >= k.o ? up : dn;
          ctx.fillRect(Math.round(b.x * hr - w / 2), Math.min(yh, yl), Math.round(w), Math.max(1, Math.abs(yl - yh)));
        }
        return;
      }
      if (this.mode === 'kagi') {
        const thin = Math.max(1, hr), fat = Math.max(2, 3 * hr);
        const seg = (x1, y1, x2, y2, isThick) => {
          ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2);
          ctx.strokeStyle = isThick ? up : dn; ctx.lineWidth = isThick ? fat : thin; ctx.stroke();
        };
        let prev = from > 0 ? d.bars[from - 1] : null;
        for (const b of vis) {
          const k = b.originalData, x = b.x * hr, yo = Y(k.o), yc = Y(k.c);
          if (yo == null || yc == null) { prev = b; continue; }
          if (prev) seg(prev.x * hr, yo, x, yo, prev.originalData.te);
          if (k.sw != null && Y(k.sw) != null) { seg(x, yo, x, Y(k.sw), k.th); seg(x, Y(k.sw), x, yc, k.te); }
          else seg(x, yo, x, yc, k.th);
          prev = b;
        }
        return;
      }
      if (this.mode === 'pnf') {
        const box = o.box || 1, w = Math.max(3, sp * 0.8);
        for (const b of vis) {
          const k = b.originalData, x = b.x * hr;
          ctx.lineWidth = Math.max(1, 1.4 * hr);
          const n = Math.max(1, Math.round((k.h - k.l) / box) + 1);
          for (let j = 0; j < n && j < 400; j++) {
            const lo = Y(k.l + (j - 0.5) * box), hi = Y(k.l + (j + 0.5) * box);
            if (lo == null || hi == null) continue;
            const h = Math.abs(lo - hi) * 0.8, cy = (lo + hi) / 2, s = Math.min(w, h) / 2;
            ctx.beginPath();
            if (k.x) { ctx.moveTo(x - s, cy - s); ctx.lineTo(x + s, cy + s); ctx.moveTo(x + s, cy - s); ctx.lineTo(x - s, cy + s); ctx.strokeStyle = up; }
            else { ctx.ellipse(x, cy, s, s, 0, 0, Math.PI * 2); ctx.strokeStyle = dn; }
            ctx.stroke();
          }
        }
      }
    });
  }
}
class View {
  constructor(L, mode) { this.L = L; this.mode = mode; this.r = new Renderer(mode); }
  renderer() { return this.r; }
  update(data, opt) { this.r.update(data, opt); }
  priceValueBuilder(k) { return k.c === undefined ? [] : [k.l, k.h, k.c]; }
  isWhitespace(k) { return k.c === undefined; }
  defaultOptions() { return {...(this.L.customSeriesDefaultOptions || {}), upColor: UP, downColor: DOWN, box: 1}; }
}

// The main series of a type on pane 0.
function makeMain(L, chart, id, priceFormat) {
  const base = {priceFormat};
  if (CUSTOM[id]) return chart.addCustomSeries(new View(L, CUSTOM[id]), base, 0);
  switch (id) {
    case 'bars': return chart.addSeries(L.BarSeries, {...base, upColor: UP, downColor: DOWN, thinBars: false}, 0);
    case 'line': return chart.addSeries(L.LineSeries, {...base, color: '#4ea1ff', lineWidth: 2}, 0);
    case 'linemarkers': return chart.addSeries(L.LineSeries, {...base, color: '#4ea1ff', lineWidth: 2, pointMarkersVisible: true, pointMarkersRadius: 3}, 0);
    case 'step': return chart.addSeries(L.LineSeries, {...base, color: '#4ea1ff', lineWidth: 2, lineType: L.LineType ? L.LineType.WithSteps : 1}, 0);
    case 'area': return chart.addSeries(L.AreaSeries, {...base, lineColor: '#4ea1ff', topColor: 'rgba(78,161,255,.3)', bottomColor: 'rgba(78,161,255,0)', lineWidth: 2}, 0);
    case 'baseline': return chart.addSeries(L.BaselineSeries, {...base, topLineColor: UP, topFillColor1: hex(UP, 0.28), topFillColor2: hex(UP, 0.05),
                                                               bottomLineColor: DOWN, bottomFillColor1: hex(DOWN, 0.05), bottomFillColor2: hex(DOWN, 0.28), lineWidth: 2}, 0);
    case 'columns': return chart.addSeries(L.HistogramSeries, {...base}, 0);
    case 'hollow': return chart.addSeries(L.CandlestickSeries, {...base, upColor: UP, downColor: DOWN, borderVisible: true, wickUpColor: UP, wickDownColor: DOWN}, 0);
    case 'renko': case 'linebreak': return chart.addSeries(L.CandlestickSeries, {...base, upColor: UP, downColor: DOWN, borderVisible: false, wickVisible: false}, 0);
    default: return chart.addSeries(L.CandlestickSeries, {...base, upColor: UP, downColor: DOWN, borderVisible: false, wickUpColor: UP, wickDownColor: DOWN}, 0);
  }
}
// After the data is set: the baseline sits in the middle of the range, point & figure knows its box.
function afterData(id, series, bars, box) {
  if (id === 'baseline' && bars.length) {
    const c = bars.map(b => b.c);
    series.applyOptions({baseValue: {type: 'price', price: (Math.max(...c) + Math.min(...c)) / 2}});
  }
  if (id === 'pnf' && box) series.applyOptions({box});
}

const ChartMath = {atr, niceBox, heikinAshi, renko, lineBreak, kagi, pointFigure, rangeBars, shape};
const ChartTypes = {TYPES, GROUPS, INFO, known, timeless, real, shape, point, makeMain, afterData, boxed: id => !!BOXED[id], math: ChartMath};
root.ChartTypes = ChartTypes;
if (typeof module !== 'undefined' && module.exports) module.exports = ChartMath;
})(typeof window !== 'undefined' ? window : globalThis);
