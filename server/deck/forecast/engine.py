"""Ingest, train, predict, keep score: the forecasts of one stock at a time, in the background.

Opening a stock's forecast in the panel builds it the first time (a minute or two: decades of prices,
reports, news since 2017) and tracks the stock. A background thread then keeps every tracked stock fresh:
every RETRAIN_H hours it downloads what is new and trains again, so the models follow the market by
themselves. Stocks nobody opened for TRACK_DAYS days are dropped from the round.

Every forecast is written down (the date, the horizon, the chance, the price) and checked once its
horizon has passed: the panel shows that live hit rate next to the walk-forward test.

Files (FORECAST_DIR, not committed): market/ (the S&P 500, the VIX, the world themes' news),
stocks/<SYMBOL>/ (prices.json, sec.json, news.json, model.pkl, result.json, log.json), tracked.json.
"""
import json
import pickle
import logging
import math
import os
import re
import threading
import time
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import requests
from django.conf import settings

from ..stocks import StockError
from . import features, learn, model, sentiment, simulate, sources

log = logging.getLogger(__name__)
RETRAIN_H = 6                    # a tracked stock trains again after this many hours
MARKET_H = 12                    # the S&P 500, the VIX and the world themes refresh after this many hours
SEC_DAYS = 3                     # reports are looked for again after this many days
TRACK_DAYS = 30
TICK_S = 15 * 60                 # the background round
TRAIN_FROM = "2008-01-01"        # older rows only warm the indicators up
HEADLINES_S = 30 * 60
SIM_DAYS = {"1w": 5, "1m": 21, "3m": 63, "6m": 126, "1y": 252, "3y": 756}
SCENARIOS = [("base", "Base: the stock's usual moves, the market's trend"), ("crash", "Market crash (S&P 500 -10% in a month)"),
             ("fear", "Fear spike (VIX over 30)"), ("rally", "Market rally (S&P 500 +8% in a month)"),
             ("news_company", "The company makes big news")] + \
            [(f"news_{k}", f"{n} in the news") for k, n, _ in sources.THEMES]
SCENARIO_NAMES = dict(SCENARIOS)

TIMINGS = "timings.json"         # how long each part of a build took on this PC (see _Clock)
GUESS_S = {"market": 8.0, "prices": 4.0, "sec": 6.0, "features": 3.0, "finish": 1.0}   # before the first build
FALLBACK_PCT = {"start": 2, "market": 8, "prices": 30, "sec": 45, "features": 64, "train": 68, "finish": 96}

_jobs = {}                       # symbol -> {"state", "step", "pct", "error", "t"}
_clocks = {}                     # symbol -> the _Clock of its running build
_jobs_lock = threading.Lock()
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="forecast")
_frames = {}                     # symbol -> the feature matrix of the last training (for the scenarios)
_heads = {}                      # symbol -> (time, headlines)
_sched = {"started": False}


# ---------------- files ----------------
def _root() -> Path:
    return Path(settings.FORECAST_DIR)


def _safe(symbol):
    return re.sub(r"[^A-Z0-9.=\-]", "_", symbol.upper().replace("^", "IDX_"))


def _file(*parts) -> Path:
    p = _root().joinpath(*parts)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _read(*parts, default=None):
    p = _root().joinpath(*parts)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(obj, *parts):
    p = _file(*parts)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, p)


def _age_h(iso):
    if not iso:
        return 1e9
    return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds() / 3600


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_symbol(s):
    s = (s or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9^.=\-]{1,20}", s):
        raise StockError("not a symbol")
    return s


# ---------------- jobs ----------------
def job(symbol):
    """The build's state; while it runs, also its seconds so far ("elapsed") and left ("eta", None while
    this PC's speed is not known yet), measured afresh at each call."""
    with _jobs_lock:
        j = _jobs.get(symbol)
        c = _clocks.get(symbol)
        j = dict(j) if j else None
    if j and c and j["state"] == "running":
        j.update(c.status())
    return j


def _step(symbol, step, pct):
    with _jobs_lock:
        _jobs[symbol] = {"state": "running", "step": step, "pct": pct, "error": "", "t": time.time()}


