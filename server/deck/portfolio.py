"""Paper portfolios for investing: target weights, their own cash, monthly contributions, rebalancing, a
comparison with a benchmark and a backtest of the mix. Play money, kept apart from the trading account.

A portfolio holds assets by target weight (60 % VTI, 40 % BND...). Investing an amount buys each asset for its
weight at the price now; fractional quantities are fine, like a broker's fractional shares. Prices drift the
weights apart: rebalance() sells what is over its target and buys what is under, back to the weights.

Money, in US dollars (an asset in another currency is converted at the exchange rate of the moment):
  contributed  every deposit and monthly contribution
  value        holdings at the price now + cash
  profit       value - contributed (realized: of what was sold; unrealized: of what is held, value - cost)
Every deposit, contribution, buy and sell is a PortfolioTxn with its own ID.

The bots' thread (deck/bot.py) calls run_due(): on the portfolio's day of the month it adds the monthly amount
and invests it by the weights, and once a day it writes the portfolio's value down (PortfolioSnapshot) for the
value-over-time chart. The benchmark is "the same money in the S&P 500" (or another symbol): each deposit buys
the benchmark at its close of that day, so both lines start with the same money and get the same money.

The backtest replays the weights on weekly closes (up to 10 years, Yahoo Finance), in each asset's own
currency, with the contributions and a yearly (or quarterly, or no) rebalance; and the benchmark beside it.
"""
import bisect
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone as dt_tz

from django.db import transaction
from django.utils import timezone

from . import markets
from .models import Portfolio, PortfolioHolding, PortfolioSnapshot, PortfolioTarget, PortfolioTxn
from .paper import TradeError, fx
from .stocks import StockError

MAX_PORTFOLIOS = 10                    # per login
MAX_ASSETS = 20
MAX_MONEY = 1_000_000_000
MIN_TRADE = 1.0                        # USD: a rebalancing trade smaller than this is left out
TXNS_SHOWN = 100
SYMBOL = re.compile(r"[A-Z0-9.^=\-]{1,20}")
REBALANCE = ("yearly", "quarterly", "never")


class PortfolioError(Exception):
    pass


# ---------------- what the panel sends ----------------
def _num(v, name, lo=0.0, hi=MAX_MONEY):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise PortfolioError(f"{name}: enter a number")
    if not math.isfinite(x) or x < lo or x > hi:
        raise PortfolioError(f"{name}: from {lo:,.0f} to {hi:,.0f}")
    return x


def _symbol(s):
    s = str(s or "").strip().upper()
    if not SYMBOL.fullmatch(s):
        raise PortfolioError(f"Not a symbol: {s or '(empty)'}")
    return s


def clean_targets(rows):
    """{symbol: weight %} from [{symbol, weight}]: at most MAX_ASSETS, adding up to 100."""
    out = {}
    for r in rows or []:
        sym = _symbol(r.get("symbol"))
        w = _num(r.get("weight"), sym, 0, 100)
        if w > 0:
            out[sym] = out.get(sym, 0) + w
    if not out:
        raise PortfolioError("Add at least one asset with a weight")
    if len(out) > MAX_ASSETS:
        raise PortfolioError(f"At most {MAX_ASSETS} assets")
    total = sum(out.values())
    if abs(total - 100) > 0.01:
        raise PortfolioError(f"The weights add up to {total:g}%: they must make 100%")
    return out


# ---------------- prices ----------------
def _quotes(symbols):
    """{symbol: {"price", "rate" (USD per unit), "currency", "name"}}; StockError when a price is missing."""
    symbols = sorted(set(symbols))
    if not symbols:
        return {}
    rows = markets.watch(symbols)
    out, rates = {}, {}
    for q in rows:
        if q.get("error") or q.get("price") is None:
            raise StockError(f"{q.get('symbol')}: {q.get('error') or 'no price right now'}")
        cur = q.get("currency") or "USD"
        if cur not in rates:
            try:
                rates[cur] = fx(cur)
            except TradeError as e:
                raise StockError(str(e))
        out[q["symbol"].upper()] = {"price": q["price"], "rate": rates[cur], "currency": cur, "name": q.get("name") or q["symbol"]}
    missing = [s for s in symbols if s not in out]
    if missing:
        raise StockError(f"{missing[0]}: no price right now")
    return out


