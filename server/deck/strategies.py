"""Strategies drawn on a Markets chart, traded by the manager on the paper account.

A strategy has an entry line and, if you like, a stop loss and a take profit line. Each line is a price level,
or a trendline through two points of the chart: {"kind": "line", "a": {"t", "p"}, "b": {"t", "p"}}. A trendline
is straight on the chart, whose bars are evenly spaced (nights and weekends left out), so its price at a bar
comes from the bars' positions, not from the clock: index_of() places a time among the bars of the strategy's
timeframe, value_at() reads the line there. The chart (static/deck/market_studio.js) and its backtest use the
same rule.

  Buy,  breakout: the price crosses the entry line upwards.     Sell, breakout: downwards.
  Buy,  pullback: the price comes down to the entry line.        Sell, pullback: it rises to it.

A cross is between two checks (last_price, then the price now), so a strategy never trades on the price it
was drawn at. The trade opens on the paper account (via "strategy") with the stop loss and take profit at the
lines' prices of that moment; a trendline's stop or take follows the line at each check. The paper account
closes the trade at them (paper._check_exits); the strategy then says so, waits for its next entry (repeat)
or is done. Every entry and exit is a StrategyEvent: the panel shows a window, the deck a message.

The manager checks every TICK of the bots' thread (deck/bot.py), with the panel closed too. Paper money only.
"""
import bisect
import logging
import re

from django.utils import timezone

from . import markets, paper
from .models import PaperTrade, Strategy, StrategyEvent
from .stocks import StockError

log = logging.getLogger(__name__)

TF_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400,
              "W1": 604800, "MN": 2592000}
MAX_STRATEGIES = 50                     # per login
EVENTS_KEPT = 200


class StrategyError(Exception):
    pass


# ---------------- the geometry: where a line is at a bar ----------------
def index_of(times, t, tf_s):
    """The position of time t among bars at `times` (sorted), as a fractional bar index: between two bars it
    is in proportion, before the first or after the last it counts whole timeframes."""
    n = len(times)
    if not n:
        return 0.0
    if t <= times[0]:
        return (t - times[0]) / tf_s
    if t >= times[-1]:
        return n - 1 + (t - times[-1]) / tf_s
    i = bisect.bisect_right(times, t) - 1
    span = times[i + 1] - times[i]
    return i + ((t - times[i]) / span if span else 0)


def value_at(line, times, i, tf_s):
    """The line's price at bar index i (None: no line)."""
    if not line:
        return None
    if line["kind"] == "level":
        return line["price"]
    ia, ib = index_of(times, line["a"]["t"], tf_s), index_of(times, line["b"]["t"], tf_s)
    if ia == ib:
        return line["b"]["p"]
    return line["a"]["p"] + (line["b"]["p"] - line["a"]["p"]) * (i - ia) / (ib - ia)


def crossed(side, trigger, before, now, level):
    """Did the price go from `before` to `now` through `level` the way this entry waits for?"""
    if before is None or now is None or level is None:
        return False
    up = before < level <= now
    down = before > level >= now
    if trigger == "pullback":
        return down if side > 0 else up
    return up if side > 0 else down


# ---------------- what the panel sends ----------------
def _num(v, name):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise StrategyError(f"{name}: enter a number")
    if not (x == x) or abs(x) > 1e12:
        raise StrategyError(f"{name}: enter a number")
    return x


def _line(d, name, required=False):
    if not d:
        if required:
            raise StrategyError(f"Draw the {name} line")
        return None
    kind = d.get("kind")
    if kind == "level":
        p = _num(d.get("price"), name)
        if p <= 0:
            raise StrategyError(f"{name}: the price must be above 0")
        return {"kind": "level", "price": p}
    if kind == "line":
        a, b = d.get("a") or {}, d.get("b") or {}
        pts = [{"t": int(_num(x.get("t"), name)), "p": _num(x.get("p"), name)} for x in (a, b)]
        if pts[0]["t"] == pts[1]["t"]:
            raise StrategyError(f"{name}: a trendline needs two points at different times")
        if min(p["p"] for p in pts) <= 0:
            raise StrategyError(f"{name}: the price must be above 0")
        pts.sort(key=lambda p: p["t"])
        return {"kind": "line", "a": pts[0], "b": pts[1]}
    raise StrategyError(f"{name}: a level or a trendline")


