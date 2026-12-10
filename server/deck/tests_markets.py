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
        with self.assertRaises(StockError):
            markets.candles("NVDA", "M7")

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

    def test_the_deck_says_trading_and_its_own_lock(self):
        self.assertEqual(self.post("code/").status_code, 200)
        bs = lock.board_state()
        self.assertRegex(bs["vc"], r"^\d{6}$")
        self.assertEqual(bs.get("vp"), 1)                                  # "Trading code for boss"
        self.assertEqual(self.post("unlock/", {"code": bs["vc"]}).status_code, 200)
        self.assertNotIn("vp", lock.board_state())
        self.assertFalse(self.c.get("/api/vault/", **H).json()["open"])    # the Vault stays locked
        self.assertTrue(self.c.get("/api/trading/", **H).json()["open"])

    def test_the_vault_code_does_not_open_trading(self):
        self.c.post("/api/vault/code/", {}, format="json", **H)
        bs = lock.board_state()
        self.assertNotIn("vp", bs)
        self.assertEqual(self.post("unlock/", {"code": bs["vc"]}).status_code, 409)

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
        self.assertFalse(self.c.get("/api/vault/", **H).json()["open"])

    def test_never_from_the_network(self):
        r = self.c.get("/api/trading/", REMOTE_ADDR="192.168.1.50", **H)
        self.assertIn(r.status_code, (401, 403, 404))
        self.assertNotIn("admin", r.content.decode())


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
