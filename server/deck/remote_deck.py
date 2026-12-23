"""The deck's own screens for the Android app (android-remote/): what its clock, player, Claude Code,
Monitor, Settings, About and Storage screens show, and the settings that can be changed from there.

Under /api/remote/ like the keys (remote.py), so an app token opens them (app_tokens.TOKEN_PATHS).
While the deck is locked all of it answers 423: the deck shows none of this on its lock screen either.

  GET  /api/remote/deck/             the deck's figures: chip, memory, storage, SD card, WiFi, Bluetooth
  GET  /api/remote/clock/            the clock screen: place, weather, stocks, position, what is on
  GET  /api/remote/map.png           its minimap
  GET  /api/remote/wallpaper/<slot>.png   keys | clock, as the deck shows it
  GET  /api/remote/photo/<id>.jpg   a photo of the standby screen
  GET  /api/remote/claude/           Claude Code usage
  GET  /api/remote/monitor/?w=300    this PC and the deck over 300, 1800 or 3600 seconds
  GET  /api/remote/player/           what plays on this PC, with the player's background colour
  POST /api/remote/show/             {"screen": "clock" | "player" | "claude" | "monitor"}  open it on the deck
  POST /api/remote/rotate/           {"value": 0 | 180}
  POST /api/remote/settings/         {"theme": 0..5} or {"icons_only": bool} or {"optimize": bool}, then a sync

Never sent to the phone: the WiFi network's name, the deck's API key and the password-reset code.
"""
from functools import wraps

from django.core.cache import cache
from django.http import HttpResponse
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import lock
from .board import BoardClient, BoardError
from .models import Device, OptimizedPage
from .remote import _call, _device
from .serializers import RotateSerializer

INFO_S = 3                                     # the deck is asked at most this often, however many phones look
INFO_KEY = "ndeck-remote-info-{}"
SCREENS = {"clock": "show_idle", "player": "show_player", "claude": "show_claude", "monitor": "show_monitor"}


def unlocked(view):
    """Only while the deck is unlocked, and only with a deck set up. The view gets (request, device)."""
    @wraps(view)
    def inner(request, *args, **kw):
        device = _device()
        if device is None:
            return Response({"error": "No deck is set up in NUI.os yet"}, status=404)
        if lock.state()["locked"]:
            return Response({"error": "The deck is locked"}, status=423)
        return view(request, device, *args, **kw)
    return inner


def _pick(d, *names):
    d = d or {}
    return {n: d.get(n) for n in names}


def deck_figures(info):
    """/api/info of the deck, only what the Settings, About, Storage and Network screens show."""
    info = info or {}
    return {
        "firmware": info.get("firmware"),
        "cpu": _pick(info.get("cpu"), "model", "revision", "mhz", "cores", "uptime_s"),
        "memory": _pick(info.get("memory"), "heap_total", "heap_free"),
        "storage": _pick(info.get("storage"), "flash_size", "app_used", "app_total", "fs_used", "fs_total"),
        "sd": _pick(info.get("sd"), "present", "formatted", "ndeck", "type", "fs", "size", "total", "used", "job"),
        "wifi": _pick(info.get("wifi"), "connected", "rssi", "ip", "hostname", "setup_ap_active"),
        "bluetooth": _pick(info.get("bluetooth"), "connected", "paired"),
        "deck": _pick(info.get("deck"), "brightness", "rotation", "pages"),
    }


def bar(device, locked):
    """The tiles of the deck's top bar, from what the deck last said (nothing is asked of it here)."""
    from . import clients, monitor, nowplaying
    last = monitor.deck_last(device.pk) or {}
    info = device.last_status or {}
    return {"bt": bool(last["ble"] if last else (info.get("bluetooth") or {}).get("connected")),
            "rssi": last["rssi"] if last else (info.get("wifi") or {}).get("rssi") or None,
            "sd": bool((info.get("sd") or {}).get("present")),
            "apps": "" if locked else clients.active(),
            "music": False if locked else bool(nowplaying.is_playing())}


@api_view(["GET"])
@unlocked
def deck(request, device):
    from . import system_info
    system = system_info.current()["name"]           # what NUI.os runs on: the badge on the About screen
    key = INFO_KEY.format(device.pk)
    hit = cache.get(key)
    if hit is None:
        try:
            hit = {"online": True, "system": system, **deck_figures(BoardClient(device).info())}
        except BoardError:                     # off, or busy: what it said last
            hit = {"online": False, "system": system, **deck_figures(device.last_status)}
        cache.set(key, hit, INFO_S)
    return Response(hit)


def _weather(device):
    """The clock screen's weather: now and 4 days (None: no city, or the service can't be reached)."""
    from . import weather
    if device.latitude is None or device.longitude is None:
        return None
    try:
        f = weather.forecast(device.latitude, device.longitude, device.fahrenheit)
    except weather.WeatherError:
        return None
    c = f["current"]
    if c["temp"] is None:
        return None
    return {"temp": c["temp"], "feels": c["feels"], "hum": c["hum"], "wind": c["wind"], "code": c["code"],
            "day": bool(c["day"]),
            "days": [{"t": d["t"] + f["offset"], "code": d["code"], "hi": d["hi"], "lo": d["lo"]}
                     for d in f["daily"][:4]]}


