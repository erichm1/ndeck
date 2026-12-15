"""The Markets bot (deck/bot.py): its decisions, its sizes, its rounds on the paper account, on and off."""
import time
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from django.utils import timezone

from . import bot as tb
from . import markets, paper
from .forecast import engine, learn
from .models import BotLog, PaperTrade, TradingBot
from .stocks import StockError
from .tests_markets import H, TradingBase

CFG = {"min_chance": 0.58, "min_skill": "none", "allow_short": False}
_no_push = mock.patch("deck.lock.push")         # the deck is not there: no lock pushes in the background


def setUpModule():
    _no_push.start()


def tearDownModule():
    _no_push.stop()


def bars(n=100, start=50.0, step=0.5, swing=3.0):
    """A zigzag trend: up (step > 0) or down, with an RSI in the middle."""
    out = []
    for i in range(n):
        c = start + step * i + swing * (-1) ** i
        out.append({"t": i * 86400, "o": c, "h": c + 1, "l": c - 1, "c": c, "v": 1000})
    return out


class DecideTests(SimpleTestCase):
    def ind(self, trend=1, rsi=55):
        return {"trend": trend, "rsi": rsi, "price": 100, "atr": 2}

    def test_buy_needs_the_chance_and_the_trend(self):
        self.assertEqual(tb.decide({"p_up": 0.62, "skill": "none"}, self.ind(), CFG)["act"], "buy")
        self.assertEqual(tb.decide({"p_up": 0.62, "skill": "none"}, self.ind(trend=0), CFG)["note"], "trend_not_up")
        self.assertEqual(tb.decide({"p_up": 0.62, "skill": "none"}, self.ind(rsi=80), CFG)["note"], "overbought")
        self.assertEqual(tb.decide({"p_up": 0.55, "skill": "none"}, self.ind(), CFG)["note"], "no_edge")
        self.assertEqual(tb.decide(None, self.ind(), CFG)["note"], "no_forecast")

    def test_the_skill_asked_for(self):
        cfg = {**CFG, "min_skill": "weak"}
        self.assertEqual(tb.decide({"p_up": 0.7, "skill": "none"}, self.ind(), cfg)["note"], "low_skill")
        self.assertEqual(tb.decide({"p_up": 0.7, "skill": "some"}, self.ind(), cfg)["act"], "buy")

    def test_sell_only_when_allowed(self):
        fc = {"p_up": 0.35, "skill": "weak"}
        self.assertEqual(tb.decide(fc, self.ind(trend=-1), CFG)["note"], "no_short")
        cfg = {**CFG, "allow_short": True}
        self.assertEqual(tb.decide(fc, self.ind(trend=-1), cfg)["act"], "sell")
        self.assertEqual(tb.decide(fc, self.ind(trend=-1, rsi=20), cfg)["note"], "oversold")
        self.assertEqual(tb.decide(fc, self.ind(trend=1), cfg)["note"], "trend_not_down")

    def test_a_position_closes_when_its_reason_is_gone(self):
        self.assertEqual(tb.decide({"p_up": 0.6}, self.ind(), CFG, holding=1)["act"], "hold")
        self.assertEqual(tb.decide({"p_up": 0.45}, self.ind(), CFG, holding=1)["note"], "forecast_turned")
        self.assertEqual(tb.decide({"p_up": 0.6}, self.ind(trend=-1), CFG, holding=1)["note"], "trend_turned")
        self.assertEqual(tb.decide({"p_up": 0.4}, self.ind(trend=-1), CFG, holding=-1)["act"], "hold")
        self.assertEqual(tb.decide({"p_up": 0.55}, self.ind(trend=-1), CFG, holding=-1)["note"], "forecast_turned")
        # a weak forecast does not close what is held: the skill filter is for new trades
        self.assertEqual(tb.decide({"p_up": 0.6, "skill": "none"}, self.ind(), {**CFG, "min_skill": "some"}, 1)["act"], "hold")

    def test_always_in_the_market(self):
        cfg = {**CFG, "pace": "always"}
        self.assertEqual(tb.decide({"p_up": 0.52}, self.ind(trend=-1, rsi=90), cfg)["note"], "leans_up")   # no trend filter
        self.assertEqual(tb.decide({"p_up": 0.48}, self.ind(), cfg)["note"], "no_short")
        self.assertEqual(tb.decide({"p_up": 0.48}, self.ind(), {**cfg, "allow_short": True})["act"], "sell")
        self.assertEqual(tb.decide({"p_up": 0.5}, self.ind(), cfg)["note"], "no_edge")
        self.assertEqual(tb.decide({"p_up": 0.51}, self.ind(trend=-1), cfg, holding=1)["act"], "hold")
        self.assertEqual(tb.decide({"p_up": 0.49}, self.ind(), cfg, holding=1)["note"], "forecast_turned")
        self.assertEqual(tb.decide({"p_up": 0.49}, self.ind(), cfg, holding=-1)["act"], "hold")

    def test_indicators(self):
        up, down = tb.indicators(bars()), tb.indicators(bars(start=150, step=-0.5))
        self.assertEqual((up["trend"], down["trend"]), (1, -1))
        self.assertTrue(30 < up["rsi"] < 75)
        self.assertAlmostEqual(up["atr"], 7.0, delta=0.6)
        self.assertIsNone(tb.indicators(bars(30)))

    def test_size(self):
        cfg = {"risk_pct": 1, "max_alloc_pct": 20}
        # 1 % of 100 000 = 1 000 at risk, the stop 2 x ATR 5 = 10 away: 100 shares (10 000, under 20 %)
        self.assertEqual(tb.size(100_000, 100_000, 100, 1, 5, cfg, "NVDA"), 100)
        # a calm stock: the risk says 1 000 shares, 20 % of the equity says 200
        self.assertEqual(tb.size(100_000, 100_000, 100, 1, 0.5, cfg, "NVDA"), 200)
        self.assertEqual(tb.size(100_000, 5_000, 100, 1, 5, cfg, "NVDA"), 49)          # the free margin
        self.assertEqual(tb.size(100_000, 100_000, 60_000, 1, 2_000, cfg, "BTC-USD"), 0.25)
        self.assertEqual(tb.size(100, 100, 1000, 1, 50, cfg, "NVDA"), 0)              # under one share
        self.assertEqual(tb.size(100_000, 100_000, 100, 0.2, 5, cfg, "PETR4.SA"), 500)  # in reais