def _needs(p, extra=()):
    return {t.symbol for t in p.targets.all()} | {h.symbol for h in p.holdings.all()} | set(extra)


# ---------------- money moves (inside a transaction, on a locked portfolio) ----------------
def _txn(p, kind, amount, why="", symbol="", qty=None, price=None):
    PortfolioTxn.objects.create(portfolio=p, kind=kind, amount=round(amount, 2), why=why, symbol=symbol,
                                qty=None if qty is None else round(qty, 8), price=price)


def _deposit(p, amount, kind="deposit"):
    p.cash = round(p.cash + amount, 2)
    p.contributed = round(p.contributed + amount, 2)
    _txn(p, kind, amount, why=kind)


def _buy(p, sym, usd, q, why):
    usd = round(min(usd, p.cash), 2)
    if usd < 0.01:
        return 0.0
    qty = usd / (q["price"] * q["rate"])
    h, _ = PortfolioHolding.objects.get_or_create(portfolio=p, symbol=sym, defaults={"currency": q["currency"]})
    h.qty, h.cost = h.qty + qty, round(h.cost + usd, 2)
    h.save()
    p.cash = round(p.cash - usd, 2)
    _txn(p, "buy", -usd, why, sym, qty, q["price"])
    return usd


def _sell(p, h, qty, q, why):
    qty = min(qty, h.qty)
    if qty <= 0:
        return 0.0
    usd = round(qty * q["price"] * q["rate"], 2)
    part = h.cost * qty / h.qty if h.qty else 0
    p.realized = round(p.realized + usd - part, 2)
    p.cash = round(p.cash + usd, 2)
    h.qty, h.cost = h.qty - qty, round(h.cost - part, 2)
    if h.qty <= 1e-9:
        h.delete()
    else:
        h.save()
    _txn(p, "sell", usd, why, h.symbol, qty, q["price"])
    return usd


def _invest(p, amount, quotes, why):
    """Buy each target asset for its weight of amount (cash that stays is under a cent per asset)."""
    amount = min(amount, p.cash)
    spent = 0.0
    for t in p.targets.all():
        spent += _buy(p, t.symbol, amount * t.weight / 100, quotes[t.symbol], why)
    return spent


def _values(p, quotes):
    return {h.symbol: h.qty * quotes[h.symbol]["price"] * quotes[h.symbol]["rate"] for h in p.holdings.all()}


def plan(p, quotes):
    """The trades back to the target weights: sells first, then buys with what the sells and the cash give."""
    vals = _values(p, quotes)
    total = sum(vals.values()) + p.cash
    weights = {t.symbol: t.weight for t in p.targets.all()}
    sells, buys = [], []
    for sym in sorted(set(weights) | set(vals)):
        want = total * weights.get(sym, 0) / 100
        diff = want - vals.get(sym, 0)
        if abs(diff) < MIN_TRADE:
            continue
        q = quotes[sym]
        row = {"symbol": sym, "usd": round(abs(diff), 2), "qty": abs(diff) / (q["price"] * q["rate"]), "price": q["price"],
               "currency": q["currency"], "now": round(100 * vals.get(sym, 0) / total, 2) if total else 0,
               "target": weights.get(sym, 0)}
        (buys if diff > 0 else sells).append({**row, "side": "buy" if diff > 0 else "sell"})
    room = p.cash + sum(s["usd"] for s in sells)
    need = sum(b["usd"] for b in buys)
    if need > room > 0:                                  # rounding: never spend more than there is
        for b in buys:
            b["usd"] = round(b["usd"] * room / need, 2)
    return sells + buys


# ---------------- what the panel does ----------------
def _mine(user, uid):
    p = Portfolio.objects.filter(user=user, uid=uid).first() if uid else None
    if p is None:
        raise PortfolioError("No such portfolio")
    return p


def _locked(p):
    return Portfolio.objects.select_for_update().get(pk=p.pk)