class _Clock:
    """Where a build is and how long the rest takes on this PC. Each part (the downloads, the features, the
    end) takes about what it took in the last builds (TIMINGS, kept between runs); the training takes its
    rows to learn (model.work) times the seconds per row this PC needed, from the last builds until this
    run has fitted its first model, then from this run. The first build ever has no time for the
    training until its first model is fitted: eta is None meanwhile."""

    def __init__(self, symbol, plan):
        self.symbol = symbol
        self.order = [p for p, _ in plan]
        self.units = dict(plan)
        self.known = _read(TIMINGS, default={}) or {}
        self.t0 = self.part_t = time.monotonic()
        self.part, self.took, self.done = "start", {}, 0

    def begin(self, part, text):
        now = time.monotonic()
        if part != self.part:
            self.took[self.part] = self.took.get(self.part, 0.0) + now - self.part_t
            self.part, self.part_t = part, now
            if part not in self.units:
                self.order.append(part)
                self.units[part] = 1
        _step(self.symbol, text, FALLBACK_PCT.get(part, 50))

    def tick(self, rows):
        self.done += rows

    def plan_train(self, rows):
        self.units["train"] = rows

    def _rate(self):
        """Seconds per row learned: this run's once it fitted a model, else the last builds'."""
        if self.done:
            spent = self.took.get("train", 0.0) + (time.monotonic() - self.part_t if self.part == "train" else 0.0)
            return spent / self.done
        return self.known.get("train_row")

    def _expect(self, part):
        if part == "train":
            r = self._rate()
            return None if r is None else r * self.units.get("train", 0)
        return self.known.get(part, GUESS_S.get(part, 1.0))

    def status(self):
        now = time.monotonic()
        elapsed, in_part = now - self.t0, now - self.part_t
        if self.part == "train":
            r = self._rate()
            left = None if r is None else r * max(0, self.units.get("train", 0) - self.done)
        else:
            e = self._expect(self.part)
            left = max(e - in_part, 0.15 * e) if self.part in self.units else 0.0
        if left is not None:
            i = self.order.index(self.part) if self.part in self.order else -1
            for p in self.order[i + 1:]:
                e = self._expect(p)
                if e is None:
                    left = None
                    break
                left += e
        if left is None:
            base = FALLBACK_PCT.get(self.part, 50)
            if self.part == "train" and self.units.get("train"):
                base += 28 * min(1.0, self.done / self.units["train"])
            pct = base
        else:
            pct = 100 * elapsed / max(1e-6, elapsed + left)
        return {"elapsed": round(elapsed), "eta": None if left is None else max(1, round(left)),
                "pct": int(max(1, min(99, pct)))}

    def save(self):
        """Keep this run's times for the next estimates (half the old figure, half this run's)."""
        self.took[self.part] = self.took.get(self.part, 0.0) + time.monotonic() - self.part_t
        known = _read(TIMINGS, default={}) or {}
        for part, s in self.took.items():
            if part in ("start", "done"):
                continue
            key, val = ("train_row", s / self.done) if part == "train" else (part, s)
            if part == "train" and not self.done:
                continue
            known[key] = round(val if known.get(key) is None else 0.5 * known[key] + 0.5 * val, 9)
        _write(known, TIMINGS)


def start(symbol, force=False):
    """Build (or rebuild) the forecast in the background; the job's state while it runs."""
    track(symbol)
    with _jobs_lock:
        j = _jobs.get(symbol)
        if j and j["state"] in ("queued", "running"):
            return dict(j)
        _jobs[symbol] = {"state": "queued", "step": "Waiting for the other forecasts", "pct": 0, "error": "", "t": time.time()}
    _pool.submit(_run, symbol)
    return job(symbol)


def _run(symbol):
    try:
        build(symbol)
        with _jobs_lock:
            _jobs[symbol] = {"state": "done", "step": "", "pct": 100, "error": "", "t": time.time()}
    except Exception as e:                                   # noqa: BLE001  (shown in the panel)
        log.exception("forecast %s failed", symbol)
        with _jobs_lock:
            _jobs[symbol] = {"state": "error", "step": "", "pct": 0, "error": str(e) or e.__class__.__name__, "t": time.time()}


