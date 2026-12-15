"""What the bot learns from the forecasts' own history: a calibration of their chances, and which trades win.

Both learn only from the walk-forward test's answers (model.fit "oos": days the model never trained on), and
both are judged on a later stretch they never saw. Neither is used unless it did better there.

1. Calibration (Platt scaling): a logistic regression of what happened on the logit of the model's chance,
   per stock and horizon. It fixes chances that are too sure, or too shy, and it can learn a reversed
   relation (a model that was right less often than a coin, steadily: its slope comes out negative). It is
   fitted on the first 60% of the test days and kept only if its Brier score on the last 40% beats both
   the raw chance and history's own rate (and a reversal only if both halves agree on it).

2. Which trades win (meta-labelling): every test day is replayed as a trade the bot could have opened that
   day (side: the forecast's lean), with its stop loss (2 ATR) and take profit (3 ATR), closed like the bot
   closes (the forecast or the trend turns against it, or the horizon passes). Its result in R (the profit
   over the risk to the stop). A logistic regression learns the chance that such a trade wins from what was
   known when it opened: the forecast's edge, the trend, the RSI, the moving averages, the volatility and
   the momentum (all turned to the trade's side). Pooled over every stock of the forecasts, ordered by date:
   it learns on the first 60% (less the horizon, so no trade of the test is half-known), picks the lowest
   chance of a win to require there, and is judged on the last 40% against the bot's own rule.

The bot uses it (TradingBot.learn) as a filter on its own signals, on daily charts: a buy or sell whose
learned chance of a win is under the threshold waits. Files: stocks/<SYMBOL>/learn.npz (the replayed trades).
"""
import logging
import math
import time

import numpy as np

from .features import HORIZONS
from .gbm import sigmoid

log = logging.getLogger(__name__)
SPLIT = 0.6                      # learn on the first 60% of the days, judge on the rest
MIN_GAIN = 0.0005                # a calibration must beat the raw chance and the base rate by this much (Brier)
MIN_CAL_ROWS = 300
SL_ATR, TP_ATR = 2.0, 3.0        # the bot's (bot.py)
MIN_TRADES = 30                  # a learned filter needs this many trades in its test to be trusted
MIN_R_GAIN = 0.02                # and an average result at least this much better (in R) than the bot's rule
Z_GAIN = 1.64                    # ... and better by 1.64 standard errors of its average (one-sided 95%): not luck
THRESHOLDS = np.round(np.arange(0.30, 0.71, 0.02), 2)
FEATURES = ("edge", "side", "trend", "rsi", "gap", "dist", "atr", "mom20", "mom5")
FEATURE_NAMES = {"edge": "The forecast's lean", "side": "Buy or sell", "trend": "The trend",
                 "rsi": "RSI (14)", "gap": "SMA 20 over SMA 50", "dist": "The price over SMA 50",
                 "atr": "Volatility (ATR)", "mom20": "Momentum, 20 days", "mom5": "Momentum, 5 days"}


# ---------------- logistic regression (Newton's method, an L2 penalty), numpy alone ----------------
def logistic_fit(X, y, l2=1.0, iters=60):
    X1 = np.column_stack([np.ones(len(X)), X])
    w = np.zeros(X1.shape[1])
    reg = np.full(X1.shape[1], float(l2))
    reg[0] = 0.0                                    # the intercept is free
    for _ in range(iters):
        p = sigmoid(X1 @ w)
        g = X1.T @ (p - y) + reg * w
        H = (X1 * (p * (1 - p))[:, None]).T @ X1 + np.diag(reg) + 1e-9 * np.eye(len(w))
        step = np.linalg.solve(H, g)
        w = w - step
        if np.abs(step).max() < 1e-8:
            break
    return w


def logistic_p(w, X):
    return sigmoid(np.column_stack([np.ones(len(X)), X]) @ np.asarray(w, float))


