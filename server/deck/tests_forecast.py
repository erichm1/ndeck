"""Markets forecasts (deck/forecast): the pieces with synthetic data, the whole build with every source
mocked (no network), and the API behind the Trading lock."""
import shutil
import tempfile
from datetime import date, timedelta
from unittest import mock

import numpy as np
from django.test import SimpleTestCase, override_settings

from . import lock
from .forecast import engine, features, gbm, model, sentiment, simulate, sources
from .tests_markets import H, TradingBase


def walk(n=1800, seed=3, start=date(2015, 1, 1), drift=0.0004):
    """n trading days of a random walk, like yahoo_daily's rows."""
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(drift, 0.02, n)))
    rows, d = [], start
    for x in c:
        while d.weekday() >= 5:
            d += timedelta(1)
        rows.append({"d": d.isoformat(), "o": x, "h": x * 1.01, "l": x * 0.99, "c": float(x), "v": 1e6})
        d += timedelta(1)
    return rows


class SentimentTests(SimpleTestCase):
    def test_good_bad_and_negated_news(self):
        self.assertGreater(sentiment.score("Nvidia beats estimates as record demand lifts profit"), 0.2)
        self.assertLess(sentiment.score("Intel shares plunge after weak guidance and layoffs"), -0.2)
        self.assertLess(sentiment.score("The company fails to beat expectations"), 0)
        self.assertEqual(sentiment.score("Apple to hold its annual meeting on Tuesday"), 0)
        self.assertEqual(sentiment.label(0.5), "Positive")


class BoosterTests(SimpleTestCase):
    def test_learns_a_signal_and_not_noise(self):
        rng = np.random.default_rng(0)
        X = rng.normal(size=(1500, 6))
        X[rng.random(X.shape) < 0.1] = np.nan                         # missing values are fine
        y = (np.nan_to_num(X[:, 0]) + rng.normal(scale=0.7, size=1500) > 0).astype(float)
        m = gbm.Booster(rounds=40).fit(X[:1000], y[:1000])
        self.assertGreater(gbm.auc(y[1000:], m.predict_proba(X[1000:])), 0.75)
        noise = (rng.random(1500) > 0.5).astype(float)
        m = gbm.Booster(rounds=40).fit(X[:1000], noise[:1000])
        self.assertLess(abs(gbm.auc(noise[1000:], m.predict_proba(X[1000:])) - 0.5), 0.08)

    def test_auc(self):
        self.assertEqual(gbm.auc([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9]), 1.0)
        self.assertEqual(gbm.auc([0, 1, 0, 1], [0.5, 0.5, 0.5, 0.5]), 0.5)
        self.assertIsNone(gbm.auc([1, 1], [0.2, 0.3]))


class FeatureTests(SimpleTestCase):
    def test_a_row_knows_nothing_after_its_close(self):
        rows = walk(600)
        _, X1, names, _, _ = features.build(rows)
        later = [dict(r) for r in rows]
        for r in later[400:]:
            r["c"] *= 3                                                  # the future changes…
        _, X2, _, _, _ = features.build(later)
        np.testing.assert_array_equal(X1[:400], X2[:400])                # …the past rows do not
        self.assertIn("rsi_14", names)

    def test_a_report_counts_from_the_day_it_was_filed(self):
        rows = walk(600, start=date(2020, 1, 1))
        q = [{"end": "2020-03-31", "filed": "2020-05-01", "rev": 100.0, "ni": 10.0, "eps": 1.0},
             {"end": "2021-03-31", "filed": "2021-05-03", "rev": 150.0, "ni": 30.0, "eps": 2.0}]
        dates, X, names, _, _ = features.build(rows, quarters=q)
        rev = X[:, names.index("rev_yoy")]
        before, after = dates.index("2021-04-30"), dates.index("2021-05-03")
        self.assertTrue(np.isnan(rev[before]))
        self.assertAlmostEqual(rev[after], 0.5)
        self.assertAlmostEqual(X[after, names.index("margin")], 0.2)

    def test_labels(self):
        rows = walk(300)
        _, _, _, c, y = features.build(rows)
        self.assertEqual(y["1w"][0], float(c[5] > c[0]))
        self.assertTrue(np.isnan(y["1m"][-1]))


