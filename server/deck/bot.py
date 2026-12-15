"""The Markets bot: it trades the paper account by itself while it is on, from the stocks' forecasts.

Each round (every round_min minutes: 1, 5 or 15; at once when it is turned on or its settings change;
on a background thread of the manager: it keeps trading while the panel is closed, and starts again
with the manager while it is on) it looks at each of its symbols:
  1. the forecast (deck/forecast) of the chosen horizon: the chance of a rise, and the skill the
     model showed in its walk-forward test. A forecast under the chosen skill is not used.
  2. the trend: the price and SMA 20 against SMA 50, and the RSI (14), on the pace's chart.
  The pace says how picky it is:
    careful  daily chart. Buy when the chance of a rise is at least min_chance and the trend is up
             (not overbought: RSI under 75); sell (short, if allowed) when the chance of a fall is
             that high and the trend is down. Closed when the forecast turns under 50 % or the trend turns.
    active   the same on the hourly chart: the trend turns more often and the stops are closer, so
             more and shorter trades; an hour's wait between two trades of a symbol.
    always   in the market whenever the forecast leans: a buy above 50 %, a sell under (if allowed),
             no trend filter; closed when the forecast crosses 50 %.
  Every trade also closes when its horizon has passed, or by its stop loss / take profit.
Size: the stop loss is SL_ATR times the ATR (14 bars of the pace's chart) away and the take profit
TP_ATR times; the volume loses risk_pct of the equity if the stop is hit, and holds max_alloc_pct of it at most.
Safety: max_positions open at once; it turns itself off (closing its trades) when the account has
lost loss_limit_pct since it was turned on. No new trade on a stale price (the market is closed).
Only its own trades (via "bot"): a symbol you hold yourself is left alone.
It is paper money, like the rest of Markets: nothing is really bought or sold.
"""
import logging
import math
import threading
import time
from datetime import timedelta

import numpy as np
from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from . import markets, paper
from .forecast import engine, learn
from .forecast.features import _rsi, _sma
from .models import BotLog, PaperTrade, TradingBot
from .stocks import StockError

log = logging.getLogger(__name__)

ROUND_MIN = (1, 5, 15)          # a bot's round, in minutes (TradingBot.round_min)
TICK_S = 20                     # the thread looks for bots due this often
MAX_SYMBOLS = 30
STALE_S = 30 * 60               # a price older than this: the market is closed, no trade
PACES = ("careful", "active", "always")
CHART = {"careful": "D1", "active": "H1", "always": "D1"}          # the chart of the trend, the RSI and the ATR
COOLDOWN_H = {"careful": 6, "active": 1, "always": 0.25}           # after a trade of a symbol closes, wait
TRACK_S = 3600                  # the forecasts' round is told about the bot's symbols this often
SL_ATR, TP_ATR = 2.0, 3.0
MIN_ORDER_USD = 10
HOLD_DAYS = {"1w": 7, "1m": 30, "3m": 91}       # a trade is closed once its forecast's horizon has passed
SKILL_RANK = {"none": 0, "weak": 1, "some": 2}
LIMITS = {"min_chance": (0.51, 0.9), "risk_pct": (0.1, 5), "max_alloc_pct": (1, 100), "max_positions": (1, 30),
          "loss_limit_pct": (1, 50)}
SETTINGS = ("symbols", "horizon", "min_chance", "min_skill", "risk_pct", "max_alloc_pct", "max_positions",
            "allow_short", "loss_limit_pct", "pace", "round_min", "learn")
HISTORY = 200                                    # the bot's closed trades its window lists
WHY = {"signal": "Bot signal", "time": "Bot time out", "off": "Bot stopped", "limit": "Loss limit"}   # PaperTrade.why


class BotError(Exception):
    pass


def bot_of(user):
    return TradingBot.objects.get_or_create(user=user)[0]


