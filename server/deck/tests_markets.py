"""Markets tab: candles per timeframe from Yahoo's chart data (mocked), the live tail, Market Watch,
and the indicator maths / buy-sell summary of static/deck/markets.js (run under node)."""
import json
import os
import pathlib
import shutil
import subprocess
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from . import lock, markets
from .models import Device
from .stocks import StockError

HERE = pathlib.Path(__file__).resolve().parent
T0 = 1_796_814_000                      # a whole hour (UTC)


def yahoo(n=10, step=3600, price=110.0, prev=100.0, start=T0):
    """A Yahoo chart result: n bars rising by 1, one bar with a missing price."""
    closes = [100.0 + i for i in range(n)]
    q = {"open": [c - 0.5 for c in closes], "high": [c + 1 for c in closes], "low": [c - 1 for c in closes],
         "close": closes, "volume": [1000] * n}
    q["close"][3] = None                                     # Yahoo leaves holes: that bar is skipped
    return {"meta": {"symbol": "NVDA", "shortName": "NVIDIA", "currency": "USD", "fullExchangeName": "NasdaqGS",
                     "regularMarketPrice": price, "chartPreviousClose": prev, "regularMarketDayHigh": 111,
                     "regularMarketDayLow": 99, "exchangeTimezoneName": "America/New_York"},
            "timestamp": [start + i * step for i in range(n)], "indicators": {"quote": [q]}}


class CandleTests(SimpleTestCase):
    def setUp(self):
        markets._cache.clear()

    def test_bars_skip_holes_and_h4_groups_four_hours(self):
        bars = markets.bars_of(yahoo(10))
        self.assertEqual(len(bars), 9)
        self.assertEqual(bars[0], {"t": T0, "o": 99.5, "h": 101.0, "l": 99.0, "c": 100.0, "v": 1000})
        h4 = markets.group_bars(markets.bars_of(yahoo(8, start=T0 - T0 % 14400)), 4)
        self.assertEqual(len(h4), 2)
        first = h4[0]                                         # hours 0-3 (hour 3 had no price)
        self.assertEqual((first["o"], first["h"], first["l"], first["c"], first["v"]), (99.5, 103.0, 99.0, 102.0, 3000))

    def test_candles_end_at_the_live_price_and_change_is_against_yesterday(self):
        calls = []

        def fetch(symbol, interval, rng, max_age):
            calls.append((interval, rng))
            return yahoo(10) if interval == "60m" else yahoo(5, step=60, price=110.0, prev=100.0)

        with mock.patch.object(markets, "_fetch", side_effect=fetch):
            d = markets.candles("nvda", "H1")
            live = markets.candles("NVDA", "H1", live=True)
        self.assertIn(("60m", "6mo"), calls)
        self.assertIn(("60m", "5d"), calls)                   # live: a short range
        self.assertEqual((d["symbol"], d["price"], d["change_pct"], d["tf"]), ("NVDA", 110.0, 10.0, "H1"))
        self.assertEqual(d["bars"][-1]["c"], 110.0)            # the forming bar ends at the latest price
        self.assertEqual(d["bars"][-1]["h"], 110.0)
        self.assertEqual(len(live["bars"]), markets.LIVE_BARS)
        for tf in ("S5", "M999", "X3"):                         # seconds, past a unit's most, an unknown unit (M7 is fine now)
            with self.assertRaises(StockError):
                markets.candles("NVDA", tf)

    def test_watch_lists_prices_and_errors(self):
        def fetch(symbol, *a):
            if symbol == "NOPE":
                raise StockError("NOPE: unknown symbol")
            return yahoo(5, step=60)

        with mock.patch.object(markets, "_fetch", side_effect=fetch):
            rows = markets.watch(["nvda", "NOPE", " "])
        self.assertEqual([r["symbol"] for r in rows], ["NVDA", "NOPE"])
        self.assertEqual(rows[0]["change_pct"], 10.0)
        self.assertEqual(rows[1]["error"], "NOPE: unknown symbol")


H = {"HTTP_X_NDECK_PANEL": "1"}
_no_push = mock.patch("deck.lock.push")


def setUpModule():
    _no_push.start()


def tearDownModule():
    _no_push.stop()


