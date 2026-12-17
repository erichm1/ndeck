"""Candles for the web panel's Markets tab (a chart like MetaTrader's: timeframes M1 to MN).

Yahoo Finance's chart data (no API key) gives open / high / low / close / volume per interval.
Each timeframe maps to a Yahoo interval and how much history to load; H4 is built from 1-hour
bars. "Live" asks for a short range only (a few seconds old at most), for the chart's last bars
and the Market Watch prices, so they move while the tab is open. Prices can be delayed by the
exchange (15 min on some markets): the panel says so.

Besides those, any custom timeframe made of them (M2, M3, M10, H2, H3, H6, H12, D2, W2...: n bars of a
Yahoo interval grouped into one, custom_tf), spreads (a formula of symbols such as "NVDA / AMD" or
"BTC-USD - ETH-USD": each bar worked out from its symbols' bars at the same time, spread()) and
seasonals (each year's path from its first day, to compare years, seasonals()).

The indicators and the buy / sell summary are worked out in the browser (static/deck/markets.js).
"""
import re
import threading
import time
from datetime import datetime, timezone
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
# custom timeframes: unit -> (seconds of one, [(Yahoo interval, its seconds, history range, live range)], max n)
# the coarsest interval that divides the timeframe is used (M10: 5-minute bars, two by two)
CUSTOM = {
    "M": (60, [("1m", 60, "5d", "1d"), ("5m", 300, "1mo", "1d"), ("15m", 900, "1mo", "5d"), ("30m", 1800, "1mo", "5d")], 240),
    "H": (3600, [("60m", 3600, "1y", "1mo")], 72),
    "D": (86400, [("1d", 86400, "5y", "3mo")], 30),
    "W": (604800, [("1wk", 604800, "max", "1y")], 26),
}
_CUSTOM_RE = re.compile(r"^([MHDW])(\d{1,3})$")
MAX_LEGS = 6                  # symbols in a spread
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


def custom_tf(tf):
    """A timeframe not in TIMEFRAMES (M2, H3, D2...) -> (interval, history range, live range, n, seconds of a
    base bar); StockError when it can't be built (seconds: Yahoo's shortest bar is a minute)."""
    m = _CUSTOM_RE.match(tf or "")
    if not m:
        raise StockError(f"unknown timeframe {tf}: use M, H, D or W and a number (M3, H2, D2); seconds are not available")
    unit, n = m.group(1), int(m.group(2))
    size, bases, most = CUSTOM[unit]
    if not 1 <= n <= most:
        raise StockError(f"{tf}: {unit} goes from 1 to {most}")
    want = size * n
    for interval, sec, hist, short in reversed(bases):
        if want % sec == 0:
            return interval, hist, short, want // sec, sec
    raise StockError(f"unknown timeframe {tf}")


def _tf(tf):
    """(interval, history range, live range, bars per candle, seconds of a bar) of a timeframe."""
    if tf in TIMEFRAMES:
        interval, hist, short, group = TIMEFRAMES[tf]
        return interval, hist, short, group, 3600
    return custom_tf(tf)


# ---------------- spreads: a formula of symbols ----------------
_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|([A-Z0-9^][A-Z0-9.^=_-]*)|([-+*/()]))")


def is_spread(symbol):
    """A formula, not one symbol: it has / * + ( ) or a minus between spaces."""
    s = (symbol or "").strip()
    return bool(re.search(r"[/*+()]", s) or " - " in s)


def parse_spread(expr):
    """The formula as a tree: ("num", x) / ("sym", s) / (op, a, b) / ("neg", a). A minus needs spaces around it
    (BTC-USD is a symbol). StockError on a bad formula."""
    expr = (expr or "").strip().upper()
    toks, pos = [], 0
    while pos < len(expr):
        if expr[pos].isspace():
            pos += 1
            continue
        m = _TOKEN.match(expr, pos)
        if not m or m.end() == pos:
            raise StockError(f"spread: can't read '{expr[pos:pos + 10]}'")
        num, sym, op = m.groups()
        if sym and sym.endswith("-"):
            raise StockError("spread: put spaces around a minus (BTC-USD - ETH-USD)")
        toks.append(("num", float(num)) if num else ("sym", sym) if sym else ("op", op))
        pos = m.end()
    i = 0

    def peek():
        return toks[i] if i < len(toks) else ("end", None)

    def take():
        nonlocal i
        if i >= len(toks):
            raise StockError("spread: the formula ends too soon")
        i += 1
        return toks[i - 1]

    def atom():
        k, v = take()
        if k == "num":
            return ("num", v)
        if k == "sym":
            return ("sym", v)
        if k == "op" and v == "-":
            return ("neg", atom())
        if k == "op" and v == "(":
            e = add()
            if peek() != ("op", ")"):
                raise StockError("spread: a ( is not closed")
            take()
            return e
        raise StockError("spread: a symbol or a number is missing")

    def mul():
        e = atom()
        while peek() in (("op", "*"), ("op", "/")):
            e = (take()[1], e, atom())
        return e

    def add():
        e = mul()
        while peek() in (("op", "+"), ("op", "-")):
            e = (take()[1], e, mul())
        return e

    if not toks:
        raise StockError("spread: empty")
    tree = add()
    if i != len(toks):
        raise StockError("spread: something is left over")
    syms = _symbols(tree)
    if not syms:
        raise StockError("spread: no symbol in it")
    if len(syms) > MAX_LEGS:
        raise StockError(f"spread: {MAX_LEGS} symbols at most")
    return tree


def _symbols(tree):
    if tree[0] == "sym":
        return [tree[1]]
    if tree[0] == "num":
        return []
    return list(dict.fromkeys(s for part in tree[1:] for s in _symbols(part)))


