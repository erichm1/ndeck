"""Strategies drawn on the Markets chart (strategies.py): the lines' geometry, the crosses, and the manager
trading the paper account at them."""
import json
import os
import shutil
import subprocess
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

from . import markets, strategies as sg
from .models import PaperTrade, Strategy, StrategyEvent
from .tests_markets import H, TradingBase

_no_push = mock.patch("deck.lock.push")


def setUpModule():
    _no_push.start()


def tearDownModule():
    _no_push.stop()


H1 = 3600


def hourly(n=10, t0=1_800_000_000, price=100.0):
    return [{"t": t0 + i * H1, "o": price, "h": price + 1, "l": price - 1, "c": price, "v": 10} for i in range(n)]


class GeometryTests(TradingBase):
    def test_a_time_among_the_bars(self):
        times = [0, 10, 20, 50]                                   # a gap between 20 and 50 (a night)
        self.assertEqual(sg.index_of(times, 10, 10), 1)
        self.assertEqual(sg.index_of(times, 35, 10), 2.5)         # half way across the gap: half a bar
        self.assertEqual(sg.index_of(times, 70, 10), 5)           # after the last bar: whole timeframes
        self.assertEqual(sg.index_of(times, -10, 10), -1)

    def test_a_trendline_is_straight_across_the_bars(self):
        times = [0, 10, 20, 50, 60]
        line = {"kind": "line", "a": {"t": 0, "p": 100}, "b": {"t": 20, "p": 110}}
        self.assertEqual(sg.value_at(line, times, 2, 10), 110)
        self.assertEqual(sg.value_at(line, times, 4, 10), 120)    # two bars on: the night doesn't bend it
        self.assertEqual(sg.value_at({"kind": "level", "price": 7}, times, 4, 10), 7)
        self.assertIsNone(sg.value_at(None, times, 4, 10))

    def test_crosses(self):
        self.assertTrue(sg.crossed(1, "breakout", 99, 101, 100))
        self.assertFalse(sg.crossed(1, "breakout", 101, 99, 100))
        self.assertTrue(sg.crossed(1, "pullback", 101, 99, 100))
        self.assertTrue(sg.crossed(-1, "breakout", 101, 99, 100))
        self.assertTrue(sg.crossed(-1, "pullback", 99, 100, 100))
        self.assertFalse(sg.crossed(1, "breakout", None, 101, 100))     # the first look only notes the price


