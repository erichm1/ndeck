"""The paper account's API (deck/paper.py).

Web panel: /api/trading/account/, wallet/, alerts/, bot/, order/, close/, deposit/, reset/: the login's own account, while its
Trading is open (vault_views.trading_guard: admins, this PC, the panel's header, the deck online).
/api/trading/bot/stop/ turns the bot off at any moment: an admin on this PC with the panel's header, even with Trading
locked or the deck offline (GET: whether it is on, for the panel's top bar).

Deck: /api/board/markets/ (one symbol's chart, price and position), order/, close/: the account of
the admin logged in on the deck (the lock screen's user), with the deck's X-Api-Key only.
"""
import logging

from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import lock, markets, paper, vault
from .models import Device
from .stocks import StockError
from .vault_views import PANEL_HEADER, _who, trading_guard

log = logging.getLogger(__name__)
DECK_BARS = 48                       # bars the deck draws
DECK_TFS = tuple(markets.TIMEFRAMES)          # M1 .. MN, like the web panel


def _no_store(r):
    r["Cache-Control"] = "no-store"
    return r


def _fail(e, status=400):
    return _no_store(Response({"error": str(e)}, status=status))


def _panel(request):
    """(user, None) when the panel may trade now, else (None, the Response saying why not)."""
    no = trading_guard(request)
    if no is not None:
        return None, _no_store(no)
    return _who(request)[0], None


@api_view(["GET"])
def account(request):
    user, no = _panel(request)
    if no:
        return no
    return _no_store(Response(paper.summary(user, request.query_params.get("symbol") or None)))


@api_view(["GET"])
def wallet(request):
    """The paper wallet: cash, the assets held by class, every buy and sell of each asset, the deposits."""
    user, no = _panel(request)
    if no:
        return no
    return _no_store(Response(paper.wallet(user)))


@api_view(["POST"])
def order(request):
    user, no = _panel(request)
    if no:
        return no
    d = request.data
    try:
        t = paper.order(user, d.get("symbol"), d.get("side"), d.get("qty"), d.get("sl"), d.get("tp"))
    except paper.TradeError as e:
        return _fail(e)
    except StockError as e:
        return _fail(e, 404)
    log.info("paper: %s %s %s %s at %s", user, "buy" if t.side > 0 else "sell", t.qty, t.symbol, t.entry)
    return _no_store(Response({"trade": t.id, "entry": t.entry, "account": paper.summary(user)}))


@api_view(["POST"])
def close(request):
    user, no = _panel(request)
    if no:
        return no
    d = request.data
    try:
        made = paper.close(user, trade_id=None if d.get("all") else d.get("id"), symbol=d.get("symbol"))
    except paper.TradeError as e:
        return _fail(e)
    return _no_store(Response({"profit": made, "account": paper.summary(user)}))


@api_view(["POST"])
def deposit(request):
    user, no = _panel(request)
    if no:
        return no
    try:
        paper.deposit(user, request.data.get("amount"))
    except paper.TradeError as e:
        return _fail(e)
    log.info("paper: %s deposited %s", user, request.data.get("amount"))
    return _no_store(Response({"account": paper.summary(user)}))


@api_view(["POST"])
def reset(request):
    user, no = _panel(request)
    if no:
        return no
    try:
        paper.reset(user, request.data.get("amount") or paper.PaperAccount.START)
    except paper.TradeError as e:
        return _fail(e)
    return _no_store(Response({"account": paper.summary(user)}))


# ---------------- the deck ----------------
def _deck(request):
    """(user, None) when the deck may trade: its key, online, unlocked by an admin; else (None, why)."""
    key = request.headers.get("X-Api-Key")
    device = Device.objects.filter(api_key=key).first() if key else None
    if device is None:
        return None, Response({"e": "missing or wrong X-Api-Key"}, status=401)
    lock.note_deck_seen(device)
    user = lock.logged_in_user()
    if user is None:
        return None, Response({"e": "The deck is locked"}, status=423)
    if not vault.is_admin(user):
        return None, Response({"e": "Trading is for admins"}, status=403)
    return user, None


def _round(v, d):
    return None if v is None else round(v, d)


@api_view(["GET"])
def board_markets(request):
    """One symbol for the deck: {s, n, p, c, cu, d, tf, b: [[o,h,l,c]...], q: net volume, e: entry,
    pl: profit, eq: equity, fr: free margin, cash: currency}. ?s=NVDA&tf=H1"""
    user, no = _deck(request)
    if no:
        return no
    sym = (request.query_params.get("s") or "").strip().upper()
    tf = request.query_params.get("tf") or "H1"
    if tf not in DECK_TFS:
        tf = "H1"
    if not sym:
        return Response({"e": "No symbol: choose stocks for the clock screen"}, status=400)
    try:
        c = markets.candles(sym, tf)
    except StockError as e:
        return Response({"e": str(e)[:60]}, status=404)
    price = c["price"]
    d = 2 if price >= 1 else 4 if price >= 0.01 else 6
    if sym.endswith("=X"):
        d = 5 if price < 10 else 3
    bars = [[_round(b["o"], d), _round(b["h"], d), _round(b["l"], d), _round(b["c"], d)] for b in c["bars"][-DECK_BARS:]]
    pos = paper.position(user, sym)
    acc = pos["acc"]
    return Response({"s": sym, "n": (c.get("name") or "")[:24], "p": round(price, d), "c": c.get("change_pct"),
                     "cu": (c.get("currency") or "")[:4], "d": d, "tf": tf, "b": bars,
                     "q": round(pos["net"], 4), "e": round(pos["entry"], d), "pl": pos["profit"], "n_open": pos["n"],
                     "eq": acc["equity"], "fr": acc["free"], "u": user.get_username()[:16]})