class TradingBase(TestCase):
    """Trading: the Markets data answers like the Vault (admins, the web panel, the deck online, a code)."""

    def setUp(self):
        markets._cache.clear()
        cache.clear()
        User = get_user_model()
        self.admin = User.objects.create_user("boss", password="pw-12345678", is_staff=True)
        self.user = User.objects.create_user("guest", password="pw-12345678")
        self.dev = Device.objects.create(host="deck.test")
        lock.note_deck_seen(self.dev)
        self.c = APIClient()
        self.c.force_login(self.admin)

    def post(self, path, data=None):
        return self.c.post("/api/trading/" + path, data or {}, format="json", **H)

    def open_trading(self):
        self.assertEqual(self.post("code/").status_code, 200)
        r = self.post("unlock/", {"code": lock.board_state()["vc"]})
        self.assertEqual(r.status_code, 200, r.content)


class EndpointTests(TradingBase):
    def test_candles_and_watch(self):
        self.open_trading()
        with mock.patch.object(markets, "_fetch", return_value=yahoo(10)):
            r = self.c.get("/api/stocks/candles/?symbol=NVDA&tf=D1", **H)
            w = self.c.get("/api/stocks/watch/?symbols=NVDA,AAPL", **H)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["bars"]), 9)
        self.assertEqual(len(w.json()), 2)
        with mock.patch.object(markets, "_fetch", side_effect=StockError("NOPE: unknown symbol")):
            self.assertEqual(self.c.get("/api/stocks/candles/?symbol=NOPE&tf=D1", **H).status_code, 404)


class TradingLockTests(TradingBase):
    def test_locked_until_the_code_is_typed(self):
        with mock.patch.object(markets, "_fetch", return_value=yahoo(10)) as f:
            self.assertEqual(self.c.get("/api/stocks/candles/?symbol=NVDA&tf=D1", **H).status_code, 423)
            self.assertEqual(self.c.get("/api/stocks/watch/?symbols=NVDA", **H).status_code, 423)
        f.assert_not_called()
        st = self.c.get("/api/trading/", **H).json()
        self.assertEqual((st["admin"], st["deck_online"], st["open"]), (True, True, False))
        self.assertNotIn("entries", st)

    def test_admins_and_the_panel_only(self):
        self.open_trading()
        self.assertEqual(self.c.get("/api/stocks/candles/?symbol=NVDA&tf=D1").status_code, 403)   # no X-NDeck-Panel
        c = APIClient()
        c.force_login(self.user)
        self.assertEqual(c.get("/api/stocks/candles/?symbol=NVDA&tf=D1", **H).status_code, 403)
        self.assertEqual(c.post("/api/trading/code/", {}, format="json", **H).status_code, 403)

    def test_the_deck_says_trading_and_the_code_opens_all_three(self):
        self.assertEqual(self.post("code/").status_code, 200)
        bs = lock.board_state()
        self.assertRegex(bs["vc"], r"^\d{6}$")
        self.assertEqual(bs.get("vp"), 1)                                  # "Trading code for boss"
        self.assertEqual(self.post("unlock/", {"code": bs["vc"]}).status_code, 200)
        self.assertNotIn("vp", lock.board_state())
        self.assertTrue(self.c.get("/api/trading/", **H).json()["open"])
        self.assertTrue(self.c.get("/api/vault/", **H).json()["open"])     # one code opens the Vault too

    def test_the_vault_code_opens_trading_too(self):
        self.c.post("/api/vault/code/", {}, format="json", **H)
        bs = lock.board_state()
        self.assertNotIn("vp", bs)                                        # the deck says "Vault code"
        self.assertEqual(self.post("unlock/", {"code": bs["vc"]}).status_code, 409)   # typed in the wrong tab
        self.assertEqual(self.c.post("/api/vault/unlock/", {"code": bs["vc"]}, format="json", **H).status_code, 200)
        self.assertTrue(self.c.get("/api/trading/", **H).json()["open"])

    def test_lock_and_the_deck_going_offline_close_it(self):
        self.open_trading()
        self.assertEqual(self.post("lock/").status_code, 200)
        self.assertFalse(self.c.get("/api/trading/", **H).json()["open"])
        self.open_trading()
        cache.clear()                                                     # the deck is not seen any more
        self.assertEqual(self.c.get("/api/stocks/candles/?symbol=NVDA&tf=D1", **H).status_code, 423)

    def test_typed_on_the_decks_keypad(self):
        code = self.post("code/", {"via": "pc"}).json()["code"]
        self.assertEqual(lock.board_state().get("vp"), 1)
        r = self.c.post(f"/api/board/vault/?code={code}", HTTP_X_API_KEY=self.dev.api_key, REMOTE_ADDR="192.168.1.50")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(self.c.get("/api/trading/", **H).json()["open"])
        self.assertTrue(self.c.get("/api/vault/", **H).json()["open"])

    def test_never_from_the_network(self):
        r = self.c.get("/api/trading/", REMOTE_ADDR="192.168.1.50", **H)
        self.assertIn(r.status_code, (401, 403, 404))
        self.assertNotIn("admin", r.content.decode())