# ---------------- tracked stocks and the background round ----------------
def track(symbol):
    t = _read("tracked.json", default={})
    t[symbol] = _now()
    _write(t, "tracked.json")


def tracked():
    t = _read("tracked.json", default={})
    return [s for s, at in t.items() if _age_h(at) < TRACK_DAYS * 24]


def start_scheduler():
    """The round that keeps the tracked stocks trained (once per process, on the first request)."""
    if _sched["started"]:
        return
    _sched["started"] = True
    threading.Thread(target=_loop, name="forecast-round", daemon=True).start()


def _loop():
    time.sleep(60)
    while True:
        try:
            for s in tracked():
                r = _read("stocks", _safe(s), "result.json")
                if not r or _age_h(r.get("trained_at")) >= RETRAIN_H:
                    start(s)
                else:
                    refresh_news(s)
        except Exception:                                    # noqa: BLE001
            log.exception("forecast round")
        time.sleep(TICK_S)


# ---------------- ingest ----------------
def _market_stale():
    return _age_h(_read("market", "meta.json", default={}).get("prices_at")) >= MARKET_H


def _sec_stale(sec):
    return "cik" not in sec or (sec.get("cik") and _age_h(sec.get("at")) >= SEC_DAYS * 24)


def _market(step):
    """The S&P 500 and the VIX, shared by every stock. step(part, text) says what it does."""
    if _market_stale():
        step("market", "Downloading the S&P 500 and the fear index")
        for sym in ("^GSPC", "^VIX"):
            rows = sources.yahoo_daily(sym)["rows"]
            _write({r["d"]: r["c"] for r in rows}, "market", _safe(sym) + ".json")
        meta = _read("market", "meta.json", default={})      # the news thread may have written meanwhile
        meta["prices_at"] = _now()
        _write(meta, "market", "meta.json")


# ---------------- the news (GDELT): slow, so on its own thread ----------------
# GDELT answers one call every few seconds and often says "busy": a build never waits for it. The news
# thread reads the world themes and the company's news; when a stock gets its news for the first time,
# it trains again with it.
_news_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="forecast-news")
_news_wait = set()


def refresh_news(symbol=None):
    key = symbol or "*"
    with _jobs_lock:
        if key in _news_wait:
            return
        _news_wait.add(key)
    _news_pool.submit(_news_run, symbol)


def _news_run(symbol):
    try:
        _themes()
        if symbol and _company_news(symbol):
            start(symbol)                                    # its first news: train again with it
    except Exception:                                        # noqa: BLE001
        log.exception("forecast news %s", symbol)
    finally:
        with _jobs_lock:
            _news_wait.discard(symbol or "*")


def _themes():
    meta = _read("market", "meta.json", default={})
    status = meta.setdefault("themes", {})
    for k, name, q in sources.THEMES:
        st = status.get(k) or {}
        if _age_h(st.get("at")) < MARKET_H:
            continue
        old = _read("market", f"news_{k}.json", default={})
        since = sources.GDELT_START if not old else date.fromisoformat(max(old)) - timedelta(days=10)
        try:
            old.update(sources.gdelt_volume(q, since))
            _write(old, "market", f"news_{k}.json")
            status[k] = {"at": _now(), "ok": True}
        except (sources.SourceBusy, requests.RequestException, ValueError) as e:
            status[k] = {"at": st.get("at"), "ok": False, "error": str(e), "tried": _now()}
        meta2 = _read("market", "meta.json", default={})     # a build may have written prices_at meanwhile
        meta2["themes"] = status
        _write(meta2, "market", "meta.json")