def clean(data):
    symbol = str(data.get("symbol") or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9.^=\-]{1,20}", symbol):
        raise StrategyError("Choose a symbol")
    tf = str(data.get("tf") or "H1")
    if tf not in TF_SECONDS:
        raise StrategyError("Unknown timeframe")
    side = 1 if int(_num(data.get("side", 1), "Side")) > 0 else -1
    trigger = data.get("trigger") if data.get("trigger") in ("breakout", "pullback") else "breakout"
    qty = _num(data.get("qty", 1), "Volume")
    if qty <= 0 or qty > 1e9:
        raise StrategyError("Enter a volume")
    return {"name": str(data.get("name") or "").strip()[:60], "symbol": symbol, "tf": tf, "side": side,
            "trigger": trigger, "qty": qty, "repeat": bool(data.get("repeat")),
            "entry": _line(data.get("entry"), "entry", True), "stop": _line(data.get("stop"), "stop loss"),
            "take": _line(data.get("take"), "take profit")}


def create(user, data):
    if Strategy.objects.filter(user=user).count() >= MAX_STRATEGIES:
        raise StrategyError(f"At most {MAX_STRATEGIES} strategies: delete one first")
    return Strategy.objects.create(user=user, **clean(data))


def update(user, uid, data):
    s = _mine(user, uid)
    if s.state == "open" and any(k in data for k in ("symbol", "tf", "side", "entry", "qty")):
        raise StrategyError("It is in a trade: only its stop loss, take profit and name can change now")
    if "on" in data and set(data) == {"on"}:                        # just on / off
        s.on = bool(data["on"])
        if s.on and s.state in ("off", "done"):
            s.state, s.last_price = "waiting", None
        elif not s.on and s.state == "waiting":
            s.state = "off"
        s.save(update_fields=["on", "state", "last_price"])
        return s
    fields = clean({**_row_input(s), **data})
    for k, v in fields.items():
        setattr(s, k, v)
    if s.state != "open":
        s.state, s.last_price, s.error = ("waiting" if s.on else "off"), None, ""
    s.save()
    return s


def delete(user, uid):
    _mine(user, uid).delete()


def _mine(user, uid):
    s = Strategy.objects.filter(user=user, uid=uid).first() if uid else None
    if s is None:
        raise StrategyError("No such strategy")
    return s


def _row_input(s):
    return {"name": s.name, "symbol": s.symbol, "tf": s.tf, "side": s.side, "trigger": s.trigger, "qty": s.qty,
            "repeat": s.repeat, "entry": s.entry, "stop": s.stop, "take": s.take}


def row(s):
    return {**_row_input(s), "uid": str(s.uid), "on": s.on, "state": s.state, "trade_id": s.trade_id,
            "last_price": s.last_price, "error": s.error,
            "last_check": s.last_check.isoformat() if s.last_check else None, "created": s.created.isoformat()}


def event_row(e):
    return {"id": e.id, "uid": str(e.strategy.uid), "name": e.strategy.name or e.strategy.symbol,
            "symbol": e.strategy.symbol, "side": e.strategy.side, "kind": e.kind, "price": e.price,
            "profit": e.profit, "text": e.text, "at": e.at.isoformat(), "seen": e.seen}


def listing(user):
    events = StrategyEvent.objects.filter(strategy__user=user).select_related("strategy")[:50]
    return {"strategies": [row(s) for s in Strategy.objects.filter(user=user)],
            "events": [event_row(e) for e in events]}


def mark_seen(user, ids):
    """The panel showed these events' windows (the first tab that got them)."""
    return StrategyEvent.objects.filter(strategy__user=user, id__in=[int(i) for i in ids or []],
                                        seen=False).update(seen=True)


# ---------------- watching the price ----------------
def _event(s, kind, text, price=None, profit=None):
    StrategyEvent.objects.create(strategy=s, kind=kind, text=text[:200], price=price, profit=profit)
    old = StrategyEvent.objects.filter(strategy__user=s.user).values_list("pk", flat=True)[EVENTS_KEPT:]
    StrategyEvent.objects.filter(pk__in=list(old)).delete()
    if kind in ("entry", "exit"):
        _tell_deck(text, "b" if (s.side > 0) == (kind == "entry") else "s")