def create(user, data):
    if Portfolio.objects.filter(user=user).count() >= MAX_PORTFOLIOS:
        raise PortfolioError(f"At most {MAX_PORTFOLIOS} portfolios: delete one first")
    name = str(data.get("name") or "").strip()[:60] or "My portfolio"
    targets = clean_targets(data.get("targets"))
    amount = _num(data.get("amount") or 0, "Amount")
    monthly, day = _num(data.get("monthly") or 0, "Monthly"), int(_num(data.get("monthly_day") or 1, "Day", 1, 28))
    bench = _symbol(data.get("benchmark") or "^GSPC")
    quotes = _quotes(targets) if amount else {}             # the network first, then the database
    today = timezone.localdate()
    with transaction.atomic():
        p = Portfolio.objects.create(user=user, name=name, benchmark=bench, monthly=monthly, monthly_day=day,
                                     last_monthly=today if monthly else None)
        PortfolioTarget.objects.bulk_create([PortfolioTarget(portfolio=p, symbol=s, weight=w) for s, w in targets.items()])
        if amount:
            _deposit(p, amount)
            _invest(p, amount, quotes, "invest")
        p.save()
        if amount:
            _snapshot(p, quotes, today)
    return p


def deposit(user, uid, amount, invest=True):
    """Put money in; invest it by the weights at once (or keep it as cash)."""
    p = _mine(user, uid)
    amount = _num(amount, "Amount", 0.01)
    quotes = _quotes(_needs(p)) if invest else None
    with transaction.atomic():
        p = _locked(p)
        _deposit(p, amount)
        if invest:
            _invest(p, amount, quotes, "invest")
        p.save()
        if quotes:
            _snapshot(p, quotes, timezone.localdate())
    return p


def invest_cash(user, uid):
    p = _mine(user, uid)
    if p.cash < 0.01:
        raise PortfolioError("No cash to invest")
    quotes = _quotes(_needs(p))
    with transaction.atomic():
        p = _locked(p)
        _invest(p, p.cash, quotes, "invest")
        p.save()
        _snapshot(p, quotes, timezone.localdate())
    return p


def rebalance(user, uid):
    """Sell what is over its weight, buy what is under (a symbol no longer in the targets is sold)."""
    p = _mine(user, uid)
    quotes = _quotes(_needs(p))
    with transaction.atomic():
        p = _locked(p)
        trades = plan(p, quotes)
        if not trades:
            raise PortfolioError("Nothing to rebalance: every asset is within a dollar of its weight")
        holdings = {h.symbol: h for h in p.holdings.all()}
        for t in trades:
            if t["side"] == "sell":
                h = holdings[t["symbol"]]
                _sell(p, h, h.qty if t["target"] == 0 else t["qty"], quotes[t["symbol"]], "rebalance")
        for t in trades:
            if t["side"] == "buy":
                _buy(p, t["symbol"], t["usd"], quotes[t["symbol"]], "rebalance")
        p.save()
        _snapshot(p, quotes, timezone.localdate())
    return p, trades


def settings_(user, uid, data):
    """Name, target weights (nothing is traded: rebalance to follow them), monthly amount and day, benchmark."""
    p = _mine(user, uid)
    if "name" in data:
        p.name = str(data.get("name") or "").strip()[:60] or p.name
    if "monthly" in data:
        m = _num(data.get("monthly") or 0, "Monthly")
        if m and not p.monthly:
            p.last_monthly = timezone.localdate()             # the first contribution is next month
        p.monthly = m
    if "monthly_day" in data:
        p.monthly_day = int(_num(data.get("monthly_day") or 1, "Day", 1, 28))
    if "benchmark" in data:
        p.benchmark = _symbol(data.get("benchmark") or "^GSPC")
    with transaction.atomic():
        if "targets" in data:
            targets = clean_targets(data.get("targets"))
            p.targets.all().delete()
            PortfolioTarget.objects.bulk_create([PortfolioTarget(portfolio=p, symbol=s, weight=w) for s, w in targets.items()])
        p.save()
    return p


