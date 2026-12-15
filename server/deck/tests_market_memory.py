"""The markets in the assistant's memory (deck/market_memory.py, rag.search(extra=...)): only from NUI.os with Trading open."""
from datetime import timedelta
from unittest import mock

from django.utils import timezone

from deck import llm, market_memory, paper, rag
from deck import bot as tb
from deck.models import PaperTrade, PromptSettings
from deck.tests_markets import H, TradingBase
from deck.tests_memory import chats, no_embed, open_prompts
from deck.tests_prompts import SyncThread, ollama_reply, reset_live

QUOTE = {"NVDA": {"symbol": "NVDA", "price": 110.0, "currency": "USD"}}
_no_push = mock.patch("deck.lock.push")


def setUpModule():
    _no_push.start()


def tearDownModule():
    _no_push.stop()


RESULT = {"symbol": "NVDA", "name": "NVIDIA Corporation", "currency": "USD", "price": 110.0, "data_end": "2026-12-11",
          "trained_at": "2026-12-12T08:00:00", "horizons": {
              "1m": {"p_up": 0.61, "skill": "some", "auc": 0.58, "base_up": 0.55,
                     "cal": {"use": True, "reversed": True}, "drivers": [{"name": "Momentum, 20 days"}]}}}


class MarketMemoryBase(TradingBase):
    def setUp(self):
        super().setUp()
        reset_live()
        rag._cache["key"] = None
        for p in (mock.patch("deck.paper._quotes", return_value=QUOTE),
                  mock.patch("deck.forecast.engine.result", side_effect=lambda s: RESULT if s == "NVDA" else None),
                  mock.patch("deck.forecast.engine.tracked", return_value=["NVDA", "AMD"]),
                  mock.patch("deck.rag.embed", side_effect=no_embed)):
            p.start()
            self.addCleanup(p.stop)
        acc = paper.account_of(self.admin)
        PaperTrade.objects.create(account=acc, symbol="NVDA", side=1, qty=2, entry=100.0, sl=90.0, tp=130.0,
                                  currency="USD", fx_entry=1, via="bot")
        PaperTrade.objects.create(account=acc, symbol="AMD", side=-1, qty=5, entry=150.0, currency="USD", fx_entry=1,
                                  via="panel", exit=160.0, profit=-50.0, why="Stop loss",
                                  closed=timezone.now() - timedelta(days=1))
        b = tb.bot_of(self.admin)
        b.symbols, b.on, b.started, b.start_equity = ["NVDA"], True, timezone.now() - timedelta(days=3), 100000.0
        b.state = {"NVDA": {"act": "hold", "note": "still_good", "p_up": 0.61, "trend": "up", "rsi": 58.2}}
        b.save()


class PartsTests(MarketMemoryBase):
    def test_the_account_its_trades_the_bot_and_the_forecasts(self):
        parts = dict(market_memory.parts(self.admin))
        self.assertEqual(list(parts), ["Paper account", "Open trades", "Last closed trades", "Trading bot", "Forecast NVDA"])
        self.assertIn("1 trades open; 1 closed, 0 of them won", parts["Paper account"])
        self.assertIn("buy 2 NVDA at 100 USD", parts["Open trades"])
        self.assertIn("by the bot; now 110, profit +20.00 USD; stop loss 90, take profit 130", parts["Open trades"])
        self.assertIn("sell 5 AMD by you: 150 to 160 USD", parts["Last closed trades"])
        self.assertIn("closed by Stop loss, profit -50.00 USD", parts["Last closed trades"])
        self.assertIn("The Markets trading bot is on since", parts["Trading bot"])
        self.assertIn("its own trades +20.00 USD", parts["Trading bot"])
        self.assertIn("NVDA: hold, its reasons still hold, chance of a rise 61%, trend up, RSI 58.2", parts["Trading bot"])
        self.assertIn("1 month: chance of a rise 61% (calibrated, reversed), skill some", parts["Forecast NVDA"])
        self.assertIn("led by Momentum, 20 days", parts["Forecast NVDA"])

    def test_a_broken_part_leaves_the_others(self):
        with mock.patch("deck.paper.summary", side_effect=RuntimeError("boom")):
            parts = dict(market_memory.parts(self.admin))
        self.assertNotIn("Paper account", parts)
        self.assertIn("Trading bot", parts)
        self.assertIn("Forecast NVDA", parts)

    def test_found_by_the_question_like_the_stored_pieces(self):
        extra = [("market", t, x) for t, x in market_memory.parts(self.admin)]
        hits = rag.search("What is the forecast for NVDA?", PromptSettings.get(), extra=extra)
        self.assertEqual(hits[0]["title"], "Forecast NVDA")
        self.assertEqual(hits[0]["kind"], "market")
        self.assertEqual(rag.search("What is the capital of France?", PromptSettings.get(), extra=extra), [])
        self.assertIn("Markets (the user's paper trading): Forecast NVDA", rag.context(hits))


class PromptTests(MarketMemoryBase):
    def setUp(self):
        super().setUp()
        open_prompts(self)
        for p in (mock.patch("deck.llm.threading.Thread", SyncThread), mock.patch("deck.llm.ensure_running", return_value=True),
                  mock.patch("deck.speech.voices", return_value=[])):
            p.start()
            self.addCleanup(p.stop)

    def ask(self, text):
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply(["Ok."])) as post:
            r = self.c.post("/api/prompts/", {"text": text, "new": True}, format="json", **H)
        self.assertEqual(r.status_code, 200, r.content)
        return chats(post)[-1][-1]["content"]

    def test_only_with_trading_open(self):
        q = "How is my NVDA trade doing?"
        with mock.patch("deck.market_memory.parts", wraps=market_memory.parts) as parts:
            self.assertNotIn("NVDA at 100", self.ask(q))         # Trading locked: never looked at
            parts.assert_not_called()
            self.open_trading()
            self.assertIn("buy 2 NVDA at 100 USD", self.ask(q))
            parts.assert_called_once()
            self.assertIn("market", [s["kind"] for s in llm.Prompt.objects.order_by("-id")[0].sources])
        open_s = self.c.get("/api/trading/", **H).json()["open_s"]
        cfg = PromptSettings.get()
        cfg.rag_market = False
        cfg.save()
        self.assertNotIn("NVDA at 100", self.ask(q))             # the switch off
        self.assertLessEqual(self.c.get("/api/trading/", **H).json()["open_s"], open_s)   # asking kept it no longer

    def test_the_deck_never_gets_them(self):
        self.open_trading()
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply(["Ok."])) as post:
            llm.ask("How is my NVDA trade doing?", user=self.admin, device=self.dev, source="deck", new=True)
        self.assertNotIn("NVDA at 100", chats(post)[-1][-1]["content"])

    def test_the_switch_is_a_setting(self):
        r = self.c.post("/api/prompts/settings/", {"rag_market": False}, format="json", **H)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(PromptSettings.get().rag_market)
        self.assertFalse(r.json()["settings"]["rag_market"])
