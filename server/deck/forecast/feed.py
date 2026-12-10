"""The news feed of the Markets tab: the headlines of the symbols in Market Watch, newest first, each
tagged with the stocks it is about and what each one did after it was published.

For every headline and stock: the move from the price when it came out to the price now ("since"),
the move to the close of the session it came out in ("session"), and the move since then minus the
S&P 500's in the same time ("vs market"), which takes out what the whole market did. It is what came
after the news, not proof the news caused it. Headlines come from Yahoo Finance and Google News (RSS),
prices from Yahoo's 15-minute bars; nothing here runs on the deck.
"""
import re
import threading
import time
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor

from .. import markets
from ..stocks import StockError
from . import sentiment, sources

MAX_SYMBOLS = 12
MAX_ITEMS = 80
HEADS_S = 15 * 60           # a symbol's headlines are read again after 15 minutes
BARS_S = 5 * 60             # its 15-minute bars after 5
FEED_S = 60                 # the whole feed after 1
MARKET = "^GSPC"
_GENERIC = {"advanced", "american", "general", "united", "international", "first", "national", "global",
            "bank", "the", "new", "digital", "energy", "health", "capital", "financial", "royal", "china"}
_lock = threading.Lock()
_heads = {}                 # symbol -> (time, name, [items])
_feeds = {}                 # tuple(symbols) -> (time, result)


def _name_of(symbol):
    try:
        return markets.day_quote(symbol).get("name") or symbol
    except StockError:
        return symbol


def _headlines(symbol):
    with _lock:
        hit = _heads.get(symbol)
    if hit and time.time() - hit[0] < HEADS_S:
        return hit[1], hit[2]
    name = _name_of(symbol)
    items = sources.headlines(symbol, name, limit=25)
    with _lock:
        _heads[symbol] = (time.time(), name, items)
    return name, items


def _series(symbol):
    """(times, closes, utc offset of the exchange, price now) from the last month of 15-minute bars."""
    res = markets._fetch(symbol, "15m", "1mo", BARS_S)
    bars = markets.bars_of(res)
    if not bars:
        return None
    off = int((res.get("meta") or {}).get("gmtoffset") or 0)
    now = (res.get("meta") or {}).get("regularMarketPrice") or bars[-1]["c"]
    return [b["t"] for b in bars], [b["c"] for b in bars], off, now


def _moves(series, t):
    """(since, session) in % for a headline published at t, or (None, None)."""
    if not series or not t:
        return None, None
    ts, cs, off, now = series
    i = bisect_right(ts, t) - 1                      # the last bar that began before the headline
    if i < 0:
        return None, None
    at = cs[i]
    since = (now / at - 1) * 100
    k = i + 1                                        # the session it came out in: the first bar after it
    if k >= len(ts):
        return since, None                           # no trading since (a weekend, the night)
    day = (ts[k] + off) // 86400
    while k + 1 < len(ts) and (ts[k + 1] + off) // 86400 == day:
        k += 1
    return since, (cs[k] / at - 1) * 100


def _keys(symbol, name):
    """What a headline says when it is about this stock: the ticker, the name, a distinctive first word."""
    base = re.split(r"[.\-=]", symbol.lstrip("^"))[0]
    n = sources.company_query(name).strip('"')
    out = []
    if len(base) >= 2:
        out.append(re.compile(rf"(?<!\w){re.escape(base)}(?!\w)"))            # ticker: case matters
    if n and n.upper() != base and len(n) >= 3:
        out.append(re.compile(rf"\b{re.escape(n)}\b", re.I))
        first = n.split()[0]
        if len(n.split()) > 1 and len(first) >= 5 and first.lower() not in _GENERIC:
            out.append(re.compile(rf"\b{re.escape(first)}\b", re.I))
    return out


def _norm(title):
    return re.sub(r"\W+", " ", title.lower().rsplit(" - ", 1)[0]).strip()


def build(symbols):
    """The feed of these symbols (Market Watch): {items: [...], symbols: [{symbol, name, mood, count}]}."""
    symbols = list(dict.fromkeys(s for s in symbols if s))[:MAX_SYMBOLS]
    key = tuple(symbols)
    with _lock:
        hit = _feeds.get(key)
    if hit and time.time() - hit[0] < FEED_S:
        return hit[1]

    def heads(s):
        try:
            return s, *_headlines(s)
        except Exception:                            # a feed that fails leaves the others
            return s, s, []

    def series(s):
        try:
            return s, _series(s)
        except (StockError, KeyError, TypeError, ValueError):
            return s, None

    with ThreadPoolExecutor(max_workers=6) as pool:
        got = list(pool.map(heads, symbols))
        bars = dict(pool.map(series, symbols + [MARKET]))
    names = {s: n for s, n, _ in got}
    keys = {s: _keys(s, n) for s, n, _ in got}

    merged = {}                                      # the same headline from two symbols' feeds is one item
    for s, _, items in got:
        for it in items:
            k = _norm(it["title"])
            m = merged.setdefault(k, {**it, "about": []})
            if s not in m["about"]:
                m["about"].append(s)
    out = []
    for it in sorted(merged.values(), key=lambda x: -(x["t"] or 0))[:MAX_ITEMS]:
        about = list(it.pop("about"))
        for s in symbols:                            # a headline that names another stock of the list
            if s not in about and any(k.search(it["title"]) for k in keys[s]):
                about.append(s)
        mkt, _ = _moves(bars.get(MARKET), it["t"])
        tags = []
        for s in about:
            since, session = _moves(bars.get(s), it["t"])
            tags.append({"symbol": s, "since": _r(since), "session": _r(session),
                         "named": any(k.search(it["title"]) for k in keys[s]),   # or only in its feed
                         "vs_market": _r(since - mkt) if since is not None and mkt is not None and s != MARKET else None})
        sc = sentiment.score(it["title"])
        out.append({**it, "s": round(sc, 2), "mood": sentiment.label(sc), "market": _r(mkt), "tags": tags})
    summary = []
    for s in symbols:
        mine = [i["s"] for i in out if any(t["symbol"] == s for t in i["tags"])]
        avg = sum(mine) / len(mine) if mine else None
        summary.append({"symbol": s, "name": names.get(s, s), "count": len(mine),
                        "mood": sentiment.label(avg) if avg is not None else None})
    res = {"items": out, "symbols": summary, "at": int(time.time())}
    with _lock:
        _feeds[key] = (time.time(), res)
        if len(_feeds) > 20:
            _feeds.clear()
    return res


def _r(x):
    return None if x is None else round(x, 2)
