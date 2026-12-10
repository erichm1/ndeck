"""The Markets paper account: practice trading with play money, kept by the manager, one per login, so
the web panel and the deck trade the same account.

The account is in US dollars, like a broker's cash account without leverage:
  balance      money put in + the profit of the closed trades
  floating     the open trades' profit at the price now
  equity       balance + floating (what the account is worth now)
  margin       what the open trades hold: price x volume at entry (100 %: no leverage)
  free margin  equity - margin: what a new trade can use
  margin level equity / margin, in %
A trade in another currency (PETR4.SA in reais, a London share in pence) is converted at the
exchange rate of the moment. An order bigger than the free margin is refused. When the margin
level falls under STOP_OUT_PCT, the losing trades are closed, worst first ("Stop out").
A stop loss or take profit closes its trade when the price reaches it: checked each time the
account is read (the panel and the deck read it every few seconds while they show it).
Prices: deck/markets.py (Yahoo Finance, a few seconds old).
"""
import math

from django.db import transaction
from django.utils import timezone

from . import markets
from .models import PaperAccount, PaperDeposit, PaperTrade
from .stocks import StockError

CURRENCY = "USD"
STOP_OUT_PCT = 50
MAX_DEPOSIT = 1_000_000_000
MAX_TRADES = 50                     # open at once
HISTORY = 100
SUBUNITS = {"GBp": ("GBP", 100), "GBX": ("GBP", 100), "ZAc": ("ZAR", 100), "ILA": ("ILS", 100)}   # quoted in cents


class TradeError(Exception):
    pass


def account_of(user):
    acc, made = PaperAccount.objects.get_or_create(user=user)
    if made:
        PaperDeposit.objects.create(account=acc, amount=acc.deposited, kind="start")
    return acc


def fx(currency):
    """US dollars per unit of currency (1 for dollars)."""
    cur = currency or CURRENCY
    div = 1
    if cur in SUBUNITS:
        cur, div = SUBUNITS[cur]
    cur = cur.upper()
    if cur == CURRENCY:
        return 1 / div
    try:
        return markets.day_quote(f"{cur}USD=X")["price"] / div
    except StockError:
        try:
            return 1 / markets.day_quote(f"USD{cur}=X")["price"] / div
        except (StockError, ZeroDivisionError):
            raise TradeError(f"No exchange rate for {cur}")


def _quotes(symbols):
    """symbol -> its latest quote (price, currency); a symbol without a price is left out."""
    return {q["symbol"].upper(): q for q in markets.watch(sorted(set(symbols))) if not q.get("error")}


def _profit(t, price, rate):
    return (price - t.entry) * t.side * t.qty * rate


def _close(acc, t, price, rate, why):
    t.exit, t.closed, t.why = price, timezone.now(), why
    t.profit = round(_profit(t, price, rate), 2)
    t.save()
    acc.balance = round(acc.balance + t.profit, 2)


def _check_exits(acc, open_trades, quotes, rates):
    """Stop loss and take profit at the price now; then the stop out. Returns the trades still open."""
    still = []
    for t in open_trades:
        q = quotes.get(t.symbol)
        if not q:
            still.append(t)
            continue
        p = q["price"]
        hit = None
        if t.side > 0:
            hit = ("Stop loss", t.sl) if t.sl and p <= t.sl else ("Take profit", t.tp) if t.tp and p >= t.tp else None
        else:
            hit = ("Stop loss", t.sl) if t.sl and p >= t.sl else ("Take profit", t.tp) if t.tp and p <= t.tp else None
        if hit:
            _close(acc, t, hit[1], rates[t.symbol], hit[0])
        else:
            still.append(t)
    while still:                                    # stop out: margin level under STOP_OUT_PCT
        margin = sum(t.entry * t.qty * t.fx_entry for t in still)
        floating = sum(_profit(t, quotes[t.symbol]["price"], rates[t.symbol]) for t in still if t.symbol in quotes)
        if not margin or (acc.balance + floating) / margin * 100 >= STOP_OUT_PCT:
            break
        worst = min((t for t in still if t.symbol in quotes),
                    key=lambda t: _profit(t, quotes[t.symbol]["price"], rates[t.symbol]), default=None)
        if worst is None:
            break
        _close(acc, worst, quotes[worst.symbol]["price"], rates[worst.symbol], "Stop out")
        still.remove(worst)
    return still