def delete(user, uid):
    _mine(user, uid).delete()


# ---------------- reading it ----------------
def _snapshot(p, quotes, day):
    value = sum(_values(p, quotes).values()) + p.cash
    PortfolioSnapshot.objects.update_or_create(portfolio=p, day=day, defaults={"value": round(value, 2), "contributed": p.contributed})
    p.last_snapshot = day
    Portfolio.objects.filter(pk=p.pk).update(last_snapshot=day)


def row(p, quotes=None):
    """The portfolio with its holdings at the prices now (quotes: those of every symbol it needs)."""
    targets = {t.symbol: t.weight for t in p.targets.all()}
    holdings = list(p.holdings.all())
    out = {"uid": str(p.uid), "name": p.name, "cash": p.cash, "contributed": p.contributed, "realized": p.realized,
           "benchmark": p.benchmark, "monthly": p.monthly, "monthly_day": p.monthly_day, "error": p.error,
           "created": p.created.isoformat(), "targets": [{"symbol": s, "weight": w} for s, w in targets.items()]}
    if quotes is None:
        return out
    rows, held = [], 0.0
    for h in holdings:
        q = quotes[h.symbol]
        v = h.qty * q["price"] * q["rate"]
        held += v
        rows.append({"symbol": h.symbol, "name": q["name"], "qty": h.qty, "price": q["price"], "currency": q["currency"],
                     "value": round(v, 2), "cost": h.cost, "profit": round(v - h.cost, 2),
                     "profit_pct": round(100 * (v / h.cost - 1), 2) if h.cost else None, "target": targets.get(h.symbol, 0)})
    value = held + p.cash
    for r in rows:
        r["weight"] = round(100 * r["value"] / value, 2) if value else 0
        r["drift"] = round(r["weight"] - r["target"], 2)
    for s, w in targets.items():                                # a target not bought yet
        if s not in {r["symbol"] for r in rows}:
            rows.append({"symbol": s, "name": quotes[s]["name"] if s in quotes else s, "qty": 0, "price": quotes.get(s, {}).get("price"),
                         "currency": quotes.get(s, {}).get("currency", ""), "value": 0, "cost": 0, "profit": 0, "profit_pct": None,
                         "target": w, "weight": 0, "drift": -w})
    rows.sort(key=lambda r: -r["value"])
    profit = value - p.contributed
    out.update(holdings=rows, value=round(value, 2), invested=round(held, 2), profit=round(profit, 2),
               unrealized=round(sum(r["profit"] for r in rows), 2),
               return_pct=round(100 * profit / p.contributed, 2) if p.contributed else None,
               max_drift=max((abs(r["drift"]) for r in rows), default=0))
    return out


def listing(user):
    ps = list(Portfolio.objects.filter(user=user).prefetch_related("targets", "holdings"))
    need = set()
    for p in ps:
        need |= _needs(p)
    try:
        quotes, error = _quotes(need), ""
    except StockError as e:
        quotes, error = None, str(e)
    return {"portfolios": [row(p, quotes) for p in ps], "error": error, "max": MAX_PORTFOLIOS}


def detail(user, uid):
    """Everything about one portfolio: holdings, the rebalancing it needs, its value over time against the
    benchmark, and its transactions."""
    p = _mine(user, uid)
    quotes = _quotes(_needs(p, [p.benchmark]))
    out = row(p, quotes)
    out["plan"] = plan(p, {k: v for k, v in quotes.items()})
    snaps = [(s.day, s.value, s.contributed) for s in p.snapshots.all()]
    today = timezone.localdate()
    snaps = [x for x in snaps if x[0] != today] + [(today, out["value"], p.contributed)]
    deposits = [(timezone.localtime(t.at).date(), t.amount) for t in p.txns.filter(kind__in=("deposit", "monthly")).order_by("at")]
    out["history"] = [{"d": d.isoformat(), "v": round(v, 2), "c": round(c, 2)} for d, v, c in snaps]
    out["stats"] = stats([(d, v, c) for d, v, c in snaps], 365)
    out["bench"] = _bench(p.benchmark, deposits, snaps, quotes[p.benchmark]["price"])
    out["txns"] = [{"uid": str(t.uid), "at": t.at.isoformat(), "kind": t.kind, "symbol": t.symbol, "qty": t.qty, "price": t.price,
                    "amount": t.amount, "why": t.why} for t in p.txns.all()[:TXNS_SHOWN]]
    return out


