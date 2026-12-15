"""The markets as pieces for the assistant's memory (deck/rag.py, kind "market"): the paper account, its open
and last closed trades, the bot, and each stock's forecast, as plain text.

They are built when a prompt is answered, never stored: prices move. Only a prompt sent from NUI.os on
this PC while Trading is open gets them (prompt_views.prompts), like the rest of Markets, and only when
the memory looks in the markets (PromptSettings.rag_market).
"""
import logging
from datetime import datetime, timezone as tz

log = logging.getLogger(__name__)

LAST_CLOSED = 10
BY = {"bot": "the bot", "strategy": "a strategy", "panel": "you", "deck": "you"}
HORIZON = {"1w": "1 week", "1m": "1 month", "3m": "3 months"}
PACE = {"careful": "Careful (daily chart)", "active": "Active (hourly chart)", "always": "Always in the market"}
NOTE = {
    "forecast_trend_up": "the forecast gives a rise a good chance and the trend is up",
    "forecast_trend_down": "the forecast gives a fall a good chance and the trend is down",
    "leans_up": "the forecast leans up", "leans_down": "the forecast leans down",
    "still_good": "its reasons still hold", "forecast_turned": "the forecast turned against it",
    "trend_turned": "the trend turned against it", "time_out": "the forecast's horizon has passed",
    "no_forecast": "no forecast for this horizon", "building": "its forecast is being built",
    "forecast_error": "its forecast failed", "no_prices": "no prices right now",
    "low_skill": "the forecast's skill is under the one chosen", "trend_not_up": "a rise is likely but the trend is not up",
    "trend_not_down": "a fall is likely but the trend is not down", "overbought": "overbought (RSI over 75)",
    "oversold": "oversold (RSI under 25)", "no_short": "a fall is likely but selling short is off",
    "no_edge": "no clear edge", "yours": "the user holds it, so the bot leaves it alone",
    "market_closed": "the market is closed", "cooldown": "a trade here closed a few hours ago",
    "max_positions": "the most positions allowed are open", "no_money": "not enough free money",
    "refused": "the order was refused", "learned_skip": "what it learned gives the trade too small a chance to win",
}


def _money(x, cur="USD"):
    return "?" if x is None else f"{x:+,.2f} {cur}" if x < 0 or x > 0 else f"0.00 {cur}"


def _num(x):
    return "?" if x is None else f"{x:,.6g}"


def _day(ts):
    return datetime.fromtimestamp(ts, tz.utc).strftime("%Y-%m-%d") if ts else "?"


def _side(s):
    return "buy" if s > 0 else "sell"


def account_parts(user):
    from . import paper
    acc = paper.summary(user)
    cur = acc["currency"]
    parts = [("Paper account", (
        f"The user's paper trading account in NUI.os Markets (practice money, nothing is really bought or sold), "
        f"in {cur}: equity {acc['equity']:,.2f}, cash balance {acc['balance']:,.2f}, open profit {_money(acc['floating'], cur)}, "
        f"deposited {acc['deposited']:,.2f}, result since the start {_money(acc['result'], cur)}, margin used {acc['margin']:,.2f}, "
        f"free {acc['free']:,.2f}. {len(acc['open'])} trades open; {acc['closed_count']} closed, {acc['won']} of them won."))]
    if acc["open"]:
        lines = ["The paper account's open trades:"]
        for r in acc["open"]:
            lines.append(f"- {_side(r['side'])} {r['qty']:g} {r['symbol']} at {_num(r['entry'])} {r['cur']} on {_day(r['t'])} "
                         f"by {BY.get(r['via'], r['via'])}; now {_num(r.get('price'))}, profit {_money(r.get('profit'))}; "
                         f"{'stop loss ' + _num(r['sl']) if r['sl'] else 'no stop loss'}, "
                         f"{'take profit ' + _num(r['tp']) if r['tp'] else 'no take profit'}")
        parts.append(("Open trades", "\n".join(lines)))
    if acc["history"]:
        lines = ["The paper account's last closed trades, newest first:"]
        for r in acc["history"][:LAST_CLOSED]:
            lines.append(f"- {_side(r['side'])} {r['qty']:g} {r['symbol']} by {BY.get(r['via'], r['via'])}: "
                         f"{_num(r['entry'])} to {_num(r['exit'])} {r['cur']}, {_day(r['t'])} to {_day(r['closed'])}, "
                         f"closed {'by hand' if r['why'] in ('Closed', '') else 'by ' + r['why']}, profit {_money(r['profit'])}")
        parts.append(("Last closed trades", "\n".join(lines)))
    return parts, acc