class ModelTests(SimpleTestCase):
    def setUp(self):
        self.r = mock.patch.object(model, "ROUNDS", 30)
        self.r.start()

    def tearDown(self):
        self.r.stop()

    def test_no_skill_says_what_history_says(self):
        rng = np.random.default_rng(1)
        X = rng.normal(size=(1200, 5))
        y = (rng.random(1200) < 0.6).astype(float)
        f = model.fit(X, y, 5, [f"f{i}" for i in range(5)])
        self.assertEqual(f["skill"], "none")
        self.assertAlmostEqual(model.predict(f, X[-1])["p_up"], f["base_up"], delta=0.1)

    def test_a_real_edge_shows(self):
        rng = np.random.default_rng(2)
        X = rng.normal(size=(1500, 5))
        y = (X[:, 2] + rng.normal(scale=0.5, size=1500) > 0).astype(float)
        f = model.fit(X, y, 5, [f"f{i}" for i in range(5)])
        self.assertEqual(f["skill"], "some")
        self.assertGreater(f["hit"], f["base"])
        self.assertEqual(f["drivers"][0]["f"], "f2")

    def test_too_little_data(self):
        self.assertIsNone(model.fit(np.zeros((100, 2)), np.ones(100), 5, ["a", "b"]))


class SimulateTests(SimpleTestCase):
    def test_fan_and_target(self):
        lr = np.random.default_rng(4).normal(0.0003, 0.02, 2000)
        out = simulate.run(100.0, lr, 63, target=2.0, base_drift=0.0003)
        fan = out["fan"]
        self.assertEqual(len(fan["50"]), 63)
        self.assertTrue(all(a <= b <= c for a, b, c in zip(fan["5"], fan["50"], fan["95"])))
        self.assertLessEqual(out["target"]["p_end"], out["target"]["p_touch"])
        self.assertLess(out["target"]["p_touch"], 0.05)                  # 2x in a quarter: rare

    def test_a_scenario_needs_three_past_episodes(self):
        lr = np.zeros(500)
        self.assertFalse(simulate.run(100.0, lr, 21, episode_starts=[10, 100])["enough"])
        self.assertTrue(simulate.run(100.0, lr, 21, episode_starts=[10, 100, 200])["enough"])

    def test_history_odds_and_crossings(self):
        c = [1, 2, 1, 1, 1, 5]
        self.assertEqual(simulate.history_odds(c, 1, 2), {"starts": 5, "hits": 2, "rate": 0.4})
        self.assertEqual(simulate._first_crossings(np.array([0, 3, 3, 0, 3]), 2, gap=2), [1, 4])

    def test_drift_for(self):
        self.assertGreater(simulate.drift_for(0.7, 0.02, 21), 0)
        self.assertEqual(simulate.drift_for(0.5, 0.02, 21), 0)


class SourcesTests(SimpleTestCase):
    def test_company_query(self):
        self.assertEqual(sources.company_query("NVIDIA Corporation"), '"NVIDIA"')
        self.assertEqual(sources.company_query("Apple Inc."), '"Apple"')

    def test_gdelt_busy_twice_raises(self):
        busy = mock.Mock(status_code=429, text="Please limit requests")
        with mock.patch.object(sources.requests, "get", return_value=busy):
            with self.assertRaises(sources.SourceBusy):
                sources.gdelt_volume("war", date(2020, 1, 1), sleep=lambda s: None)


def fake_sources(stack):
    """Every source of the build mocked: a walk for prices, no reports, no news."""
    px = {"name": "Test Corp", "currency": "USD", "rows": walk()}
    mkt = {"name": "S&P", "currency": "USD", "rows": walk(seed=9)}
    stack.enter_context(mock.patch.object(sources, "yahoo_daily", side_effect=lambda s: mkt if s.startswith("^") else px))
    stack.enter_context(mock.patch.object(sources, "sec_cik", return_value=None))
    stack.enter_context(mock.patch.object(engine, "refresh_news"))
    stack.enter_context(mock.patch.object(model, "ROUNDS", 20))
    stack.enter_context(mock.patch.object(sources, "headlines", return_value=[
        {"title": "Test Corp beats estimates", "link": "https://example.com/a", "source": "X", "t": 1}]))