class RunTests(TradingBase):
    def setUp(self):
        super().setUp()
        self.price = 98.0
        self.bars = hourly()
        self.notes = []

        def quote(s):
            return {"symbol": s, "price": self.price, "currency": "USD", "name": s, "change_pct": 0, "time": 0}

        def candles(s, tf):
            b = [dict(x) for x in self.bars]
            b[-1]["c"] = self.price
            return {**quote(s), "tf": tf, "bars": b}

        patches = [mock.patch.object(markets, "day_quote", side_effect=quote),
                   mock.patch.object(markets, "watch", side_effect=lambda ss: [quote(s) for s in ss]),
                   mock.patch.object(markets, "candles", side_effect=candles),
                   mock.patch("deck.board.BoardClient.notify", side_effect=lambda text, c: self.notes.append((text, c)))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def make(self, **kw):
        data = {"symbol": "NVDA", "tf": "H1", "side": 1, "qty": 2, "entry": {"kind": "level", "price": 100},
                "stop": {"kind": "level", "price": 95}, "take": {"kind": "level", "price": 110}, **kw}
        return sg.create(self.admin, data)

    def tick(self, price):
        self.price = price
        sg.run_due()

    def test_a_breakout_buy_opens_and_takes_profit(self):
        s = self.make()
        self.tick(98)                                    # notes the price
        self.tick(99)
        self.assertEqual(Strategy.objects.get().state, "waiting")
        self.tick(101)                                   # through 100: bought at the price seen, 101
        s.refresh_from_db()
        t = PaperTrade.objects.get(pk=s.trade_id)
        self.assertEqual((s.state, t.side, t.qty, t.sl, t.tp, t.via), ("open", 1, 2, 95, 110, "strategy"))
        self.assertEqual(self.notes[-1][1], "b")
        self.tick(111)                                   # the paper account takes the profit
        s.refresh_from_db()
        self.assertEqual(s.state, "done")
        t.refresh_from_db()
        self.assertEqual((t.why, t.exit), ("Take profit", 110))
        kinds = list(StrategyEvent.objects.order_by("at").values_list("kind", flat=True))
        self.assertEqual(kinds, ["entry", "exit"])
        self.assertIn("profit +18.00 USD", StrategyEvent.objects.get(kind="exit").text)

    def test_it_never_trades_on_the_price_it_was_drawn_at(self):
        self.make()
        self.tick(101)                                   # already above the line at the first look
        self.tick(102)
        self.assertEqual(Strategy.objects.get().state, "waiting")
        self.assertFalse(PaperTrade.objects.exists())

    def test_a_trendline_stop_follows_its_line(self):
        t0 = self.bars[0]["t"]
        s = self.make(stop={"kind": "line", "a": {"t": t0, "p": 90}, "b": {"t": t0 + 9 * H1, "p": 99}}, take=None)
        self.tick(98)
        self.tick(100.5)
        s.refresh_from_db()
        trade = PaperTrade.objects.get(pk=s.trade_id)
        self.assertEqual(trade.sl, 99)                   # the line at the last bar
        self.bars.append({**self.bars[-1], "t": t0 + 10 * H1})
        self.tick(100.8)
        trade.refresh_from_db()
        self.assertEqual(trade.sl, 100)                  # one bar on, one up
        self.tick(99.5)                                  # under the line: stopped out
        s.refresh_from_db()
        trade.refresh_from_db()
        self.assertEqual((s.state, trade.why), ("done", "Stop loss"))

    def test_repeat_waits_for_the_next_entry(self):
        s = self.make(repeat=True)
        self.tick(98)
        self.tick(101)
        self.tick(94)                                    # stopped
        s.refresh_from_db()
        self.assertEqual((s.state, s.trade_id), ("waiting", None))
        self.tick(101)                                   # through the line again
        s.refresh_from_db()
        self.assertEqual(s.state, "open")
        self.assertEqual(PaperTrade.objects.count(), 2)

    def test_a_pullback_sell(self):
        s = self.make(side=-1, trigger="pullback", stop={"kind": "level", "price": 105},
                      take={"kind": "level", "price": 90})
        self.tick(97)
        self.tick(100.2)                                 # up to the line: sold
        s.refresh_from_db()
        self.assertEqual(PaperTrade.objects.get(pk=s.trade_id).side, -1)
        self.assertEqual(self.notes[-1][1], "s")

    def test_a_refused_order_is_an_event(self):
        self.make(qty=1e8)                               # far more than the free margin
        self.tick(98)
        self.tick(101)
        e = StrategyEvent.objects.get()
        self.assertEqual(e.kind, "error")
        self.assertIn("refused", e.text)
        self.assertEqual(Strategy.objects.get().state, "done")

    def test_a_trade_closed_by_hand_ends_it(self):
        s = self.make()
        self.tick(98)
        self.tick(101)
        s.refresh_from_db()
        from . import paper
        paper.close(self.admin, s.trade_id)
        self.tick(101)
        s.refresh_from_db()
        self.assertEqual(s.state, "done")
        self.assertIn("closed (closed)", StrategyEvent.objects.get(kind="exit").text)

    def test_off_strategies_wait(self):
        s = self.make()
        sg.update(self.admin, s.uid, {"on": False})
        self.tick(98)
        self.tick(101)
        self.assertFalse(PaperTrade.objects.exists())
        sg.update(self.admin, s.uid, {"on": True})
        self.assertEqual(Strategy.objects.get().state, "waiting")


class ApiTests(TradingBase):
    def test_locked_trading_answers_nothing(self):
        self.assertEqual(self.c.get("/api/trading/strategies/", **H).status_code, 423)

    def test_create_edit_seen_and_delete(self):
        self.open_trading()
        line = {"kind": "line", "a": {"t": 1_800_003_600, "p": 105}, "b": {"t": 1_800_000_000, "p": 100}}
        r = self.post("strategies/", {"symbol": "nvda", "tf": "H1", "side": -1, "trigger": "pullback",
                                      "entry": line, "qty": 3, "name": "Down channel"})
        self.assertEqual(r.status_code, 200, r.content)
        s = r.json()["strategies"][0]
        self.assertEqual((s["symbol"], s["side"], s["state"], s["entry"]["a"]["t"]), ("NVDA", -1, "waiting", 1_800_000_000))
        uid = s["uid"]
        r = self.post("strategies/edit/", {"uid": uid, "take": {"kind": "level", "price": 90}})
        self.assertEqual(r.json()["strategies"][0]["take"], {"kind": "level", "price": 90})
        ev = StrategyEvent.objects.create(strategy=Strategy.objects.get(), kind="entry", text="x")
        self.assertEqual(self.post("strategies/seen/", {"ids": [ev.id]}).json(), {"marked": 1})
        self.assertEqual(self.post("strategies/seen/", {"ids": [ev.id]}).json(), {"marked": 0})   # another tab: shown already
        self.assertEqual(self.post("strategies/edit/", {"uid": uid, "delete": True}).json()["strategies"], [])

    def test_bad_strategies_are_refused(self):
        self.open_trading()
        for bad, why in (({"symbol": "NVDA"}, "Draw the entry line"),
                         ({"symbol": "NVDA", "entry": {"kind": "level", "price": -1}}, "above 0"),
                         ({"symbol": "NVDA", "entry": {"kind": "line", "a": {"t": 5, "p": 1}, "b": {"t": 5, "p": 2}}}, "different times"),
                         ({"symbol": "", "entry": {"kind": "level", "price": 1}}, "Choose a symbol"),
                         ({"symbol": "NVDA", "tf": "X9", "entry": {"kind": "level", "price": 1}}, "timeframe")):
            r = self.post("strategies/", bad)
            self.assertEqual(r.status_code, 400, bad)
            self.assertIn(why, r.json()["error"])

    def test_another_logins_strategies_stay_theirs(self):
        other = Strategy.objects.create(user=self.user, symbol="AAPL", entry={"kind": "level", "price": 1})
        self.open_trading()
        self.assertEqual(self.c.get("/api/trading/strategies/", **H).json()["strategies"], [])
        r = self.post("strategies/edit/", {"uid": str(other.uid), "delete": True})
        self.assertEqual(r.status_code, 400)
        self.assertTrue(Strategy.objects.filter(pk=other.pk).exists())


class StudioMathTests(SimpleTestCase):
    """The chart's maths (static/deck/market_studio.js, under node): the analysis, the backtest, and the same
    trendline geometry as the manager's."""

    def test_the_analysis_and_the_backtest(self):
        node = os.environ.get("NODE") or shutil.which("node")
        if not node:
            self.skipTest("node is not installed (or set NODE)")
        here = Path(__file__).resolve().parent
        r = subprocess.run([node, str(here / "i18n" / "js_harness" / "studio_check.js"), str(here / "static" / "deck" / "market_studio.js")],
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        # the browser places times and reads lines like the manager does (strategies.py)
        times = [1_700_000_000 + i * H1 for i in range(121)]
        line = {"kind": "line", "a": {"t": times[2], "p": 100}, "b": {"t": times[6], "p": 108}}
        self.assertEqual(d["index_of"], [sg.index_of(times, times[3], H1), sg.index_of(times, times[3] + 1800, H1),
                                         sg.index_of(times, times[0] - 7200, H1), sg.index_of(times, times[-1] + 3 * H1, H1)])
        self.assertEqual(d["value_at"], [sg.value_at(line, times, 4, H1), sg.value_at(line, times, 10, H1), 7])
        self.assertEqual(d["crossed"], [sg.crossed(1, "breakout", 99, 101, 100), sg.crossed(1, "breakout", 101, 99, 100),
                                        sg.crossed(1, "pullback", 101, 99, 100), sg.crossed(-1, "breakout", 101, 99, 100),
                                        sg.crossed(-1, "pullback", 99, 101, 100), False])
        self.assertEqual(d["crossed"], [True, False, True, True, True, False])
        # a range turning at 110 and 90: two key levels, touched three times or more
        self.assertEqual(d["levels"], [[110, "resistance", True], [90, "support", True]])
        self.assertEqual(d["asc"], "Ascending triangle")
        self.assertTrue(d["asc_target_above"])
        self.assertEqual(d["fib"], {"a": 99.8, "b": 150.2, "l618": 119.05})       # the move 100 -> 150, not its pullback
        self.assertEqual(d["range"], {"ok": True, "n": 10})
        # a buy breakout at 105: bought at the line, closed at the take profit 115
        self.assertEqual(d["backtest"], {"count": 1, "entry": 105, "why": "Take profit", "exit": 115, "won": 1})
        # a sell on a pullback to 118: still open at the end (the price never came back to 125 nor had a take profit)
        self.assertEqual(d["backtest_short"], {"count": 0, "open": True})