def _row(t, quote=None, rate=None):
    out = {"id": t.id, "symbol": t.symbol, "side": t.side, "qty": t.qty, "entry": t.entry, "sl": t.sl, "tp": t.tp,
           "cur": t.currency, "t": int(t.opened.timestamp()), "via": t.via}
    if t.closed:
        out.update(exit=t.exit, profit=t.profit, why=t.why, closed=int(t.closed.timestamp()))
    elif quote:
        out.update(price=quote["price"], profit=round(_profit(t, quote["price"], rate), 2))
    else:
        out.update(price=None, profit=None)
    return out


def summary(user, symbol=None):
    """The account now: money, open trades valued at the price now, the last closed ones.
    Closes what a stop loss, take profit or the stop out says to first."""
    with transaction.atomic():
        acc = PaperAccount.objects.select_for_update().get(pk=account_of(user).pk)
        open_trades = list(acc.trades.filter(closed__isnull=True))
        quotes = _quotes([t.symbol for t in open_trades] + ([symbol] if symbol else []))
        rates = {}
        for s, q in quotes.items():
            try:
                rates[s] = fx(q.get("currency"))
            except TradeError:
                pass
        quotes = {s: q for s, q in quotes.items() if s in rates}
        before = acc.balance
        open_trades = _check_exits(acc, open_trades, quotes, rates)
        if acc.balance != before:
            acc.save(update_fields=["balance"])
    rows = [_row(t, quotes.get(t.symbol), rates.get(t.symbol)) for t in open_trades]
    floating = round(sum(r["profit"] or 0 for r in rows), 2)
    margin = round(sum(t.entry * t.qty * t.fx_entry for t in open_trades), 2)
    equity = round(acc.balance + floating, 2)
    closed = list(acc.trades.filter(closed__isnull=False).order_by("-closed")[:HISTORY])
    done = acc.trades.filter(closed__isnull=False)
    won = done.filter(profit__gt=0).count()
    return {"currency": CURRENCY, "balance": round(acc.balance, 2), "deposited": round(acc.deposited, 2),
            "floating": floating, "equity": equity, "margin": margin, "free": round(equity - margin, 2),
            "level": round(equity / margin * 100, 1) if margin else None, "stop_out": STOP_OUT_PCT,
            "result": round(equity - acc.deposited, 2),
            "open": rows, "history": [_row(t) for t in closed], "won": won, "closed_count": done.count(),
            "prices": {s: {"price": q["price"], "cur": q.get("currency", ""), "fx": rates[s]} for s, q in quotes.items()}}


def _number(v, name, allow_none=False):
    if v in (None, "") and allow_none:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise TradeError(f"{name} must be a number")
    if not math.isfinite(f):
        raise TradeError(f"{name} must be a number")
    return f


