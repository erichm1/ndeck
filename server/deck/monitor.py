"""Resource monitor: this PC, the deck and the phones, now and over the last hour.

- This PC: a thread samples CPU, memory, disk, network and battery every SAMPLE_S seconds (psutil).
- The deck: it sends its numbers with the lock check it already makes every few seconds
  (GET /api/board/lock/?hp=<free heap>&hs=<heap size>&rs=<WiFi dBm>&up=<uptime s>&tc=<chip °C x10>&bt=<0|1>),
  so watching it costs no extra request.
- A phone: the phone remote and the web panel on a phone POST what the browser knows (battery,
  charging, network) every PHONE_EVERY_S seconds while they are open.

Only kept in memory: a restart starts the history again. The Monitor tab reads snapshot(), the
deck's Monitor view board()."""
import os
import platform
import socket
import threading
import time
from collections import deque

SAMPLE_S = 3
KEEP = 3600 // SAMPLE_S                 # an hour of samples
DECK_KEEP = 400                         # the deck reports every 3 to 15 s: an hour or more
PHONE_KEEP = 360
PHONE_EVERY_S = 15
PHONE_GONE_S = 120                      # a phone that stopped reporting is shown as away
MAX_PHONES = 4
SERIES_MAX = 240                        # points per series sent to the panel (longer windows are averaged)

_lock = threading.Lock()
_started = False
_pc = deque(maxlen=KEEP)                # (t, cpu %, ram %, disk %, up KB/s, down KB/s, battery % | None)
_pc_info = {}
_net = None                             # (t, bytes sent, bytes received) at the last sample
_deck = {}                              # device id -> {"last": {...}, "series": deque((t, heap %, rssi, °C))}
_phones = {}                            # phone id -> {"last": {...}, "series": deque((t, battery %))}


def _psutil():
    try:
        import psutil
        return psutil
    except ImportError:                  # requirements.txt has it; an old env may not
        return None


def _disk_root():
    return (os.environ.get("SystemDrive", "C:") + "\\") if os.name == "nt" else "/"


def sample_pc(now=None):
    """One sample of this PC (also the first one, before the thread runs)."""
    global _net
    ps = _psutil()
    if ps is None:
        return None
    now = time.time() if now is None else now
    cpu = ps.cpu_percent(None)
    vm = ps.virtual_memory()
    try:
        disk = ps.disk_usage(_disk_root()).percent
    except OSError:
        disk = None
    up = down = 0.0
    try:
        n = ps.net_io_counters()
        if _net and now > _net[0]:
            dt = now - _net[0]
            up = max(0.0, (n.bytes_sent - _net[1]) / dt / 1024)
            down = max(0.0, (n.bytes_recv - _net[2]) / dt / 1024)
        _net = (now, n.bytes_sent, n.bytes_recv)
    except (OSError, AttributeError):
        pass
    bat = plugged = None
    try:
        b = ps.sensors_battery()
        if b is not None:
            bat, plugged = round(b.percent), bool(b.power_plugged)
    except (OSError, AttributeError, NotImplementedError):
        pass
    row = (now, round(cpu, 1), round(vm.percent, 1), disk, round(up, 1), round(down, 1), bat)
    with _lock:
        _pc.append(row)
        if not _pc_info:
            freq = ps.cpu_freq()
            _pc_info.update(name=socket.gethostname()[:40], os=f"{platform.system()} {platform.release()}",
                            cores=ps.cpu_count() or 0, mhz=round(freq.max or freq.current) if freq else 0,
                            ram_total=vm.total, boot=ps.boot_time())
        _pc_info.update(plugged=plugged, procs=len(ps.pids()), ram_used=vm.used,
                        disk_total=ps.disk_usage(_disk_root()).total if disk is not None else 0)
    return row


def _loop():
    while True:
        try:
            sample_pc()
        except Exception:                # never let the sampler die
            pass
        time.sleep(SAMPLE_S)


def start():
    """Sample this PC in the background (once per process)."""
    global _started
    with _lock:
        if _started:
            return
        _started = True
    if _psutil() is not None:
        _psutil().cpu_percent(None)      # the first reading is always 0: prime it
    threading.Thread(target=_loop, daemon=True, name="monitor").start()


# ---------------- the deck ----------------
def _num(v, lo, hi, cast=float):
    try:
        x = cast(v)
    except (TypeError, ValueError):
        return None
    return x if lo <= x <= hi else None