def _closes(symbol, since):
    """[(date, close)] of symbol's daily (2 years) or weekly (10 years) bars, enough to reach since."""
    tf = "D1" if (timezone.localdate() - since).days < 700 else "W1"
    bars = markets.candles(symbol, tf)["bars"]
    return [(datetime.fromtimestamp(b["t"], dt_tz.utc).date(), b["c"]) for b in bars if b["c"]]


def _price_on(closes, day):
    i = bisect.bisect_right([d for d, _ in closes], day) - 1
    return closes[max(0, i)][1] if closes else None


def _bench(symbol, deposits, snaps, price_now):
    """The same money in the benchmark: each deposit buys it at that day's close."""
    if not deposits:
        return None
    try:
        closes = _closes(symbol, deposits[0][0])
    except StockError as e:
        return {"symbol": symbol, "error": str(e)}
    if not closes:
        return {"symbol": symbol, "error": "no history"}
    buys = [(d, a / _price_on(closes, d)) for d, a in deposits]
    line = []
    for day, _, c in snaps:
        units = sum(u for d, u in buys if d <= day)
        px = price_now if day == snaps[-1][0] else _price_on(closes, day)
        line.append((day, units * px, c))
    return {"symbol": symbol, "history": [{"d": d.isoformat(), "v": round(v, 2)} for d, v, _ in line], "value": round(line[-1][1], 2),
            "stats": stats(line, 365)}


def stats(points, per_year):
    """Return, volatility and worst drawdown of [(date, value, contributed)], money put in taken out: each
    step's return is (value - new money) / value before - 1, chained (a time-weighted return)."""
    if len(points) < 2:
        v, c = (points[0][1], points[0][2]) if points else (0, 0)
        return {"points": len(points), "profit": round(v - c, 2), "return_pct": round(100 * (v / c - 1), 2) if c else None,
                "twr_pct": None, "cagr_pct": None, "vol_pct": None, "max_dd_pct": None, "years": []}
    rets, idx, peak, dd = [], 1.0, 1.0, 0.0
    by_year = {}
    for (d0, v0, c0), (d1, v1, c1) in zip(points, points[1:]):
        r = ((v1 - (c1 - c0)) / v0 - 1) if v0 > 0 else 0.0
        rets.append(r)
        idx *= 1 + r
        peak = max(peak, idx)
        dd = max(dd, 1 - idx / peak)
        y = by_year.setdefault(d1.year, 1.0)
        by_year[d1.year] = y * (1 + r)
    m = sum(rets) / len(rets)
    sd = math.sqrt(sum((r - m) ** 2 for r in rets) / max(1, len(rets) - 1))
    span = max(1, (points[-1][0] - points[0][0]).days) / 365.25
    v, c = points[-1][1], points[-1][2]
    return {"points": len(points), "profit": round(v - c, 2), "return_pct": round(100 * (v / c - 1), 2) if c else None,
            "twr_pct": round(100 * (idx - 1), 2), "cagr_pct": round(100 * (idx ** (1 / span) - 1), 2) if span >= 1 else None,
            "vol_pct": round(100 * sd * math.sqrt(per_year), 2), "max_dd_pct": round(100 * dd, 2),
            "years": [{"y": y, "pct": round(100 * (g - 1), 2)} for y, g in sorted(by_year.items())]}


# ---------------- the backtest ----------------
def _weekly(symbol):
    bars = markets.candles(symbol, "W1")["bars"]
    out = {}
    for b in bars:
        d = datetime.fromtimestamp(b["t"], dt_tz.utc).date()
        out[d - timedelta(days=d.weekday())] = b["c"]           # the week's Monday: markets start their week differently
    return out


