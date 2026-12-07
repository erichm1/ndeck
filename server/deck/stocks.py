"""Stock prices for the deck's sleep screen (Yahoo Finance chart data, no API key).

The deck cannot do HTTPS (the TLS stack does not fit next to Bluetooth + WiFi on the CYD),
so the manager downloads the prices and serves the deck a small, chart-ready summary.
"""
import time

import requests

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
RANGES = {          # range -> (Yahoo interval, label)
    "1d": ("5m", "1 day"),
    "5d": ("30m", "5 days"),
    "1mo": ("1d", "1 month"),
    "6mo": ("1d", "6 months"),
    "1y": ("1wk", "1 year"),
}
POINTS = 48         # points per chart sent to the deck (its charts are ~94 px wide)
MAX_STOCKS = 3
CACHE_SECONDS = 300
_cache: dict[tuple[str, str], tuple[float, dict]] = {}


class StockError(Exception):
    pass


def parse_symbols(text: str) -> list[str]:
    """'aapl, msft petr4.sa' -> ['AAPL', 'MSFT', 'PETR4.SA']"""
    symbols = [s.strip().upper() for s in text.replace(";", ",").replace(" ", ",").split(",") if s.strip()]
    return list(dict.fromkeys(symbols))


def _downsample(values: list[float], n: int) -> list[float]:
    if len(values) <= n:
        return values
    step = (len(values) - 1) / (n - 1)
    return [values[round(i * step)] for i in range(n)]