def note_deck(device_id, params, now=None):
    """The numbers the deck sent with its lock check (missing ones: an older firmware)."""
    hp, hs = _num(params.get("hp"), 0, 1 << 24, int), _num(params.get("hs"), 1, 1 << 24, int)
    if hp is None or hs is None:
        return
    now = time.time() if now is None else now
    heap = round(100 * (1 - hp / hs), 1) if hs >= hp else None
    rssi = _num(params.get("rs"), -127, 0, int)
    rssi = rssi if rssi else None                     # 0: not connected
    tc = _num(params.get("tc"), -400, 1500, int)
    temp = round(tc / 10, 1) if tc is not None else None
    last = {"t": now, "heap": heap, "heap_free": hp, "heap_size": hs, "rssi": rssi, "temp": temp,
            "uptime": _num(params.get("up"), 0, 1 << 31, int), "ble": params.get("bt") == "1",
            "firmware": str(params.get("fw", ""))[:16]}
    with _lock:
        d = _deck.setdefault(device_id, {"series": deque(maxlen=DECK_KEEP)})
        d["last"] = last
        d["series"].append((now, heap, rssi, temp))


# ---------------- phones ----------------
def note_phone(pid, data, user="", now=None):
    """What a phone's browser reported (battery, network)."""
    pid = str(pid or "")[:40]
    if not pid:
        return False
    now = time.time() if now is None else now
    level = _num(data.get("battery"), 0, 1)
    last = {"t": now, "name": str(data.get("name") or "Phone")[:30], "user": str(user)[:40],
            "battery": round(level * 100) if level is not None else None,
            "charging": bool(data.get("charging")) if data.get("charging") is not None else None,
            "net": str(data.get("net") or "")[:12], "type": str(data.get("type") or "")[:12],
            "downlink": _num(data.get("downlink"), 0, 10000), "rtt": _num(data.get("rtt"), 0, 60000, int),
            "memory": _num(data.get("memory"), 0, 1024), "cores": _num(data.get("cores"), 0, 256, int)}
    with _lock:
        if pid not in _phones and len(_phones) >= MAX_PHONES:     # the one heard from longest ago goes
            del _phones[min(_phones, key=lambda k: _phones[k]["last"]["t"])]
        p = _phones.setdefault(pid, {"series": deque(maxlen=PHONE_KEEP)})
        p["last"] = last
        p["series"].append((now, last["battery"]))
    return True


