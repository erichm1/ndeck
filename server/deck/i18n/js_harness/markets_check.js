// Runs the Markets tab's indicator maths (static/deck/markets.js) on known series and prints the
// results as JSON for deck/tests_markets.py.   node markets_check.js <markets.js>
const M = require(process.argv[2]);
const range = (n, f) => Array.from({length: n}, (_, i) => f(i));
const barsOf = c => c.map((x, i) => ({t: i * 60, o: i ? c[i - 1] : x, h: Math.max(x, i ? c[i - 1] : x) + 0.5, l: Math.min(x, i ? c[i - 1] : x) - 0.5, c: x, v: 100}));
const rising = range(250, i => 100 + i), falling = range(250, i => 400 - i);
const wave = range(250, i => 100 + 10 * Math.sin(i / 8));
const pick = s => ({rating: s.rating, score: s.score, buy: s.buy, sell: s.sell, neutral: s.neutral, votes: s.votes.map(v => [v.name, v.vote])});
const out = {
  sma: M.sma([1, 2, 3, 4, 5], 3),
  ema_flat: M.ema([5, 5, 5, 5, 5, 5], 3),
  rsi_up: M.rsi(range(30, i => i)).slice(-1)[0],
  rsi_down: M.rsi(range(30, i => 30 - i)).slice(-1)[0],
  macd_flat: M.macd(range(60, () => 7)).macd.slice(-1)[0],
  bb_flat: (b => [b.upper.slice(-1)[0], b.mid.slice(-1)[0], b.lower.slice(-1)[0]])(M.bollinger(range(30, () => 3))),
  stoch_top: M.stochastic(barsOf(rising)).k.slice(-1)[0],
  crosses: M.crosses([1, 2, 3, 2, 1], [2, 2, 2, 2, 2]),
  ratings: [1, 0.5, 0.3, 0, -0.3, -0.5, -1].map(M.rating),
  rising: pick(M.summary(barsOf(rising))),
  falling: pick(M.summary(barsOf(falling))),
  wave: pick(M.summary(barsOf(wave))),
  short: pick(M.summary(barsOf(range(15, i => 10 + i)))),
  // the simulation tools
  patterns: (() => {
    const B = (o, h, l, c) => ({o, h, l, c});
    const down = [B(20, 20.5, 18.9, 19), B(19, 19.5, 17.9, 18), B(18, 18.5, 16.9, 17), B(17, 17.5, 15.9, 16), B(16, 16.5, 14.9, 15)];
    return {
      doji: M.patterns([B(10, 11, 9, 10.05)]).map(p => p.name),
      engulf_up: M.patterns([B(10, 10.2, 8.8, 9), B(8.9, 10.6, 8.8, 10.5)]).map(p => [p.i, p.name, p.dir]),
      engulf_down: M.patterns([B(9, 10.2, 8.8, 10), B(10.1, 10.2, 8.4, 8.5)]).map(p => [p.i, p.name, p.dir]),
      hammer: M.patterns([...down, B(14.6, 15, 12, 15)]).filter(p => p.i === 5).map(p => p.name),
      morning: M.patterns([B(20, 20.2, 15.8, 16), B(15.9, 16.3, 15.5, 16.1), B(16.2, 19.6, 16.1, 19.5)]).filter(p => p.i === 2).map(p => p.name),
      soldiers: M.patterns([B(10, 11.1, 9.9, 11), B(10.5, 12.1, 10.4, 12), B(11.5, 13.1, 11.4, 13)]).filter(p => p.i === 2).map(p => p.name),
    };
  })(),
  // more candle shapes, each in its trend, and chart patterns on series of closes
  more_patterns: (M => {
    const range = (n, f) => Array.from({length: n}, (_, i) => f(i));
    const barsOf = c => c.map((x, i) => ({t: i * 60, o: i ? c[i - 1] : x, h: Math.max(x, i ? c[i - 1] : x) + 0.5, l: Math.min(x, i ? c[i - 1] : x) - 0.5, c: x, v: 100}));
    const B = (o, h, l, c, v) => ({o, h, l, c, v});
    const down = [B(20, 20.5, 18.9, 19), B(19, 19.5, 17.9, 18), B(18, 18.5, 16.9, 17), B(17, 17.5, 15.9, 16), B(16, 16.5, 14.9, 15)];
    const up = [B(20, 21.1, 19.9, 21), B(21, 22.1, 20.9, 22), B(22, 23.1, 21.9, 23), B(23, 24.1, 22.9, 24), B(24, 25.1, 23.9, 25)];
    const at = (bars, i) => M.patterns(bars).filter(p => p.i === i).map(p => [p.name, p.dir, p.kind]);
    const named = (bars, kind) => M.patterns(bars).filter(p => p.kind === kind).map(p => [p.i, p.name, p.dir, p.from]);
    const line = (...legs) => { const c = [legs[0][0]]; for (const [a, b, n] of legs) for (let k = 1; k <= n; k++) c.push(a + (b - a) * k / n); return c; };
    const flatG = range(10, () => B(10, 10.3, 9.8, 10.1)), flatR = range(10, () => B(10.1, 10.3, 9.8, 10));
    const box = range(25, i => B(100, 101, 99, 100 + (i % 2 ? 0.5 : -0.5), 100));
    return {
      dragonfly: at([B(10, 10.05, 8, 10.02)], 0),
      gravestone: at([B(10, 12, 9.98, 10.01)], 0),
      hanging: at([...up, B(25, 25.6, 23.5, 25.5)], 5),
      inv_hammer: at([...down, B(14.6, 17, 14.5, 15)], 5),
      maru_up: at([...flatG, B(10, 11.02, 9.99, 11)], 10),
      maru_down: at([...flatR, B(10, 10.01, 8.99, 9)], 10),
      harami_up: at([...down, B(15.1, 15.6, 15, 15.5)], 5),
      harami_down: at([...up, B(24.8, 24.9, 24.3, 24.4)], 5),
      inside_up: at([...down, B(15.1, 15.6, 15, 15.5), B(15.5, 16.6, 15.4, 16.5)], 6),
      inside_down: at([...up, B(24.8, 24.9, 24.3, 24.4), B(24.3, 24.4, 23.2, 23.5)], 6),
      piercing: at([...down, B(14.5, 15.8, 14.4, 15.7)], 5),
      dark_cloud: at([...up, B(25.5, 25.6, 24.2, 24.3)], 5),
      tweezer_bottom: at([...down, B(15, 15.6, 14.9, 15.5)], 5),
      tweezer_top: at([...up, B(25, 25.1, 24.4, 24.5)], 5),
      double_bottom: named(barsOf(line([120, 100, 10], [100, 110, 8], [110, 100, 8], [100, 115, 10])), 'chart'),
      double_top: named(barsOf(line([80, 100, 10], [100, 90, 8], [90, 100, 8], [100, 85, 10])), 'chart'),
      hs: named(barsOf(line([100, 110, 10], [110, 104, 6], [104, 116, 12], [116, 104, 12], [104, 110, 6], [110, 98, 12])), 'chart'),
      inverse_hs: named(barsOf(line([100, 90, 10], [90, 96, 6], [96, 84, 12], [84, 96, 12], [96, 90, 6], [90, 102, 12])), 'chart'),
      breakout: named([...box, B(100.5, 105.2, 100.4, 105, 300)], 'chart'),
      breakout_quiet: named([...box, B(100.5, 105.2, 100.4, 105, 100)], 'chart'),
      breakdown: named([...box, B(99.5, 99.6, 94.8, 95, 300)], 'chart'),
      gaps: named([B(10, 10.5, 9.5, 10), B(10.8, 11, 10.7, 10.9), B(10.9, 11, 10.75, 10.8), B(10.2, 10.6, 10.1, 10.3)], 'chart'),
      no_peek: named(barsOf(line([120, 100, 10], [100, 110, 8], [110, 100, 8], [100, 115, 10])).slice(0, 30), 'chart'),
      sorted: (p => p.every((x, k) => !k || p[k - 1].i <= x.i))(M.patterns(barsOf(range(300, i => 100 + 10 * Math.sin(i / 7) + (i % 5))))),
    };
  })(M),
  stats: M.rangeStats([{t: 1, o: 10, h: 12, l: 9, c: 11, v: 100}, {t: 2, o: 11, h: 13, l: 10, c: 12.1, v: 300}, {t: 3, o: 12.1, h: 12.5, l: 8, c: 9.68, v: 200}], 2, 0),
  corr: [M.correlation([1, 2, 3], [2, 4, 6]), M.correlation([1, 2, 3], [3, 2, 1]), M.correlation([1, 1, 1], [1, 2, 3])],
  resample: M.resample([0, 10], 3),
  compare: (b => { const c = M.compareRanges(b, [0, 9], [20, 29]); return [Math.round(c.similarity * 1000) / 1000, c.lineA[0], c.lineB[0], c.a.n, c.b.n]; })(barsOf(range(40, i => 100 + (i % 20)))),
  similar: M.similar(barsOf(range(120, i => 100 + 10 * Math.sin(i / 5))), 100, 115, {top: 3, ahead: 4}).map(h => [h.a, h.b, Math.round(h.corr * 100), h.ahead]),
  similar_tiny: M.similar(barsOf(range(50, i => i)), 10, 12),
  profit: [M.profit({side: 1, entry: 10, qty: 2}, 12), M.profit({side: -1, entry: 10, qty: 2}, 12)],
  exits: [M.hitExit({side: 1, sl: 9, tp: 12}, 8.5, 10), M.hitExit({side: 1, sl: 9, tp: 12}, 9.5, 12.5), M.hitExit({side: -1, sl: 11, tp: 8}, 9, 11.2),
          M.hitExit({side: -1, sl: 11, tp: 8}, 7.9, 10), M.hitExit({side: 1, sl: 0, tp: 0}, 1, 100)],
};
process.stdout.write(JSON.stringify(out));