def logit(p):
    p = np.clip(np.asarray(p, float), 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def brier(p, y):
    return float(np.mean((np.asarray(p, float) - np.asarray(y, float)) ** 2))


# ---------------- 1. calibration ----------------
def calibrate(p, y):
    """{a, b, use, reversed, brier: {raw, base, calibrated}, tested} from the test's answers in date order, or None."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    if len(p) < MIN_CAL_ROWS or len(set(y.tolist())) < 2:
        return None
    cut = int(len(p) * SPLIT)
    if len(set(y[:cut].tolist())) < 2:
        return None
    w = logistic_fit(logit(p[:cut])[:, None], y[:cut])
    tp, ty = p[cut:], y[cut:]
    b_raw = brier(tp, ty)
    b_base = brier(np.full(len(ty), y[:cut].mean()), ty)
    b_cal = brier(logistic_p(w, logit(tp)[:, None]), ty)
    final = logistic_fit(logit(p)[:, None], y)
    use = b_cal < min(b_raw, b_base) - MIN_GAIN and np.sign(w[1]) == np.sign(final[1])
    return {"a": round(float(final[0]), 5), "b": round(float(final[1]), 5), "use": bool(use),
            "reversed": bool(use and final[1] < 0),
            "brier": {"raw": round(b_raw, 5), "base": round(b_base, 5), "calibrated": round(b_cal, 5)},
            "tested": int(len(ty))}


def calibrated(cal, p):
    """The model's chance through its calibration (only when it earned its use)."""
    return float(sigmoid(cal["a"] + cal["b"] * float(logit(p))))


# ---------------- 2. the trades a bot could have made ----------------
def _sma(x, n):
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        c = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def _rsi(c, n=14):
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    d = np.diff(c)
    gain, loss = np.maximum(d, 0), np.maximum(-d, 0)
    g, lo = gain[:n].mean(), loss[:n].mean()
    out[n] = 100 if lo == 0 else 100 - 100 / (1 + g / lo)
    for i in range(n + 1, len(c)):
        g = (g * (n - 1) + gain[i - 1]) / n
        lo = (lo * (n - 1) + loss[i - 1]) / n
        out[i] = 100 if lo == 0 else 100 - 100 / (1 + g / lo)
    return out


def daily(c, h, lo):
    """The daily numbers of every bar: the bot's trend, RSI and ATR, and what the learning adds."""
    c, h, lo = (np.asarray(a, float) for a in (c, h, lo))
    tr = np.empty(len(c))
    tr[0] = h[0] - lo[0]
    tr[1:] = np.maximum(h[1:] - lo[1:], np.maximum(abs(h[1:] - c[:-1]), abs(lo[1:] - c[:-1])))
    atr = np.full(len(c), np.nan)
    if len(c) > 14:
        atr[14:] = _sma(tr[1:], 14)[13:]             # the 14 true ranges up to each bar, like bot.indicators
    s20, s50 = _sma(c, 20), _sma(c, 50)
    trend = np.where((c > s50) & (s20 > s50), 1, np.where((c < s50) & (s20 < s50), -1, 0))
    ret = lambda k: np.concatenate([np.full(k, np.nan), c[k:] / c[:-k] - 1]) if len(c) > k else np.full(len(c), np.nan)
    return {"c": c, "h": h, "l": lo, "s20": s20, "s50": s50, "rsi": _rsi(c), "atr": atr, "trend": trend,
            "mom20": ret(20), "mom5": ret(5)}


def feature_row(dd, i, p_model, side):
    """What was known on bar i, turned to the trade's side (a rising RSI is good for a buy, bad for a sell)."""
    c = dd["c"][i]
    return [side * (p_model - 0.5), side, side * dd["trend"][i], side * (dd["rsi"][i] - 50) / 50,
            side * (dd["s20"][i] / dd["s50"][i] - 1), side * (c / dd["s50"][i] - 1), dd["atr"][i] / c,
            side * dd["mom20"][i], side * dd["mom5"][i]]


def replay(dd, rows, p_model, p_shown, horizon_days):
    """The trade opened at the close of each bar in rows (side: the shown chance's lean), followed bar by bar:
    the stop loss first when a bar reaches both, then the take profit, the forecast or the trend turning
    against it (at that close), or the horizon. Returns (rows kept, side, R, X)."""
    at = {int(r): k for k, r in enumerate(rows)}
    keep, sides, R, X = [], [], [], []
    n = len(dd["c"])
    for k, i in enumerate(rows):
        i = int(i)
        atr, c0 = dd["atr"][i], dd["c"][i]
        side = 1 if p_shown[k] > 0.5 else -1 if p_shown[k] < 0.5 else 0
        if not side or not np.isfinite(atr) or atr <= 0 or not np.isfinite(dd["s50"][i]) or not np.isfinite(dd["mom20"][i]):
            continue
        end = i + horizon_days
        if end >= n:
            continue
        risk = SL_ATR * atr
        sl, tp = c0 - side * risk, c0 + side * TP_ATR * atr
        out = dd["c"][end]
        against = dd["trend"][i] == -side               # opened against the trend: only its turning closes it
        for j in range(i + 1, end + 1):
            if (side > 0 and dd["l"][j] <= sl) or (side < 0 and dd["h"][j] >= sl):
                out = sl
                break
            if (side > 0 and dd["h"][j] >= tp) or (side < 0 and dd["l"][j] <= tp):
                out = tp
                break
            kj = at.get(j)
            if (dd["trend"][j] == -side and not against) or (kj is not None and (p_shown[kj] - 0.5) * side < 0):
                out = dd["c"][j]
                break
        keep.append(k)
        sides.append(side)
        R.append(side * (out - c0) / risk)
        X.append(feature_row(dd, i, float(p_model[k]), side))
    return np.array(keep, int), np.array(sides, int), np.array(R, float), np.array(X, float).reshape(-1, len(FEATURES))


def candidates(dates, c, h, lo, fit, shown, horizon_days, offset=0):
    """The replayed trades of one stock and horizon from its fit's test answers: {d, X, R, sp, trend, rsi, skill}.
    dates/c/h/lo: every bar of the stock; the fit's rows start at bar `offset` (its first trained day). shown(p):
    the chance the panel would have shown for p (the forecast's own pull toward history, or its calibration)."""
    oos = fit.get("oos") if fit else None
    if not oos or not len(oos["i"]):
        return None
    dd = daily(c, h, lo)
    p_model = np.asarray(oos["p"], float)
    p_shown = np.array([shown(float(p)) for p in p_model])
    keep, side, R, X = replay(dd, np.asarray(oos["i"]) + offset, p_model, p_shown, horizon_days)
    if not len(keep):
        return None
    rows = np.asarray(oos["i"])[keep] + offset
    return {"d": np.array([int(dates[i].replace("-", "")) for i in rows]), "X": X, "R": R,
            "sp": p_shown[keep], "trend": dd["trend"][rows], "rsi": dd["rsi"][rows],
            "skill": np.full(len(keep), {"none": 0, "weak": 1, "some": 2}.get(fit.get("skill"), 0))}


# ---------------- 3. pooled: learn which trades win, and judge it against the bot's rule ----------------
def rule_takes(sp, trend, rsi, skill, cfg):
    """The bot's careful rule on each replayed day (bot.decide without a position)."""
    rank = {"none": 0, "weak": 1, "some": 2}.get(cfg.get("min_skill", "none"), 0)
    ok = skill >= rank
    mc = cfg.get("min_chance", 0.58)
    if cfg.get("pace") == "always":
        long_ = ok & (sp > 0.5)
        short = ok & (sp < 0.5) & bool(cfg.get("allow_short"))
    else:
        long_ = ok & (sp >= mc) & (trend > 0) & (rsi <= 75)
        short = ok & (sp <= 1 - mc) & (trend < 0) & (rsi >= 25) & bool(cfg.get("allow_short"))
    return long_ | short


def _stats(R):
    R = np.asarray(R, float)
    if not len(R):
        return {"trades": 0, "won": None, "avg_r": None, "total_r": 0.0, "profit_factor": None}
    gains, losses = R[R > 0].sum(), -R[R < 0].sum()
    return {"trades": int(len(R)), "won": round(float((R > 0).mean()), 4), "avg_r": round(float(R.mean()), 4),
            "total_r": round(float(R.sum()), 2), "profit_factor": round(float(gains / losses), 3) if losses > 0 else None}


def learn(pool, horizon_days, cfg):
    """pool: candidates() of every stock (one horizon). The learned filter, judged on the last 40% of the dates:
    {use, threshold, w, mu, sd, test: {rule, filtered}, train_rows, test_rows, from, to, cut, weights}."""
    pool = [x for x in pool if x]
    if not pool:
        return None
    d = np.concatenate([x["d"] for x in pool])
    X = np.concatenate([x["X"] for x in pool])
    R = np.concatenate([x["R"] for x in pool])
    take = np.concatenate([rule_takes(x["sp"], x["trend"], x["rsi"], x["skill"], cfg) for x in pool])
    good = np.isfinite(X).all(axis=1) & np.isfinite(R)
    d, X, R, take = d[good], X[good], R[good], take[good]
    if len(d) < 500:
        return None
    order = np.argsort(d, kind="stable")
    d, X, R, take = d[order], X[order], R[order], take[order]
    cut_d = int(np.quantile(d, SPLIT))
    gap = _shift(cut_d, -int(horizon_days * 7 / 5) - 2)          # its trades all closed before the test starts
    tr, te = d < gap, d >= cut_d
    if tr.sum() < 300 or te.sum() < 100:
        return None
    mu, sd = X[tr].mean(axis=0), X[tr].std(axis=0)
    sd[sd == 0] = 1.0
    w = logistic_fit((X[tr] - mu) / sd, (R[tr] > 0).astype(float), l2=5.0)
    p_tr = logistic_p(w, (X[tr] - mu) / sd)
    best, best_t = None, None                                     # the threshold, chosen on the learning part
    for t in THRESHOLDS:
        sel = take[tr] & (p_tr >= t)
        if sel.sum() < max(MIN_TRADES, 0.05 * take[tr].sum()):
            continue
        m = R[tr][sel].mean()
        if best is None or m > best:
            best, best_t = m, float(t)
    p_te = logistic_p(w, (X[te] - mu) / sd)
    rule = _stats(R[te][take[te]])
    filt = _stats(R[te][take[te] & (p_te >= best_t)]) if best_t is not None else _stats([])
    sel_te = take[te] & (p_te >= best_t) if best_t is not None else np.zeros(int(te.sum()), bool)
    se = float(R[te][sel_te].std() / math.sqrt(sel_te.sum())) if sel_te.sum() > 1 else None
    need = max(MIN_R_GAIN, Z_GAIN * se) if se is not None else None          # better than chance can explain
    use = (best_t is not None and filt["trades"] >= MIN_TRADES and filt["avg_r"] is not None and filt["avg_r"] > 0
           and (rule["avg_r"] is None or filt["avg_r"] >= rule["avg_r"] + need))
    filt["needed_gain_r"] = round(need, 4) if need is not None else None
    final = logistic_fit((X - mu) / sd, (R > 0).astype(float), l2=5.0)   # every day, the same scale and threshold
    weights = sorted(({"f": f, "name": FEATURE_NAMES[f], "w": round(float(v), 4)} for f, v in zip(FEATURES, final[1:])),
                     key=lambda x: -abs(x["w"]))
    return {"use": bool(use), "threshold": best_t, "w": [float(v) for v in final], "mu": mu.tolist(), "sd": sd.tolist(),
            "test": {"rule": rule, "filtered": filt}, "train_rows": int(tr.sum()), "test_rows": int(te.sum()),
            "from": _iso(d[0]), "cut": _iso(cut_d), "to": _iso(d[-1]), "weights": weights, "stocks": len(pool)}


def p_win(model, x):
    """The learned chance that a trade with these features (feature_row) wins."""
    z = (np.asarray(x, float) - np.asarray(model["mu"])) / np.asarray(model["sd"])
    return float(logistic_p(model["w"], z[None, :])[0])


def _shift(yyyymmdd, days):
    from datetime import date, timedelta
    s = str(int(yyyymmdd))
    t = date(int(s[:4]), int(s[4:6]), int(s[6:])) + timedelta(days=days)
    return int(t.strftime("%Y%m%d"))


def _iso(yyyymmdd):
    s = str(int(yyyymmdd))
    return f"{s[:4]}-{s[4:6]}-{s[6:]}"


# ---------------- the files ----------------
def save(path, by_h):
    """by_h: {horizon: candidates()} -> stocks/<SYMBOL>/learn.npz."""
    arrays = {}
    for h, c in by_h.items():
        if c:
            for k, v in c.items():
                arrays[f"{h}_{k}"] = v
    np.savez_compressed(path, **arrays)


def load(path, h):
    try:
        with np.load(path) as z:
            keys = [k[len(h) + 1:] for k in z.files if k.startswith(h + "_")]
            return {k: z[f"{h}_{k}"] for k in keys} if keys else None
    except (OSError, ValueError):
        return None


_cache = {}


def model_for(paths, h, cfg):
    """learn() over the saved replays, kept until a file or the settings change."""
    key = (h, round(float(cfg.get("min_chance", 0.58)), 3), bool(cfg.get("allow_short")), cfg.get("min_skill", "none"),
           cfg.get("pace", "careful"), tuple(sorted((str(p), _mtime(p)) for p in paths)))
    hit = _cache.get(h)
    if hit and hit[0] == key:
        return hit[1]
    t = time.time()
    m = learn([load(p, h) for p in paths], HORIZONS[h], cfg)
    if m:
        m["seconds"] = round(time.time() - t, 2)
    _cache[h] = (key, m)
    return m


def _mtime(p):
    try:
        return p.stat().st_mtime
    except OSError:
        return 0
