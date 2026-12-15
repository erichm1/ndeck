"""What the bot learns (deck/forecast/learn.py): calibration, the replayed trades, the filter judged on unseen days."""
import numpy as np
from django.test import SimpleTestCase

from .forecast import learn, model


def days(n, start=20000101):
    out, d = [], np.datetime64(f"{str(start)[:4]}-{str(start)[4:6]}-{str(start)[6:]}")
    for k in range(n):
        out.append(int(str(d + k).replace("-", "")))
    return np.array(out)


class LogisticTests(SimpleTestCase):
    def test_it_finds_the_weights(self):
        rng = np.random.default_rng(1)
        X = rng.normal(size=(5000, 2))
        y = (rng.random(5000) < 1 / (1 + np.exp(-(0.5 + 2 * X[:, 0] - X[:, 1])))).astype(float)
        w = learn.logistic_fit(X, y, l2=0.01)
        self.assertAlmostEqual(w[1], 2, delta=0.2)
        self.assertAlmostEqual(w[2], -1, delta=0.15)


class CalibrationTests(SimpleTestCase):
    def setUp(self):
        self.rng = np.random.default_rng(3)

    def test_an_overconfident_model_is_calmed(self):
        true = self.rng.uniform(0.35, 0.65, 4000)
        y = (self.rng.random(4000) < true).astype(float)
        p = 1 / (1 + np.exp(-4 * np.log(true / (1 - true))))            # far too sure of itself
        c = learn.calibrate(p, y)
        self.assertTrue(c["use"])
        self.assertFalse(c["reversed"])
        self.assertLess(c["brier"]["calibrated"], c["brier"]["raw"])
        self.assertAlmostEqual(learn.calibrated(c, float(p[0])), true[0], delta=0.06)

    def test_a_reversed_model_is_turned_around(self):
        true = self.rng.uniform(0.3, 0.7, 4000)
        y = (self.rng.random(4000) < true).astype(float)
        c = learn.calibrate(1 - true, y)                                  # steadily wrong
        self.assertTrue(c["use"] and c["reversed"])
        self.assertGreater(learn.calibrated(c, 0.3), 0.6)

    def test_noise_is_not_used(self):
        y = (self.rng.random(4000) < 0.55).astype(float)
        c = learn.calibrate(self.rng.uniform(0.3, 0.7, 4000), y)
        self.assertFalse(c["use"])
        self.assertIsNone(learn.calibrate([0.5] * 50, [1] * 50))          # too few days

    def test_the_forecast_shows_the_calibrated_chance_only_when_it_earned_it(self):
        class M:
            def predict_proba(self, x):
                return np.array([0.3])
        fit = {"model": M(), "base_up": 0.6, "auc": 0.5}
        self.assertEqual(model.predict(fit, np.zeros(3))["p_up"], 0.6)                  # no skill: history's rate
        rev = {"a": 0.0, "b": -1.0, "use": True}
        out = model.predict(fit, np.zeros(3), rev)
        self.assertEqual((out["p_up"], out["calibrated"]), (0.7, True))
        self.assertEqual(model.predict(fit, np.zeros(3), {**rev, "use": False})["p_up"], 0.6)


class ReplayTests(SimpleTestCase):
    def bars(self, c):
        c = np.asarray(c, float)
        return learn.daily(c, c * 1.002, c * 0.998)

    def test_the_take_profit_and_the_stop(self):
        up = np.concatenate([np.full(60, 100.0) + np.sin(np.arange(60)), np.linspace(100, 130, 30)])
        dd = self.bars(up)
        i = 70
        keep, side, R, X = learn.replay(dd, [i], np.array([0.7]), np.array([0.7]), 15)
        self.assertEqual((side[0], round(R[0], 6)), (1, 1.5))             # 3 ATR made, 2 ATR risked
        keep, side, R, X = learn.replay(dd, [i], np.array([0.3]), np.array([0.3]), 15)
        self.assertEqual((side[0], round(R[0], 6)), (-1, -1.0))           # a sell into the rise: stopped
        self.assertEqual(X.shape, (1, len(learn.FEATURES)))
        self.assertEqual(learn.replay(dd, [85], np.array([0.7]), np.array([0.7]), 15)[0].size, 0)   # no future yet


class FilterTests(SimpleTestCase):
    def pool(self, informative, n=6000, seed=5):
        rng = np.random.default_rng(seed)
        X = rng.normal(size=(n, len(learn.FEATURES)))
        X[:, 1] = 1
        win = rng.random(n) < (1 / (1 + np.exp(-2.5 * X[:, 2])) if informative else 0.45)
        R = np.where(win, 1.5, -1.0)
        return [{"d": days(n), "X": X, "R": R, "sp": np.full(n, 0.6), "trend": np.ones(n), "rsi": np.full(n, 50.0),
                 "skill": np.zeros(n)}]

    def test_a_feature_that_tells_winners_is_learned_and_used(self):
        m = learn.learn(self.pool(True), 21, {"min_chance": 0.58})
        self.assertTrue(m["use"])
        self.assertGreater(m["test"]["filtered"]["avg_r"], m["test"]["rule"]["avg_r"])
        self.assertEqual(m["weights"][0]["f"], "trend")
        self.assertGreater(learn.p_win(m, [0, 1, 2, 0, 0, 0, 0.01, 0, 0]), learn.p_win(m, [0, 1, -2, 0, 0, 0, 0.01, 0, 0]))

    def test_noise_does_not_beat_the_rule(self):
        m = learn.learn(self.pool(False), 21, {"min_chance": 0.58})
        self.assertFalse(m["use"])

    def test_the_test_never_overlaps_what_it_learned(self):
        m = learn.learn(self.pool(True), 63, {"min_chance": 0.58})
        self.assertLess(m["train_rows"] + m["test_rows"], 6000)          # the horizon's gap is left out
        self.assertLess(m["from"], m["cut"])

    def test_the_rule_follows_the_settings(self):
        sp, trend, rsi, skill = np.array([0.6, 0.6, 0.4, 0.6]), np.array([1, 1, -1, -1]), np.array([50, 80, 50, 50.0]), np.zeros(4)
        self.assertEqual(learn.rule_takes(sp, trend, rsi, skill, {"min_chance": 0.58}).tolist(), [True, False, False, False])
        self.assertEqual(learn.rule_takes(sp, trend, rsi, skill, {"min_chance": 0.58, "allow_short": True}).tolist(),
                         [True, False, True, False])
        self.assertEqual(learn.rule_takes(sp, trend, rsi, skill, {"pace": "always", "allow_short": True}).tolist(),
                         [True, True, True, True])