# ---------------- the decision (pure: the tests call it with numbers) ----------------
def indicators(bars):
    """The daily numbers the bot reads, or None with too few bars."""
    if len(bars) < 60:
        return None
    c = np.array([b["c"] for b in bars], float)
    h, lo = np.array([b["h"] for b in bars], float), np.array([b["l"] for b in bars], float)
    tr = np.maximum(h[1:] - lo[1:], np.maximum(abs(h[1:] - c[:-1]), abs(lo[1:] - c[:-1])))
    out = {"price": float(c[-1]), "sma20": float(_sma(c, 20)[-1]), "sma50": float(_sma(c, 50)[-1]),
           "rsi": float(_rsi(c)[-1]), "atr": float(tr[-14:].mean())}
    up = out["price"] > out["sma50"] and out["sma20"] > out["sma50"]
    down = out["price"] < out["sma50"] and out["sma20"] < out["sma50"]
    out["trend"] = 1 if up else -1 if down else 0
    return out


def decide(fc, ind, cfg, holding=0):
    """What to do with one symbol: {"act": buy | sell | close | hold | wait, "note": why}.
    fc: the forecast of the bot's horizon ({p_up, skill}); ind: indicators(); holding: the side the bot holds."""
    if not fc or ind is None:
        return {"act": "hold" if holding else "wait", "note": "no_forecast" if not fc else "no_prices"}
    p, trend = fc["p_up"], ind["trend"]
    if cfg.get("pace") == "always":                  # whenever the forecast leans, no trend filter
        if holding:
            return {"act": "close", "note": "forecast_turned"} if (p - 0.5) * holding < 0 else {"act": "hold", "note": "still_good"}
        if SKILL_RANK.get(fc.get("skill"), 0) < SKILL_RANK.get(cfg["min_skill"], 0):
            return {"act": "wait", "note": "low_skill"}
        if p > 0.5:
            return {"act": "buy", "note": "leans_up"}
        if p < 0.5:
            return {"act": "sell", "note": "leans_down"} if cfg["allow_short"] else {"act": "wait", "note": "no_short"}
        return {"act": "wait", "note": "no_edge"}
    if holding > 0:
        if p < 0.5:
            return {"act": "close", "note": "forecast_turned"}
        if trend < 0:
            return {"act": "close", "note": "trend_turned"}
        return {"act": "hold", "note": "still_good"}
    if holding < 0:
        if p > 0.5:
            return {"act": "close", "note": "forecast_turned"}
        if trend > 0:
            return {"act": "close", "note": "trend_turned"}
        return {"act": "hold", "note": "still_good"}
    if SKILL_RANK.get(fc.get("skill"), 0) < SKILL_RANK.get(cfg["min_skill"], 0):
        return {"act": "wait", "note": "low_skill"}
    if p >= cfg["min_chance"]:
        if trend <= 0:
            return {"act": "wait", "note": "trend_not_up"}
        if ind["rsi"] > 75:
            return {"act": "wait", "note": "overbought"}
        return {"act": "buy", "note": "forecast_trend_up"}
    if p <= 1 - cfg["min_chance"]:
        if not cfg["allow_short"]:
            return {"act": "wait", "note": "no_short"}
        if trend >= 0:
            return {"act": "wait", "note": "trend_not_down"}
        if ind["rsi"] < 25:
            return {"act": "wait", "note": "oversold"}
        return {"act": "sell", "note": "forecast_trend_down"}
    return {"act": "wait", "note": "no_edge"}


def strength(fc):
    """Which signal goes first when the money or the slots run short: the stronger chance, the better skill."""
    return abs(fc["p_up"] - 0.5) + 0.05 * SKILL_RANK.get(fc.get("skill"), 0)


def size(equity, free, price, rate, atr, cfg, symbol):
    """The volume: risk_pct of the equity lost at the stop loss, at most max_alloc_pct of it (and the free margin)."""
    if price <= 0 or atr <= 0 or rate <= 0 or equity <= 0:
        return 0
    risk_usd = equity * cfg["risk_pct"] / 100
    qty = risk_usd / (SL_ATR * atr * rate)
    cap = min(equity * cfg["max_alloc_pct"] / 100, max(0.0, free) * 0.98) / (price * rate)
    qty = min(qty, cap)
    if paper.asset_class(symbol) in ("stock", "index"):
        qty = math.floor(qty)                        # whole shares
    else:
        qty = math.floor(qty * 10000) / 10000
    return qty if qty * price * rate >= MIN_ORDER_USD else 0


