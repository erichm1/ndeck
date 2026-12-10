"""Thousands of possible futures for a price, and the odds of a target.

Each path is built from real days of the stock's own history, in blocks of 5 days (so calm and wild
weeks stay together): a block bootstrap. The base scenario keeps the stock's last 3 years of daily
moves (its real risk) but not their trend: a boom of the past is not a forecast. Its trend is the
S&P 500's average since 1990, tilted toward the model's chance of a rise only as far as the model has
shown skill (and for 3 months at most).

A scenario ("War news spikes", "Market crash", "Fear spike"…) first replays how the stock moved in
the month after the same thing happened before (each time the news about the theme jumped, the S&P
500 fell 10% in a month, the VIX went over 30), then the base days. With fewer than 3 past episodes a
scenario says it has not enough history.

The target odds: the share of paths that reach the target at any time within the horizon, and that
end above it. Next to them, how often the stock itself did it in its whole history (any start day).
"""
import math
from collections import deque
from statistics import NormalDist

import numpy as np

PATHS = 2000
BLOCK = 5
EPISODE_DAYS = 21
BASE_YEARS = 3
PCTS = (5, 25, 50, 75, 95)


def _first_crossings(values, above, gap=30):
    """Indexes where values first go over `above`, at least `gap` rows after the last one."""
    out, last = [], -10 ** 9
    prev = False
    for i, v in enumerate(values):
        on = not np.isnan(v) and v > above
        if on and not prev and i - last >= gap:
            out.append(i)
            last = i
        prev = on
    return out


def episodes(kind, f, names, n_rows):
    """The rows where a scenario's event happened before. f: the feature matrix (rows x names)."""
    col = {n: i for i, n in enumerate(names)}
    if kind == "crash" and "mkt_ret_20d" in col:
        return _first_crossings(-f[:, col["mkt_ret_20d"]], 0.10)
    if kind == "fear" and "vix" in col:
        return _first_crossings(f[:, col["vix"]], 30)
    if kind == "rally" and "mkt_ret_20d" in col:
        return _first_crossings(f[:, col["mkt_ret_20d"]], 0.08)
    if kind.startswith("news_") and kind in col:
        return _first_crossings(f[:, col[kind]], 2.0)
    return []


def _blocks(pool, days, rng, n):
    """n paths of `days` daily log returns, drawn in blocks of BLOCK days from pool."""
    if len(pool) < BLOCK:
        pool = np.resize(pool, BLOCK)
    nb = math.ceil(days / BLOCK)
    starts = rng.integers(0, len(pool) - BLOCK + 1, size=(n, nb))
    idx = (starts[:, :, None] + np.arange(BLOCK)).reshape(n, nb * BLOCK)[:, :days]
    return pool[idx]


def drift_for(p_up, sigma_daily, days):
    """The daily drift at which a random walk with this volatility ends higher with chance p_up."""
    p = min(0.95, max(0.05, p_up))
    return NormalDist().inv_cdf(p) * sigma_daily * math.sqrt(days) / days


def run(close, log_rets, days, p_up=None, skill_w=0.0, episode_starts=None, target=None, base_drift=None, seed=11):
    """Percentile paths, the odds of ending higher, of the target, and the spread of the outcomes.
    close: the price now; log_rets: the stock's daily log returns (oldest first)."""
    rng = np.random.default_rng(seed)
    base = log_rets[-252 * BASE_YEARS:]
    base = base[~np.isnan(base)]
    own, sd = float(base.mean()), float(base.std())
    mu0 = own if base_drift is None else base_drift
    paths = _blocks(base - own + mu0, days, rng, PATHS)
    mu = mu0
    if p_up is not None and skill_w > 0:            # the model's tilt, for the days it can see (3 months)
        mu = (1 - skill_w) * mu0 + skill_w * drift_for(p_up, sd, min(days, 63))
        paths[:, :min(days, 63)] += mu - mu0
    note = None
    if episode_starts is not None:
        ep = [log_rets[i + 1:i + 1 + EPISODE_DAYS] for i in episode_starts if i + 1 + EPISODE_DAYS <= len(log_rets)]
        if len(ep) < 3:
            return {"enough": False, "episodes": len(ep)}
        k = min(days, EPISODE_DAYS)
        pick = rng.integers(0, len(ep), size=PATHS)
        first = np.stack([ep[j][:k] for j in pick])
        paths[:, :k] = first
        note = len(ep)
    cum = np.cumsum(paths, axis=1)
    prices = close * np.exp(cum)
    final = prices[:, -1]
    out = {"enough": True, "days": days, "paths": PATHS, "episodes": note,
           "fan": {str(p): [round(float(x), 6) for x in np.percentile(prices, p, axis=0)] for p in PCTS},
           "p_higher": round(float((final > close).mean()), 4),
           "median_return": round(float(np.median(final) / close - 1), 4),
           "mean_return": round(float(final.mean() / close - 1), 4),
           "worst_5": round(float(np.percentile(final, 5) / close - 1), 4),
           "best_5": round(float(np.percentile(final, 95) / close - 1), 4),
           "drift_daily": round(mu, 6), "drift_base": round(mu0, 6), "own_drift": round(own, 6),
           "vol_daily": round(sd, 6)}
    edges = np.linspace(-0.6, 1.0, 33)
    hist, _ = np.histogram(np.clip(final / close - 1, -0.6, 1.0), bins=edges)
    out["hist"] = {"edges": [round(float(e), 3) for e in edges], "counts": [int(x) for x in hist]}
    if target:
        level = close * target
        out["target"] = {"x": target, "price": round(level, 6),
                         "p_touch": round(float((prices.max(axis=1) >= level).mean()), 4),
                         "p_end": round(float((final >= level).mean()), 4)}
    return out


def history_odds(close_series, days, target):
    """How often the stock reached target x its price within `days` trading days, over its whole
    history (every start day): what it actually did, not a model."""
    c = np.asarray(close_series, dtype=float)
    n = len(c) - days
    if n <= 0:
        return None
    dq, best = deque(), np.empty(len(c))       # the highest close of the next `days` days, from the end
    for i in range(len(c) - 1, -1, -1):
        while dq and c[dq[-1]] <= c[i]:
            dq.pop()
        dq.append(i)
        while dq[0] > i + days:
            dq.popleft()
        best[i] = c[dq[0]]
    hits = int((best[:n] >= c[:n] * target).sum())
    return {"starts": int(n), "hits": hits, "rate": round(hits / n, 4)}
