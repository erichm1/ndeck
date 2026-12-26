"""Claude Code usage on this PC, for the deck (clock-screen card and Claude view) and the web page.

Claude Code writes every conversation to ~/.claude/projects/<project>/<session>.jsonl (subagents
in subfolders). Each assistant reply carries the API usage: input_tokens, output_tokens,
cache_creation_input_tokens, cache_read_input_tokens. One reply can be split over several lines
(one per content block) with the same message id: it is counted once.

Everything is local: the files are only read on this PC, and only the totals go to the deck on
the LAN. Nothing is asked from Anthropic, so the gauges are estimates against your own busiest
5-hour block / day / week, not your plan's real limits (which only Anthropic knows).

Totals:
  day / week / month   since local midnight / Monday 00:00 / the 1st, each with the change
                       against the same point of the previous period (today until now vs
                       yesterday until the same time, and so on)
  5-hour block         the window Claude plans count usage in: it starts at the hour of the first
                       reply after a 5-hour pause and ends 5 hours later
  7-day window         the same idea over 7 days (the weekly reset)
Token counts include the cache reads and writes (like the usage the API reports), output apart.

Plan: read from Claude Code's own sign-in files (plan, billing, since when, extra usage). The
tokens and the e-mail in those files are never read out or sent anywhere.
"""
import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

BLOCK = timedelta(hours=5)
WEEK = timedelta(days=7)
KEEP = timedelta(days=70)           # last month + this month, and enough history for the peaks
CACHE_SECONDS = 20

PLANS = {"free": "Free", "pro": "Pro", "max": "Max", "team": "Team", "enterprise": "Enterprise"}
BILLING = {"google_play_subscription": "Google Play", "apple_subscription": "App Store",
           "stripe_subscription": "Card", "stripe": "Card"}


def config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude"))


def projects_dir() -> Path:
    return config_dir() / "projects"


class _File:
    __slots__ = ("offset", "rows")

    def __init__(self):
        self.offset = 0
        self.rows = []              # (datetime local, key, total, output, model, session)


_files: dict[str, _File] = {}
_lock = threading.Lock()
_cache = {"at": 0.0, "data": None}


def _parse_line(line: str):
    if '"usage"' not in line or '"assistant"' not in line:
        return None
    try:
        d = json.loads(line)
    except ValueError:
        return None
    if d.get("type") != "assistant":
        return None
    m = d.get("message") or {}
    u = m.get("usage") or {}
    if not u or m.get("model") == "<synthetic>":
        return None
    try:
        ts = datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
    except (KeyError, ValueError, AttributeError):
        return None
    out = int(u.get("output_tokens") or 0)
    total = (int(u.get("input_tokens") or 0) + out + int(u.get("cache_creation_input_tokens") or 0)
             + int(u.get("cache_read_input_tokens") or 0))
    key = f'{m.get("id", "")}:{d.get("requestId", "")}'
    return ts, key, total, out, m.get("model") or "", d.get("sessionId") or ""


def _read_new(path: Path, f: _File, since: datetime):
    """Only the bytes added since the last call (the current session's file keeps growing)."""
    size = path.stat().st_size
    if size < f.offset:                     # rewritten: start again
        f.offset, f.rows = 0, []
    if size == f.offset:
        return
    with path.open("rb") as fh:
        fh.seek(f.offset)
        chunk = fh.read(size - f.offset)
    end = chunk.rfind(b"\n")
    if end < 0:
        return                              # half-written line: next time
    f.offset += end + 1
    for raw in chunk[:end].split(b"\n"):
        row = _parse_line(raw.decode("utf-8", "replace"))
        if row and row[0] >= since:
            f.rows.append(row)


def _rows(now: datetime):
    root = projects_dir()
    since = now - KEEP
    cutoff = time.time() - KEEP.total_seconds()
    rows, seen = [], set()
    if not root.is_dir():
        return rows
    live = set()
    for path in root.rglob("*.jsonl"):
        try:
            if path.stat().st_mtime < cutoff:
                continue
            key = str(path)
            live.add(key)
            f = _files.setdefault(key, _File())
            _read_new(path, f, since)
            f.rows = [r for r in f.rows if r[0] >= since]
            for r in f.rows:
                if r[1] not in seen:
                    seen.add(r[1])
                    rows.append(r)
        except OSError:
            continue
    for gone in set(_files) - live:
        _files.pop(gone, None)
    rows.sort(key=lambda r: r[0])
    return rows