class ChartTypeTests(SimpleTestCase):
    """The chart types' maths (static/deck/market_charts.js, under node), on series worked out by hand."""

    def test_the_boxes_of_each_type(self):
        node = os.environ.get("NODE") or shutil.which("node")
        if not node:
            self.skipTest("node is not installed (or set NODE)")
        r = subprocess.run([node, str(HERE / "i18n" / "js_harness" / "charts_check.js"), str(HERE / "static" / "deck" / "market_charts.js")],
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["nice"], [0.25, 1, 2, 2.5, 5, 10, 0.005])
        self.assertEqual(d["heikin"], [10.5, 11.5])
        # Renko, box 2: three bricks up, then two boxes back to turn
        self.assertEqual(d["renko"], [[100, 102], [102, 104], [104, 106], [104, 102], [102, 100]])
        self.assertEqual(d["renko_times"], [1060, 1061, 1062])        # one bar, three bricks: each its own time
        # Line break (3): the reversal goes under the lowest of the last 3 lines
        self.assertEqual(d["linebreak"], [[10, 11], [11, 12], [12, 13], [12, 9.5]])
        # Kagi, reversal 2: thin from where it falls under the last waist (11)
        self.assertEqual(d["kagi"], [[10, 15, True, None, True], [15, 11, True, None, True], [11, 17, True, None, True],
                                     [17, 9, True, 11, False]])
        # Point & figure, box 1, 3-box reversal
        self.assertEqual(d["pnf"], [["X", 100, 110], ["O", 105, 109], ["X", 106, 109]])
        self.assertEqual(d["range"], [[10, 11], [11, 12], [12, 13], [13, 13]])
        self.assertTrue(d["shape_cap"])
        self.assertEqual(d["shape_time"], 2)