@api_view(["GET"])
@unlocked
def clock(request, device):
    from . import geo, photos, stocks
    ph = photos.board_fields(device)
    symbols = stocks.parse_symbols(device.stocks)
    pos = geo.board_fields(device)
    return Response({
        "city": device.weather_city.split(",")[0][:20], "located": device.latitude is not None,
        "fahrenheit": device.fahrenheit, "weather": _weather(device),
        "stocks_on": bool(symbols),
        "stocks": stocks.board_summary(symbols, device.stock_range)["stocks"] if symbols else [],
        "music_on": device.music_on_idle, "claude_on": device.claude_on_idle, "matrix_s": device.matrix_seconds,
        "position": {"lat": pos["la"], "lon": pos["lo"], "map": pos["g"]} if pos["g"] else None,
        "wallpaper": _wallpaper_version(device, "clock"),
        "photos": {"mode": ph["m"], "seconds": ph["s"], "effect": ph["x"], "ids": [p[0] for p in ph["l"]]},
    })


def _wallpaper_version(device, slot):
    from . import wallpapers
    return wallpapers.deck_file(getattr(device, f"wallpaper_{slot}"))[0]


def _png(data):
    return HttpResponse(data, content_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@api_view(["GET"])
@unlocked
def map_png(request, device):
    from . import geo
    if not geo.board_fields(device)["g"]:      # no position, or the clock screen hides it
        return HttpResponse(status=404)
    try:
        return _png(geo.png(geo.MAP_W * 3, geo.MAP_H * 3))
    except Exception:                          # no internet for the tiles
        return HttpResponse(status=503)


@api_view(["GET"])
@unlocked
def wallpaper_png(request, device, slot):
    from . import wallpapers
    wp = getattr(device, f"wallpaper_{slot}") if slot in ("keys", "clock") else None
    return _png(wallpapers.preview_png(wp)) if wp else HttpResponse(status=404)


@api_view(["GET"])
@unlocked
def photo_jpg(request, device, fid):
    from . import photos
    data = photos.by_id(fid)
    if data is None:
        return HttpResponse(status=404)
    return HttpResponse(data, content_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@api_view(["GET"])
@unlocked
def claude(request, device):
    from . import claude_usage
    return Response(claude_usage.board_summary())


@api_view(["GET"])
@unlocked
def monitor(request, device):
    from . import monitor as mon
    try:
        window = int(request.query_params.get("w", 300))
    except ValueError:
        window = 300
    last = mon.deck_last(device.pk)
    seen = lock.deck_seen_seconds(device)
    d = None
    if last:
        d = {"heap": last["heap"], "wifi": mon.wifi_quality(last["rssi"]) if last["rssi"] else None,
             **{k: last[k] for k in ("rssi", "temp", "flash", "uptime", "ble", "firmware")}}
    return Response({**mon.board(window, device.pk), "deck": d, "online": seen is not None and seen < 60})


@api_view(["GET"])
@unlocked
def player(request, device):
    from . import nowplaying
    try:
        d = nowplaying.now_playing()
        if not d or not (d["title"] or d["artist"]):
            return Response({"ok": False})
        tint = nowplaying.rgb_of_565(nowplaying.art_tint()) if d["art"] else None
    except nowplaying.MediaError as e:
        return Response({"ok": False, "error": str(e)})
    return Response({"ok": True, **{k: d.get(k) for k in ("title", "artist", "album", "app", "src", "playing", "art")},
                     "position": d["position"], "duration": d["duration"],
                     "tint": "#%02x%02x%02x" % tint if tint else None})


@api_view(["POST"])
@unlocked
def show(request, device):
    screen = str(request.data.get("screen", ""))
    if screen not in SCREENS:
        return Response({"error": "screen: " + ", ".join(SCREENS)}, status=400)
    return _call(request, "show", {"screen": screen}, getattr(BoardClient(device), SCREENS[screen]))


@api_view(["POST"])
@unlocked
def rotate(request, device):
    s = RotateSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    v = s.validated_data["value"]
    r = _call(request, "rotate", {"value": v}, BoardClient(device).rotate, v)
    if r.status_code == 502 and "answered 404" in str(r.data.get("error", "")):
        return Response({"error": "The deck's firmware can't rotate its screen yet: update it in NUI.os"}, status=409)
    cache.delete(INFO_KEY.format(device.pk))
    return r


@api_view(["POST"])
@unlocked
def settings(request, device):
    """Theme, Button labels and Optimize, as in the deck's Settings. Kept here, then the deck is synced."""
    from .views import _sync_later
    d = request.data
    if "theme" in d:
        if device.optimize:
            return Response({"error": "Optimize is on: E-ink only"}, status=409)
        if type(d["theme"]) is not int or d["theme"] not in dict(Device.THEMES):
            return Response({"error": "theme: 0 to 5"}, status=400)
        field, value = "theme", d["theme"]
    elif "icons_only" in d or "optimize" in d:
        field = "icons_only" if "icons_only" in d else "optimize"
        value = d[field]
        if type(value) is not bool:
            return Response({"error": f"{field}: true or false"}, status=400)
        if field == "optimize" and value and not OptimizedPage.of(device).exists():
            return Response({"error": "Choose the pages for Optimize first, in NUI.os (Keys)"}, status=409)
    else:
        return Response({"error": "theme, icons_only or optimize"}, status=400)
    if getattr(device, field) != value:
        setattr(device, field, value)
        device.save(update_fields=[field])
        _sync_later(device, request.get_port())
    return Response({"result": "ok", field: value})