# ---------------- settings, on and off ----------------
def _clean(data, bot):
    out = {}
    for k in SETTINGS:
        if k not in data:
            continue
        v = data[k]
        if k == "symbols":
            syms = []
            for s in (v if isinstance(v, list) else str(v or "").split(",")):
                try:
                    s = engine.clean_symbol(s)
                except StockError:
                    raise BotError(f"{s}: not a symbol")
                if s not in syms:
                    syms.append(s)
            if len(syms) > MAX_SYMBOLS:
                raise BotError(f"At most {MAX_SYMBOLS} symbols")
            out[k] = syms
        elif k == "horizon":
            if v not in dict(TradingBot.HORIZONS):
                raise BotError("Unknown horizon")
            out[k] = v
        elif k == "min_skill":
            if v not in SKILL_RANK:
                raise BotError("Unknown skill")
            out[k] = v
        elif k == "pace":
            if v not in PACES:
                raise BotError("Unknown pace")
            out[k] = v
        elif k == "round_min":
            try:
                v = int(v)
            except (TypeError, ValueError):
                v = None
            if v not in ROUND_MIN:
                raise BotError("A round every 1, 5 or 15 minutes")
            out[k] = v
        elif k in ("allow_short", "learn"):
            out[k] = v in (True, "true", "1", 1, "on")
        else:
            lo, hi = LIMITS[k]
            try:
                f = float(v)
            except (TypeError, ValueError):
                raise BotError(f"{k}: a number from {lo} to {hi}")
            if not math.isfinite(f) or not lo <= f <= hi:
                raise BotError(f"{k}: a number from {lo} to {hi}")
            out[k] = int(f) if k == "max_positions" else f
    return out


def update(user, data):
    """Change the settings (also while it runs); {"on": true} turns it on."""
    bot = bot_of(user)
    for k, v in _clean(data, bot).items():
        setattr(bot, k, v)
    if bot.on and not bot.symbols:
        raise BotError("Choose the symbols the bot may trade")
    if data.get("on") in (True, "true", "1", 1) and not bot.on:
        if not bot.symbols:
            raise BotError("Choose the symbols the bot may trade")
        bot.on, bot.started, bot.last_run, bot.error = True, timezone.now(), None, ""
        bot.start_equity = paper.summary(user)["equity"]
        bot.save()
        BotLog.objects.create(bot=bot, act="on", data={"equity": bot.start_equity, "symbols": bot.symbols})
        ensure_running()
    else:
        bot.save()
    if bot.on:
        run_now(bot)                                   # the first round at once, and new settings act at once
    return bot


def turn_off(user, close_trades=False, why="off"):
    """Stop the bot now. close_trades: exit its open trades at the price now (else they stay, with their stops)."""
    bot = bot_of(user)
    was_on = bot.on
    TradingBot.objects.filter(pk=bot.pk).update(on=False)
    bot.on = False
    closed, profit = 0, 0.0
    if close_trades:
        closed, profit = _close_bot_trades(user, WHY[why])
    if was_on or closed:
        BotLog.objects.create(bot=bot, act="off", note="loss_limit" if why == "limit" else "by_you",
                              data={"closed": closed, "profit": round(profit, 2)})
    return bot


def _close_bot_trades(user, why, symbol=None):
    qs = paper.account_of(user).trades.filter(closed__isnull=True, via="bot")
    if symbol:
        qs = qs.filter(symbol=symbol)
    n, total = 0, 0.0
    for tid in list(qs.values_list("id", flat=True)):
        try:
            total += paper.close(user, trade_id=tid, why=why)
            n += 1
        except paper.TradeError:
            continue                                  # no price now: it stays open with its stops
    return n, total


