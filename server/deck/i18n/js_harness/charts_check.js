// Runs the Markets chart types' maths (static/deck/market_charts.js) on known series and prints the results
// as JSON for deck/tests_markets.py.   node charts_check.js <market_charts.js>
const M = require(process.argv[2]);
const closes = c => c.map((x, i) => ({t: 1000 + i * 60, o: i ? c[i - 1] : x, h: Math.max(x, i ? c[i - 1] : x), l: Math.min(x, i ? c[i - 1] : x), c: x, v: 10}));
const oc = a => a.map(b => [+b.o.toFixed(6), +b.c.toFixed(6)]);
const out = {
  nice: [0.37, 1.2, 1.8, 3, 6, 9, 0.0042].map(M.niceBox),
  heikin: (h => [+h.o.toFixed(4), +h.c.toFixed(4)])(M.heikinAshi([{t: 0, o: 10, h: 12, l: 9, c: 11, v: 1}, {t: 60, o: 11, h: 13, l: 10, c: 12, v: 1}])[1]),
  renko: oc(M.renko(closes([100, 101, 103, 105, 106, 104, 101, 100]), 2)),
  renko_times: M.renko(closes([100, 106]), 2).map(b => b.t),
  linebreak: oc(M.lineBreak(closes([10, 11, 12, 13, 12.5, 11, 9.5]), 3)),
  kagi: M.kagi(closes([10, 12, 15, 13, 11, 16, 17, 12, 9]), 2).map(k => [k.o, k.c, k.th, k.sw, k.te]),
  pnf: M.pointFigure(closes([100, 102, 105, 110, 108, 106, 105, 109]), 1, 3).map(k => [k.x ? 'X' : 'O', k.l, k.h]),
  range: oc(M.rangeBars([{t: 0, o: 10, h: 13, l: 10, c: 13, v: 6}], 1)),
  shape_cap: M.shape('renko', closes(Array.from({length: 3000}, (_, i) => 100 + 40 * Math.sin(i / 3)))).bars.length <= 4000,
  shape_time: M.shape('candles', closes([1, 2])).bars.length,
};
process.stdout.write(JSON.stringify(out));