def model_family(model: str) -> str:
    """claude-opus-5-5 -> "opus" (the colour of the badge)"""
    for fam in ("opus", "sonnet", "haiku", "fable"):
        if fam in model:
            return fam
    return "other" if model else ""


def short_model(model: str) -> str:
    """claude-opus-5-5 -> "Opus 5.5" """
    parts = model.replace("claude-", "").split("-")
    if not parts or not parts[0]:
        return ""
    nums = [p for p in parts[1:] if p.isdigit() and len(p) <= 2]
    return parts[0].capitalize() + (" " + ".".join(nums) if nums else "")


_short_model = short_model                  # older name


def _windows(rows, length):
    """Usage windows (5-hour blocks, 7-day windows): [start, tokens, output, replies]. A window starts at
    the hour of the first reply after the previous one ended."""
    out = []
    for r in rows:
        if not out or r[0] >= out[-1][0] + length:
            out.append([r[0].replace(minute=0, second=0, microsecond=0), 0, 0, 0])
        w = out[-1]
        w[1] += r[2]
        w[2] += r[3]
        w[3] += 1
    return out


def _sum(rows, start, end=None):
    sel = [r for r in rows if r[0] >= start and (end is None or r[0] < end)]
    return sum(r[2] for r in sel), sum(r[3] for r in sel), len(sel), sel


def _change(cur, prev):
    if not prev:
        return None
    return round((cur - prev) * 100 / prev)


def _pct(cur, peak):
    if not peak:
        return 100 if cur else 0
    return round(cur * 100 / peak)