def _company_news(symbol):
    """Bring the company's news up to date; True when it had none before."""
    d = _safe(symbol)
    px = _read("stocks", d, "prices.json")
    if not px:
        return False
    news = _read("stocks", d, "news.json", default={"query": None, "days": {}})
    query = sources.company_query(px["name"])
    if news.get("query") != query:
        news = {"query": query, "days": {}}
    if _age_h(news.get("at")) < MARKET_H:
        return False
    first = not news["days"]
    since = sources.GDELT_START if first else date.fromisoformat(max(news["days"])) - timedelta(days=10)
    try:
        news["days"].update(sources.gdelt_volume(query, since))
        news.update(at=_now(), ok=True, error="")
    except (sources.SourceBusy, requests.RequestException, ValueError) as e:
        news.update(ok=False, error=str(e))
        first = False
    _write(news, "stocks", d, "news.json")
    return first


def news_status():
    """How far the world news has come: themes read / all."""
    meta = _read("market", "meta.json", default={})
    return sum(1 for v in meta.get("themes", {}).values() if v.get("ok")), len(sources.THEMES)


def _stock(symbol, step):
    """The stock's daily prices and its reports (the news comes on the news thread)."""
    d = _safe(symbol)
    step("prices", "Downloading the daily prices")
    px = sources.yahoo_daily(symbol)
    if len(px["rows"]) < features.WARMUP + 200:
        raise StockError(f"{symbol}: not enough daily history to learn from ({len(px['rows'])} days)")
    _write(px, "stocks", d, "prices.json")
    sec = _read("stocks", d, "sec.json", default={})
    if _sec_stale(sec):
        step("sec", "Reading the company's reports (SEC)")
        try:
            cik = sec.get("cik") if "cik" in sec else sources.sec_cik(symbol)
            sec = {"cik": cik, "at": _now(), "quarters": sources.sec_quarters(cik) if cik else []}
            _write(sec, "stocks", d, "sec.json")
        except (requests.RequestException, ValueError, KeyError) as e:
            sec.setdefault("quarters", [])
            sec["error"] = str(e)
    news = _read("stocks", d, "news.json", default={}) or {}
    return px, sec, news


def frame(symbol):
    """(dates, X, names, close, labels) from the files on disk."""
    d = _safe(symbol)
    px = _read("stocks", d, "prices.json")
    if not px:
        raise StockError(f"{symbol}: no data yet")
    themes = {k: _read("market", f"news_{k}.json", default={}) for k, _, _ in sources.THEMES}
    return features.build(px["rows"], market=_read("market", "IDX_GSPC.json", default={}),
                          vix=_read("market", "IDX_VIX.json", default={}),
                          quarters=(_read("stocks", d, "sec.json", default={}) or {}).get("quarters"),
                          company_news=(_read("stocks", d, "news.json", default={}) or {}).get("days"),
                          themes={k: v for k, v in themes.items() if v})


# ---------------- train ----------------
def _plan(symbol):
    """The parts a build of symbol will go through, with their size (the training: rows to learn)."""
    d = _safe(symbol)
    parts = [("market", 1)] if _market_stale() else []
    parts.append(("prices", 1))
    if _sec_stale(_read("stocks", d, "sec.json", default={}) or {}):
        parts.append(("sec", 1))
    px = _read("stocks", d, "prices.json") or {}
    rows = sum(1 for r in px.get("rows") or [] if r["d"] >= TRAIN_FROM) or 4500    # a guess until the prices come
    parts += [("features", 1), ("train", sum(model.work(rows - n, n) for n in features.HORIZONS.values())), ("finish", 1)]
    return parts


def build(symbol):
    symbol = clean_symbol(symbol)
    clock = _Clock(symbol, _plan(symbol))
    with _jobs_lock:
        _clocks[symbol] = clock
    try:
        result = _build(symbol, clock)
        clock.save()
        return result
    finally:
        with _jobs_lock:
            _clocks.pop(symbol, None)


