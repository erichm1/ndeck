"""Where the forecasts' data comes from. Every source is free and needs no key:

- Yahoo Finance: daily candles of the stock, the S&P 500 (^GSPC) and the fear index (^VIX), adjusted
  for splits and dividends, as far back as Yahoo has them.
- SEC EDGAR: the quarterly reports of US-listed companies (revenue, net income, earnings per share),
  each with the day it was filed, so the model only knows a report from the day it was public.
- GDELT: how much the world's news talks about the company, and about world themes (war,
  sanctions, interest rates, inflation, recession, tariffs, laws, elections, banking crises,
  pandemics), day by day since 2017. GDELT asks for one request every 5 seconds at most: one lock
  spaces every call, and a busy answer (429) is retried once, later, then the old data stays.
- RSS: today's headlines about the company (Yahoo Finance and Google News), shown with a sentiment.

No personal detail goes out: the client names itself "NDeck Manager" only.
"""
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote
from xml.etree import ElementTree

import requests

from ..stocks import CHART_URL, StockError

UA = {"User-Agent": "Mozilla/5.0 (NDeck Manager)"}
SEC_UA = {"User-Agent": "NDeck Manager research-client", "Accept-Encoding": "gzip"}
GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_START = date(2017, 1, 1)       # the GDELT news timelines begin here
GDELT_GAP_S = 8                      # seconds between two GDELT calls (it asks for 5 at least)
GDELT_RETRY_S = 35

# world themes: id, name, GDELT query (English news only)
THEMES = [
    ("war", "War and conflict", '(war OR invasion OR airstrike OR "military conflict")'),
    ("sanctions", "Sanctions", '(sanctions OR embargo)'),
    ("rates", "Interest rates", '("interest rate" OR "rate hike" OR "rate cut" OR "central bank")'),
    ("inflation", "Inflation", '(inflation OR "consumer prices")'),
    ("recession", "Recession", '(recession OR "economic crisis" OR layoffs)'),
    ("tariffs", "Tariffs and trade", '(tariff OR tariffs OR "trade war" OR "export ban")'),
    ("laws", "Laws and regulation", '(regulation OR antitrust OR legislation OR "new law")'),
    ("politics", "Elections and government", '(election OR "government shutdown" OR coup)'),
    ("banking", "Banking crisis", '("bank failure" OR "banking crisis" OR "bank run" OR default)'),
    ("pandemic", "Pandemic", '(pandemic OR epidemic OR lockdown OR outbreak)'),
]
THEME_NAMES = {k: n for k, n, _ in THEMES}


class SourceBusy(Exception):
    """A source refused for now (rate limit): keep the old data and try again later."""


# ---------------- Yahoo: daily candles ----------------
HISTORY_FROM = 631152000            # 1990-01-01: dates, not range=max (Yahoo thins a long "max" to months)


def yahoo_daily(symbol: str) -> dict:
    """{"name", "currency", "rows": [{"d": "YYYY-MM-DD", "o", "h", "l", "c", "v"}]}: daily bars,
    adjusted for splits and dividends (Yahoo's adjusted close)."""
    r = requests.get(CHART_URL.format(symbol=quote(symbol, safe="")),
                     params={"interval": "1d", "period1": HISTORY_FROM, "period2": int(time.time()),
                             "includeAdjustedClose": "true", "events": "div,splits"},
                     headers=UA, timeout=25)
    if r.status_code == 404:
        raise StockError(f"{symbol}: unknown symbol")
    r.raise_for_status()
    res = ((r.json().get("chart") or {}).get("result") or [None])[0]
    if not res or not res.get("timestamp"):
        raise StockError(f"{symbol}: no daily data")
    meta = res.get("meta") or {}
    off = meta.get("gmtoffset") or 0
    q = res["indicators"]["quote"][0]
    adj = ((res["indicators"].get("adjclose") or [{}])[0]).get("adjclose") or q["close"]
    rows = []
    for i, t in enumerate(res["timestamp"]):
        c, a = q["close"][i], adj[i]
        if c is None or a is None or c <= 0:
            continue
        f = a / c                                   # the adjustment of that day
        d = datetime.fromtimestamp(t + off, timezone.utc).date().isoformat()
        o, h, lo = (q[k][i] for k in ("open", "high", "low"))
        row = {"d": d, "o": (o or c) * f, "h": (h or c) * f, "l": (lo or c) * f, "c": a, "v": q["volume"][i] or 0}
        if rows and rows[-1]["d"] == d:
            rows[-1] = row                          # the same day twice (today's live bar): keep the last
        else:
            rows.append(row)
    return {"name": meta.get("longName") or meta.get("shortName") or symbol,
            "currency": meta.get("currency", ""), "rows": rows}