class IndicatorTests(SimpleTestCase):
    def test_the_maths_and_the_summary(self):
        node = os.environ.get("NODE") or shutil.which("node")
        if not node:
            self.skipTest("node is not installed (or set NODE)")
        r = subprocess.run([node, str(HERE / "i18n" / "js_harness" / "markets_check.js"), str(HERE / "static" / "deck" / "markets.js")],
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["sma"], [None, None, 2, 3, 4])
        self.assertEqual(d["ema_flat"][2:], [5, 5, 5, 5])
        self.assertEqual((d["rsi_up"], d["rsi_down"]), (100, 0))
        self.assertAlmostEqual(d["macd_flat"], 0)
        self.assertEqual(d["bb_flat"], [3, 3, 3])
        self.assertGreater(d["stoch_top"], 80)
        self.assertEqual(d["crosses"], [{"i": 2, "dir": 1}, {"i": 4, "dir": -1}])
        self.assertEqual(d["ratings"], ["Strong buy", "Strong buy", "Buy", "Neutral", "Sell", "Strong sell", "Strong sell"])
        # a steady rise: the trend votes buy, the RSI says overbought
        self.assertIn(d["rising"]["rating"], ("Buy", "Strong buy"))
        self.assertIn(["RSI (14)", -1], d["rising"]["votes"])
        self.assertIn(d["falling"]["rating"], ("Sell", "Strong sell"))
        self.assertEqual(len(d["rising"]["votes"]), 8)
        self.assertEqual(d["rising"]["buy"] + d["rising"]["sell"] + d["rising"]["neutral"], 8)
        self.assertLess(len(d["short"]["votes"]), 8)          # 15 bars: no SMA 50 / 200 vote
        # the simulation tools
        p = d["patterns"]
        self.assertEqual(p["doji"], ["Doji"])
        self.assertEqual(p["engulf_up"], [[1, "Bullish engulfing", 1]])
        self.assertEqual(p["engulf_down"], [[1, "Bearish engulfing", -1]])
        self.assertEqual((p["hammer"], p["morning"], p["soldiers"]), (["Hammer"], ["Morning star"], ["Three white soldiers"]))
        m = d["more_patterns"]
        for key, name, way in [("dragonfly", "Dragonfly doji", 1), ("gravestone", "Gravestone doji", -1),
                               ("hanging", "Hanging man", -1), ("inv_hammer", "Inverted hammer", 1),
                               ("maru_up", "Bullish marubozu", 1), ("maru_down", "Bearish marubozu", -1),
                               ("harami_up", "Bullish harami", 1), ("harami_down", "Bearish harami", -1),
                               ("inside_up", "Three inside up", 1), ("inside_down", "Three inside down", -1),
                               ("piercing", "Piercing line", 1), ("dark_cloud", "Dark cloud cover", -1),
                               ("tweezer_bottom", "Tweezer bottom", 1), ("tweezer_top", "Tweezer top", -1)]:
            self.assertEqual(m[key], [[name, way, "candle"]], key)
        # chart patterns: [bar that confirms it, name, direction, first bar]
        self.assertEqual(m["double_bottom"], [[34, "Double bottom", 1, 10]])
        self.assertEqual(m["double_top"], [[34, "Double top", -1, 10]])
        self.assertEqual(m["hs"], [[53, "Head and shoulders", -1, 10]])
        self.assertEqual(m["inverse_hs"], [[53, "Inverse head and shoulders", 1, 10]])
        self.assertEqual(m["breakout"], [[25, "Breakout", 1, 5]])
        self.assertEqual(m["breakout_quiet"], [])             # no volume behind it: not a breakout
        self.assertEqual(m["breakdown"], [[25, "Breakdown", -1, 5]])
        self.assertEqual(m["gaps"], [[1, "Gap up", 1, 0], [3, "Gap down", -1, 2]])
        self.assertEqual(m["no_peek"], [])                    # before the breakout bar, the double bottom is not there yet
        self.assertTrue(m["sorted"])
        s = d["stats"]                                         # bars 2..0: the order of a drag does not matter
        self.assertEqual((s["a"], s["b"], s["n"], s["open"], s["close"], s["high"], s["low"]), (0, 2, 3, 10, 9.68, 13, 8))
        self.assertAlmostEqual(s["changePct"], -3.2)
        self.assertAlmostEqual(s["drawdown"], -20)             # 12.10 -> 9.68
        self.assertAlmostEqual(s["volatility"], 21.2132, places=3)
        self.assertEqual((s["up"], s["down"], s["avgVol"]), (2, 1, 200))
        self.assertEqual(d["corr"], [1, -1, 0])
        self.assertEqual(d["resample"], [0, 5, 10])
        self.assertEqual(d["compare"], [1, 100, 100, 10, 10])  # the same shape, both indexed to 100
        # a sine of period ~31 bars: the look-alikes sit whole periods away, never overlapping the selection
        self.assertEqual(sorted(h[0] for h in d["similar"]), [6, 37, 69])
        self.assertTrue(all(h[2] >= 99 and h[1] - h[0] == 15 for h in d["similar"]))
        self.assertEqual(d["similar_tiny"], [])                # under 5 bars: nothing to look for
        self.assertEqual(d["profit"], [4, -4])
        self.assertEqual(d["exits"], [9, 12, 11, 8, None])