def _build(symbol, clock):
    step = clock.begin
    step("start", "Starting")
    _market(step)
    px, sec, news = _stock(symbol, step)
    step("features", "Building the features")
    dates, X, names, close, labels = frame(symbol)
    start_i = next((i for i, d in enumerate(dates) if d >= TRAIN_FROM), 0)
    start_i = max(start_i, features.WARMUP)
    Xt = X[start_i:]
    clock.plan_train(sum(model.work(int((~np.isnan(labels[h][start_i:])).sum()), n) for h, n in features.HORIZONS.items()))
    fits = {}
    for k, (h, n) in enumerate(features.HORIZONS.items()):
        step("train", f"Training the forecast for {features.HORIZON_NAMES[h]} ahead ({k + 1} of {len(features.HORIZONS)})")
        fits[h] = model.fit(Xt, labels[h][start_i:], n, names, tick=clock.tick)
    if not any(fits.values()):
        raise StockError(f"{symbol}: not enough history to train")
    step("finish", "Checking past forecasts")
    x_now = X[-1]
    cals = _learn(symbol, px, dates, close, fits, start_i)
    horizons = {}
    for h, f in fits.items():
        if not f:
            continue
        horizons[h] = {**model.predict(f, x_now, cals.get(h)), **{k: f[k] for k in ("hit", "base", "auc", "edge", "tested", "base_up", "skill")},
                       "cal": cals.get(h),
                       "drivers": [{**x, "name": features.FEATURE_NAMES.get(x["f"], _feature_name(x["f"]))} for x in f["drivers"]]}
    d = _safe(symbol)
    with open(_file("stocks", d, "model.pkl"), "wb") as fh:
        pickle.dump({"models": {h: f["model"] for h, f in fits.items() if f}, "names": names, "data_end": dates[-1]}, fh)
    live = _keep_score(symbol, dates, close, horizons)
    col = {n: i for i, n in enumerate(names)}
    now_news = [{"k": k, "name": sources.THEME_NAMES[k], "z": _r(x_now[col[f"news_{k}"]])}
                for k, _, _ in sources.THEMES if f"news_{k}" in col]
    result = {
        "symbol": symbol, "name": px["name"], "currency": px["currency"], "price": round(float(close[-1]), 6),
        "data_end": dates[-1], "trained_at": _now(), "rows": len(Xt), "from": dates[start_i],
        "horizons": horizons, "live": live,
        "news_now": {"company": _r(x_now[col["news_company"]]) if "news_company" in col else None, "themes": now_news},
        "sources": {
            "prices": {"rows": len(px["rows"]), "from": px["rows"][0]["d"]},
            "sec": {"quarters": len(sec.get("quarters") or []), "us": bool(sec.get("cik")),
                    "last": max((q["filed"] for q in sec.get("quarters") or []), default=None), "error": sec.get("error", "")},
            "news": {"days": len(news.get("days") or {}), "ok": news.get("ok", False), "error": news.get("error", "")},
            "themes": dict(zip(("ok", "of"), news_status())),
        },
    }
    _write(result, "stocks", d, "result.json")
    _frames[symbol] = (dates, X, names, close)
    refresh_news(symbol)                                     # the news catches up on its own thread
    return result


def _learn(symbol, px, dates, close, fits, start_i):
    """Calibrate each horizon's chance and replay the trades a bot could have made on the test's days
    (learn.py: stocks/<SYMBOL>/learn.npz). {horizon: calibration}. Learning never stops a forecast."""
    cals, by_h = {}, {}
    try:
        rows = {r["d"]: r for r in px["rows"]}
        hi = np.array([rows[d]["h"] if d in rows else c for d, c in zip(dates, close)], float)
        lo = np.array([rows[d]["l"] if d in rows else c for d, c in zip(dates, close)], float)
        for h, f in fits.items():
            if not f:
                continue
            cal = learn.calibrate(f["oos"]["p"], f["oos"]["y"])
            cals[h] = cal
            shown = ((lambda p, c=cal: learn.calibrated(c, p)) if cal and cal["use"]
                     else (lambda p, f=f: model.shown_chance(p, f["base_up"], f["auc"])))
            by_h[h] = learn.candidates(dates, close, hi, lo, f, shown, features.HORIZONS[h], offset=start_i)
        learn.save(_file("stocks", _safe(symbol), "learn.npz"), by_h)
    except Exception:
        log.exception("forecast %s: learning from the test failed", symbol)
    return cals


def learned(horizon, cfg):
    """The bot's learned filter for this horizon and settings, pooled over every stock with a replay (learn.py)."""
    paths = sorted(p for p in (_root() / "stocks").glob("*/learn.npz")) if (_root() / "stocks").exists() else []
    return learn.model_for(paths, horizon, cfg) if paths else None