# ---------------- SEC EDGAR: quarterly reports ----------------
REVENUE = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
           "RevenueFromContractWithCustomerIncludingAssessedTax")
NET_INCOME = ("NetIncomeLoss", "ProfitLoss")
EPS = ("EarningsPerShareDiluted", "EarningsPerShareBasic")


def sec_cik(symbol: str):
    """The SEC's company number of a US ticker, or None (not listed in the US, an index, a coin…)."""
    if not re.fullmatch(r"[A-Z][A-Z.\-]{0,6}", symbol):
        return None
    r = requests.get("https://efts.sec.gov/LATEST/search-index", params={"keysTyped": symbol},
                     headers=SEC_UA, timeout=20)
    r.raise_for_status()
    for h in (r.json().get("hits") or {}).get("hits") or []:
        tickers = (h.get("_source") or {}).get("tickers") or ""
        if symbol in [t.strip().upper() for t in tickers.split(",")]:
            return int(h["_id"])
    return None


def _quarters(facts, names):
    """{(start, end): (value, filed)}: the 3-month figures of the first concept found, each with the
    day it was first filed (later reports repeat it as a comparison: the first filing counts)."""
    out = {}
    for name in names:
        units = ((facts.get(name) or {}).get("units")) or {}
        for rows in units.values():
            for x in rows:
                if x.get("form") not in ("10-Q", "10-K", "10-Q/A", "10-K/A") or not x.get("start"):
                    continue
                days = (date.fromisoformat(x["end"]) - date.fromisoformat(x["start"])).days
                if not 80 <= days <= 100:
                    continue
                k = (x["start"], x["end"])
                if k not in out or x["filed"] < out[k][1]:
                    out[k] = (float(x["val"]), x["filed"])
    return out


def sec_quarters(cik: int) -> list:
    """[{"end", "filed", "rev", "ni", "eps"}] sorted by the end of the quarter."""
    r = requests.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", headers=SEC_UA, timeout=60)
    r.raise_for_status()
    facts = (r.json().get("facts") or {}).get("us-gaap") or {}
    rev, ni, eps = _quarters(facts, REVENUE), _quarters(facts, NET_INCOME), _quarters(facts, EPS)
    rows = []
    for k in sorted(set(rev) | set(ni) | set(eps), key=lambda k: k[1]):
        filed = min(v[1] for v in (rev.get(k), ni.get(k), eps.get(k)) if v)
        rows.append({"end": k[1], "filed": filed, "rev": (rev.get(k) or (None,))[0],
                     "ni": (ni.get(k) or (None,))[0], "eps": (eps.get(k) or (None,))[0]})
    return rows


# ---------------- GDELT: news attention, day by day ----------------
_gd_lock = threading.Lock()
_gd_last = [0.0]