def _left(end, now):
    return max(0, int((end - now).total_seconds() // 60))


def _elapsed(start, length, now):
    """How much of a window has gone, in % (the gauge counts down to its reset)."""
    return max(0, min(100, round((now - start) / length * 100)))


def _month_start(d: datetime, back=0):
    y, m = d.year, d.month - back
    while m < 1:
        y, m = y - 1, m + 12
    return d.replace(year=y, month=m, day=1, hour=0, minute=0, second=0, microsecond=0)


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def subscription() -> dict:
    """The plan Claude Code is signed in with. Only these fields are read: never the tokens or the e-mail."""
    base = config_dir()
    cred = (_read_json(base / ".credentials.json").get("claudeAiOauth") or {})
    cfg_path = (base / ".claude.json") if os.environ.get("CLAUDE_CONFIG_DIR") else (Path.home() / ".claude.json")
    acct = _read_json(cfg_path).get("oauthAccount") or {}
    raw = (cred.get("subscriptionType") or (acct.get("organizationType") or "").replace("claude_", "") or "").lower()
    tier = (cred.get("rateLimitTier") or "").lower()
    plan = PLANS.get(raw, raw.capitalize())
    for x in ("20x", "5x"):
        if plan == "Max" and x in tier:
            plan = f"Max {x}"
    now_ms = time.time() * 1000
    exp = cred.get("refreshTokenExpiresAt")
    signed_in = bool(cred.get("refreshToken") or cred.get("accessToken")) and (not exp or exp > now_ms)
    since = (acct.get("subscriptionCreatedAt") or "")[:10] or None
    billing = acct.get("billingType") or ""
    return {
        "plan": plan,
        "paid_until": paid_until(since),
        "status": "Active" if signed_in and plan else ("Signed out" if plan else "Not signed in"),
        "active": bool(signed_in and plan),
        "billing": BILLING.get(billing, billing.replace("_", " ").capitalize()),
        "since": since,
        "extra_usage": bool(acct.get("hasExtraUsageEnabled")),
    }


def paid_until(since, today=None):
    """Next monthly renewal after today, from the day the subscription started (Claude Code only stores
    the start date, so a monthly plan is assumed). "2026-08-28" -> "2026-12-28" on 7 Dec 2026."""
    import calendar
    from datetime import date
    if not since:
        return None
    try:
        start = date.fromisoformat(since[:10])
    except ValueError:
        return None
    today = today or date.today()
    y, m = today.year, today.month
    for _ in range(2):
        d = date(y, m, min(start.day, calendar.monthrange(y, m)[1]))
        if d > today:
            return d.isoformat()
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return None


def summary(now: datetime | None = None) -> dict:
    """Totals for the deck and the web page (cached for a few seconds)."""
    with _lock:
        if now is None and _cache["data"] and time.time() - _cache["at"] < CACHE_SECONDS:
            return _cache["data"]
        now_ = now or datetime.now()
        rows = _rows(now_)
        data = _compute(rows, now_)
        if now is None:
            _cache.update(at=time.time(), data=data)
        return data


def _by_model(rows):
    """Tokens, output and replies per model, the most used first."""
    per = {}
    for r in rows:
        m = per.setdefault(r[4], [0, 0, 0])
        m[0] += r[2]
        m[1] += r[3]
        m[2] += 1
    total = sum(m[0] for m in per.values()) or 1
    return sorted(({"id": k, "name": short_model(k), "family": model_family(k), "tokens": t, "output": o, "replies": n,
                    "share": round(t * 100 / total)} for k, (t, o, n) in per.items()), key=lambda x: -x["tokens"])


def _compute(rows, now):
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    monday = midnight - timedelta(days=midnight.weekday())
    month = _month_start(now)

    # ---- day / week / month with the change against the same point of the previous period ----
    def period(start, prev_start, prev_end):
        t, o, n, _ = _sum(rows, start)
        pt, _, _, _ = _sum(rows, prev_start, prev_end)
        return {"tokens": t, "output": o, "replies": n, "prev": pt, "change": _change(t, pt)}

    last_month = _month_start(now, 1)
    prev_month_end = min(last_month + (now - month), month)
    periods = {
        "day": period(midnight, midnight - timedelta(days=1), now - timedelta(days=1)),
        "week": period(monday, monday - WEEK, now - WEEK),
        "month": period(month, last_month, prev_month_end),
    }

    # ---- 5-hour block ----
    blocks = _windows(rows, BLOCK)
    cur_b = blocks[-1] if blocks and now < blocks[-1][0] + BLOCK else None
    past_b = [b[1] for b in blocks if b is not cur_b]
    b_tok = cur_b[1] if cur_b else 0
    block = {
        "active": cur_b is not None,
        "start": cur_b[0].strftime("%H:%M") if cur_b else None,
        "resets": (cur_b[0] + BLOCK).strftime("%H:%M") if cur_b else None,
        "minutes_left": _left(cur_b[0] + BLOCK, now) if cur_b else 0,
        "tokens": b_tok, "output": cur_b[2] if cur_b else 0, "replies": cur_b[3] if cur_b else 0,
        "peak": max(past_b, default=0), "pct": _pct(b_tok, max(past_b, default=0)) if cur_b else 0,
        "time_pct": _elapsed(cur_b[0], BLOCK, now) if cur_b else 0,
    }

    # ---- today (gauge resets at midnight) ----
    per_day, per_day_out, per_day_n = {}, {}, {}
    for r in rows:
        k = r[0].date()
        per_day[k] = per_day.get(k, 0) + r[2]
        per_day_out[k] = per_day_out.get(k, 0) + r[3]
        per_day_n[k] = per_day_n.get(k, 0) + 1
    d_tok = per_day.get(midnight.date(), 0)
    d_peak = max((v for k, v in per_day.items() if k != midnight.date()), default=0)
    today_t, today_o, today_n, today_rows = _sum(rows, midnight)
    day = {"tokens": d_tok, "peak": d_peak, "pct": _pct(d_tok, d_peak),
           "resets": "00:00", "minutes_left": _left(midnight + timedelta(days=1), now),
           "time_pct": _elapsed(midnight, timedelta(days=1), now)}

    # ---- 7-day window (weekly reset) ----
    weeks = _windows(rows, WEEK)
    cur_w = weeks[-1] if weeks and now < weeks[-1][0] + WEEK else None
    past_w = [w[1] for w in weeks if w is not cur_w]
    w_tok = cur_w[1] if cur_w else 0
    w_end = cur_w[0] + WEEK if cur_w else None
    week = {"active": cur_w is not None, "tokens": w_tok, "peak": max(past_w, default=0),
            "pct": _pct(w_tok, max(past_w, default=0)) if cur_w else 0,
            "start": cur_w[0].strftime("%a %H:%M") if cur_w else None,
            "resets": w_end.strftime("%a %H:%M") if cur_w else None,
            "resets_date": w_end.strftime("%Y-%m-%d %H:%M") if cur_w else None,
            "minutes_left": _left(w_end, now) if cur_w else 0,
            "time_pct": _elapsed(cur_w[0], WEEK, now) if cur_w else 0}

    # ---- models: today's (this week's before the first reply) for the deck, the last 30 days for the web page ----
    latest = rows[-1][4] if rows else ""
    models = _by_model(today_rows or [r for r in rows if r[0] >= monday])
    top = models[0]["id"] if models else latest

    # ---- last 30 days, for the web page's chart and its models ----
    days = [(midnight - timedelta(days=i)).date() for i in range(29, -1, -1)]
    models_30d = _by_model([r for r in rows if r[0].date() >= days[0]])
    daily = [{"date": d.isoformat(), "tokens": per_day.get(d, 0), "output": per_day_out.get(d, 0),
              "replies": per_day_n.get(d, 0)} for d in days]

    return {
        "ok": root_ok(),
        "now": now.strftime("%H:%M"),
        "block": block,
        "day": day,
        "week": week,
        "today": {"tokens": today_t, "output": today_o, "replies": today_n,
                  "sessions": len({r[5] for r in today_rows})},
        "periods": periods,
        "model": short_model(top),
        "current_model": {"id": latest, "name": short_model(latest), "family": model_family(latest)},
        "models": models,
        "models_30d": models_30d,
        "daily": daily,
        "subscription": subscription(),
        "last": rows[-1][0].strftime("%H:%M") if rows else None,
    }


def root_ok() -> bool:
    return projects_dir().is_dir()


def board_summary() -> dict:
    """Compact form for the deck (small JSON). Card: ok act bt bo bn bl br td to tn ts m last.
    Claude view: dt dc wt wc mt mc (tokens + % change; change null = no earlier data), gauges
    5-hour block / day / 7-day window: g?t (% of the window gone: the ring), g?k (tokens), g? (% of
    your busiest such window), g?r (reset time), g?l (minutes left), cm cf (model
    in use + family), pl pa pu (plan, signed in, paid until "28 Dec")."""
    s = summary()
    b, t, p, sub = s["block"], s["today"], s["periods"], s["subscription"]
    cm = s["current_model"]
    until = ""
    if sub["paid_until"]:
        d = datetime.strptime(sub["paid_until"], "%Y-%m-%d")
        until = f"{d.day} {d.strftime('%b')}"
    return {"ok": 1 if s["ok"] else 0, "act": 1 if b["active"] else 0,
            "bt": b["tokens"], "bo": b["output"], "bn": b["replies"], "bl": b["minutes_left"],
            "br": b["resets"] or "", "td": t["tokens"], "to": t["output"], "tn": t["replies"],
            "ts": t["sessions"], "m": s["model"][:12], "last": s["last"] or "",
            "dt": p["day"]["tokens"], "dc": p["day"]["change"],
            "wt": p["week"]["tokens"], "wc": p["week"]["change"],
            "mt": p["month"]["tokens"], "mc": p["month"]["change"],
            "gb": b["pct"], "gbt": b["time_pct"], "gbk": b["tokens"], "gbr": b["resets"] or "", "gbl": b["minutes_left"],
            "gd": s["day"]["pct"], "gdt": s["day"]["time_pct"], "gdk": s["day"]["tokens"],
            "gdr": s["day"]["resets"], "gdl": s["day"]["minutes_left"],
            "gw": s["week"]["pct"], "gwt": s["week"]["time_pct"], "gwk": s["week"]["tokens"],
            "gwr": s["week"]["resets"] or "", "gwl": s["week"]["minutes_left"],
            "cm": (cm["name"] or s["model"])[:12], "cf": cm["family"] or model_family(s["model"].lower()),
            "pl": sub["plan"][:12], "pa": 1 if sub["active"] else 0, "pu": until}