def _feature_name(f):
    if f.startswith("news_"):
        return "News: " + sources.THEME_NAMES.get(f[5:], f[5:])
    return f


def _r(x, n=2):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) or np.isnan(x) else round(float(x), n)


def _keep_score(symbol, dates, close, horizons):
    """Write today's forecasts down and check the old ones whose horizon has passed."""
    d = _safe(symbol)
    book = _read("stocks", d, "log.json", default=[])
    at = {x: i for i, x in enumerate(dates)}
    seen = {(e["d"], e["h"]) for e in book}
    for h, f in horizons.items():
        if (dates[-1], h) not in seen:
            book.append({"d": dates[-1], "h": h, "p": f["p_up"], "c": round(float(close[-1]), 6)})
    for e in book:
        i = at.get(e["d"])
        n = features.HORIZONS.get(e["h"])
        if "up" not in e and i is not None and n and i + n < len(close):
            e["up"] = bool(close[i + n] > close[i])
    book = book[-3000:]
    _write(book, "stocks", d, "log.json")
    out = {}
    for h in features.HORIZONS:
        done = [e for e in book if e["h"] == h and "up" in e]
        hits = sum(1 for e in done if (e["p"] >= 0.5) == e["up"])
        out[h] = {"checked": len(done), "hits": hits, "rate": round(hits / len(done), 4) if done else None,
                  "waiting": sum(1 for e in book if e["h"] == h and "up" not in e)}
    return out


# ---------------- what the panel asks ----------------
def result(symbol):
    return _read("stocks", _safe(symbol), "result.json")


def scenario(symbol, kind="base", horizon="1m", target=None):
    """A simulation of the price over the horizon: the fan of outcomes, the odds of a rise and of the target."""
    symbol = clean_symbol(symbol)
    if kind not in SCENARIO_NAMES:
        raise StockError("unknown scenario")
    if horizon not in SIM_DAYS:
        raise StockError("unknown horizon")
    res = result(symbol)
    if not res:
        raise StockError(f"{symbol}: no forecast yet")
    fr = _frames.get(symbol)
    if not fr or fr[0][-1] != res["data_end"]:
        dates, X, names, close, _ = frame(symbol)
        fr = _frames[symbol] = (dates, X, names, close)
    dates, X, names, close = fr
    days = SIM_DAYS[horizon]
    lr = np.diff(np.log(close), prepend=np.log(close[0]))
    mh = "1w" if days <= 5 else "1m" if days <= 21 else "3m"
    hz = res["horizons"].get(mh) or {}
    w = 0.0 if not hz.get("auc") else min(1.0, max(0.0, (hz["auc"] - 0.5) / 0.1))
    eps = None
    if kind != "base":
        col = names.index(kind) if kind in names else None
        if kind.startswith("news_") and (col is None or np.isnan(X[:, col]).all()):
            return {"enough": False, "episodes": 0, "nodata": True, "kind": kind, "name": SCENARIO_NAMES[kind]}
        eps = simulate.episodes(kind, X, names, len(close))
    out = simulate.run(float(close[-1]), lr, days, p_up=hz.get("p_up"), skill_w=w, episode_starts=eps,
                       target=target, base_drift=_market_drift())
    out.update(kind=kind, name=SCENARIO_NAMES[kind], horizon=horizon, start=float(close[-1]),
               dates=_future_days(res["data_end"], days), last_date=res["data_end"],
               history=[round(float(x), 6) for x in close[-min(len(close), max(60, days)):]],
               history_dates=dates[-min(len(close), max(60, days)):])
    if eps is not None:
        out["past"] = [{"d": dates[i], "ret": _r(close[min(i + simulate.EPISODE_DAYS, len(close) - 1)] / close[i] - 1, 4)}
                       for i in eps][-12:]
    if target:
        out["history_odds"] = simulate.history_odds(close, days, target)
    return out


