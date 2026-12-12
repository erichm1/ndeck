"""Where this PC is: Windows Location (Wi-Fi based, usually tens of metres), for the deck's clock screen.

- A thread reads the position every READ_EVERY_S (started with the manager, like the trading bot). Location
  must be on in Windows Settings > Privacy > Location; when it is off the clock shows no position.
- The deck gets la, lo (and g, the map's version) in its lock poll (lock.board_state), and downloads the
  minimap when g changes: GET /api/board/geo/map/ -> MAP_W x MAP_H RGB565 (little-endian, like wallpapers).
- The map is made of OpenStreetMap tiles (https://www.openstreetmap.org/copyright), cached in
  server/map_cache/ for a week: OpenStreetMap sees which area is asked for, never who asks.
- Each reading is logged (GeoLog: coordinates, accuracy and the street nearby) for the Position log in
  NUI.os. The street comes from OpenStreetMap Nominatim, which receives the coordinates: asked only
  after a move of more than MOVED_M, and never when DECK_GEO_STREETS=0 in .env.
"""
import asyncio
import io
import json
import math
import zlib
import threading
import time
from pathlib import Path

import numpy as np
import requests
from django.conf import settings
from PIL import Image, ImageDraw

READ_EVERY_S = 120
MOVED_M = 25                       # a new map when the position moved this much
MAP_W, MAP_H = 72, 64              # the deck's minimap
MAP_ZOOM = 15
TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
TILE_DAYS = 7
UA = "Mozilla/5.0 (compatible; deck-minimap/1.0)"
LOG_DAYS = 30                      # the Position log keeps this many days
NOMINATIM = "https://nominatim.openstreetmap.org/reverse"
GEOCODE_UA = "NUI.os position log"
_lock = threading.Lock()
_s = {"lat": None, "lon": None, "acc": None, "at": 0.0, "ver": 0, "error": "", "source": ""}
_maps = {}
_started = False
_loaded = threading.Event()


def cache_dir() -> Path:
    return Path(getattr(settings, "MAP_CACHE_DIR", Path(settings.BASE_DIR) / "map_cache"))


def _saved_file() -> Path:
    return cache_dir() / "position.json"


def _load():
    """The last position, kept across restarts: the deck keeps its map while the manager starts again."""
    try:
        d = json.loads(_saved_file().read_text(encoding="utf-8"))
        lat, lon = float(d["lat"]), float(d["lon"])
    except (OSError, ValueError, KeyError, TypeError):
        return
    with _lock:
        if _s["lat"] is None:
            _s.update(lat=lat, lon=lon, acc=d.get("acc"), at=float(d.get("at") or 0), ver=version(lat, lon),
                      source=d.get("source") or "windows")


def _save():
    s = state()
    try:
        cache_dir().mkdir(parents=True, exist_ok=True)
        _saved_file().write_text(json.dumps({k: s[k] for k in ("lat", "lon", "acc", "at", "source")}), encoding="utf-8")
    except OSError:
        pass


def version(lat, lon):
    """The map's version: from where it is (about 10 m), so it is the same after a restart."""
    return (zlib.crc32(f"{lat:.4f},{lon:.4f}".encode()) & 0x7FFFFFFF) or 1


def state():
    if _s["lat"] is None and not _loaded.is_set():
        _loaded.set()
        _load()
    with _lock:
        return dict(_s)


def distance_m(a_lat, a_lon, b_lat, b_lon):
    r = 6371000
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def set_position(lat, lon, acc=None, source="windows"):
    """A new reading: a new map (its version) when it moved more than MOVED_M (or is the first)."""
    state()                                       # the saved position first
    with _lock:
        moved = _s["lat"] is None or distance_m(_s["lat"], _s["lon"], lat, lon) > MOVED_M
        if moved:                                 # within MOVED_M the map (and its centre) stays
            _s.update(lat=round(lat, 6), lon=round(lon, 6), ver=version(lat, lon))
        _s.update(acc=round(acc) if acc is not None else None, at=time.time(), error="", source=source)
    if moved:
        _save()
    return moved


def read_windows():
    """(lat, lon, accuracy m) from Windows Location. RuntimeError when Location is off or denied."""
    from winrt.windows.devices.geolocation import GeolocationAccessStatus, Geolocator

    async def run():
        if await Geolocator.request_access_async() != GeolocationAccessStatus.ALLOWED:
            raise RuntimeError("Location is off: turn it on in Windows Settings > Privacy > Location")
        pos = await Geolocator().get_geoposition_async()
        c = pos.coordinate
        return c.point.position.latitude, c.point.position.longitude, c.accuracy
    return asyncio.run(run())


def refresh():
    try:
        lat, lon, acc = read_windows()
    except Exception as e:                       # off, denied, no Wi-Fi, not Windows
        with _lock:
            _s["error"] = str(e)[:120] or type(e).__name__
        return False
    if set_position(lat, lon, acc):
        from . import lock
        lock.push()                              # the deck hears the new position now (not in 15 s)
    try:
        log_point(lat, lon, acc)
    except Exception:                            # the log never stops the position
        pass
    return True


# ---------------- the Position log ----------------
_street = {"lat": None, "lon": None, "name": ""}      # the last street looked up, and where