def backtest(data):
    """The weights replayed on weekly closes: {"series": [{d, v, b, c}], "mix": stats, "bench": stats, "from", "to"}."""
    targets = clean_targets(data.get("targets"))
    years = int(_num(data.get("years") or 5, "Years", 1, 10))
    amount = _num(data.get("amount") or 10_000, "Amount", 1)
    monthly = _num(data.get("monthly") or 0, "Monthly")
    rebal = data.get("rebalance") if data.get("rebalance") in REBALANCE else "yearly"
    bench = _symbol(data.get("benchmark") or "^GSPC")
    syms = list(targets)
    with ThreadPoolExecutor(max_workers=min(6, len(syms) + 1)) as pool:
        weekly = dict(zip(syms + [bench], pool.map(_weekly, syms + [bench])))
    since = timezone.localdate() - timedelta(days=round(years * 365.25))
    weeks = sorted(set.intersection(*(set(weekly[s]) for s in syms)))
    young = max(syms, key=lambda s: min(weekly[s]) if weekly[s] else date.max)
    weeks = [w for w in weeks if w >= since]
    if len(weeks) < 26:
        first = min(weekly[young]).isoformat() if weekly[young] else "-"
        raise PortfolioError(f"Not enough history together: {young} has prices only since {first}")
    bw = weekly[bench]
    bkeys = sorted(bw)

    def bench_px(w):
        i = bisect.bisect_right(bkeys, w) - 1
        return bw[bkeys[max(0, i)]] if bkeys else None

    units = {s: amount * targets[s] / 100 / weekly[s][weeks[0]] for s in syms}
    bunits = amount / bench_px(weeks[0]) if bench_px(weeks[0]) else 0
    put, series = amount, []
    for k, w in enumerate(weeks):
        px = {s: weekly[s][w] for s in syms}
        if k:
            prev = weeks[k - 1]
            if monthly and w.month != prev.month:                 # a new month: its contribution, by the weights
                for s in syms:
                    units[s] += monthly * targets[s] / 100 / px[s]
                if bench_px(w):
                    bunits += monthly / bench_px(w)
                put += monthly
            if (rebal == "yearly" and w.year != prev.year) or (rebal == "quarterly" and (w.month - 1) // 3 != (prev.month - 1) // 3):
                total = sum(units[s] * px[s] for s in syms)
                units = {s: total * targets[s] / 100 / px[s] for s in syms}
        v = sum(units[s] * px[s] for s in syms)
        b = bunits * (bench_px(w) or 0)
        series.append({"d": w.isoformat(), "v": round(v, 2), "b": round(b, 2), "c": round(put, 2)})
    pts = lambda key: [(date.fromisoformat(x["d"]), x[key], x["c"]) for x in series]      # noqa: E731
    return {"series": series, "mix": stats(pts("v"), 52), "bench": stats(pts("b"), 52), "benchmark": bench,
            "from": weeks[0].isoformat(), "to": weeks[-1].isoformat(), "rebalance": rebal, "put": round(put, 2)}


# ---------------- by itself (the bots' thread) ----------------
def run_due(now=None):
    """Each portfolio's monthly contribution on its day, and its value once a day."""
    today = timezone.localdate(now) if now else timezone.localdate()
    for p in Portfolio.objects.all():
        monthly_due = p.monthly > 0 and today.day >= p.monthly_day and (
            p.last_monthly is None or (p.last_monthly.year, p.last_monthly.month) != (today.year, today.month))
        if not monthly_due and p.last_snapshot == today:
            continue
        try:
            quotes = _quotes(_needs(p))
            with transaction.atomic():
                p = _locked(p)
                if monthly_due:
                    _deposit(p, p.monthly, "monthly")
                    _invest(p, p.monthly, quotes, "monthly")
                    p.last_monthly = today
                p.error = ""
                p.save()
                if p.holdings.exists() or p.cash:
                    _snapshot(p, quotes, today)
                else:
                    Portfolio.objects.filter(pk=p.pk).update(last_snapshot=today)
        except (StockError, PortfolioError) as e:
            Portfolio.objects.filter(pk=p.pk).update(error=str(e)[:200])