def _market_drift():
    """The S&P 500's average daily log return since 1990 (None before it is downloaded)."""
    m = _read("market", "IDX_GSPC.json", default={})
    if len(m) < 1000:
        return None
    c = np.log(np.array([m[k] for k in sorted(m)], dtype=float))
    return float((c[-1] - c[0]) / (len(c) - 1))


def _future_days(last, n):
    """The next n weekdays after `last` (holidays are not known here: close enough for a chart)."""
    d, out = date.fromisoformat(last), []
    while len(out) < n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            out.append(d.isoformat())
    return out


def _feel(vix):
    if vix is None:
        return None
    return "Calm" if vix < 15 else "Normal" if vix < 20 else "Nervous" if vix < 30 else "Fearful"


def _at(series: dict, day: str):
    """(index, sorted keys) of the last date of series on or before day."""
    keys = sorted(series)
    return bisect_right(keys, day) - 1, keys


def context(symbol, day, with_news=True):
    """What the market felt around a day (S&P 500, VIX) and the news about the company then: for the
    tooltip of a candle pattern. Past days are kept on disk: their news does not change. Without
    with_news it answers at once (no GDELT): the panel shows the market first, the news when it comes."""
    symbol = clean_symbol(symbol)
    try:
        d = date.fromisoformat(day)
    except ValueError:
        raise StockError("not a date")
    cached = _read("context", _safe(symbol), day + ".json")
    if cached:
        return cached
    if not _read("market", "IDX_GSPC.json"):
        _market(lambda *a: None)
    sp, vx = _read("market", "IDX_GSPC.json", default={}), _read("market", "IDX_VIX.json", default={})
    out = {"day": day, "market": None, "news": None, "busy": False,
           "search": "https://news.google.com/search?q=" + requests.utils.quote(
               f"{sources.company_query(_name(symbol))} after:{(d - timedelta(days=2)).isoformat()} before:{(d + timedelta(days=2)).isoformat()}")}
    i, keys = _at(sp, day)
    if i >= 5:
        c = [sp[k] for k in keys]
        j, vk = _at(vx, day)
        v = vx[vk[j]] if j >= 0 else None
        out["market"] = {"sp_day": round(c[i] / c[i - 1] - 1, 4), "sp_week": round(c[i] / c[i - 5] - 1, 4),
                         "vix": round(v, 1) if v else None, "feel": _feel(v)}
    if not with_news:
        out["pending"] = d >= sources.GDELT_START
        if not out["pending"]:
            out.update(news=[], note="before")
        return out
    if d < sources.GDELT_START:
        out["news"] = []
        out["note"] = "before"
    else:
        try:
            items = sources.gdelt_articles(sources.company_query(_name(symbol)), d - timedelta(days=1), d + timedelta(days=1))
            for it in items:
                it["s"] = round(sentiment.score(it["title"]), 2)
                it["mood"] = sentiment.label(it["s"])
            out["news"] = items
            avg = sum(x["s"] for x in items) / len(items) if items else None
            out["mood"] = sentiment.label(avg) if avg is not None else None
        except (sources.SourceBusy, requests.RequestException, ValueError):
            out["busy"] = True
    if not out["busy"] and d < date.today() - timedelta(days=3):
        _write(out, "context", _safe(symbol), day + ".json")
    return out


def _name(symbol):
    px = _read("stocks", _safe(symbol), "prices.json")
    if px:
        return px["name"]
    try:
        from .. import markets
        return markets.day_quote(symbol)["name"]
    except Exception:                                        # noqa: BLE001
        return symbol


def news(symbol):
    """Today's headlines with their mood (cached half an hour)."""
    symbol = clean_symbol(symbol)
    hit = _heads.get(symbol)
    if hit and time.time() - hit[0] < HEADLINES_S:
        return hit[1]
    res = result(symbol) or {}
    items = sources.headlines(symbol, res.get("name") or symbol)
    for it in items:
        it["s"] = round(sentiment.score(it["title"]), 2)
        it["mood"] = sentiment.label(it["s"])
    avg = round(sum(i["s"] for i in items) / len(items), 2) if items else None
    out = {"items": items, "mood": avg, "label": sentiment.label(avg) if avg is not None else None}
    _heads[symbol] = (time.time(), out)
    return out