def _tell_deck(text, color):
    """A short message on the deck's top bar (it waits there while the clock or a full-screen view shows)."""
    from .board import BoardClient, BoardError
    from .models import Device
    device = Device.objects.first()
    if device is None:
        return
    try:
        BoardClient(device).notify(text, color)
    except BoardError:
        pass                                       # the deck is off: the panel still has the window


def _fmt(p):
    return f"{p:,.6f}".rstrip("0").rstrip(".") if p is not None else "-"


def _sides_ok(side, price, sl, tp):
    """The stop loss and take profit that are on the right side of the price (paper.order refuses others)."""
    if sl is not None and ((side > 0 and sl >= price) or (side < 0 and sl <= price)):
        sl = None
    if tp is not None and ((side > 0 and tp <= price) or (side < 0 and tp >= price)):
        tp = None
    return sl, tp


def check(s, now=None):
    """One look at a strategy: its entry while it waits, its trade while it is in one."""
    now = now or timezone.now()
    data = markets.candles(s.symbol, s.tf)                    # cached a few seconds; the forming bar ends at the price
    bars, price = data["bars"], data.get("price")
    if not bars or price is None:
        raise StockError(f"{s.symbol}: no price right now")
    times, tf_s = [b["t"] for b in bars], TF_SECONDS[s.tf]
    i = len(bars) - 1                                          # the bar forming now
    sl, tp = value_at(s.stop, times, i, tf_s), value_at(s.take, times, i, tf_s)
    label = s.name or f"{s.symbol} {'buy' if s.side > 0 else 'sell'}"

    if s.state == "waiting":
        level = value_at(s.entry, times, i, tf_s)
        if crossed(s.side, s.trigger, s.last_price, price, level):
            sl, tp = _sides_ok(s.side, price, sl, tp)
            try:
                t = paper.order(s.user, s.symbol, s.side, s.qty, sl, tp, via="strategy")
            except paper.TradeError as e:
                s.state = "waiting" if s.repeat else "done"
                _event(s, "error", f"{label}: its entry was reached but the order was refused: {e}", price)
            else:
                s.state, s.trade_id = "open", t.id
                _event(s, "entry", f"{label}: {'bought' if s.side > 0 else 'sold'} {s.qty:g} {s.symbol} at "
                       f"{_fmt(t.entry)}" + (f", S/L {_fmt(sl)}" if sl else "") + (f", T/P {_fmt(tp)}" if tp else ""),
                       t.entry)
    elif s.state == "open":
        paper.summary(s.user)                                  # the paper account closes it at its S/L or T/P
        t = PaperTrade.objects.filter(pk=s.trade_id).first()
        if t is None or t.closed:
            why = t.why if t else "Gone"
            _event(s, "exit", f"{label}: closed ({why.lower()}) at {_fmt(t.exit if t else None)}, "
                   f"profit {t.profit:+,.2f} USD" if t else f"{label}: its trade is gone", t.exit if t else None,
                   t.profit if t else None)
            s.trade_id = None
            s.state = "waiting" if s.repeat and s.on else "done"
        else:                                                   # a trendline's stop / take follows its line
            new_sl, new_tp = _sides_ok(t.side, price, sl, tp)
            changed = {}
            if s.stop and s.stop["kind"] == "line" and new_sl is not None and new_sl != t.sl:
                changed["sl"] = round(new_sl, 6)
            if s.take and s.take["kind"] == "line" and new_tp is not None and new_tp != t.tp:
                changed["tp"] = round(new_tp, 6)
            if changed:
                PaperTrade.objects.filter(pk=t.pk, closed__isnull=True).update(**changed)
    s.last_price = price if s.state in ("waiting", "open") else None      # the next cross starts from here
    s.last_check, s.error = now, ""
    s.save(update_fields=["state", "trade_id", "last_price", "last_check", "error"])


def run_due(now=None):
    """Check every strategy that is on and waiting or in a trade (the bots' thread, every TICK)."""
    now = now or timezone.now()
    for s in Strategy.objects.filter(on=True, state__in=("waiting", "open")).select_related("user"):
        try:
            check(s, now)                                       # paper.order keeps its own transaction
        except Exception as e:                                  # noqa: BLE001  (shown in the panel, tried again)
            if not isinstance(e, StockError):
                log.exception("strategy %s", s.uid)
            Strategy.objects.filter(pk=s.pk).update(error=(str(e) or e.__class__.__name__)[:200], last_check=now)
