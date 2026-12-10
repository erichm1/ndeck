"""One row of numbers per trading day: what was known at that day's close, and nothing after it.

Price (the stock's own history): returns over 1 day to 6 months, volatility, RSI, MACD, distance to
the 50 and 200-day averages, distance to the year's high and low, unusual volume.
Market: the S&P 500's returns and trend, the stock against the market, the fear index (VIX).
Reports (SEC, US companies): revenue and earnings per share against the same quarter a year before,
the net margin, the days since the last report. A report counts from the day it was filed.
News (GDELT, since 2017): how unusual the news about the company is, and the same for each world
theme (war, sanctions, rates…), as a z-score against the 90 days before.

The targets: did the close rise after 5, 21 and 63 trading days (one week, one month, three months)?
"""
import math
from bisect import bisect_right
from datetime import date, timedelta

import numpy as np

HORIZONS = {"1w": 5, "1m": 21, "3m": 63}
HORIZON_NAMES = {"1w": "1 week", "1m": "1 month", "3m": "3 months"}
WARMUP = 252                                 # days of history a row needs (the year's high, the 200-day average)


def _sma(x, n):
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        c = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def _ema(x, n):
    out = np.empty(len(x))
    k, e = 2 / (n + 1), x[0]
    for i, v in enumerate(x):
        e = v * k + e * (1 - k)
        out[i] = e
    return out


def _rolling(x, n, fn):
    out = np.full(len(x), np.nan)
    for i in range(n - 1, len(x)):
        out[i] = fn(x[i - n + 1:i + 1])
    return out


def _rsi(c, n=14):
    d = np.diff(c, prepend=c[0])
    up, dn = np.clip(d, 0, None), np.clip(-d, 0, None)
    au, ad = _ema(up, 2 * n - 1), _ema(dn, 2 * n - 1)        # Wilder's smoothing
    return np.where(ad == 0, 100.0, 100 - 100 / (1 + au / np.where(ad == 0, 1, ad)))


def _zscore(values, n=90):
    """Each day against the n days before it (not including it): how unusual it is."""
    out = np.full(len(values), np.nan)
    for i in range(n, len(values)):
        w = values[i - n:i]
        w = w[~np.isnan(w)]
        if len(w) < n // 2 or np.isnan(values[i]):
            continue
        s = w.std()
        out[i] = (values[i] - w.mean()) / s if s > 1e-9 else 0.0
    return out


def _asof(dates, series: dict):
    """The series' value on each date, or its last value before (weekends, holidays); NaN before it starts."""
    keys = sorted(series)
    vals = [series[k] for k in keys]
    out = np.full(len(dates), np.nan)
    for i, d in enumerate(dates):
        j = bisect_right(keys, d) - 1
        if j >= 0:
            out[i] = vals[j] if vals[j] is not None else np.nan
    return out


def _daily_news(dates, series: dict, window=7):
    """The z-score of the news share (log), averaged over the last `window` calendar days."""
    if not series:
        return np.full(len(dates), np.nan)
    first, last = date.fromisoformat(min(series)), date.fromisoformat(max(series))
    days = [(first + timedelta(i)).isoformat() for i in range((last - first).days + 1)]
    v = np.array([math.log1p(series.get(d, 0.0)) for d in days])
    z = _zscore(v)
    zs = np.convolve(np.nan_to_num(z), np.ones(window) / window, mode="full")[:len(z)]
    zs[np.isnan(z)] = np.nan
    return _asof(dates, dict(zip(days, zs)))


def _fundamentals(dates, quarters):
    """Revenue and EPS growth against the same quarter a year before, net margin, days since the
    report: as known on each date (from the day the report was filed)."""
    names = ("rev_yoy", "eps_yoy", "margin", "report_age")
    out = {k: np.full(len(dates), np.nan) for k in names}
    if not quarters:
        return out
    by_end = {q["end"]: q for q in quarters}
    known = []                                  # (filed, row of features) in filing order
    for q in sorted(quarters, key=lambda q: q["filed"]):
        end = date.fromisoformat(q["end"])
        prev = next((by_end[e] for e in by_end if abs((date.fromisoformat(e) - (end - timedelta(365))).days) <= 20), None)
        f = {"rev_yoy": np.nan, "eps_yoy": np.nan, "margin": np.nan}
        if prev and q["rev"] and prev.get("rev"):
            f["rev_yoy"] = q["rev"] / prev["rev"] - 1
        if prev and q["eps"] is not None and prev.get("eps"):
            f["eps_yoy"] = (q["eps"] - prev["eps"]) / abs(prev["eps"])
        if q["rev"] and q["ni"] is not None:
            f["margin"] = q["ni"] / q["rev"]
        known.append((q["filed"], f))
    filed = [k[0] for k in known]
    for i, d in enumerate(dates):
        j = bisect_right(filed, d) - 1
        if j < 0:
            continue
        f = known[j][1]
        for k in ("rev_yoy", "eps_yoy", "margin"):
            out[k][i] = np.clip(f[k], -5, 5) if not np.isnan(f[k]) else np.nan
        out["report_age"][i] = min((date.fromisoformat(d) - date.fromisoformat(filed[j])).days, 200)
    return out