# ---------------- what the panel and the deck read ----------------
def _series(rows, cols, since, names):
    """Columns of the rows after `since`, averaged down to SERIES_MAX points."""
    rows = [r for r in rows if r[0] >= since]
    step = max(1, -(-len(rows) // SERIES_MAX))
    out = {n: [] for n in ["t", *names]}
    for i in range(0, len(rows), step):
        chunk = rows[i:i + step]
        out["t"].append(round(chunk[-1][0], 1))
        for n, c in zip(names, cols):
            vals = [r[c] for r in chunk if r[c] is not None]
            out[n].append(round(sum(vals) / len(vals), 1) if vals else None)
    return out


def snapshot(window_s=300, device_id=None, now=None):
    """Everything the Monitor tab shows: now, and the series over the window."""
    now = time.time() if now is None else now
    if not _pc:
        sample_pc(now)
    since = now - window_s
    with _lock:
        pc_rows, info = list(_pc), dict(_pc_info)
        deck = _deck.get(device_id) if device_id is not None else None
        deck_last, deck_rows = (dict(deck["last"]), list(deck["series"])) if deck else (None, [])
        phones = [(pid, dict(p["last"]), list(p["series"])) for pid, p in _phones.items()]
    pc = None
    if pc_rows:
        t, cpu, ram, disk, up, down, bat = pc_rows[-1]
        pc = {**info, "t": t, "cpu": cpu, "ram": ram, "disk": disk, "up": up, "down": down, "battery": bat,
              "uptime": round(now - info["boot"]) if info.get("boot") else None,
              "series": _series(pc_rows, [1, 2, 4, 5], since, ["cpu", "ram", "up", "down"])}
    d = None
    if deck_last:
        d = {**deck_last, "age": round(now - deck_last["t"]),
             "series": _series(deck_rows, [1, 2, 3], since, ["heap", "rssi", "temp"])}
    ph = []
    for pid, last, rows in sorted(phones, key=lambda p: -p[1]["t"]):
        age = round(now - last["t"])
        ph.append({**last, "id": pid, "age": age, "away": age > PHONE_GONE_S,
                   "series": _series(rows, [1], since, ["battery"])})
    return {"t": now, "window": window_s, "sample_s": SAMPLE_S, "pc": pc, "deck": d, "phones": ph}


DECK_WINDOWS = (300, 1800, 3600)                # the deck's 5 min, 30 min and 1 h
DECK_POINTS = 60


def _buckets(rows, col, since, window):
    """DECK_POINTS averages over equal slices of the window (-1: no sample in that slice)."""
    w = window / DECK_POINTS
    sums, counts = [0.0] * DECK_POINTS, [0] * DECK_POINTS
    for r in rows:
        i = int((r[0] - since) // w)
        if 0 <= i < DECK_POINTS and r[col] is not None:
            sums[i] += r[col]
            counts[i] += 1
    return [round(s / c) if c else -1 for s, c in zip(sums, counts)]


def wifi_quality(rssi):
    """dBm -> 0..100 % (-100 dBm or less: 0, -50 or more: 100)."""
    return None if rssi is None else max(0, min(100, 2 * (rssi + 100)))


def board(window_s=300, device_id=None, now=None):
    """The deck's Monitor view (GET /api/board/monitor/?w=300|1800|3600): this PC, the deck and the
    phone, so the deck switches between them at once. Short keys, whole numbers; each series is
    DECK_POINTS averages over the window in time order (-1: nothing in that slice).
      PC     c r d (%), u w (KB/s up, down), b bc (battery, plugged), h m (CPU, RAM series)
      deck   dh dq (memory in use, WiFi quality series)
      phone  p (battery, -1 unknown, -2 no phone), pc (charging), pn (network), pa (s since heard),
             pm (name), pl (downlink Mbps x10), pt (round trip ms), pg (memory GB), pb (battery series)"""
    now = time.time() if now is None else now
    window_s = window_s if window_s in DECK_WINDOWS else DECK_WINDOWS[0]
    if not _pc:
        sample_pc(now)
    since = now - window_s
    with _lock:
        rows = [r for r in _pc if r[0] > since]
        info = dict(_pc_info)
        deck = _deck.get(device_id)
        deck_rows = [r for r in deck["series"] if r[0] > since] if deck else []
        live = [p for p in _phones.values() if now - p["last"]["t"] <= PHONE_GONE_S]
        phone = max(live, key=lambda p: p["last"]["t"]) if live else None
        phone_rows = [r for r in phone["series"] if r[0] > since] if phone else []
        phone = dict(phone["last"]) if phone else None
    out = {"ok": 1 if rows else 0, "n": info.get("name", "PC")[:14], "win": window_s}
    if rows:
        t, cpu, ram, disk, up, down, bat = rows[-1]
        out.update(c=round(cpu), r=round(ram), d=round(disk) if disk is not None else -1,
                   u=round(up), w=round(down), b=bat if bat is not None else -1,
                   bc=1 if info.get("plugged") else 0,
                   h=_buckets(rows, 1, since, window_s), m=_buckets(rows, 2, since, window_s))
    q = [(r[0], wifi_quality(r[2])) for r in deck_rows]
    out.update(dh=_buckets(deck_rows, 1, since, window_s), dq=_buckets(q, 1, since, window_s))
    if phone:
        out.update(p=phone["battery"] if phone["battery"] is not None else -1,
                   pc=1 if phone["charging"] else 0, pn=(phone["type"] or phone["net"] or "")[:8],
                   pa=round(now - phone["t"]), pm=phone["name"][:14],
                   pl=round(phone["downlink"] * 10) if phone["downlink"] is not None else -1,
                   pt=phone["rtt"] if phone["rtt"] is not None else -1,
                   pg=round(phone["memory"]) if phone["memory"] is not None else -1,
                   pb=_buckets(phone_rows, 1, since, window_s))
    else:
        out["p"] = -2                                   # no phone reporting
    return out


def reset():
    """Forget everything (tests)."""
    global _net
    with _lock:
        _pc.clear(); _pc_info.clear(); _deck.clear(); _phones.clear()
        _net = None