@api_view(["POST"])
def board_order(request):
    """?s=NVDA&side=1|-1&q=10: buy or sell at the price now (the deck asks twice: tap, then confirm)."""
    user, no = _deck(request)
    if no:
        return no
    p = request.query_params
    try:
        t = paper.order(user, p.get("s"), p.get("side"), p.get("q"), via="deck")
    except paper.TradeError as e:
        return Response({"e": str(e)[:70]}, status=400)
    except StockError as e:
        return Response({"e": str(e)[:70]}, status=404)
    log.info("paper (deck): %s %s %s %s at %s", user, "buy" if t.side > 0 else "sell", t.qty, t.symbol, t.entry)
    return Response({"r": f"{'Bought' if t.side > 0 else 'Sold'} {t.qty:g} {t.symbol} @ {t.entry:g}"})


@api_view(["POST"])
def board_close(request):
    """?s=NVDA: exit every open trade of that symbol."""
    user, no = _deck(request)
    if no:
        return no
    try:
        made = paper.close(user, symbol=request.query_params.get("s"))
    except paper.TradeError as e:
        return Response({"e": str(e)[:70]}, status=400)
    return Response({"r": f"Closed {'+' if made >= 0 else ''}{made:,.2f} USD", "pl": made})


# ---------------- price alerts (deck/alerts.py) ----------------
@api_view(["GET", "POST"])
def alerts(request):
    """GET: the alerts waiting and the last that fired. POST {symbol, side: buy|sell, price, note, price_then}: a new one."""
    from . import alerts as al
    user, no = _panel(request)
    if no:
        return no
    if request.method == "POST":
        d = request.data
        try:
            al.add(user, d.get("symbol"), d.get("side"), d.get("price"), d.get("note", ""), d.get("price_then"))
        except al.AlertError as e:
            return _fail(e)
    return _no_store(Response(al.listing(user)))


@api_view(["POST"])
def alert_delete(request):
    from . import alerts as al
    user, no = _panel(request)
    if no:
        return no
    try:
        al.delete(user, request.data.get("uid"))
    except (al.AlertError, ValueError) as e:
        return _fail(e)
    return _no_store(Response(al.listing(user)))


@api_view(["POST"])
def alert_fire(request):
    """{uid, price}: the price reached it. {"show": true} for the first tab to say so."""
    from . import alerts as al
    user, no = _panel(request)
    if no:
        return no
    try:
        show, row = al.fire(user, request.data.get("uid"), request.data.get("price"))
    except (al.AlertError, ValueError) as e:
        return _fail(e)
    return _no_store(Response({"show": show, "alert": row}))


@api_view(["GET", "POST"])
def bot(request):
    """GET: the bot's settings, what it thinks of each symbol, its trades and its log.
    POST {symbols, horizon, min_chance, min_skill, risk_pct, max_alloc_pct, max_positions, allow_short,
    loss_limit_pct, on}: change the settings; "on": true turns it on."""
    from . import bot as tb
    user, no = _panel(request)
    if no:
        return no
    if request.method == "POST":
        try:
            tb.update(user, request.data)
        except tb.BotError as e:
            return _fail(e)
        log.info("trading bot: %s settings %s", user, {k: v for k, v in request.data.items()})
    return _no_store(Response(tb.status(user)))


@api_view(["GET", "POST"])
def bot_stop(request):
    """Turn the bot off: POST {close: true} also exits its open trades. Allowed without Trading open, so the
    bot can always be stopped. GET: {on, started} for the top bar."""
    from . import bot as tb
    if request.headers.get(PANEL_HEADER) != "1":
        return _fail("Trading answers only the NDeck web panel", 403)
    user = _who(request)[0]
    if not vault.is_admin(user):
        return _fail("Trading is a premium feature: only admins can use it for now", 403)
    if request.method == "POST":
        close_trades = request.data.get("close") in (True, "true", "1", 1)
        b = tb.turn_off(user, close_trades=close_trades)
        log.info("trading bot: %s turned it off%s", user, " and closed its trades" if close_trades else "")
    else:
        b = tb.bot_of(user)
    return _no_store(Response({"on": b.on, "started": int(b.started.timestamp()) if b.started else None,
                               "open": paper.account_of(user).trades.filter(via="bot", closed__isnull=True).count()}))