def quote(symbol: str, rng: str = "1d") -> dict:
    """{'symbol', 'name', 'price', 'change_pct', 'currency', 'prev_close', 'points'}"""
    key = (symbol, rng)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    interval = RANGES.get(rng, RANGES["1d"])[0]
    try:
        r = requests.get(CHART_URL.format(symbol=symbol), params={"range": rng, "interval": interval},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        raise StockError(f"{symbol}: price service not reachable ({e})") from e
    chart = (data.get("chart") or {})
    result = (chart.get("result") or [None])[0]
    if not result:
        raise StockError(f"{symbol}: unknown symbol")
    meta = result.get("meta", {})
    closes = ((result.get("indicators", {}).get("quote") or [{}])[0].get("close") or [])
    points = [round(v, 4) for v in closes if v is not None]
    price = meta.get("regularMarketPrice") or (points[-1] if points else None)
    if price is None:
        raise StockError(f"{symbol}: no price data")
    # change over the chart's range (1 day: against the previous close)
    base = meta.get("chartPreviousClose") if rng == "1d" else (points[0] if points else None)
    base = base or meta.get("previousClose") or price
    out = {"symbol": meta.get("symbol", symbol), "name": meta.get("shortName") or meta.get("longName") or symbol,
           "price": round(price, 4), "change_pct": round((price - base) / base * 100, 2) if base else 0.0,
           "currency": meta.get("currency", ""), "prev_close": round(base, 4),
           "points": _downsample(points, POINTS) or [price]}
    _cache[key] = (time.time(), out)
    return out


def board_summary(symbols: list[str], rng: str) -> dict:
    """What the deck downloads: short keys to keep it small."""
    items = []
    for s in symbols[:MAX_STOCKS]:
        try:
            q = quote(s, rng)
        except StockError:
            continue
        items.append({"s": q["symbol"][:10], "p": q["price"], "c": q["change_pct"], "b": q["prev_close"],
                      "cur": q["currency"][:3], "pts": q["points"]})
    return {"range": RANGES.get(rng, RANGES["1d"])[1], "stocks": items, "t": int(time.time())}


# ---- The list of stocks to pick from (any other Yahoo symbol can be found with search()) ----
CATALOG = [
    ("US tech", [("AAPL", "Apple"), ("MSFT", "Microsoft"), ("NVDA", "NVIDIA"), ("GOOGL", "Alphabet (Google)"),
                 ("AMZN", "Amazon"), ("META", "Meta Platforms"), ("TSLA", "Tesla"), ("NFLX", "Netflix"),
                 ("AMD", "AMD"), ("INTC", "Intel"), ("AVGO", "Broadcom"), ("ORCL", "Oracle"), ("CRM", "Salesforce"),
                 ("ADBE", "Adobe"), ("IBM", "IBM"), ("PLTR", "Palantir"), ("UBER", "Uber"), ("SHOP", "Shopify")]),
    ("US others", [("BRK-B", "Berkshire Hathaway"), ("JPM", "JPMorgan Chase"), ("V", "Visa"), ("MA", "Mastercard"),
                   ("KO", "Coca-Cola"), ("PEP", "PepsiCo"), ("MCD", "McDonald's"), ("DIS", "Disney"),
                   ("NKE", "Nike"), ("WMT", "Walmart"), ("JNJ", "Johnson & Johnson"), ("XOM", "Exxon Mobil"),
                   ("BA", "Boeing")]),
    ("Brazil (B3)", [("PETR4.SA", "Petrobras PN"), ("VALE3.SA", "Vale"), ("ITUB4.SA", "Itaú Unibanco PN"),
                     ("BBDC4.SA", "Bradesco PN"), ("BBAS3.SA", "Banco do Brasil"), ("ABEV3.SA", "Ambev"),
                     ("WEGE3.SA", "WEG"), ("B3SA3.SA", "B3"), ("MGLU3.SA", "Magazine Luiza"),
                     ("ELET3.SA", "Eletrobras"), ("SUZB3.SA", "Suzano"), ("RENT3.SA", "Localiza"),
                     ("BPAC11.SA", "BTG Pactual"), ("EMBR3.SA", "Embraer")]),
    ("Europe & Asia", [("ASML", "ASML"), ("SAP", "SAP"), ("NVO", "Novo Nordisk"), ("TSM", "TSMC"),
                       ("BABA", "Alibaba"), ("TM", "Toyota"), ("SONY", "Sony")]),
    ("Indexes & ETFs", [("^GSPC", "S&P 500"), ("^IXIC", "Nasdaq Composite"), ("^DJI", "Dow Jones"),
                        ("^BVSP", "Ibovespa"), ("^STOXX50E", "Euro Stoxx 50"), ("SPY", "SPDR S&P 500 ETF"),
                        ("QQQ", "Invesco QQQ (Nasdaq 100)"), ("BOVA11.SA", "iShares Ibovespa ETF")]),
    ("Crypto", [("BTC-USD", "Bitcoin (USD)"), ("ETH-USD", "Ethereum (USD)"), ("SOL-USD", "Solana (USD)"),
                ("BTC-BRL", "Bitcoin (BRL)")]),
    ("Currencies & commodities", [("USDBRL=X", "Dollar / Real"), ("EURBRL=X", "Euro / Real"),
                                  ("EURUSD=X", "Euro / Dollar"), ("GC=F", "Gold"), ("CL=F", "Crude oil (WTI)")]),
]
CATALOG_NAMES = {s: n for _, items in CATALOG for s, n in items}
SEARCH_URL = "https://query1.finance.yahoo.com/v1/finance/search"


def catalog_choices(extra=()):
    """Grouped choices for a <select>: [("", "-"), (group, [(symbol, "SYMBOL - Name"), ...]), ...].
    extra: symbols in use that are not in the list (kept selectable)."""
    choices = [("", "- none -")]
    others = [s for s in extra if s and s not in CATALOG_NAMES]
    if others:
        choices.append(("Your symbols", [(s, s) for s in others]))
    choices += [(g, [(s, f"{s} - {n}") for s, n in items]) for g, items in CATALOG]
    return choices


def search(text: str, limit: int = 8) -> list[dict]:
    """Find any symbol on Yahoo Finance: [{'symbol', 'name', 'exchange', 'type'}]."""
    text = text.strip()
    if not text:
        return []
    try:
        r = requests.get(SEARCH_URL, params={"q": text, "quotesCount": limit, "newsCount": 0},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
        quotes = r.json().get("quotes") or []
    except (requests.RequestException, ValueError) as e:
        raise StockError(f"search not reachable ({e})") from e
    return [{"symbol": q["symbol"], "name": q.get("longname") or q.get("shortname") or q["symbol"],
             "exchange": q.get("exchDisp", ""), "type": q.get("typeDisp", "")}
            for q in quotes if q.get("symbol") and q.get("isYahooFinance", True)]
