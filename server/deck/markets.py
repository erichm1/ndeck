"""Candles for the web panel's Markets tab (a chart like MetaTrader's: timeframes M1 to MN).

Yahoo Finance's chart data (no API key) gives open / high / low / close / volume per interval.
Each timeframe maps to a Yahoo interval and how much history to load; H4 is built from 1-hour
bars. "Live" asks for a short range only (a few seconds old at most), for the chart's last bars
and the Market Watch prices, so they move while the tab is open. Prices can be delayed by the
exchange (15 min on some markets): the panel says so.

The indicators and the buy / sell summary are worked out in the browser (static/deck/markets.js).
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from .stocks import CATALOG_NAMES, CHART_URL, StockError

# timeframe -> (Yahoo interval, history range, live range, 1-hour bars per candle)
TIMEFRAMES = {
    "M1": ("1m", "5d", "1d", 1),
    "M5": ("5m", "1mo", "1d", 1),
    "M15": ("15m", "1mo", "5d", 1),
    "M30": ("30m", "1mo", "5d", 1),
    "H1": ("60m", "6mo", "5d", 1),
    "H4": ("60m", "1y", "1mo", 4),
    "D1": ("1d", "2y", "1mo", 1),
    "W1": ("1wk", "10y", "1y", 1),
    "MN": ("1mo", "max", "5y", 1),
}
HISTORY_CACHE_S = 30
LIVE_CACHE_S = 2
LIVE_BARS = 5                 # bars a live update sends (the last one is still forming)
MAX_WATCH = 40
_cache = {}                   # (symbol, interval, range) -> (time, data)
_cache_lock = threading.Lock()


def _fetch(symbol, interval, rng, max_age):
    key = (symbol, interval, rng)
    with _cache_lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < max_age:
        return hit[1]
    try:
        r = requests.get(CHART_URL.format(symbol=symbol), params={"range": rng, "interval": interval},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        raise StockError(f"{symbol}: price service not reachable ({e})") from e
    result = ((data.get("chart") or {}).get("result") or [None])[0]
    if not result:
        raise StockError(f"{symbol}: unknown symbol")
    with _cache_lock:
        _cache[key] = (time.time(), result)
        if len(_cache) > 300:                       # old entries go (a long session, many symbols)
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:100]:
                _cache.pop(k, None)
    return result


def bars_of(result):
    """[{t, o, h, l, c, v}] from Yahoo's chart result; bars with a missing price are skipped."""
    q = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    out = []
    for i, t in enumerate(result.get("timestamp") or []):
        try:
            o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        except (KeyError, IndexError):
            continue
        if None in (o, h, l, c):
            continue
        v = (q.get("volume") or [None] * (i + 1))[i] or 0
        out.append({"t": int(t), "o": round(o, 6), "h": round(h, 6), "l": round(l, 6), "c": round(c, 6), "v": int(v)})
    return out


def group_bars(bars, n, seconds=3600):
    """n bars of `seconds` into one (1-hour bars into H4), aligned to the hour of the day (UTC)."""
    if n <= 1:
        return bars
    size = seconds * n
    out = []
    for b in bars:
        start = b["t"] - b["t"] % size
        if out and out[-1]["t"] == start:
            g = out[-1]
            g["h"], g["l"], g["c"], g["v"] = max(g["h"], b["h"]), min(g["l"], b["l"]), b["c"], g["v"] + b["v"]
        else:
            out.append({**b, "t": start})
    return out


def _quote_of(result, symbol):
    meta = result.get("meta") or {}
    price = meta.get("regularMarketPrice")
    prev = meta.get("chartPreviousClose") or meta.get("previousClose")
    return {"symbol": meta.get("symbol", symbol),
            "name": meta.get("shortName") or meta.get("longName") or CATALOG_NAMES.get(symbol, symbol),
            "currency": meta.get("currency", ""), "exchange": meta.get("fullExchangeName") or meta.get("exchangeName", ""),
            "price": price, "prev_close": prev,
            "change_pct": round((price - prev) / prev * 100, 2) if price is not None and prev else None,
            "day_high": meta.get("regularMarketDayHigh"), "day_low": meta.get("regularMarketDayLow"),
            "time": meta.get("regularMarketTime"), "tz": meta.get("exchangeTimezoneName", "")}


def candles(symbol: str, tf: str = "H1", live: bool = False) -> dict:
    """The quote and the candles of symbol on timeframe tf (all of them, or the last few: live)."""
    symbol = (symbol or "").strip().upper()
    if not symbol:
        raise StockError("no symbol")
    if tf not in TIMEFRAMES:
        raise StockError(f"unknown timeframe {tf}")
    interval, hist, short, group = TIMEFRAMES[tf]
    result = _fetch(symbol, interval, short if live else hist, LIVE_CACHE_S if live else HISTORY_CACHE_S)
    bars = group_bars(bars_of(result), group)
    q = day_quote(symbol)                           # price and change against yesterday's close
    if bars and q["price"] is not None:             # the forming bar ends at the latest price
        last = bars[-1]
        last["c"] = q["price"]
        last["h"], last["l"] = max(last["h"], q["price"]), min(last["l"], q["price"])
    if live:
        bars = bars[-LIVE_BARS:]
    return {**q, "tf": tf, "live": live, "bars": bars}


def day_quote(symbol: str) -> dict:
    """The latest price, the day's high / low and the change since yesterday's close (a 1-day,
    1-minute range: Yahoo's previous close is the day before only for that range)."""
    q = _quote_of(_fetch(symbol, "1m", "1d", LIVE_CACHE_S * 2), symbol)
    if q["price"] is None:
        raise StockError(f"{symbol}: no price data")
    return q


def watch(symbols) -> list[dict]:
    """Market Watch: the latest price of each symbol (a few seconds old)."""
    symbols = [s.strip().upper() for s in symbols if s and s.strip()][:MAX_WATCH]

    def one(s):
        try:
            return day_quote(s)
        except StockError as e:
            return {"symbol": s, "error": str(e)}

    if not symbols:
        return []
    with ThreadPoolExecutor(max_workers=min(6, len(symbols))) as pool:
        return list(pool.map(one, symbols))