# ---------------- a round ----------------
def run_round(bot, prev=None, now=None):
    """One look at every symbol of the bot: exits first, then new trades, strongest first."""
    user, now = bot.user, now or timezone.now()
    cfg = {k: getattr(bot, k) for k in SETTINGS}
    acc = paper.summary(user)                          # stop losses and take profits close first
    since = prev or bot.started or now
    for t in paper.account_of(user).trades.filter(via="bot", closed__gt=since, closed__lte=now,
                                                   why__in=("Stop loss", "Take profit", "Stop out")):
        BotLog.objects.create(bot=bot, symbol=t.symbol, act="close", note=t.why.lower().replace(" ", "_"),
                              data={"profit": t.profit, "exit": t.exit, "side": t.side, "qty": t.qty})
    if bot.start_equity and since_on(bot, acc)["bot"] <= -bot.start_equity * bot.loss_limit_pct / 100:   # its own losses
        turn_off(user, close_trades=True, why="limit")
        return
    mine = [r for r in acc["open"] if r["via"] == "bot"]
    yours = {r["symbol"] for r in acc["open"] if r["via"] != "bot"}
    for r in mine:                                     # the horizon has passed
        if now.timestamp() - r["t"] > HOLD_DAYS[bot.horizon] * 86400:
            try:
                profit = paper.close(user, trade_id=r["id"], why=WHY["time"])
                BotLog.objects.create(bot=bot, symbol=r["symbol"], act="close", note="time_out", data={"profit": profit})
            except paper.TradeError:
                pass
    engine.start_scheduler()
    state, wants = {}, []
    held = {}
    for r in paper.summary(user)["open"]:
        if r["via"] == "bot":
            held[r["symbol"]] = r["side"]
    for sym in cfg["symbols"]:
        st = state[sym] = {"at": int(now.timestamp())}
        try:
            if time.time() - _tracked.get(sym, 0) > TRACK_S:
                engine.track(sym)                      # its forecast keeps training while the bot trades it
                _tracked[sym] = time.time()
            res = engine.result(sym)
            if not res:
                job = engine.job(sym)
                if not job or job["state"] not in ("queued", "running", "error"):
                    engine.start(sym)
                st.update(act="wait", note="forecast_error" if job and job["state"] == "error" else "building")
                continue
            fc = (res.get("horizons") or {}).get(bot.horizon)
            c = markets.candles(sym, CHART[bot.pace])
            ind = indicators(c["bars"])
            stale = not c.get("time") or now.timestamp() - c["time"] > STALE_S
        except StockError as e:
            st.update(act="wait", note="no_prices", error=str(e)[:120])
            continue
        d = decide(fc, ind, cfg, held.get(sym, 0))
        st.update(d, p_up=fc and fc["p_up"], skill=fc and fc.get("skill"), trend=ind and ind["trend"],
                  rsi=ind and round(ind["rsi"], 1), price=c.get("price"), stale=stale, chart=CHART[bot.pace],
                  trained=res.get("trained_at"))
        if d["act"] == "close":
            if stale:
                st["note"] = "market_closed"
                continue
            n, profit = _close_bot_trades(user, WHY["signal"], sym)
            if n:
                BotLog.objects.create(bot=bot, symbol=sym, act="close", note=d["note"],
                                      data={"profit": round(profit, 2), "p_up": fc["p_up"], "trend": ind["trend"]})
                held.pop(sym, None)
        elif d["act"] in ("buy", "sell"):
            if sym in yours:
                st.update(act="wait", note="yours")
            elif stale:
                st.update(act="wait", note="market_closed")
            elif PaperTrade.objects.filter(account__user=user, via="bot", symbol=sym,
                                           closed__gte=now - timedelta(hours=COOLDOWN_H[bot.pace])).exists():
                st.update(act="wait", note="cooldown")
            else:
                gate = learned_gate(bot, cfg, fc, c, d)
                if gate:
                    st["p_win"] = gate["p_win"]
                if gate and not gate["ok"]:
                    st.update(act="wait", note="learned_skip")
                else:
                    wants.append((strength(fc), sym, d, fc, ind, c))
    slots = cfg["max_positions"] - len(held)
    wants.sort(key=lambda w: -w[0])
    for k, (_, sym, d, fc, ind, c) in enumerate(wants):
        if k >= slots:
            state[sym].update(act="wait", note="max_positions")
            continue
        if not TradingBot.objects.filter(pk=bot.pk, on=True).exists():
            return                                     # turned off during the round
        acc = paper.summary(user)
        rate = (acc["prices"].get(sym) or {}).get("fx")
        try:
            rate = rate or paper.fx(c.get("currency"))
        except paper.TradeError as e:
            state[sym].update(act="wait", note="no_prices", error=str(e)[:120])
            continue
        side = 1 if d["act"] == "buy" else -1
        price, atr = c["price"], ind["atr"]
        qty = size(acc["equity"], acc["free"], price, rate, atr, cfg, sym)
        if not qty:
            state[sym].update(act="wait", note="no_money")
            continue
        sl, tp = round(price - side * SL_ATR * atr, 6), round(price + side * TP_ATR * atr, 6)
        try:
            t = paper.order(user, sym, side, qty, sl if sl > 0 else None, tp if tp > 0 else None, via="bot")
        except (paper.TradeError, StockError) as e:
            state[sym].update(act="wait", note="refused", error=str(e)[:120])
            BotLog.objects.create(bot=bot, symbol=sym, act="skip", note="refused", data={"error": str(e)[:160]})
            continue
        held[sym] = side
        BotLog.objects.create(bot=bot, symbol=sym, act=d["act"], note=d["note"],
                              data={"qty": t.qty, "price": t.entry, "sl": t.sl, "tp": t.tp, "p_up": fc["p_up"],
                                    "skill": fc.get("skill"), "rsi": round(ind["rsi"], 1), "trade": str(t.uid),
                                    **({"p_win": state[sym]["p_win"]} if "p_win" in state[sym] else {})})
    TradingBot.objects.filter(pk=bot.pk).update(state=state, error="")