# ---------------- strategies drawn on the charts (deck/strategies.py) ----------------
@api_view(["GET", "POST"])
def strategies(request):
    """GET: the strategies and their last events. POST {symbol, tf, side, trigger, entry, stop, take, qty, repeat, name}:
    a new one (the lines: {"kind": "level", "price"} or {"kind": "line", "a": {"t", "p"}, "b": {"t", "p"}})."""
    from . import strategies as sg
    user, no = _panel(request)
    if no:
        return no
    if request.method == "POST":
        try:
            sg.create(user, request.data)
        except sg.StrategyError as e:
            return _fail(e)
    return _no_store(Response(sg.listing(user)))


@api_view(["POST"])
def strategy_edit(request):
    """{uid, ...the fields to change} or {uid, "on": true / false} or {uid, "delete": true}."""
    from . import strategies as sg
    user, no = _panel(request)
    if no:
        return no
    data = dict(request.data)
    uid = data.pop("uid", None)
    try:
        if data.get("delete"):
            sg.delete(user, uid)
        else:
            sg.update(user, uid, data)
    except (sg.StrategyError, ValueError) as e:
        return _fail(e)
    return _no_store(Response(sg.listing(user)))


@api_view(["POST"])
def strategy_seen(request):
    """{ids: [...]}: the panel showed these events' windows. {"marked": n}: 0 when another tab showed them first."""
    from . import strategies as sg
    user, no = _panel(request)
    if no:
        return no
    try:
        n = sg.mark_seen(user, request.data.get("ids"))
    except (TypeError, ValueError) as e:
        return _fail(e)
    return _no_store(Response({"marked": n}))


# ---------------- paper portfolios for investing (deck/portfolio.py) ----------------
@api_view(["GET", "POST"])
def portfolios(request):
    """GET: the portfolios at the prices now. POST {name, targets: [{symbol, weight}], amount, monthly, monthly_day,
    benchmark}: a new one, its amount invested by the weights at once."""
    from . import portfolio as pf
    user, no = _panel(request)
    if no:
        return no
    if request.method == "POST":
        try:
            p = pf.create(user, request.data)
        except (pf.PortfolioError, StockError) as e:
            return _fail(e)
        return _no_store(Response({**pf.listing(user), "uid": str(p.uid)}))
    return _no_store(Response(pf.listing(user)))


@api_view(["GET"])
def portfolio_detail(request):
    """?uid=: holdings, the rebalancing it needs, its value over time against its benchmark, its transactions."""
    from . import portfolio as pf
    user, no = _panel(request)
    if no:
        return no
    try:
        return _no_store(Response(pf.detail(user, request.query_params.get("uid"))))
    except (pf.PortfolioError, StockError) as e:
        return _fail(e)


@api_view(["POST"])
def portfolio_action(request):
    """{uid, action}: deposit {amount, invest}, invest (the cash), rebalance, settings {name, targets, monthly,
    monthly_day, benchmark} or delete."""
    from . import portfolio as pf
    user, no = _panel(request)
    if no:
        return no
    d, uid = request.data, request.data.get("uid")
    act = d.get("action")
    try:
        extra = {}
        if act == "deposit":
            pf.deposit(user, uid, d.get("amount"), invest=d.get("invest", True) is not False)
        elif act == "invest":
            pf.invest_cash(user, uid)
        elif act == "rebalance":
            extra["trades"] = pf.rebalance(user, uid)[1]
        elif act == "settings":
            pf.settings_(user, uid, {k: v for k, v in d.items() if k in ("name", "targets", "monthly", "monthly_day", "benchmark")})
        elif act == "delete":
            pf.delete(user, uid)
            return _no_store(Response(pf.listing(user)))
        else:
            return _fail("unknown action")
        return _no_store(Response({**pf.detail(user, uid), **extra}))
    except (pf.PortfolioError, StockError) as e:
        return _fail(e)


@api_view(["POST"])
def portfolio_backtest(request):
    """{targets, years, amount, monthly, rebalance: yearly|quarterly|never, benchmark}: the mix on weekly closes."""
    from . import portfolio as pf
    _, no = _panel(request)
    if no:
        return no
    try:
        return _no_store(Response(pf.backtest(request.data)))
    except (pf.PortfolioError, StockError) as e:
        return _fail(e)


# ---------------- notices: what was bought, sold and closed, for NUI.os's bell ----------------
@api_view(["GET"])
def notices(request):
    """GET ?since=<epoch s>: the trades opened and closed since then (by the bot, by you, by a strategy), newest first.
    Like bot/stop/, an admin on this PC with the panel's header, even with Trading locked: the bot trades while it is."""
    if request.headers.get(PANEL_HEADER) != "1":
        return _fail("Trading answers only the NDeck web panel", 403)
    user = _who(request)[0]
    if not vault.is_admin(user):
        return _fail("Trading is a premium feature: only admins can use it for now", 403)
    since = request.query_params.get("since")
    try:
        since = float(since) if since else None
    except ValueError:
        return _fail("since: a time in seconds")
    return _no_store(Response(paper.notices(user, since)))