def order(user, symbol, side, qty, sl=None, tp=None, via="panel"):
    """Buy (side 1) or sell (side -1) qty of symbol at the price now. Checked: the volume, the stop
    loss / take profit on the right side of the price, and the free margin."""
    symbol = (symbol or "").strip().upper()
    side = 1 if int(_number(side, "side")) > 0 else -1
    qty = _number(qty, "Volume")
    sl, tp = _number(sl, "Stop loss", True) or None, _number(tp, "Take profit", True) or None
    if not symbol:
        raise TradeError("Choose a symbol")
    if qty <= 0 or qty > 1e9:
        raise TradeError("Enter a volume")
    q = markets.day_quote(symbol)                     # StockError: unknown symbol / no price
    price, rate = q["price"], fx(q.get("currency"))
    if side > 0 and ((sl and sl >= price) or (tp and tp <= price)):
        raise TradeError("A buy needs its stop loss below the price and its take profit above it")
    if side < 0 and ((sl and sl <= price) or (tp and tp >= price)):
        raise TradeError("A sell needs its stop loss above the price and its take profit below it")
    acc = summary(user)
    need = round(price * qty * rate, 2)
    if len(acc["open"]) >= MAX_TRADES:
        raise TradeError(f"At most {MAX_TRADES} open trades")
    if need > acc["free"]:
        raise TradeError(f"Not enough free margin: this order needs {need:,.2f} USD, {max(0, acc['free']):,.2f} USD is free")
    with transaction.atomic():
        a = PaperAccount.objects.select_for_update().get(user=user)
        t = PaperTrade.objects.create(account=a, symbol=q["symbol"].upper(), side=side, qty=qty, entry=price, sl=sl,
                                      tp=tp, currency=q.get("currency") or CURRENCY, fx_entry=rate, via=via)
    return t


def close(user, trade_id=None, symbol=None, why="Closed"):
    """Exit one trade (trade_id), every trade of a symbol, or every trade, at the price now.
    Returns the profit made."""
    acc = account_of(user)
    qs = acc.trades.filter(closed__isnull=True)
    if trade_id is not None:
        qs = qs.filter(pk=trade_id)
    if symbol:
        qs = qs.filter(symbol=symbol.strip().upper())
    trades = list(qs)
    if not trades:
        raise TradeError("No such open trade")
    quotes = _quotes([t.symbol for t in trades])
    total = 0.0
    with transaction.atomic():
        a = PaperAccount.objects.select_for_update().get(pk=acc.pk)
        for t in trades:
            q = quotes.get(t.symbol)
            if not q:
                raise TradeError(f"{t.symbol}: no price right now, try again")
            _close(a, t, q["price"], fx(q.get("currency")), why)
            total += t.profit
        a.save(update_fields=["balance"])
    return round(total, 2)


def deposit(user, amount):
    """Put test money in (admins only: the views check)."""
    amount = _number(amount, "Amount")
    if amount <= 0 or amount > MAX_DEPOSIT:
        raise TradeError(f"Deposit between 0.01 and {MAX_DEPOSIT:,} USD")
    with transaction.atomic():
        acc = PaperAccount.objects.select_for_update().get(pk=account_of(user).pk)
        acc.balance = round(acc.balance + amount, 2)
        acc.deposited = round(acc.deposited + amount, 2)
        acc.save(update_fields=["balance", "deposited"])
        PaperDeposit.objects.create(account=acc, amount=amount, kind="deposit")
    return acc


def reset(user, amount=PaperAccount.START):
    """Start again: the open trades are closed (no profit counted), the history cleared, amount put in."""
    amount = _number(amount, "Amount")
    if amount <= 0 or amount > MAX_DEPOSIT:
        raise TradeError(f"Deposit between 0.01 and {MAX_DEPOSIT:,} USD")
    with transaction.atomic():
        acc = PaperAccount.objects.select_for_update().get(pk=account_of(user).pk)
        acc.trades.all().delete()
        acc.deposits.all().delete()
        acc.balance = acc.deposited = round(amount, 2)
        acc.save(update_fields=["balance", "deposited"])
        PaperDeposit.objects.create(account=acc, amount=amount, kind="reset")
    return acc


def position(user, symbol):
    """The deck's view of one symbol: the net volume (+ long, - short), the average entry and the profit now."""
    s = summary(user, symbol)
    mine = [r for r in s["open"] if r["symbol"] == symbol.upper()]
    net = sum(r["side"] * r["qty"] for r in mine)
    side_trades = [r for r in mine if (r["side"] > 0) == (net > 0)] if net else mine
    vol = sum(r["qty"] for r in side_trades)
    entry = sum(r["entry"] * r["qty"] for r in side_trades) / vol if vol else 0
    return {"net": net, "entry": entry, "profit": round(sum(r["profit"] or 0 for r in mine), 2), "n": len(mine), "acc": s}