# ---------------- what it learned (forecast/learn.py) ----------------
def learned_model(bot, cfg=None):
    """The learned filter for the bot's horizon and settings, or None (not built yet, or too few stocks)."""
    try:
        return engine.learned(bot.horizon, cfg or {k: getattr(bot, k) for k in SETTINGS})
    except Exception:
        log.exception("trading bot: the learned filter")
        return None


def learned_gate(bot, cfg, fc, chart, d):
    """{p_win, ok} for a buy or sell signal, when the bot uses what it learned and that passed its test; else None.
    Daily charts only (careful, always): it learned from daily bars."""
    if not cfg.get("learn") or CHART[cfg.get("pace", "careful")] != "D1":
        return None
    m = learned_model(bot, cfg)
    if not m or not m["use"] or m["threshold"] is None:
        return None
    bars = chart.get("bars") or []
    if len(bars) < 60:
        return None
    dd = learn.daily([b["c"] for b in bars], [b["h"] for b in bars], [b["l"] for b in bars])
    side = 1 if d["act"] == "buy" else -1
    x = learn.feature_row(dd, len(bars) - 1, fc.get("p_model", fc["p_up"]), side)
    if not np.isfinite(x).all():
        return None
    p = learn.p_win(m, x)
    return {"p_win": round(p, 4), "ok": p >= m["threshold"]}


def learned_view(bot):
    """What the panel shows of the learning: the filter's test against the bot's rule, and each symbol's calibration."""
    cfg = {k: getattr(bot, k) for k in SETTINGS}
    m = learned_model(bot, cfg)
    cal = []
    for sym in bot.symbols:
        try:
            r = engine.result(sym) or {}
        except Exception:
            r = {}
        c = ((r.get("horizons") or {}).get(bot.horizon) or {}).get("cal")
        if c:
            cal.append({"symbol": sym, "use": c["use"], "reversed": c["reversed"], "brier": c["brier"], "tested": c["tested"]})
    keys = ("use", "threshold", "test", "train_rows", "test_rows", "from", "cut", "to", "weights", "stocks")
    return {"filter": {k: m[k] for k in keys} if m else None, "daily": CHART[bot.pace] == "D1", "calibration": cal}


# ---------------- what the panel shows ----------------
def since_on(bot, acc):
    """The account since the bot was turned on, in parts that add up: its own trades (closed since then, and
    open now), the money deposited, and the rest: your trades. acc: paper.summary(). The loss limit uses "bot"."""
    from .models import PaperDeposit
    if not bot.started or bot.start_equity is None:
        return {"account": None, "bot": 0.0, "you": None, "deposits": 0.0}
    a = paper.account_of(bot.user)
    closed = sum(t.profit or 0 for t in a.trades.filter(via="bot", closed__gte=bot.started))
    floating = sum(r["profit"] or 0 for r in acc["open"] if r["via"] == "bot")
    deposits = sum(d.amount for d in PaperDeposit.objects.filter(account=a, at__gte=bot.started).exclude(kind="start"))
    change = acc["equity"] - bot.start_equity
    mine = closed + floating
    return {"account": round(change, 2), "bot": round(mine, 2), "deposits": round(deposits, 2),
            "you": round(change - deposits - mine, 2)}