class PaperTests(TradingBase):
    """The paper account (paper.py): US dollars, no leverage, valued at the price now."""
    PRICES = {"NVDA": (100.0, "USD"), "PETR4.SA": (40.0, "BRL"), "BRLUSD=X": (0.2, "USD"), "VOD.L": (80.0, "GBp"),
              "GBPUSD=X": (1.25, "USD")}

    def setUp(self):
        super().setUp()
        self.px = dict(self.PRICES)

        def quote(symbol):
            if symbol not in self.px:
                raise StockError(f"{symbol}: no price data")
            p, cur = self.px[symbol]
            return {"symbol": symbol, "price": p, "currency": cur, "name": symbol, "change_pct": 1.0}

        def watch(symbols):
            out = []
            for s in symbols:
                try:
                    out.append(quote(s))
                except StockError as e:
                    out.append({"symbol": s, "error": str(e)})
            return out

        patches = [mock.patch.object(markets, "day_quote", side_effect=quote), mock.patch.object(markets, "watch", side_effect=watch)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.open_trading()

    def acc(self):
        r = self.c.get("/api/trading/account/", **H)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_a_new_account_and_the_money_of_a_buy(self):
        a = self.acc()
        self.assertEqual((a["balance"], a["equity"], a["margin"], a["free"], a["level"]), (10000, 10000, 0, 10000, None))
        r = self.post("order/", {"symbol": "nvda", "side": 1, "qty": 10})
        self.assertEqual(r.status_code, 200, r.content)
        self.px["NVDA"] = (103.0, "USD")
        a = self.acc()
        self.assertEqual(a["open"][0]["profit"], 30)                       # (103 - 100) x 10
        self.assertEqual((a["balance"], a["floating"], a["equity"], a["margin"], a["free"]), (10000, 30, 10030, 1000, 9030))
        self.assertEqual(a["level"], 1003.0)
        r = self.post("close/", {"id": a["open"][0]["id"]})
        self.assertEqual(r.json()["profit"], 30)
        a = r.json()["account"]
        self.assertEqual((a["balance"], a["equity"], a["margin"], a["open"], a["won"], a["result"]), (10030, 10030, 0, [], 1, 30))

    def test_the_wallet(self):
        self.px["BTC-USD"] = (50000.0, "USD")
        self.post("order/", {"symbol": "NVDA", "side": 1, "qty": 10})            # 1,000
        self.post("order/", {"symbol": "NVDA", "side": 1, "qty": 10})            # 1,000 more
        self.post("order/", {"symbol": "BTC-USD", "side": 1, "qty": 0.1})        # 5,000
        first = self.acc()["open"][-1]["id"]                                     # the first NVDA buy
        self.px["NVDA"] = (110.0, "USD")
        self.post("close/", {"id": first})                                       # +100 realised
        self.px["BTC-USD"] = (45000.0, "USD")                                    # -500 open
        r = self.c.get("/api/trading/wallet/", **H)
        self.assertEqual(r.status_code, 200, r.content)
        w = r.json()
        self.assertEqual((w["cash"], w["realized"], w["floating"], w["equity"]), (4100, 100, -400, 9700))
        self.assertEqual(w["cash"] + w["invested"], w["equity"])
        cls = {c["k"]: c for c in w["classes"]}
        nvda, btc = cls["stock"]["assets"][0], cls["crypto"]["assets"][0]
        self.assertEqual((nvda["net"], nvda["value"], nvda["profit"], nvda["realized"], nvda["trades"]), (10, 1100, 100, 100, 2))
        self.assertEqual([e["act"] for e in nvda["events"]], ["Sell", "Buy", "Buy"])   # newest first: the close, two buys
        self.assertEqual((btc["value"], btc["profit_pct"]), (4500, -10))
        self.assertEqual((cls["crypto"]["value"], cls["currency"]["assets"]), (4500, []))
        self.assertEqual(w["deposits"][0]["kind"], "start")
        # the numbers add up: money put in + realised + open profit = total = cash + invested
        c = w["check"]
        self.assertTrue(c["ok"], c)
        self.assertEqual((c["deposited"], c["realized"], c["floating"], c["equity"]), (10000, 100, -400, 9700))
        self.assertEqual((c["assets_value"], c["assets_total"]), (w["invested"], w["result"]))
        self.assertEqual((cls["stock"]["cost"], cls["stock"]["value"], cls["stock"]["realized"], cls["stock"]["total"]), (1000, 1100, 100, 200))
        self.assertEqual((nvda["cost"], nvda["total"], nvda["bought"], nvda["sold"], nvda["closed"]), (1000, 200, 20, 10, 1))
        self.assertEqual(btc["total"], -500)
        # every transaction has its own UUID; a trade's opening and closing share the trade's
        ids = [e["uid"] for a in (nvda, btc) for e in a["events"]] + [d["uid"] for d in w["deposits"]]
        self.assertEqual(len(ids), 5)
        self.assertEqual(len(set(ids)), 5)
        self.assertTrue(all(len(i) == 36 for i in ids))
        close, opening = nvda["events"][0], next(e for e in nvda["events"] if e["open"] and e["trade"] == nvda["events"][0]["trade"])
        self.assertNotEqual(close["uid"], opening["uid"])
        self.assertEqual(close["trade"], opening["uid"])
        self.assertEqual(self.c.get("/api/trading/wallet/").status_code, 403)    # the panel only

    def test_every_total_adds_up_to_the_cent(self):
        cents = lambda x: round(x * 100)
        self.px["NVDA"] = (33.3337, "USD")
        self.px["AMD"] = (12.3456, "USD")
        for sym, q in (("NVDA", 3.33), ("NVDA", 1.17), ("AMD", 7.77), ("AMD", 2.01)):
            self.post("order/", {"symbol": sym, "side": 1, "qty": q})
        self.post("close/", {"id": self.acc()["open"][-1]["id"]})
        self.px["NVDA"], self.px["AMD"] = (34.4449, "USD"), (11.1111, "USD")
        w = self.c.get("/api/trading/wallet/", **H).json()
        stock = w["classes"][0]
        self.assertEqual(sum(cents(a["value"]) for a in stock["assets"]), cents(stock["value"]))
        self.assertEqual(sum(cents(a["total"]) for a in stock["assets"]), cents(stock["total"]))
        self.assertEqual(sum(cents(c["value"]) for c in w["classes"]), cents(w["invested"]))
        self.assertEqual(cents(w["cash"]) + cents(w["invested"]), cents(w["equity"]))
        self.assertEqual(cents(w["deposited"]) + cents(w["realized"]) + cents(w["floating"]), cents(w["equity"]))
        self.assertEqual(sum(cents(c["total"]) for c in w["classes"]), cents(w["result"]))
        for row in stock["assets"] + [stock]:          # got back + value now - put in = total profit, to the cent
            self.assertEqual(cents(row["got_back"]) + cents(row["value"]) - cents(row["put_in"]), cents(row["total"]), row.get("symbol"))
        self.assertEqual(w["equity"], self.acc()["equity"])                     # the same as the Markets account bar
        self.assertTrue(w["check"]["ok"])

    def test_the_order_of_the_trades_cannot_move_a_cent(self):
        """These three costs add to 6348.755: in one order floats round it up, in another down."""
        import itertools
        from types import SimpleNamespace
        from . import paper
        trades = [SimpleNamespace(symbol="X", entry=e, qty=1, fx_entry=1) for e in (918.748, 1393.682, 4036.325, 0.005, 1.115)]
        got = {paper._margin_by_symbol(list(o))["X"] for o in itertools.permutations(trades)}
        self.assertEqual(len(got), 1)

    def test_price_alerts(self):
        r = self.post("alerts/", {"symbol": "nvda", "side": "buy", "price": 95, "note": "Lower band", "price_then": 100})
        self.assertEqual(r.status_code, 200, r.content)
        a = r.json()["active"][0]
        self.assertEqual((a["symbol"], a["side"], a["price"], a["note"], a["price_then"], a["fired"]), ("NVDA", "buy", 95, "Lower band", 100, None))
        self.assertEqual(len(a["uid"]), 36)
        # a buy alert goes below the price now, a sell alert above it
        self.assertEqual(self.post("alerts/", {"symbol": "NVDA", "side": "buy", "price": 105, "price_then": 100}).status_code, 400)
        self.assertEqual(self.post("alerts/", {"symbol": "NVDA", "side": "sell", "price": 90, "price_then": 100}).status_code, 400)
        self.assertEqual(self.post("alerts/", {"symbol": "NVDA", "side": "hold", "price": 90}).status_code, 400)
        self.assertEqual(self.post("alerts/", {"symbol": "NVDA", "side": "sell", "price": -1}).status_code, 400)
        sell = self.post("alerts/", {"symbol": "NVDA", "side": "sell", "price": 110}).json()["active"]
        self.assertEqual(len(sell), 2)
        # it fires only when the price has reached it, and only once
        self.assertEqual(self.post("alerts/fire/", {"uid": a["uid"], "price": 96}).status_code, 400)
        r = self.post("alerts/fire/", {"uid": a["uid"], "price": 94.5}).json()
        self.assertTrue(r["show"])
        self.assertEqual((r["alert"]["fired_price"], r["alert"]["price"]), (94.5, 95))
        self.assertFalse(self.post("alerts/fire/", {"uid": a["uid"], "price": 94}).json()["show"])     # another tab
        lst = self.c.get("/api/trading/alerts/", **H).json()
        self.assertEqual(([x["side"] for x in lst["active"]], [x["uid"] for x in lst["fired"]]), (["sell"], [a["uid"]]))
        # delete; somebody else's alert or a bad ID is not found
        self.assertEqual(self.post("alerts/delete/", {"uid": "not-a-uuid"}).status_code, 400)
        self.assertEqual(self.post("alerts/delete/", {"uid": lst["active"][0]["uid"]}).json()["active"], [])
        self.assertEqual(self.c.get("/api/trading/alerts/").status_code, 403)     # the panel only

    def test_a_closed_asset_still_shows_its_price(self):
        self.post("order/", {"symbol": "NVDA", "side": 1, "qty": 10})
        self.post("close/", {"id": self.acc()["open"][0]["id"]})
        w = self.c.get("/api/trading/wallet/", **H).json()
        nvda = w["classes"][0]["assets"][0]
        self.assertEqual((nvda["open_trades"], nvda["price"], nvda["value"], nvda["cost"], nvda["total"]), (0, 100, 0, 0, 0))
        self.assertEqual((nvda["put_in"], nvda["got_back"], nvda["avg_all"]), (1000, 1000, 100))   # what was traded still shows
        self.assertTrue(w["check"]["ok"])

    def test_asset_classes(self):
        from . import paper
        self.assertEqual([paper.asset_class(s) for s in ("NVDA", "PETR4.SA", "BTC-USD", "EURUSD=X", "GC=F", "^GSPC")],
                         ["stock", "stock", "crypto", "currency", "commodity", "index"])

    def test_a_sell_gains_when_the_price_falls(self):
        self.post("order/", {"symbol": "NVDA", "side": -1, "qty": 5})
        self.px["NVDA"] = (90.0, "USD")
        self.assertEqual(self.acc()["floating"], 50)

    def test_other_currencies_are_converted_to_dollars(self):
        self.post("order/", {"symbol": "PETR4.SA", "side": 1, "qty": 100})     # 4,000 reais = 800 dollars
        self.post("order/", {"symbol": "VOD.L", "side": 1, "qty": 100})        # 8,000 pence = 80 pounds = 100 dollars
        self.px["PETR4.SA"] = (45.0, "BRL")
        a = self.acc()
        self.assertEqual(a["margin"], 900)
        self.assertEqual(a["floating"], 100)                                   # 500 reais x 0.2

    def test_not_enough_free_margin(self):
        r = self.post("order/", {"symbol": "NVDA", "side": 1, "qty": 101})     # 10,100 > 10,000
        self.assertEqual(r.status_code, 400)
        self.assertIn("free margin", r.json()["error"])
        self.assertEqual(self.post("order/", {"symbol": "NVDA", "side": 1, "qty": 100}).status_code, 200)

    def test_stop_loss_and_take_profit(self):
        bad = self.post("order/", {"symbol": "NVDA", "side": 1, "qty": 1, "sl": 105})
        self.assertIn("stop loss below", bad.json()["error"])
        self.post("order/", {"symbol": "NVDA", "side": 1, "qty": 10, "sl": 95, "tp": 120})
        self.px["NVDA"] = (94.0, "USD")
        a = self.acc()
        self.assertEqual(a["open"], [])
        h = a["history"][0]
        self.assertEqual((h["why"], h["exit"], h["profit"]), ("Stop loss", 95, -50))   # closed at its stop
        self.assertEqual(a["balance"], 9950)

    def test_stop_out_closes_the_worst_trade(self):
        self.post("order/", {"symbol": "NVDA", "side": -1, "qty": 90})        # 9,000 short
        self.px["NVDA"] = (155.0, "USD")                                       # -4,950: equity 5,050, level 56 %
        self.assertEqual(len(self.acc()["open"]), 1)
        self.px["NVDA"] = (162.0, "USD")                                       # -5,580: level 49 %: stop out
        a = self.acc()
        self.assertEqual(a["open"], [])
        self.assertEqual(a["history"][0]["why"], "Stop out")

    def test_deposit_and_reset(self):
        r = self.post("deposit/", {"amount": 25_000_000})
        a = r.json()["account"]
        self.assertEqual((a["balance"], a["deposited"], a["result"]), (25_010_000, 25_010_000, 0))
        self.assertEqual(self.post("deposit/", {"amount": -5}).status_code, 400)
        self.post("order/", {"symbol": "NVDA", "side": 1, "qty": 1})
        a = self.post("reset/", {}).json()["account"]
        self.assertEqual((a["balance"], a["open"], a["history"]), (10000, [], []))

    def test_locked_trading_and_guests_cannot_use_it(self):
        self.post("lock/")
        self.assertEqual(self.c.get("/api/trading/account/", **H).status_code, 423)
        self.assertEqual(self.post("deposit/", {"amount": 5}).status_code, 423)
        c = APIClient()
        c.force_login(self.user)
        self.assertEqual(c.post("/api/trading/deposit/", {"amount": 5}, format="json", **H).status_code, 403)

    def deck(self, path, method="get", **params):
        q = "&".join(f"{k}={v}" for k, v in params.items())
        return getattr(self.c, method)(f"/api/board/markets/{path}?{q}", HTTP_X_API_KEY=self.dev.api_key, REMOTE_ADDR="192.168.1.50")

    def test_the_deck_trades_the_same_account(self):
        bars = {"bars": [{"t": i, "o": 99, "h": 101, "l": 98, "c": 100} for i in range(60)], "price": 100.0,
                "name": "NVIDIA", "currency": "USD", "change_pct": 1.0}
        with mock.patch.object(lock, "logged_in_user", return_value=self.admin), \
             mock.patch.object(markets, "candles", return_value=bars):
            r = self.deck("", s="NVDA", tf="H1")
            self.assertEqual(r.status_code, 200, r.content)
            d = r.json()
            self.assertEqual((len(d["b"]), d["q"], d["p"], d["eq"]), (48, 0, 100.0, 10000))
            for tf in ("M1", "M15", "H4", "W1", "MN"):                        # every panel range works on the deck
                self.assertEqual(self.deck("", s="NVDA", tf=tf).json()["tf"], tf)
            self.assertEqual(self.deck("", s="NVDA", tf="Y9").json()["tf"], "H1")  # unknown: back to H1
            r = self.deck("order/", "post", s="NVDA", side=1, q=10)
            self.assertEqual(r.json()["r"], "Bought 10 NVDA @ 100")
            self.px["NVDA"] = (102.0, "USD")
            d = self.deck("", s="NVDA").json()
            self.assertEqual((d["q"], d["e"], d["pl"]), (10, 100, 20))
            self.assertEqual(self.acc()["open"][0]["via"], "deck")
            r = self.deck("close/", "post", s="NVDA")
            self.assertEqual(r.json()["pl"], 20)
        with mock.patch.object(lock, "logged_in_user", return_value=None):
            self.assertEqual(self.deck("", s="NVDA").status_code, 423)        # nobody logged in on the deck
        with mock.patch.object(lock, "logged_in_user", return_value=self.user):
            self.assertEqual(self.deck("", s="NVDA").status_code, 403)         # not an admin
        r = self.c.get("/api/board/markets/?s=NVDA", REMOTE_ADDR="127.0.0.1")
        self.assertEqual(r.status_code, 401)                                   # the key is a must, even here


class DeckViewsTests(TradingBase):
    """The web panel opens Markets on the deck (Watch or Trade) and drives its microSD card."""

    def test_show_markets_on_the_deck_in_watch_or_trade(self):
        from .board import BoardClient
        with mock.patch.object(BoardClient, "_request", return_value={"result": "ok"}) as req:
            r = self.c.post(f"/api/devices/{self.dev.id}/show-markets/", {"mode": "watch", "i": 1}, format="json")
            self.assertEqual(r.status_code, 200)
            req.assert_called_with("POST", "/api/markets?mode=watch&i=1")
            self.c.post(f"/api/devices/{self.dev.id}/show-markets/", {"mode": "trade"}, format="json")
            req.assert_called_with("POST", "/api/markets?mode=trade")
            self.assertEqual(self.c.post(f"/api/devices/{self.dev.id}/show-markets/", {"mode": "sell"}, format="json").status_code, 400)
            guest = APIClient(); guest.force_login(self.user)
            self.assertEqual(guest.post(f"/api/devices/{self.dev.id}/show-markets/", {"mode": "watch"}, format="json").status_code, 403)

    def test_sd_card_format_is_for_admins_and_scan_asks_the_deck(self):
        from .board import BoardClient
        with mock.patch.object(BoardClient, "_request", return_value={"result": "ok"}) as req:
            guest = APIClient(); guest.force_login(self.user)
            self.assertEqual(guest.post(f"/api/devices/{self.dev.id}/sd-format/").status_code, 403)
            req.assert_not_called()
            self.assertEqual(self.c.post(f"/api/devices/{self.dev.id}/sd-format/").status_code, 200)
            req.assert_called_with("POST", "/api/sd/format")
            self.assertEqual(self.c.post(f"/api/devices/{self.dev.id}/sd-scan/").status_code, 200)
            req.assert_called_with("POST", "/api/sd/scan")


class ShutdownTests(SimpleTestCase):
    """While Python shuts down no thread may start: a round of the bot still running then got
    'cannot schedule new futures after interpreter shutdown' from Market Watch."""
    def test_market_watch_works_one_by_one_while_python_shuts_down(self):
        refuse = RuntimeError("cannot schedule new futures after interpreter shutdown")
        with mock.patch("concurrent.futures.ThreadPoolExecutor.submit", side_effect=refuse), \
                mock.patch("deck.markets.day_quote", side_effect=lambda s: {"symbol": s, "price": 1.0}):
            self.assertEqual([q["symbol"] for q in markets.watch(["AAPL", "MSFT"])], ["AAPL", "MSFT"])

    def test_other_errors_are_not_hidden(self):
        with mock.patch("concurrent.futures.ThreadPoolExecutor.submit", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                markets.pmap(str, [1, 2])