def gdelt_volume(query: str, start: date, end: date = None, sleep=time.sleep) -> dict:
    """{"YYYY-MM-DD": share of the day's news (per 10,000 articles)} for an English news query."""
    end = end or date.today()
    params = {"query": f"{query} sourcelang:english", "mode": "timelinevolraw", "format": "json",
              "STARTDATETIME": start.strftime("%Y%m%d000000"), "ENDDATETIME": end.strftime("%Y%m%d235959"),
              "TIMELINESMOOTH": 0}
    for attempt in (0, 1):
        with _gd_lock:
            wait = _gd_last[0] + GDELT_GAP_S - time.time()
            if wait > 0:
                sleep(wait)
            try:
                r = requests.get(GDELT_URL, params=params, headers=UA, timeout=60)
            finally:
                _gd_last[0] = time.time()
        if r.status_code == 429 or not r.text.lstrip().startswith("{"):
            if attempt == 0:
                sleep(GDELT_RETRY_S)
                continue
            raise SourceBusy("GDELT is busy: the news data is retried later")
        r.raise_for_status()
        break
    out = {}
    for series in r.json().get("timeline") or []:
        for p in series.get("data") or []:
            d = p["date"][:8]
            norm = p.get("norm") or 0
            out[f"{d[:4]}-{d[4:6]}-{d[6:]}"] = (p.get("value") or 0) * 1e4 / norm if norm else 0.0
    return out


def gdelt_articles(query: str, start: date, end: date, limit: int = 8) -> list:
    """News articles of a few days (one try: a busy GDELT raises SourceBusy at once, the panel waits for no one)."""
    params = {"query": f"{query} sourcelang:english", "mode": "artlist", "format": "json", "maxrecords": limit,
              "sort": "hybridrel", "STARTDATETIME": start.strftime("%Y%m%d000000"),
              "ENDDATETIME": end.strftime("%Y%m%d235959")}
    with _gd_lock:
        wait = _gd_last[0] + GDELT_GAP_S - time.time()
        if wait > 0:
            time.sleep(wait)
        try:
            r = requests.get(GDELT_URL, params=params, headers=UA, timeout=30)
        finally:
            _gd_last[0] = time.time()
    if r.status_code == 429 or not r.text.lstrip().startswith("{"):
        raise SourceBusy("GDELT is busy")
    r.raise_for_status()
    out = []
    for a in r.json().get("articles") or []:
        seen = a.get("seendate") or ""
        out.append({"title": (a.get("title") or "").strip(), "link": a.get("url") or "", "source": a.get("domain") or "",
                    "d": f"{seen[:4]}-{seen[4:6]}-{seen[6:8]}" if len(seen) >= 8 else ""})
    return [x for x in out if x["title"]]


def company_query(name: str) -> str:
    """The GDELT query of a company: its name without "Inc.", "Corporation"…"""
    n = re.sub(r"[,.]|\b(inc|corp|corporation|co|ltd|plc|sa|ag|nv|se|holdings?|group|company|class [a-z])\b", " ",
               name, flags=re.I)
    n = re.sub(r"[^\w&' -]", " ", n)
    n = " ".join(n.split()) or name
    return f'"{n}"'


# ---------------- RSS: today's headlines ----------------
def _rss(url):
    r = requests.get(url, headers=UA, timeout=15)
    r.raise_for_status()
    out = []
    for item in ElementTree.fromstring(r.content).iter("item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        try:
            when = parsedate_to_datetime(item.findtext("pubDate") or "").astimezone(timezone.utc)
        except (TypeError, ValueError):
            when = None
        src = item.find("source")
        out.append({"title": title, "link": (item.findtext("link") or "").strip(),
                    "source": (src.text or "").strip() if src is not None and src.text else "",
                    "t": int(when.timestamp()) if when else None})
    return out


def headlines(symbol: str, name: str, limit: int = 30) -> list:
    """The latest headlines about the company, newest first, without repeats."""
    items = []
    for url in (f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={quote(symbol)}&region=US&lang=en-US",
                "https://news.google.com/rss/search?q=" + quote(f"{company_query(name)} stock when:14d")
                + "&hl=en-US&gl=US&ceid=US:en"):
        try:
            items += _rss(url)
        except (requests.RequestException, ElementTree.ParseError):
            continue
    seen, out = set(), []
    oldest = time.time() - 21 * 86400           # three weeks of news at most
    for it in sorted(items, key=lambda x: -(x["t"] or 0)):
        key = re.sub(r"\W+", " ", it["title"].lower().rsplit(" - ", 1)[0]).strip()
        if key in seen or (it["t"] and it["t"] < oldest):
            continue
        seen.add(key)
        out.append(it)
    return out[:limit]


def days_ago(n: int) -> date:
    return date.today() - timedelta(days=n)