class ForecastApiTests(TradingBase):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.settings_ = override_settings(FORECAST_DIR=self.dir)
        self.settings_.enable()
        self.addCleanup(self.settings_.disable)
        engine._jobs.clear()
        engine._frames.clear()
        engine._heads.clear()
        for p in (mock.patch.object(engine, "start_scheduler"), mock.patch.object(lock, "push")):   # no threads here
            p.start()
            self.addCleanup(p.stop)

    def test_locked_until_trading_is_open(self):
        self.assertEqual(self.c.get("/api/forecast/?s=NVDA", **H).status_code, 423)
        self.assertEqual(self.c.get("/api/forecast/?s=NVDA").status_code, 403)        # not the panel

    def test_build_simulate_and_news(self):
        from contextlib import ExitStack
        self.open_trading()
        with ExitStack() as stack:
            fake_sources(stack)
            with mock.patch.object(engine._pool, "submit", side_effect=lambda fn, s: fn(s)):   # run the job now
                r = self.c.get("/api/forecast/?s=TEST", **H)
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(r.json()["job"]["state"], "done")
            res = self.c.get("/api/forecast/?s=TEST", **H).json()["result"]
            self.assertEqual(set(res["horizons"]), {"1w", "1m", "3m"})
            self.assertIn(res["horizons"]["1m"]["skill"], ("none", "weak", "some"))
            self.assertEqual(res["live"]["1w"]["waiting"], 1)
            self.assertFalse(res["sources"]["sec"]["us"])
            s = self.c.get("/api/forecast/simulate/?s=TEST&scenario=base&horizon=1y&target=2", **H).json()
            self.assertTrue(s["enough"])
            self.assertEqual(len(s["dates"]), 252)
            self.assertIn("history_odds", s)
            war = self.c.get("/api/forecast/simulate/?s=TEST&scenario=news_war&horizon=1m", **H).json()
            self.assertTrue(war["nodata"])                               # no news downloaded yet
            self.assertEqual(self.c.get("/api/forecast/simulate/?s=TEST&target=500", **H).status_code, 400)
            self.assertEqual(self.c.get("/api/forecast/simulate/?s=TEST&scenario=nope", **H).status_code, 400)
            n = self.c.get("/api/forecast/news/?s=TEST", **H).json()
            self.assertEqual(n["items"][0]["mood"], "Positive")
            self.assertIn("TEST", engine.tracked())
            # the build timed its parts on this PC, for the next estimates
            t = engine._read(engine.TIMINGS)
            self.assertGreater(t["train_row"], 0)
            self.assertIn("prices", t)
            self.assertNotIn("TEST", engine._clocks)

    def test_the_time_left_comes_from_this_pc(self):
        """A build that runs: its job says the seconds so far and left, from the last builds' times, then
        from this run's own speed once it has fitted a model."""
        engine._write({"prices": 4.0, "features": 2.0, "finish": 1.0, "train_row": 0.001}, engine.TIMINGS)
        c = engine._Clock("ABC", [("prices", 1), ("features", 1), ("train", 10_000), ("finish", 1)])
        engine._clocks["ABC"] = c
        self.addCleanup(engine._clocks.pop, "ABC", None)
        c.begin("prices", "Downloading the daily prices")
        j = engine.job("ABC")
        self.assertEqual((j["state"], j["step"]), ("running", "Downloading the daily prices"))
        self.assertAlmostEqual(j["eta"], 4 + 2 + 10 + 1, delta=1.5)        # 10,000 rows at 1 ms each
        self.assertLess(j["pct"], 10)
        c.begin("train", "Training")
        c.part_t -= 30                                                   # 30 s into the training…
        c.t0 -= 34
        c.tick(5_000)                                                    # …for half the rows: 6 ms a row here
        j = engine.job("ABC")
        self.assertAlmostEqual(j["eta"], 30 + 1, delta=1.5)              # this run's speed, not the stored one
        self.assertGreater(j["pct"], 40)

    def test_the_first_build_has_no_time_until_it_trains(self):
        c = engine._Clock("ABC", [("features", 1), ("train", 1000), ("finish", 1)])
        engine._clocks["ABC"] = c
        self.addCleanup(engine._clocks.pop, "ABC", None)
        c.begin("train", "Training")
        j = engine.job("ABC")
        self.assertIsNone(j["eta"])
        self.assertEqual(j["pct"], engine.FALLBACK_PCT["train"])
        c.tick(500)
        self.assertIsNotNone(engine.job("ABC")["eta"])

    def test_the_work_grows_with_the_rows(self):
        self.assertEqual(model.work(100, 5), 0)                          # too little to train
        self.assertGreater(model.work(4000, 21), model.work(2000, 21) * 1.8)
        seen = []
        rng = np.random.default_rng(3)
        model.fit(rng.normal(size=(900, 3)), (rng.random(900) < 0.5).astype(float), 5, ["a", "b", "c"], tick=seen.append)
        self.assertEqual(sum(seen), model.work(900, 5))

    def test_the_day_of_a_pattern(self):
        self.open_trading()
        rows = walk(400, start=date(2019, 1, 1))
        engine._write({r["d"]: r["c"] for r in rows}, "market", "IDX_GSPC.json")
        engine._write({r["d"]: 25.0 for r in rows}, "market", "IDX_VIX.json")
        engine._write({"name": "Test Corp", "rows": rows}, "stocks", "TEST", "prices.json")
        day = rows[200]["d"]
        art = [{"title": "Test Corp shares surge on record profit", "link": "https://example.com/n", "source": "example.com", "d": day}]
        with mock.patch.object(sources, "gdelt_articles", return_value=art) as g:
            quick = self.c.get(f"/api/forecast/context/?s=TEST&d={day}&news=0", **H).json()
            self.assertEqual(g.call_count, 0)                              # the market at once, no GDELT
            self.assertTrue(quick["pending"])
            self.assertEqual(quick["market"]["feel"], "Nervous")          # VIX 25
            full = self.c.get(f"/api/forecast/context/?s=TEST&d={day}", **H).json()
            self.assertEqual((full["news"][0]["mood"], full["mood"]), ("Positive", "Positive"))
            self.assertIn("news.google.com/search", full["search"])
            self.c.get(f"/api/forecast/context/?s=TEST&d={day}", **H)       # a past day: kept on disk
            self.assertEqual(g.call_count, 1)
        old = self.c.get("/api/forecast/context/?s=TEST&d=2015-06-01", **H).json()
        self.assertEqual((old["note"], old["news"]), ("before", []))
        with mock.patch.object(sources, "gdelt_articles", side_effect=sources.SourceBusy("busy")):
            self.assertTrue(self.c.get(f"/api/forecast/context/?s=TEST&d={rows[201]['d']}", **H).json()["busy"])
        self.assertEqual(self.c.get("/api/forecast/context/?s=TEST&d=nope", **H).status_code, 400)

    def test_bad_symbol(self):
        self.open_trading()
        self.assertEqual(self.c.get("/api/forecast/?s=" + "x" * 30, **H).status_code, 400)

    def test_the_build_fails_politely(self):
        self.open_trading()
        with mock.patch.object(sources, "yahoo_daily", side_effect=engine.StockError("NOPE: unknown symbol")), \
             mock.patch.object(engine._pool, "submit", side_effect=lambda fn, s: fn(s)):
            j = self.c.get("/api/forecast/?s=NOPE", **H).json()["job"]
        self.assertEqual((j["state"], j["error"]), ("error", "NOPE: unknown symbol"))


