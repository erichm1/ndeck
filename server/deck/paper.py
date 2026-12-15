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
import uuid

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
    t.exit, t.closed, t.why, t.close_uid = price, timezone.now(), why, uuid.uuid4()   # the closing's own UUID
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


def _cents(x):
    return int(round((x or 0) * 100))


def _cents_sum(values):
    return sum(_cents(v) for v in values) / 100


def _cost(t):
    """What a trade cost when it opened, in US cents: rounded once, so every sum of costs agrees."""
    return _cents(t.entry * t.qty * t.fx_entry)


def _margin_by_symbol(open_trades):
    """symbol -> what its open trades hold, in US dollars (the margin is their sum). Whole cents are
    added, so the order of the trades cannot move a sum by a cent."""
    out = {}
    for t in open_trades:
        out[t.symbol] = out.get(t.symbol, 0) + _cost(t)
    return {k: v / 100 for k, v in out.items()}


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
    margin = _cents_sum(_margin_by_symbol(open_trades).values())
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
    if markets.is_spread(symbol):
        raise TradeError("A spread can't be traded: trade the symbols in it")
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


# ---------------- the wallet: what the account holds, by asset, and each asset's buys and sells ----------------
CLASSES = [("stock", "Stocks and funds"), ("crypto", "Crypto"), ("currency", "Currencies"),
           ("commodity", "Commodities"), ("index", "Indexes")]
CRYPTO_QUOTES = ("-USD", "-EUR", "-BRL", "-GBP", "-USDT", "-BTC")


def asset_class(symbol):
    """stock, crypto, currency, commodity or index, from the Yahoo symbol's shape."""
    s = symbol.upper()
    if s.startswith("^"):
        return "index"
    if s.endswith("=X"):
        return "currency"
    if s.endswith("=F"):
        return "commodity"
    if s.endswith(CRYPTO_QUOTES):
        return "crypto"
    return "stock"


def _events(t):
    """A trade's transactions: the opening (a buy, or a sell for a short), and the closing when it is
    closed. Each one has its own UUID; "trade" is the UUID of the trade both belong to."""
    trade = str(t.uid)
    out = [{"uid": trade, "trade": trade, "t": int(t.opened.timestamp()), "at": t.opened.timestamp(),
            "act": "Buy" if t.side > 0 else "Sell", "open": True,
            "qty": t.qty, "price": t.entry, "usd": _cost(t) / 100, "via": t.via}]
    if t.closed:
        out.append({"uid": str(t.close_uid) if t.close_uid else None, "trade": trade,
                    "t": int(t.closed.timestamp()), "at": t.closed.timestamp(),
                    "act": "Sell" if t.side > 0 else "Buy", "open": False,
                    "qty": t.qty, "price": t.exit, "profit": t.profit, "why": t.why, "via": t.via,
                    "usd": (_cost(t) + _cents(t.profit)) / 100})     # what came back to the cash
    return out


def _prices(symbols):
    """symbol -> price now, for assets no longer held too (20 per request, as Market Watch)."""
    out = {}
    symbols = sorted(set(symbols))
    for i in range(0, len(symbols), markets.MAX_WATCH):
        for s, q in _quotes(symbols[i:i + markets.MAX_WATCH]).items():
            out[s] = q["price"]
    return out


def _total(items, key):
    return _cents_sum(x[key] for x in items)


