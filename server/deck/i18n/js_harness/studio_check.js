// Runs the Markets studio's maths (static/deck/market_studio.js) on built series and prints the results as
// JSON for deck/tests_strategies.py.   node studio_check.js <market_studio.js>
const M = require(process.argv[2]);
// bars through the given (index, close) corners, straight between them; each bar 1 hour, highs / lows 0.2 out
function zig(points, step = 3600) {
  const c = [];
  for (let k = 0; k < points.length - 1; k++) {
    const [i0, p0] = points[k], [i1, p1] = points[k + 1];
    for (let i = i0; i < i1; i++) c.push(p0 + (p1 - p0) * (i - i0) / (i1 - i0));
  }
  c.push(points[points.length - 1][1]);
  return c.map((x, i) => ({t: 1_700_000_000 + i * step, o: i ? c[i - 1] : x, h: Math.max(x, i ? c[i - 1] : x) + 0.2,
                           l: Math.min(x, i ? c[i - 1] : x) - 0.2, c: x, v: 100}));
}
const corners = (from, n, every, hi, lo) => Array.from({length: n}, (_, k) => [from + k * every, k % 2 ? hi(k) : lo(k)]);
// a range: turns at 110 and 90 again and again
const range = zig(corners(0, 13, 10, () => 110, () => 90));
// an ascending triangle: a flat top at 110, higher lows
const asc = zig([[0, 80], ...corners(10, 9, 8, () => 110, k => 92 + k * 1.5), [80, 106]]);
// up from 100 to 150, back to 131 and a little up: Fibonacci measures 100 -> 150, not the pullback
const fib = zig([[0, 105], [10, 100], [30, 150], [42, 131], [48, 134]]);
const times = range.map(b => b.t);
const line = {kind: 'line', a: {t: times[2], p: 100}, b: {t: times[6], p: 108}};
// a breakout: flat at 100, up through 105, to 120; then a stop loss at 103 and a take profit at 115
const brk = zig([[0, 100], [20, 101], [30, 120], [40, 110]]);
const er = M.expectedRange(range, 10);
const out = {
  index_of: [M.indexOf(times, times[3], 3600), M.indexOf(times, times[3] + 1800, 3600), M.indexOf(times, times[0] - 7200, 3600),
             M.indexOf(times, times[times.length - 1] + 3 * 3600, 3600)],
  value_at: [M.valueAt(line, times, 4, 3600), M.valueAt(line, times, 10, 3600), M.valueAt({kind: 'level', price: 7}, times, 3, 3600)],
  crossed: [M.crossed(1, 'breakout', 99, 101, 100), M.crossed(1, 'breakout', 101, 99, 100), M.crossed(1, 'pullback', 101, 99, 100),
            M.crossed(-1, 'breakout', 101, 99, 100), M.crossed(-1, 'pullback', 99, 101, 100), M.crossed(1, 'breakout', null, 101, 100)],
  levels: M.keyLevels(range).map(l => [Math.round(l.price), l.kind, l.touches >= 3]),
  asc: (M.emergingPatterns(asc)[0] || {}).name || null,
  asc_target_above: (p => p ? p.targetUp[0] > 110 : null)(M.emergingPatterns(asc)[0]),
  fib: (f => ({a: f.retracement.a.p, b: f.retracement.b.p, l618: +f.retracement.levels[3].price.toFixed(2)}))(M.fibPatterns(fib)),
  range: {ok: er.points[9].hi > er.price && er.points[9].lo < er.price && er.points[9].hi > er.points[0].hi, n: er.points.length},
  backtest: (r => ({count: r.count, entry: r.trades[0] && +r.trades[0].entry.toFixed(4), why: r.trades[0] && r.trades[0].why,
                    exit: r.trades[0] && r.trades[0].exit, won: r.winRate}))(
    M.backtest(brk, {side: 1, trigger: 'breakout', qty: 2, entry: {kind: 'level', price: 105}, stop: {kind: 'level', price: 103},
                     take: {kind: 'level', price: 115}}, 3600)),
  backtest_short: (r => ({count: r.count, open: !!r.open, why: r.trades[0] && r.trades[0].why}))(
    M.backtest(brk, {side: -1, trigger: 'pullback', qty: 1, entry: {kind: 'level', price: 118}, stop: {kind: 'level', price: 125}}, 3600)),
};
process.stdout.write(JSON.stringify(out));