class NewsFeedTests(TradingBase):
    """The News section: headlines of Market Watch, tagged with the stocks they are about and their moves."""
    def setUp(self):
        super().setUp()
        from .forecast import feed
        self.feed = feed
        feed._heads.clear()
        feed._feeds.clear()
        p = mock.patch.object(lock, "push")                          # no threads here
        p.start()
        self.addCleanup(p.stop)

    def test_moves_since_and_that_session(self):
        day = 86400
        # three bars on day 1 (100, 102, 104), two on day 2 (110, 99); the price now 99
        s = ([day, day + 900, day + 1800, 2 * day, 2 * day + 900], [100, 102, 104, 110, 99], 0, 99.0)
        since, session = self.feed._moves(s, day + 100)              # out during day 1's first bar
        self.assertAlmostEqual(since, -1.0)
        self.assertAlmostEqual(session, 4.0)                         # 100 -> day 1's close 104
        since, session = self.feed._moves(s, 2 * day + 1000)         # after the last bar: no trading since
        self.assertAlmostEqual(since, 0.0)
        self.assertIsNone(session)
        self.assertEqual(self.feed._moves(s, 10), (None, None))      # before the bars
        self.assertEqual(self.feed._moves(None, day), (None, None))

    def test_the_feed(self):
        from .forecast import feed
        t0 = 1_000_000
        flat = ([t0 - 900, t0 + 900], [100.0, 100.0], 0, 100.0)
        series = {"NVDA": ([t0 - 900, t0 + 900], [100.0, 105.0], 0, 110.0),   # +10% since
                  "AMD": ([t0 - 900, t0 + 900], [50.0, 49.0], 0, 45.0),       # -10% since
                  "^GSPC": ([t0 - 900, t0 + 900], [100.0, 101.0], 0, 102.0)}  # +2% since
        heads = {"NVDA": [{"title": "Nvidia and AMD sign a chip deal", "link": "https://e.com/1", "source": "A", "t": t0},
                          {"title": "Inflation report weighs on markets", "link": "https://e.com/2", "source": "B", "t": t0}],
                 "AMD": [{"title": "Nvidia and AMD sign a chip deal - Reuters", "link": "https://e.com/3", "source": "C", "t": t0}]}
        names = {"NVDA": "NVIDIA Corporation", "AMD": "Advanced Micro Devices, Inc."}
        with mock.patch.object(feed.markets, "day_quote", side_effect=lambda s: {"name": names.get(s, s)}), \
             mock.patch.object(feed.sources, "headlines", side_effect=lambda s, n, limit: heads[s]), \
             mock.patch.object(feed, "_series", side_effect=lambda s: series.get(s, flat)):
            self.assertEqual(self.c.get("/api/forecast/feed/?symbols=NVDA,AMD", **H).status_code, 423)
            self.open_trading()
            self.assertEqual(self.c.get("/api/forecast/feed/?symbols=", **H).status_code, 400)
            r = self.c.get("/api/forecast/feed/?symbols=NVDA,AMD", **H)
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(len(d["items"]), 2)                         # the deal is one item, from both feeds
        deal = next(i for i in d["items"] if "deal" in i["title"])
        tags = {t["symbol"]: t for t in deal["tags"]}
        self.assertEqual(set(tags), {"NVDA", "AMD"})
        self.assertTrue(tags["NVDA"]["named"] and tags["AMD"]["named"])
        self.assertEqual((tags["NVDA"]["since"], tags["NVDA"]["session"], tags["NVDA"]["vs_market"]), (10, 5, 8))
        self.assertEqual((tags["AMD"]["since"], tags["AMD"]["vs_market"]), (-10, -12))
        self.assertEqual(deal["market"], 2)
        infl = next(i for i in d["items"] if "Inflation" in i["title"])
        self.assertEqual([(t["symbol"], t["named"]) for t in infl["tags"]], [("NVDA", False)])   # from its feed only
        self.assertEqual([s["symbol"] for s in d["symbols"]], ["NVDA", "AMD"])
        self.assertEqual(self.c.get("/api/forecast/feed/?symbols=NVDA").status_code, 403)       # the panel only

    def test_a_ticker_or_a_name_in_the_headline(self):
        keys = self.feed._keys("AMD", "Advanced Micro Devices, Inc.")
        hit = lambda t: any(k.search(t) for k in keys)
        self.assertTrue(hit("Why $AMD fell today"))
        self.assertTrue(hit("Advanced Micro Devices beats estimates"))
        self.assertFalse(hit("Advanced materials rally"))             # a generic first word is not the company
        self.assertFalse(hit("Amd is lowercase here"))
        self.assertTrue(any(k.search("Nvidia earnings") for k in self.feed._keys("NVDA", "NVIDIA Corporation")))