def wallet(user):
    """The account as a wallet: cash, each asset held or traded before (cost, value, open and realised
    profit), every buy and sell with its UUID, and the money put in. The numbers add up:
    money put in + realised + open profit = total value = cash + invested."""
    s = summary(user)                               # closes what a stop loss / take profit says first
    acc = account_of(user)
    trades = list(acc.trades.all().order_by("opened"))
    open_by = {}
    for r in s["open"]:
        open_by.setdefault(r["symbol"], []).append(r)
    prices = {k: v["price"] for k, v in s["prices"].items()}
    try:
        prices.update(_prices({t.symbol for t in trades} - set(prices)))
    except StockError:
        pass
    assets = {}
    for t in trades:
        a = assets.setdefault(t.symbol, {"symbol": t.symbol, "class": asset_class(t.symbol), "cur": t.currency,
                                         "events": [], "realized": 0.0, "trades": 0, "won": 0, "closed": 0,
                                         "bought": 0.0, "sold": 0.0})
        for e in _events(t):
            a["events"].append(e)
            a["bought" if e["act"] == "Buy" else "sold"] += e["qty"]
        a["trades"] += 1
        if t.closed:
            a["closed"] += 1
            a["realized"] += t.profit or 0
            a["won"] += 1 if (t.profit or 0) > 0 else 0
    costs = _margin_by_symbol([x for x in trades if not x.closed])
    for sym, a in assets.items():
        rows = open_by.get(sym, [])
        held = [x for x in trades if x.symbol == sym and not x.closed]
        net = sum(x.side * x.qty for x in held)
        cost = costs.get(sym, 0.0)                                  # what the open trades hold (USD, to the cent)
        profit = _cents_sum(r["profit"] for r in rows)
        priced = all(r["profit"] is not None for r in rows)          # no open trades: nothing to price
        same = [x for x in held if (x.side > 0) == (net > 0)] if net else held
        vol = sum(x.qty for x in same)
        a.update(net=round(net, 6), open_trades=len(held), avg=sum(x.entry * x.qty for x in same) / vol if vol else None,
                 price=prices.get(sym), cost=cost, value=(_cents(cost) + _cents(profit)) / 100,
                 profit=round(profit, 2) if priced else None,
                 profit_pct=round(profit / cost * 100, 2) if priced and cost else None,
                 realized=_cents_sum(t.profit for t in trades if t.symbol == sym and t.closed),
                 bought=round(a["bought"], 6), sold=round(a["sold"], 6),
                 avg_all=(sum(x.entry * x.qty for x in trades if x.symbol == sym)
                          / (sum(x.qty for x in trades if x.symbol == sym) or 1)),        # of every trade, open or closed
                 put_in=sum(_cost(x) for x in trades if x.symbol == sym) / 100,           # every trade's cost
                 got_back=sum(_cost(x) + _cents(x.profit) for x in trades if x.symbol == sym and x.closed) / 100)
        a["total"] = (_cents(a["realized"]) + _cents(a["profit"])) / 100   # everything this asset made or lost
        a["events"].sort(key=lambda e: e.pop("at"), reverse=True)      # the exact time: several can share a second
    cash = (_cents(s["balance"]) - _cents(s["margin"])) / 100     # the margin is the assets' costs, to the cent
    classes = []
    for k, n in CLASSES:
        mine = sorted((a for a in assets.values() if a["class"] == k),
                      key=lambda a: (-(a["open_trades"] > 0), -a["value"], a["symbol"]))
        classes.append({"k": k, "name": n, "assets": mine, "value": _total(mine, "value"), "cost": _total(mine, "cost"),
                        "profit": _total(mine, "profit"), "realized": _total(mine, "realized"), "total": _total(mine, "total"),
                        "put_in": _total(mine, "put_in"), "got_back": _total(mine, "got_back")})
    realized = _cents_sum(t.profit for t in trades if t.closed)
    invested = _total(classes, "value")                         # the assets' values, to the cent
    equity = (_cents(cash) + _cents(invested)) / 100
    floating = _total(classes, "profit")
    result = (_cents(equity) - _cents(s["deposited"])) / 100
    check = {"deposited": s["deposited"], "realized": realized, "floating": floating, "equity": equity,
             "cash": cash, "invested": invested, "assets_value": invested, "assets_total": _total(classes, "total")}
    check["ok"] = (_cents(s["deposited"]) + _cents(realized) + _cents(floating) == _cents(equity)   # in whole cents
                   and _cents(check["assets_total"]) == _cents(result)
                   and all(a["profit"] is not None for c in classes for a in c["assets"]))
    deposits = [{"uid": str(d.uid), "t": int(d.at.timestamp()), "amount": d.amount, "kind": d.kind} for d in acc.deposits.all()]
    return {"currency": CURRENCY, "equity": equity, "cash": cash, "balance": s["balance"], "invested": invested,
            "deposited": s["deposited"], "result": result,
            "result_pct": round(result / s["deposited"] * 100, 2) if s["deposited"] else None,
            "floating": floating, "realized": realized, "check": check,
            "classes": classes, "deposits": deposits}


# ---------------- notices: NUI.os's bell and its toasts ----------------
NOTICES = 50
BY = {"bot": "bot", "strategy": "strategy", "panel": "you", "deck": "you"}


def notices(user, since=None, limit=NOTICES):
    """Every buy and sell opened, and every trade closed, on the account, newest first: by the bot, by you (the
    panel or the deck) or by a strategy. since: only what happened after that time (epoch seconds)."""
    from datetime import datetime, timezone as tz
    qs = account_of(user).trades.all()
    after = datetime.fromtimestamp(float(since), tz=tz.utc) if since else None
    opened = qs.filter(opened__gt=after) if after else qs
    closed = qs.filter(closed__isnull=False).exclude(why="Reset")       # a reset closes everything: one toast is enough
    if after:
        closed = closed.filter(closed__gt=after)
    out = []
    for t in opened.order_by("-opened", "-id")[:limit]:
        out.append({"id": f"o-{t.uid}", "at": t.opened.timestamp(), "act": "buy" if t.side > 0 else "sell",
                    "symbol": t.symbol, "qty": t.qty, "price": t.entry, "currency": t.currency,
                    "by": BY.get(t.via, "you"), "via": t.via})
    for t in closed.order_by("-closed", "-id")[:limit]:
        out.append({"id": f"c-{t.uid}", "at": t.closed.timestamp(), "act": "close", "side": t.side,
                    "symbol": t.symbol, "qty": t.qty, "price": t.exit, "currency": t.currency,
                    "profit": t.profit, "why": t.why, "by": BY.get(t.via, "you"), "via": t.via})
    out.sort(key=lambda e: e["at"], reverse=True)
    return {"notices": out[:limit], "now": timezone.now().timestamp()}