def status(user):
    bot = bot_of(user)
    trades = paper.account_of(user).trades.filter(via="bot")
    closed = trades.filter(closed__isnull=False)
    acc = paper.summary(user) if bot.on or trades.filter(closed__isnull=True).exists() else None
    open_rows = [r for r in acc["open"] if r["via"] == "bot"] if acc else []
    realized = round(sum(t.profit or 0 for t in closed), 2)
    floating = round(sum(r["profit"] or 0 for r in open_rows), 2)
    nxt = (bot.last_run + timedelta(minutes=bot.round_min)) if bot.on and bot.last_run else None
    return {"on": bot.on, **{k: getattr(bot, k) for k in SETTINGS},
            "started": int(bot.started.timestamp()) if bot.started else None, "start_equity": bot.start_equity,
            "equity": acc["equity"] if acc else None,
            "since": since_on(bot, acc) if acc and bot.on else None,
            "learned": learned_view(bot),
            "last_run": int(bot.last_run.timestamp()) if bot.last_run else None,
            "next_run": int(nxt.timestamp()) if nxt else None, "error": bot.error,
            "state": bot.state or {}, "open": open_rows,
            "result": {"realized": realized, "floating": floating, "total": round(realized + floating, 2),
                       "closed": closed.count(), "won": closed.filter(profit__gt=0).count()},
            "log": [{"at": int(x.at.timestamp()), "symbol": x.symbol, "act": x.act, "note": x.note, "data": x.data}
                    for x in bot.log.all()[:60]],
            "history": [{"symbol": t.symbol, "side": t.side, "qty": t.qty, "entry": t.entry, "exit": t.exit,   # its trades
                         "profit": t.profit, "why": t.why, "currency": t.currency,
                         "opened": int(t.opened.timestamp()), "closed": int(t.closed.timestamp())}
                        for t in closed.order_by("-closed", "-id")[:HISTORY]],
            "limits": LIMITS, "max_symbols": MAX_SYMBOLS}


# ---------------- the thread ----------------
_tracked = {}                   # symbol -> when engine.track was last called
_thread = {"started": False}
_thread_lock = threading.Lock()


def ensure_running():
    """Start the bots' thread once per process (not in the tests: TRADING_BOT_THREAD)."""
    if not getattr(settings, "TRADING_BOT_THREAD", True):
        return
    with _thread_lock:
        if _thread["started"]:
            return
        _thread["started"] = True
    threading.Thread(target=_loop, name="trading-bot", daemon=True).start()


def _claim_and_run(bot, now):
    """Run one round of bot, claimed first (its last_run moved to now), so two callers never run the same round.
    The next round is round_min minutes after this one."""
    prev = bot.last_run
    if not TradingBot.objects.filter(pk=bot.pk, on=True, last_run=prev).update(last_run=now):
        return False
    bot.last_run = now
    try:
        run_round(bot, prev=prev, now=now)
    except Exception as e:                           # noqa: BLE001  (shown in the panel, tried again next round)
        log.exception("trading bot of %s", bot.user)
        TradingBot.objects.filter(pk=bot.pk).update(error=(str(e) or e.__class__.__name__)[:200])
    return True


def run_now(bot):
    """A round right now (turned on, or its settings changed), not waiting for the thread's next look."""
    bot = TradingBot.objects.select_related("user").get(pk=bot.pk)
    return _claim_and_run(bot, timezone.now()) if bot.on else False


def run_due(now=None):
    """Run every bot that is on and due."""
    now = now or timezone.now()
    for bot in TradingBot.objects.filter(on=True).select_related("user"):
        if bot.last_run and (now - bot.last_run).total_seconds() < bot.round_min * 60 - 5:
            continue
        _claim_and_run(bot, now)


def _loop():
    time.sleep(20)
    while True:
        close_old_connections()
        try:
            run_due()
        except Exception:                            # noqa: BLE001
            log.exception("trading bots")
        try:                                         # the strategies drawn on the charts (deck/strategies.py)
            from . import strategies
            strategies.run_due()
        except Exception:                            # noqa: BLE001
            log.exception("strategies")
        try:                                         # the portfolios' monthly money and daily value (deck/portfolio.py)
            from . import portfolio
            portfolio.run_due()
        except Exception:                            # noqa: BLE001
            log.exception("portfolios")
        finally:
            close_old_connections()
        time.sleep(TICK_S)
