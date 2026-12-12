"""Paper portfolios (portfolio.py): investing by target weights, rebalancing, the monthly contribution, the
daily value, the benchmark and the backtest, on made-up prices."""
from datetime import date, datetime, timedelta, timezone as dt_tz
from unittest import mock

from django.utils import timezone

from . import markets, portfolio as pf
from .models import Portfolio, PortfolioSnapshot, PortfolioTxn
from .tests_markets import TradingBase

_no_push = mock.patch("deck.lock.push")


def setUpModule():
    _no_push.start()


def tearDownModule():
    _no_push.stop()


class Prices:
    """markets.watch / candles on prices the test sets (all in US dollars)."""

    def __init__(self, **px):
        self.px = dict(px)

    def watch(self, symbols):
        return [{"symbol": s, "price": self.px[s], "currency": "USD", "name": s + " Inc"} if s in self.px
                else {"symbol": s, "error": "unknown symbol"} for s in symbols]

    def candles(self, symbol, tf="H1", live=False):
        """Weekly (or daily) bars: a straight line from half the price now, 10 years ago, to the price now."""
        now = self.px[symbol]
        step = 7 if tf == "W1" else 1
        n = 520 if tf == "W1" else 500
        t_end = datetime.now(dt_tz.utc)
        bars = []
        for i in range(n):
            c = now * (0.5 + 0.5 * i / (n - 1))
            t = int((t_end - timedelta(days=step * (n - 1 - i))).timestamp())
            bars.append({"t": t, "o": c, "h": c, "l": c, "c": c, "v": 1})
        return {"symbol": symbol, "price": now, "bars": bars}