def build(rows, market=None, vix=None, quarters=None, company_news=None, themes=None):
    """(dates, X, names, close, labels{h: y}) from the daily rows of the stock and its context.
    market / vix: {date: close}; quarters: sec_quarters(); company_news, themes[k]: {date: share}."""
    dates = [r["d"] for r in rows]
    c = np.array([r["c"] for r in rows], dtype=float)
    v = np.array([r["v"] for r in rows], dtype=float)
    lc = np.log(c)
    r1 = np.diff(lc, prepend=lc[0])
    f = {}
    for n in (1, 5, 20, 60, 120):
        f[f"ret_{n}d"] = np.concatenate([np.full(n, np.nan), lc[n:] - lc[:-n]])
    f["vol_20d"] = _rolling(r1, 20, np.std) * math.sqrt(252)
    f["vol_60d"] = _rolling(r1, 60, np.std) * math.sqrt(252)
    f["vol_ratio"] = f["vol_20d"] / f["vol_60d"]
    f["rsi_14"] = _rsi(c)
    macd = _ema(c, 12) - _ema(c, 26)
    f["macd_hist"] = (macd - _ema(macd, 9)) / c
    f["vs_sma50"] = c / _sma(c, 50) - 1
    f["vs_sma200"] = c / _sma(c, 200) - 1
    f["from_high_1y"] = c / _rolling(c, 252, np.max) - 1
    f["from_low_1y"] = c / _rolling(c, 252, np.min) - 1
    lv = np.log1p(v)
    f["volume_z"] = (lv - _sma(lv, 60)) / np.where(_rolling(lv, 60, np.std) > 1e-9, _rolling(lv, 60, np.std), np.nan)
    if market:
        m = _asof(dates, market)
        lm = np.log(m)
        f["mkt_ret_5d"] = np.concatenate([np.full(5, np.nan), lm[5:] - lm[:-5]])
        f["mkt_ret_20d"] = np.concatenate([np.full(20, np.nan), lm[20:] - lm[:-20]])
        f["mkt_vs_sma200"] = m / _sma(m, 200) - 1
        f["vs_market_20d"] = f["ret_20d"] - f["mkt_ret_20d"]
    if vix:
        x = _asof(dates, vix)
        f["vix"] = x
        f["vix_chg_5d"] = np.concatenate([np.full(5, np.nan), x[5:] / x[:-5] - 1])
    f.update(_fundamentals(dates, quarters or []))
    f["news_company"] = _daily_news(dates, company_news or {})
    for k, series in (themes or {}).items():
        f[f"news_{k}"] = _daily_news(dates, series)
    names = list(f)
    X = np.column_stack([f[k] for k in names]).astype(float)
    X[~np.isfinite(X)] = np.nan
    labels = {}
    for h, n in HORIZONS.items():
        y = np.full(len(c), np.nan)
        y[:-n] = (c[n:] > c[:-n]).astype(float)
        labels[h] = y
    return dates, X, names, c, labels


FEATURE_NAMES = {
    "ret_1d": "Return, 1 day", "ret_5d": "Return, 1 week", "ret_20d": "Return, 1 month",
    "ret_60d": "Return, 3 months", "ret_120d": "Return, 6 months", "vol_20d": "Volatility, 1 month",
    "vol_60d": "Volatility, 3 months", "vol_ratio": "Volatility now vs 3 months", "rsi_14": "RSI 14",
    "macd_hist": "MACD histogram", "vs_sma50": "Price vs 50-day average", "vs_sma200": "Price vs 200-day average",
    "from_high_1y": "Below the year's high", "from_low_1y": "Above the year's low", "volume_z": "Unusual volume",
    "mkt_ret_5d": "S&P 500, 1 week", "mkt_ret_20d": "S&P 500, 1 month", "mkt_vs_sma200": "S&P 500 vs its 200-day average",
    "vs_market_20d": "Stock vs S&P 500, 1 month", "vix": "Fear index (VIX)", "vix_chg_5d": "VIX change, 1 week",
    "rev_yoy": "Revenue growth (year on year)", "eps_yoy": "EPS growth (year on year)", "margin": "Net margin",
    "report_age": "Days since the last report", "news_company": "News about the company",
}