def street_name(lat, lon):
    """The street near (lat, lon), e.g. "Avenue Anatole France, 5 · Gros-Caillou, Paris", or "".
    Within MOVED_M of the last lookup the same name (Nominatim asks for one request a second at most:
    this is one every 2 minutes at most, and only after a move)."""
    if not getattr(settings, "DECK_GEO_STREETS", True):
        return ""
    if _street["lat"] is not None and distance_m(_street["lat"], _street["lon"], lat, lon) <= MOVED_M:
        return _street["name"]
    r = requests.get(NOMINATIM, params={"format": "jsonv2", "lat": f"{lat:.5f}", "lon": f"{lon:.5f}",
                                        "zoom": 18, "addressdetails": 1},
                     headers={"User-Agent": GEOCODE_UA}, timeout=10)
    r.raise_for_status()
    a = r.json().get("address") or {}
    road = a.get("road") or a.get("pedestrian") or a.get("footway") or a.get("path") or ""
    if road and a.get("house_number"):
        road += ", " + a["house_number"]
    area = ", ".join(x for x in (a.get("suburb") or a.get("neighbourhood") or a.get("quarter"),
                                 a.get("city") or a.get("town") or a.get("village") or a.get("municipality")) if x)
    name = " · ".join(x for x in (road, area) if x)[:200]
    _street.update(lat=lat, lon=lon, name=name)
    return name


def log_point(lat, lon, acc=None, source="windows"):
    """Save one reading in the Position log (and drop what is older than LOG_DAYS)."""
    from datetime import timedelta

    from django.utils import timezone

    from .models import GeoLog
    try:
        street = street_name(lat, lon)
    except Exception:                            # offline, Nominatim busy: the coordinates still go in
        street = ""
    GeoLog.objects.create(lat=round(lat, 6), lon=round(lon, 6), acc=round(acc) if acc is not None else None,
                          street=street, source=source)
    GeoLog.objects.filter(at__lt=timezone.now() - timedelta(days=LOG_DAYS)).delete()


def _loop():
    while True:
        refresh()
        time.sleep(READ_EVERY_S)


def start():
    """Read the position in the background (once per process)."""
    global _started
    with _lock:
        if _started:
            return
        _started = True
    threading.Thread(target=_loop, daemon=True, name="geo").start()


# ---- the minimap ----
def _tile(z, x, y):
    n = 2 ** z
    x %= n
    if not 0 <= y < n:
        return Image.new("RGB", (256, 256), (170, 211, 223))
    f = cache_dir() / str(z) / str(x) / f"{y}.png"
    if f.exists() and time.time() - f.stat().st_mtime < TILE_DAYS * 86400:
        return Image.open(f).convert("RGB")
    r = requests.get(TILE_URL.format(z=z, x=x, y=y), headers={"User-Agent": UA}, timeout=8)
    r.raise_for_status()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(r.content)
    return Image.open(io.BytesIO(r.content)).convert("RGB")


def render(lat, lon, w, h, zoom=MAP_ZOOM, acc=None, scale=2):
    """A w x h picture of the map around (lat, lon), the position as a red dot (and its accuracy as a
    blue ring). Drawn at `scale` times the size, then made smaller (sharper streets)."""
    n = 2 ** zoom
    px = (lon + 180) / 360 * n * 256
    lat_r = math.radians(max(-85.05, min(85.05, lat)))
    py = (1 - math.log(math.tan(lat_r) + 1 / math.cos(lat_r)) / math.pi) / 2 * n * 256
    W, H = w * scale, h * scale
    x0, y0 = int(px - W / 2), int(py - H / 2)
    big = Image.new("RGB", (W, H))
    for ty in range(y0 // 256, (y0 + H) // 256 + 1):
        for tx in range(x0 // 256, (x0 + W) // 256 + 1):
            big.paste(_tile(zoom, tx, ty), (tx * 256 - x0, ty * 256 - y0))
    img = big.resize((w, h), Image.LANCZOS)
    d = ImageDraw.Draw(img, "RGBA")
    cx, cy = w / 2, h / 2
    if acc:
        m_per_px = 156543.03 * math.cos(lat_r) / n * scale
        r = acc / m_per_px
        if 4 < r < max(w, h):
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(66, 133, 244, 40), outline=(66, 133, 244, 160))
    d.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=(255, 255, 255))
    d.ellipse([cx - 3.5, cy - 3.5, cx + 3.5, cy + 3.5], fill=(229, 57, 53))
    return img


def rgb565(img: Image.Image) -> bytes:
    """RGB -> RGB565 little-endian (the deck's wallpaper format)."""
    a = np.asarray(img.convert("RGB"), dtype=np.uint16)
    v = ((a[..., 0] >> 3) << 11) | ((a[..., 1] >> 2) << 5) | (a[..., 2] >> 3)
    return v.astype("<u2").tobytes()


def deck_map(w=MAP_W, h=MAP_H):
    """(version, RGB565 bytes) of the minimap now, or (0, b"") without a position. Cached per version."""
    s = state()
    if s["lat"] is None:
        return 0, b""
    key = (s["ver"], w, h)
    if key not in _maps:
        _maps.clear()
        _maps[key] = rgb565(render(s["lat"], s["lon"], w, h, acc=s["acc"]))
    return s["ver"], _maps[key]


def png(w=320, h=200, zoom=MAP_ZOOM):
    """The map for the web panel (PNG bytes), or b"" without a position."""
    s = state()
    if s["lat"] is None:
        return b""
    buf = io.BytesIO()
    render(s["lat"], s["lon"], w, h, zoom=zoom, acc=s["acc"]).save(buf, "PNG")
    return buf.getvalue()


def board_fields(device):
    """For the deck's lock poll: la, lo and g (the map's version), when the clock shows the position."""
    s = state()
    if not getattr(device, "show_position", True) or s["lat"] is None:
        return {"g": 0}
    return {"la": round(s["lat"], 5), "lo": round(s["lon"], 5), "g": s["ver"]}