class PortfolioTests(TradingBase):
    def setUp(self):
        super().setUp()
        self.p = Prices(VTI=100.0, BND=50.0, GLD=200.0, **{"^GSPC": 5000.0})
        for name, fn in (("watch", self.p.watch), ("candles", self.p.candles)):
            m = mock.patch.object(markets, name, side_effect=fn)
            m.start()
            self.addCleanup(m.stop)

    def make(self, **kw):
        data = {"name": "Long run", "targets": [{"symbol": "VTI", "weight": 60}, {"symbol": "BND", "weight": 40}],
                "amount": 10_000, **kw}
        return pf.create(self.admin, data)

    def test_it_invests_by_the_weights(self):
        p = self.make()
        h = {x.symbol: x for x in p.holdings.all()}
        self.assertAlmostEqual(h["VTI"].qty, 60)                  # 6,000 USD at 100
        self.assertAlmostEqual(h["BND"].qty, 80)                  # 4,000 USD at 50
        self.assertEqual((p.cash, p.contributed), (0, 10_000))
        self.assertEqual(list(p.txns.order_by("id").values_list("kind", flat=True)), ["deposit", "buy", "buy"])
        r = pf.row(p, pf._quotes(["VTI", "BND"]))
        self.assertEqual((r["value"], r["profit"], r["max_drift"]), (10_000, 0, 0))
        self.assertEqual(PortfolioSnapshot.objects.get(portfolio=p).value, 10_000)

    def test_the_weights_must_make_100(self):
        with self.assertRaisesMessage(pf.PortfolioError, "add up to 90%"):
            self.make(targets=[{"symbol": "VTI", "weight": 50}, {"symbol": "BND", "weight": 40}])
        with self.assertRaises(pf.PortfolioError):
            self.make(targets=[{"symbol": "not a symbol!", "weight": 100}])

    def test_rebalance_back_to_the_weights(self):
        p = self.make()
        self.p.px["VTI"] = 150.0                                  # VTI 9,000 + BND 4,000 = 13,000: VTI is 69%
        r = pf.row(p, pf._quotes(["VTI", "BND"]))
        self.assertEqual(r["profit"], 3_000)
        self.assertAlmostEqual(r["holdings"][0]["drift"], 9.23, places=2)
        p, trades = pf.rebalance(self.admin, p.uid)
        self.assertEqual([(t["symbol"], t["side"]) for t in trades], [("VTI", "sell"), ("BND", "buy")])
        h = {x.symbol: x for x in p.holdings.all()}
        self.assertAlmostEqual(h["VTI"].qty * 150, 7_800, delta=0.02)          # 60% of 13,000
        self.assertAlmostEqual(h["BND"].qty * 50, 5_200, delta=0.02)
        self.assertAlmostEqual(p.realized, 1_200 * 50 / 150, delta=0.05)      # sold 8 of 60 VTI bought at 100
        with self.assertRaisesMessage(pf.PortfolioError, "Nothing to rebalance"):
            pf.rebalance(self.admin, p.uid)

    def test_a_new_target_is_bought_and_a_dropped_one_sold(self):
        p = self.make()
        pf.settings_(self.admin, p.uid, {"targets": [{"symbol": "VTI", "weight": 50}, {"symbol": "GLD", "weight": 50}]})
        p, trades = pf.rebalance(self.admin, p.uid)
        self.assertEqual({x.symbol for x in p.holdings.all()}, {"VTI", "GLD"})
        self.assertIn(("BND", "sell"), [(t["symbol"], t["side"]) for t in trades])
        self.assertLess(p.cash, 0.05)

    def test_deposit_and_the_cash(self):
        p = self.make()
        pf.deposit(self.admin, p.uid, 1_000, invest=False)
        p.refresh_from_db()
        self.assertEqual((p.cash, p.contributed), (1_000, 11_000))
        pf.invest_cash(self.admin, p.uid)
        p.refresh_from_db()
        self.assertLess(p.cash, 0.05)
        self.assertAlmostEqual({x.symbol: x.qty for x in p.holdings.all()}["VTI"], 66)

    def test_the_monthly_money_and_the_daily_value(self):
        p = self.make(monthly=500, monthly_day=1)
        self.assertEqual(p.last_monthly, timezone.localdate())    # the first one is next month
        pf.run_due()
        self.assertEqual(p.txns.filter(kind="monthly").count(), 0)
        next_month = (timezone.localdate().replace(day=28) + timedelta(days=5)).replace(day=2)
        Portfolio.objects.filter(pk=p.pk).update(last_snapshot=None)
        with mock.patch.object(timezone, "localdate", return_value=next_month):
            pf.run_due()
            pf.run_due()                                          # once a month, once a day
        p.refresh_from_db()
        self.assertEqual(p.txns.filter(kind="monthly").count(), 1)
        self.assertEqual(p.contributed, 10_500)
        self.assertEqual(p.last_monthly, next_month)
        self.assertTrue(PortfolioSnapshot.objects.filter(portfolio=p, day=next_month, contributed=10_500).exists())

    def test_the_benchmark_gets_the_same_money(self):
        p = self.make()
        d = pf.detail(self.admin, p.uid)
        self.assertEqual(d["bench"]["symbol"], "^GSPC")
        self.assertEqual(d["bench"]["value"], 10_000)            # bought today at today's price
        self.assertEqual(d["history"][-1]["v"], 10_000)
        self.assertEqual(d["plan"], [])
        # a deposit 100 days ago bought the benchmark cheaper: it is worth more now
        PortfolioTxn.objects.filter(portfolio=p, kind="deposit").update(at=timezone.now() - timedelta(days=100))
        d = pf.detail(self.admin, p.uid)
        self.assertGreater(d["bench"]["value"], 10_000)

    def test_stats_take_the_new_money_out(self):
        days = [date(2025, 1, 1) + timedelta(days=i) for i in range(3)]
        s = pf.stats([(days[0], 100, 100), (days[1], 210, 200), (days[2], 189, 200)], 365)
        self.assertEqual(s["twr_pct"], -1.0)                      # +10% (the 100 put in is not a gain), then -10%: 1.1 x 0.9
        self.assertEqual(s["max_dd_pct"], 10.0)
        self.assertEqual(s["profit"], -11)

    def test_the_backtest(self):
        out = pf.backtest({"targets": [{"symbol": "VTI", "weight": 60}, {"symbol": "BND", "weight": 40}],
                           "years": 5, "amount": 10_000, "monthly": 100, "rebalance": "yearly"})
        self.assertGreater(len(out["series"]), 250)
        self.assertGreater(out["mix"]["cagr_pct"], 0)             # every price rises steadily here
        self.assertEqual(out["mix"]["max_dd_pct"], 0)
        self.assertGreater(out["put"], 10_000 + 100 * 55)         # about 60 contributions
        self.assertEqual(out["series"][-1]["c"], out["put"])
        self.assertEqual(out["benchmark"], "^GSPC")

    def test_the_api(self):
        self.assertEqual(self.post("portfolios/", {}).status_code, 423)                  # Trading locked
        self.open_trading()
        r = self.post("portfolios/", {"name": "Mine", "targets": [{"symbol": "VTI", "weight": 100}], "amount": 1000})
        self.assertEqual(r.status_code, 200, r.content)
        uid = r.json()["uid"]
        self.assertEqual(r.json()["portfolios"][0]["value"], 1000)
        d = self.c.get(f"/api/trading/portfolios/detail/?uid={uid}", **{"HTTP_X_NDECK_PANEL": "1"}).json()
        self.assertEqual(d["holdings"][0]["qty"], 10)
        r = self.post("portfolios/action/", {"uid": uid, "action": "deposit", "amount": 500})
        self.assertEqual(r.json()["contributed"], 1500)
        self.assertEqual(self.post("portfolios/action/", {"uid": uid, "action": "nope"}).status_code, 400)
        r = self.post("portfolios/backtest/", {"targets": [{"symbol": "VTI", "weight": 100}], "years": 3})
        self.assertEqual(r.status_code, 200, r.content)
        other = Portfolio.objects.create(user=self.user, name="Not mine")
        self.assertEqual(self.post("portfolios/action/", {"uid": str(other.uid), "action": "delete"}).status_code, 400)
        self.assertEqual(self.post("portfolios/action/", {"uid": uid, "action": "delete"}).json()["portfolios"], [])