class BotRoundTests(TradingBase):
    def setUp(self):
        super().setUp()
        self.bars = {"NVDA": bars(), "AMD": bars(start=20, step=0.3, swing=1), "INTC": bars(start=150, step=-0.5)}
        self.fc = {"NVDA": {"p_up": 0.64, "skill": "weak"}, "AMD": {"p_up": 0.6, "skill": "none"},
                   "INTC": {"p_up": 0.3, "skill": "weak"}}
        self.stale = False
        self.started = []

        def price(s):
            if s not in self.bars:
                raise StockError(f"{s}: no price data")
            return self.bars[s][-1]["c"]

        def quote(s):
            return {"symbol": s, "price": price(s), "currency": "USD", "name": s, "change_pct": 0,
                    "time": time.time() - (3600 if self.stale else 5)}

        def watch(symbols):
            out = []
            for s in symbols:
                try:
                    out.append(quote(s))
                except StockError as e:
                    out.append({"symbol": s, "error": str(e)})
            return out

        self.charts = []

        def candles(s, tf):
            self.charts.append(tf)
            return {**quote(s), "tf": tf, "bars": self.bars[s]}

        def result(s):
            f = self.fc.get(s)
            return {"trained_at": "2026-12-10T00:00:00+00:00", "horizons": {"1m": f}} if f else None

        patches = [mock.patch.object(markets, "day_quote", side_effect=quote), mock.patch.object(markets, "watch", side_effect=watch),
                   mock.patch.object(markets, "candles", side_effect=candles), mock.patch.object(engine, "result", side_effect=result),
                   mock.patch.object(engine, "track"), mock.patch.object(engine, "start_scheduler"),
                   mock.patch.object(engine, "job", return_value=None),
                   mock.patch.object(engine, "start", side_effect=lambda s, force=False: self.started.append(s))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def bot(self):
        return TradingBot.objects.get(user=self.admin)

    def turn_on(self, **settings):
        self.open_trading()
        r = self.post("bot/", {"symbols": ["NVDA", "AMD", "INTC"], **settings, "on": True})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def bot_trades(self, **kw):
        return PaperTrade.objects.filter(account__user=self.admin, via="bot", **kw)

    def test_it_needs_trading_open_and_symbols(self):
        r = self.post("bot/", {"on": True})
        self.assertEqual(r.status_code, 423)
        self.open_trading()
        r = self.post("bot/", {"on": True})
        self.assertEqual((r.status_code, r.json()["error"]), (400, "Choose the symbols the bot may trade"))
        for bad in ({"min_chance": 0.4}, {"risk_pct": 50}, {"symbols": ["NV DA"]}, {"horizon": "2y"}, {"max_positions": 0}):
            self.assertEqual(self.post("bot/", bad).status_code, 400, bad)
        self.assertFalse(self.bot().on)

    def test_a_round_buys_on_the_forecast_and_the_trend(self):
        s = self.turn_on()
        self.assertTrue(s["on"])
        self.assertEqual(s["start_equity"], 10_000)
        tb.run_due()
        t = self.bot_trades().get(symbol="NVDA")
        self.assertEqual(t.side, 1)
        atr = tb.indicators(self.bars["NVDA"])["atr"]
        self.assertAlmostEqual(t.sl, t.entry - 2 * atr, places=4)
        self.assertAlmostEqual(t.tp, t.entry + 3 * atr, places=4)
        self.assertEqual(t.qty, int(100 / (2 * atr)))               # 1 % of the equity at the stop
        st = self.bot().state
        self.assertEqual(st["INTC"]["note"], "no_short")
        self.assertEqual(self.bot_trades().filter(symbol="AMD").count(), 1)   # 0.60 >= 0.58: AMD too
        self.assertEqual(list(BotLog.objects.values_list("act", flat=True).order_by("id")), ["on", "buy", "buy"])
        tb.run_due()                                                 # not due yet: nothing new
        self.assertEqual(self.bot_trades().count(), 2)

    def test_it_trades_as_soon_as_it_is_turned_on(self):
        s = self.turn_on()                                           # no thread in the tests: the request ran the round
        self.assertEqual(sorted(t["symbol"] for t in s["open"]), ["AMD", "NVDA"])
        self.assertEqual(s["state"]["NVDA"]["act"], "buy")
        self.assertIsNotNone(s["last_run"])
        self.assertEqual(s["next_run"], s["last_run"] + 60 * s["round_min"])   # every minute at first
        tb.run_due()                                                 # the thread's next look: not due for 15 minutes
        self.assertEqual(self.bot_trades().count(), 2)
        # new settings act at once too: shorts allowed, INTC is sold now
        s = self.post("bot/", {"allow_short": True}).json()
        self.assertEqual(self.bot_trades().get(symbol="INTC").side, -1)
        self.assertEqual(s["state"]["NVDA"]["act"], "hold")

    def test_the_pace_and_the_rounds(self):
        s = self.turn_on(pace="active", round_min=5)
        self.assertEqual(set(self.charts), {"H1"})                  # active: the hourly chart
        self.assertEqual(s["state"]["NVDA"]["chart"], "H1")
        n = len(self.charts)
        tb.run_due(now=timezone.now() + timedelta(minutes=2))       # a round every 5 minutes: not yet
        self.assertEqual(len(self.charts), n)
        tb.run_due(now=timezone.now() + timedelta(minutes=5))
        self.assertGreater(len(self.charts), n)
        for bad in ({"pace": "wild"}, {"round_min": 2}):
            self.assertEqual(self.post("bot/", bad).status_code, 400, bad)
        s = self.post("bot/", {"pace": "always", "allow_short": True}).json()   # INTC leans down: sold at once
        self.assertEqual(self.bot_trades().get(symbol="INTC").side, -1)
        self.assertEqual(s["state"]["INTC"]["chart"], "D1")

    def test_the_strongest_first_and_max_positions(self):
        self.turn_on(max_positions=1)
        tb.run_due()
        self.assertEqual(list(self.bot_trades().values_list("symbol", flat=True)), ["NVDA"])
        self.assertEqual(self.bot().state["AMD"]["note"], "max_positions")

    def test_shorts_when_allowed(self):
        self.turn_on(allow_short=True)
        tb.run_due()
        self.assertEqual(self.bot_trades().get(symbol="INTC").side, -1)

    def test_it_leaves_your_own_trades_alone(self):
        paper.order(self.admin, "NVDA", 1, 3)                       # yours, before the bot starts
        self.turn_on()
        self.assertFalse(self.bot_trades().filter(symbol="NVDA").exists())
        self.assertEqual(self.bot().state["NVDA"]["note"], "yours")
        self.bot_trades().update(opened=timezone.now() - timedelta(days=40))
        tb.run_round(self.bot(), now=timezone.now())
        self.assertEqual(paper.account_of(self.admin).trades.filter(via="panel", closed__isnull=True).count(), 1)

    def test_it_closes_when_the_forecast_turns_then_waits(self):
        self.turn_on()
        tb.run_due()
        self.fc["NVDA"] = {"p_up": 0.42, "skill": "weak"}
        tb.run_round(self.bot(), now=timezone.now())
        t = self.bot_trades().get(symbol="NVDA")
        self.assertEqual(t.why, "Bot signal")
        self.assertTrue(BotLog.objects.filter(act="close", symbol="NVDA", note="forecast_turned").exists())
        self.fc["NVDA"] = {"p_up": 0.7, "skill": "weak"}
        tb.run_round(self.bot(), now=timezone.now())
        self.assertEqual(self.bot_trades().filter(symbol="NVDA").count(), 1)   # 6 hours before a new one
        self.assertEqual(self.bot().state["NVDA"]["note"], "cooldown")

    def test_the_horizon_passes(self):
        self.turn_on()
        tb.run_due()
        self.bot_trades().update(opened=timezone.now() - timedelta(days=31))
        tb.run_round(self.bot(), now=timezone.now())
        self.assertEqual(set(self.bot_trades().values_list("why", flat=True)), {"Bot time out"})

    def test_no_trade_on_a_closed_market(self):
        self.stale = True
        self.turn_on()
        tb.run_due()
        self.assertFalse(self.bot_trades().exists())
        self.assertEqual(self.bot().state["NVDA"]["note"], "market_closed")

    def test_a_missing_forecast_is_built(self):
        self.fc.pop("AMD")
        self.turn_on()
        tb.run_due()
        self.assertEqual(self.started, ["AMD"])
        self.assertEqual(self.bot().state["AMD"]["note"], "building")

    def test_stop_loss_closes_are_written_down(self):
        self.turn_on()
        tb.run_due()
        t = self.bot_trades().get(symbol="NVDA")
        self.bars["NVDA"] = self.bars["NVDA"][:-1] + [{**self.bars["NVDA"][-1], "c": t.sl - 1}]
        tb.run_round(self.bot(), prev=self.bot().last_run, now=timezone.now() + timedelta(seconds=1))
        self.assertTrue(BotLog.objects.filter(act="close", symbol="NVDA", note="stop_loss").exists())

    def test_the_loss_limit_turns_it_off(self):
        self.turn_on()
        tb.run_due()
        for t in self.bot_trades(closed__isnull=True):                # its own trades lose 20%
            self.bars[t.symbol][-1] = {**self.bars[t.symbol][-1], "c": t.entry * (1 - 0.2 * t.side)}
        TradingBot.objects.filter(user=self.admin).update(start_equity=1_000, loss_limit_pct=10)
        tb.run_round(self.bot(), now=timezone.now())
        self.assertFalse(self.bot().on)
        self.assertFalse(self.bot_trades().filter(closed__isnull=True).exists())
        self.assertLessEqual(set(self.bot_trades().values_list("why", flat=True)), {"Loss limit", "Stop loss"})   # a 20% drop passes its stops too
        self.assertTrue(BotLog.objects.filter(act="off", note="loss_limit").exists())

    def test_your_losses_and_deposits_are_not_the_bots(self):
        self.turn_on()
        tb.run_due()
        TradingBot.objects.filter(user=self.admin).update(start_equity=10_000_000)     # the account far below its start
        tb.run_round(self.bot(), now=timezone.now())
        self.assertTrue(self.bot().on)                                # its own trades did not lose: it goes on
        self.assertEqual(self.post("deposit/", {"amount": 5000}).status_code, 200)
        s = self.post("bot/", {}).json()["since"]
        self.assertEqual(s["deposits"], 5000)
        self.assertAlmostEqual(s["bot"] + s["you"] + s["deposits"], s["account"], places=1)

    def test_stop_at_any_moment(self):
        self.turn_on()
        tb.run_due()
        self.post("lock/")                                           # Trading locked: still stoppable
        self.assertEqual(self.post("bot/", {}).status_code, 423)
        r = self.c.get("/api/trading/bot/stop/", **H)
        self.assertEqual((r.status_code, r.json()["on"], r.json()["open"]), (200, True, 2))
        r = self.post("bot/stop/", {"close": False})
        self.assertEqual((r.json()["on"], r.json()["open"]), (False, 2))   # its trades stay, with their stops
        tb.run_due(now=timezone.now() + timedelta(hours=1))
        self.assertEqual(self.bot_trades().count(), 2)               # off: no round
        self.turn_on()
        r = self.post("bot/stop/", {"close": True})
        self.assertEqual(r.json()["open"], 0)
        self.assertEqual(set(self.bot_trades().values_list("why", flat=True)), {"Bot stopped"})

    def test_only_admins_on_the_panel_can_stop_it(self):
        self.assertEqual(self.c.post("/api/trading/bot/stop/", {}, format="json").status_code, 403)
        guest = APIClient_for(get_user_model().objects.get(username="guest"))
        self.assertEqual(guest.post("/api/trading/bot/stop/", {}, format="json", **H).status_code, 403)

    def learned(self, threshold, use=True):
        n = len(learn.FEATURES)
        stats = {"trades": 120, "won": 0.5, "avg_r": 0.2, "total_r": 24.0, "profit_factor": 1.4}
        return {"use": use, "threshold": threshold, "w": [-5.0] + [0.0] * n, "mu": [0.0] * n, "sd": [1.0] * n,
                "test": {"rule": stats, "filtered": stats}, "train_rows": 900, "test_rows": 600, "from": "2010-01-01",
                "cut": "2020-01-01", "to": "2026-01-01", "weights": [], "stocks": 3}

    def test_what_it_learned_filters_its_signals_only_when_on_and_earned(self):
        with mock.patch.object(engine, "learned", return_value=self.learned(0.5)):
            self.turn_on(learn=False)
            tb.run_due()
            self.assertEqual(self.bot_trades().count(), 2)                # off: the rule alone
            self.post("bot/stop/", {"close": True})
            PaperTrade.objects.filter(via="bot").delete()
            self.turn_on(learn=True)                                     # its first round runs now
            self.assertEqual(self.bot_trades(closed__isnull=True).count(), 0)   # a learned chance of 0.7%: they wait
            st = self.bot().state["NVDA"]
            self.assertEqual((st["act"], st["note"]), ("wait", "learned_skip"))
            self.assertLess(st["p_win"], 0.01)
            s = self.post("bot/", {}).json()
            self.assertTrue(s["learn"])
            self.assertEqual(s["learned"]["filter"]["threshold"], 0.5)
        with mock.patch.object(engine, "learned", return_value=self.learned(0.5, use=False)):
            tb.run_round(self.bot(), now=timezone.now())
            self.assertEqual(self.bot_trades(closed__isnull=True).count(), 2)   # it did not earn its use: the rule

    def test_the_active_pace_does_not_use_it(self):
        with mock.patch.object(engine, "learned", return_value=self.learned(0.5)):
            self.assertIsNone(tb.learned_gate(tb.bot_of(self.admin), {"learn": True, "pace": "active"}, {"p_up": 0.7}, {"bars": []}, {"act": "buy"}))

    def test_the_status(self):
        self.turn_on()
        tb.run_due()
        tb.run_round(self.bot(), now=timezone.now())
        s = self.post("bot/", {}).json()
        self.assertEqual(len(s["open"]), 2)
        self.assertEqual(s["result"]["closed"], 0)
        self.assertEqual(s["log"][0]["act"], "buy")
        self.assertIsNotNone(s["next_run"])
        self.assertEqual(s["state"]["NVDA"]["act"], "hold")
        self.assertEqual(s["state"]["NVDA"]["note"], "still_good")
        self.assertEqual(s["history"], [])
        # changing the settings while it runs keeps it on
        s = self.post("bot/", {"min_chance": 0.6}).json()
        self.assertEqual((s["on"], s["min_chance"]), (True, 0.6))

    def test_its_closed_trades_are_its_history(self):
        self.turn_on()
        tb.run_due()
        self.post("bot/stop/", {"close": True})
        h = self.post("bot/", {}).json()["history"]
        self.assertEqual(len(h), 2)
        self.assertEqual({x["why"] for x in h}, {"Bot stopped"})
        self.assertTrue(all(x["closed"] >= x["opened"] and x["exit"] is not None for x in h))

    # NUI.os's bell: what was bought, sold and closed, by the bot or by you, even with Trading locked
    def notices(self, since=None):
        r = self.c.get("/api/trading/notices/" + (f"?since={since}" if since else ""), **H)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_the_bots_and_yours_newest_first(self):
        self.turn_on()
        tb.run_due()
        self.assertEqual(self.post("order/", {"symbol": "AMD", "side": 1, "qty": 3}).status_code, 200)
        n = self.notices()["notices"]
        self.assertEqual(n[0]["by"], "you")
        self.assertEqual((n[0]["act"], n[0]["symbol"], n[0]["qty"]), ("buy", "AMD", 3))
        self.assertEqual({x["by"] for x in n[1:]}, {"bot"})
        self.assertEqual(len(n), 3)
        self.assertTrue(all(a["at"] >= b["at"] for a, b in zip(n, n[1:])))

    def test_since_and_closed_trades_and_a_locked_trading(self):
        self.turn_on()
        tb.run_due()
        first = self.notices()
        self.assertEqual(self.notices(first["now"])["notices"], [])
        self.post("bot/stop/", {"close": True})
        self.post("lock/")                                      # Trading locked: the bell still hears
        later = self.notices(first["now"])["notices"]
        self.assertEqual({(x["act"], x["by"], x["why"]) for x in later}, {("close", "bot", "Bot stopped")})
        self.assertTrue(all(x["profit"] is not None for x in later))

    def test_only_admins_on_the_panel(self):
        self.assertEqual(self.c.get("/api/trading/notices/").status_code, 403)
        guest = APIClient_for(get_user_model().objects.get(username="guest"))
        self.assertEqual(guest.get("/api/trading/notices/", **H).status_code, 403)
        self.assertEqual(self.c.get("/api/trading/notices/?since=x", **H).status_code, 400)

    def test_a_failing_round_is_shown_and_tried_again(self):
        with mock.patch.object(tb, "run_round", side_effect=RuntimeError("Yahoo is down")):
            self.assertTrue(self.turn_on()["on"])                   # still on: the next round tries again
        self.assertEqual(self.bot().error, "Yahoo is down")
        tb.run_due(now=timezone.now() + timedelta(minutes=1))
        self.assertEqual(self.bot().error, "")


def APIClient_for(user):
    from rest_framework.test import APIClient
    c = APIClient()
    c.force_login(user)
    return c