def _eval(tree, val):
    k = tree[0]
    if k == "num":
        return tree[1]
    if k == "sym":
        return val[tree[1]]
    if k == "neg":
        return -_eval(tree[1], val)
    a, b = _eval(tree[1], val), _eval(tree[2], val)
    if k == "+":
        return a + b
    if k == "-":
        return a - b
    if k == "*":
        return a * b
    if b == 0:
        raise ZeroDivisionError
    return a / b


def spread_name(tree):
    k = tree[0]
    if k == "num":
        return f"{tree[1]:g}"
    if k == "sym":
        return tree[1]
    if k == "neg":
        return "-" + spread_name(tree[1])
    return f"({spread_name(tree[1])} {k} {spread_name(tree[2])})"


def spread(expr, tf="H1", live=False):
    """The candles of a formula: its symbols' bars at the same times, each price worked out from theirs
    (the high and low: the highest and lowest of the four results). No volume."""
    tree = parse_spread(expr)
    syms = _symbols(tree)
    legs = {}
    for s, d in zip(syms, pmap(lambda s: candles(s, tf, live), syms)):
        legs[s] = d
    times = set.intersection(*[{b["t"] for b in legs[s]["bars"]} for s in syms])
    by = {s: {b["t"]: b for b in legs[s]["bars"]} for s in syms}
    bars = []
    for t in sorted(times):
        try:
            v = {k: _eval(tree, {s: by[s][t][k] for s in syms}) for k in "ohlc"}
        except ZeroDivisionError:
            continue
        bars.append({"t": t, "o": round(v["o"], 8), "h": round(max(v.values()), 8), "l": round(min(v.values()), 8),
                     "c": round(v["c"], 8), "v": 0})

    def at(key):
        try:
            return _eval(tree, {s: legs[s][key] for s in syms})
        except (TypeError, ZeroDivisionError):
            return None

    price, prev = at("price"), at("prev_close")
    return {"symbol": expr.strip().upper(), "name": spread_name(tree)[1:-1] if len(tree) == 3 else spread_name(tree),
            "currency": "", "exchange": "Spread", "price": round(price, 8) if price is not None else None,
            "prev_close": prev, "change_pct": round((price - prev) / abs(prev) * 100, 2) if price is not None and prev else None,
            "day_high": None, "day_low": None, "time": min((legs[s].get("time") or 0) for s in syms) or None,
            "tz": legs[syms[0]].get("tz", ""), "spread": syms, "tf": tf, "live": live,
            "bars": bars[-LIVE_BARS:] if live else bars}


# ---------------- seasonals: the years side by side ----------------
SEASON_YEARS = 10


def seasonals(symbol):
    """Each year's path, in % from its first close, by day of the year, and the average of the full years
    (the last 10). Yahoo daily closes."""
    symbol = (symbol or "").strip().upper()
    if not symbol or is_spread(symbol):
        raise StockError("seasonals need one symbol")
    bars = bars_of(_fetch(symbol, "1d", f"{SEASON_YEARS + 1}y", 3600))     # daily bars ("max" gives months)
    years = {}
    for b in bars:
        d = datetime.fromtimestamp(b["t"], timezone.utc)
        years.setdefault(d.year, []).append((d.timetuple().tm_yday, b["c"]))
    now = datetime.now(timezone.utc).year
    keep = sorted(y for y in years if y > now - SEASON_YEARS - 1)[-(SEASON_YEARS + 1):]
    out = {}
    for y in keep:
        rows = years[y]
        base = rows[0][1]
        if not base:
            continue
        out[str(y)] = [[day, round((c / base - 1) * 100, 2)] for day, c in rows]
    full = [y for y in keep if y < now and str(y) in out and out[str(y)][0][0] <= 7 and out[str(y)][-1][0] >= 358]
    avg = []
    if full:
        for day in range(1, 367):
            vals = []
            for y in full:
                last = None
                for d, p in out[str(y)]:
                    if d > day:
                        break
                    last = p
                if last is not None:
                    vals.append(last)
            if len(vals) == len(full):
                avg.append([day, round(sum(vals) / len(vals), 2)])
    q = day_quote(symbol)
    return {"symbol": symbol, "name": q["name"], "years": out, "average": avg, "full_years": full, "this_year": str(now)}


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
    if is_spread(symbol):
        return spread(symbol, tf, live)
    interval, hist, short, group, sec = _tf(tf)
    result = _fetch(symbol, interval, short if live else hist, LIVE_CACHE_S if live else HISTORY_CACHE_S)
    bars = group_bars(bars_of(result), group, sec)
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


def pmap(fn, items, workers=6) -> list:
    """[fn(x) for x in items], a few at a time. While Python shuts down (a reload, the manager closing) no new
    thread may start: a background round still running then (the bot, the strategies) does them one by one."""
    items = list(items)
    if len(items) < 2:
        return [fn(x) for x in items]
    try:
        with ThreadPoolExecutor(max_workers=min(workers, len(items))) as pool:
            return list(pool.map(fn, items))
    except RuntimeError as e:
        if "shutdown" not in str(e):
            raise
        return [fn(x) for x in items]


def watch(symbols) -> list[dict]:
    """Market Watch: the latest price of each symbol (a few seconds old)."""
    symbols = [s.strip().upper() for s in symbols if s and s.strip()][:MAX_WATCH]

    def one(s):
        try:
            if is_spread(s):
                d = spread(s, "D1", live=True)
                d.pop("bars", None)
                return d
            return day_quote(s)
        except StockError as e:
            return {"symbol": s, "error": str(e)}

    if not symbols:
        return []
    return pmap(one, symbols)