def bot_parts(user, acc):
    from . import bot as tb
    b = tb.bot_of(user)
    if not b.on and not b.symbols:
        return [("Trading bot", "The Markets trading bot is off and has no symbols.")]
    from . import paper
    closed = list(paper.account_of(user).trades.filter(via="bot", closed__isnull=False))
    won = sum(1 for t in closed if (t.profit or 0) > 0)
    s = [f"The Markets trading bot is {'on since ' + b.started.strftime('%Y-%m-%d') if b.on and b.started else 'off'}. "
         f"Pace {PACE.get(b.pace, b.pace)}, horizon {HORIZON.get(b.horizon, b.horizon)}, symbols {', '.join(b.symbols) or 'none'}; "
         f"it buys at a chance of {b.min_chance:.0%} or more, risks {b.risk_pct:g}% of the equity a trade, "
         f"holds {b.max_positions} positions at most, selling short {'allowed' if b.allow_short else 'off'}, "
         f"turns off after losing {b.loss_limit_pct:g}% of the equity it started with; "
         f"what it learned is {'used when it earned it' if b.learn else 'not used'}."]
    if b.on and acc:
        since = tb.since_on(b, acc)
        if since["account"] is not None:
            s.append(f"Since it was turned on: its own trades {_money(since['bot'])}, the user's trades {_money(since['you'])}, "
                     f"deposits {_money(since['deposits'])}, the whole account {_money(since['account'])}.")
    s.append(f"All its trades: {len(closed)} closed, {won} won, {_money(round(sum(t.profit or 0 for t in closed), 2))}.")
    for sym, st in (b.state or {}).items():
        if sym not in b.symbols:
            continue
        bits = [f"{sym}: {st.get('act', 'wait')}"]
        if st.get("note"):
            bits.append(NOTE.get(st["note"], st["note"]))
        if st.get("p_up") is not None:
            bits.append(f"chance of a rise {st['p_up']:.0%}")
        if st.get("trend"):
            bits.append(f"trend {st['trend']}")
        if st.get("rsi") is not None:
            bits.append(f"RSI {st['rsi']}")
        s.append("- " + ", ".join(bits))
    return [("Trading bot", "\n".join(s))]


def forecast_parts(symbols):
    from .forecast import engine
    parts = []
    for sym in symbols:
        try:
            r = engine.result(sym)
        except Exception:
            r = None
        if not r:
            continue
        hs = []
        for h, f in (r.get("horizons") or {}).items():
            cal = f.get("cal") or {}
            how = " (calibrated, reversed)" if cal.get("use") and cal.get("reversed") else " (calibrated)" if cal.get("use") else ""
            drivers = ", ".join(d["name"] for d in (f.get("drivers") or [])[:3])
            hs.append(f"{HORIZON.get(h, h)}: chance of a rise {f['p_up']:.0%}{how}, skill {f.get('skill', '?')} "
                      f"(AUC {f.get('auc', 0):.2f} in its walk-forward test, history's rate {f.get('base_up', 0):.0%})"
                      + (f", led by {drivers}" if drivers else ""))
        parts.append((f"Forecast {sym}", f"NUI.os Forecast for {r.get('name') or sym} ({sym}): price {_num(r.get('price'))} "
                                         f"{r.get('currency', '')} on {r.get('data_end', '?')}, trained {str(r.get('trained_at', '?'))[:10]}.\n"
                      + "\n".join("- " + x for x in hs)
                      + "\nA chance near history's rate or a skill of none means the forecast knows little."))
    return parts


def parts(user):
    """[(title, text)]: the market pieces of this user. [] when there is nothing, or on an error."""
    out, acc = [], None
    try:
        got, acc = account_parts(user)
        out += got
    except Exception:
        log.exception("market memory: the account")
    try:
        out += bot_parts(user, acc)
    except Exception:
        log.exception("market memory: the bot")
    try:
        from .forecast import engine
        from . import bot as tb
        syms = list(dict.fromkeys(list(tb.bot_of(user).symbols) + [t["symbol"] for t in (acc or {}).get("open", [])]
                                  + engine.tracked()))
        out += forecast_parts(syms)
    except Exception:
        log.exception("market memory: the forecasts")
    return out
