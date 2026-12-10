"""What is playing on this PC, for the deck's audio player.

Windows keeps a "now playing" entry for every app that shows up in the volume pop-up
(System Media Transport Controls): Spotify, Deezer, Apple Music, iTunes, VLC, foobar2000,
YouTube / SoundCloud / Deezer in Chrome, Edge or Firefox, the Media Player... The manager
reads it here and passes title, artist, album, progress and the cover to the deck (which
can't do HTTPS or decode JPEG itself).
"""
import asyncio
import hashlib
import io
import re
import threading
import time
import unicodedata

from PIL import Image, ImageOps

from . import winaudio

ART_SIZE = 96                 # the deck's player shows the cover at 96 x 96 (RGB565 = 18 KB)
CACHE_SECONDS = 1.0

_lock = threading.Lock()
_cache = {"at": 0.0, "data": None}
_art = {"key": None, "png": None, "raw": {}}      # cover of the current track


class MediaError(Exception):
    pass


def _winrt():
    try:
        from winrt.windows.media.control import \
            GlobalSystemMediaTransportControlsSessionManager as Manager
        from winrt.windows.media.control import \
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status
    except ImportError as e:     # not Windows, or the winrt packages are missing
        raise MediaError("reading the player needs Windows 10/11 and "
                         "'pip install -r requirements.txt' (winrt packages)") from e
    return Manager, Status


# Known players by their app id (AUMID or exe name). Anything else gets a cleaned-up name.
APP_NAMES = [
    ("spotify", "Spotify"), ("deezer", "Deezer"), ("applemusic", "Apple Music"), ("itunes", "iTunes"),
    ("tidal", "TIDAL"), ("amazon", "Amazon Music"), ("youtube", "YouTube Music"), ("vlc", "VLC"),
    ("foobar", "foobar2000"), ("musicbee", "MusicBee"), ("aimp", "AIMP"), ("winamp", "Winamp"),
    ("zunemusic", "Media Player"), ("zunevideo", "Movies & TV"), ("microsoft.media.player", "Media Player"),
    ("chrome", "Chrome"), ("msedge", "Edge"), ("firefox", "Firefox"), ("opera", "Opera"), ("brave", "Brave"),
    ("vivaldi", "Vivaldi"), ("plex", "Plex"), ("soundcloud", "SoundCloud"), ("qobuz", "Qobuz"),
]


def app_name(aumid: str) -> str:
    low = (aumid or "").lower()
    for key, name in APP_NAMES:
        if key in low:
            return name
    base = re.split(r"[!\\/]", aumid or "")[-1] or aumid or ""
    base = re.sub(r"\.exe$", "", base, flags=re.I)
    return base[:16] or "Player"


# The source shown as a badge on the deck's player (its colour and mark): by app id, then name.
SOURCES = [("spotify", "spotify"), ("youtube", "youtube"), ("vlc", "vlc"), ("deezer", "deezer"),
           ("applemusic", "apple"), ("apple music", "apple"), ("itunes", "apple"), ("tidal", "tidal"),
           ("soundcloud", "soundcloud"), ("amazon", "amazon"), ("twitch", "twitch"), ("netflix", "netflix"),
           ("zune", "media"), ("microsoft.media", "media"), ("media player", "media"), ("movies & tv", "media"),
           ("chrome", "browser"), ("msedge", "browser"), ("firefox", "browser"), ("opera", "browser"),
           ("brave", "browser"), ("vivaldi", "browser")]
SOURCE_IDS = sorted({src for _, src in SOURCES} | {"other"})


def source_id(app_id: str, app: str = "") -> str:
    """'spotify', 'youtube', 'vlc', ... 'browser', 'media' or 'other': which badge the deck shows."""
    for text in ((app_id or "").lower(), (app or "").lower()):
        for key, src in SOURCES:
            if key in text:
                return src
    return "other"


def _with_source(data):
    """data with 'src' set; a browser playing a known site (its window title says it, e.g.
    'Lofi - YouTube - Brave') is shown as that site, the browser named after it."""
    src = source_id(data["app_id"], data["app"])
    if src == "browser":
        site = winaudio.browser_site(data["title"])
        if site:
            data["app"], src = f"{site[0]} - {data['app']}", site[1]
    data["src"] = src
    return data


def _with_vlc(data):
    """VLC doesn't tell Windows' media controls what it plays: when they show nothing playing,
    VLC's window title and audio session may (see winaudio.py)."""
    if data and data["playing"]:
        return data
    v = winaudio.vlc_now()
    if v and (v["playing"] or not data):
        return v
    return data


def ascii_text(s: str, limit: int = 60) -> str:
    """The deck's fonts only have ASCII: 'Beyoncé – Halo' -> 'Beyonce - Halo'."""
    s = (s or "").replace("–", "-").replace("—", "-").replace("’", "'").replace("‘", "'")
    s = s.replace("“", '"').replace("”", '"').replace("…", "...")
    out = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    out = re.sub(r"\s+", " ", out).strip()
    if not out and s.strip():
        out = "?"                                  # only non-Latin characters (e.g. Japanese)
    return out[:limit]


async def _read_thumbnail(ref):
    from winrt.windows.storage.streams import Buffer, InputStreamOptions
    stream = await ref.open_read_async()
    size = int(stream.size)
    if not size or size > 8 * 1024 * 1024:
        return None
    buf = Buffer(size)
    out = await stream.read_async(buf, size, InputStreamOptions.READ_AHEAD)
    return bytes(memoryview(out))[:out.length]


def _pick(mgr, Status):
    """The session Windows shows in its volume pop-up, unless it is paused while another one plays."""
    sessions = list(mgr.get_sessions())
    if not sessions:
        return None
    current = mgr.get_current_session()
    playing = [s for s in sessions if s.get_playback_info().playback_status == Status.PLAYING]
    if current is not None:
        cid = current.source_app_user_model_id
        if not playing or any(s.source_app_user_model_id == cid for s in playing):
            return current
    return (playing or sessions)[0]


async def _query(want_art):
    Manager, Status = _winrt()
    mgr = await Manager.request_async()
    s = _pick(mgr, Status)
    if s is None:
        return None, None
    sessions = list(mgr.get_sessions())
    props = await s.try_get_media_properties_async()
    info = s.get_playback_info()
    tl = s.get_timeline_properties()
    status = info.playback_status
    duration = max(0.0, (tl.end_time - tl.start_time).total_seconds())
    position = max(0.0, tl.position.total_seconds())
    is_playing = status == Status.PLAYING
    if is_playing and duration:                  # players update the position only now and then
        try:
            from datetime import datetime, timezone
            since = (datetime.now(timezone.utc) - tl.last_updated_time).total_seconds()
            if 0 < since < 3600:
                position += since
        except (TypeError, ValueError, AttributeError):
            pass
    data = {
        "app": app_name(s.source_app_user_model_id),
        "app_id": s.source_app_user_model_id,
        "title": props.title or "",
        "artist": props.artist or props.album_artist or "",
        "album": props.album_title or "",
        "playing": is_playing,
        "status": {Status.PLAYING: "playing", Status.PAUSED: "paused", Status.STOPPED: "stopped",
                   Status.CHANGING: "changing", Status.OPENED: "opened"}.get(status, "closed"),
        "position": round(min(position, duration) if duration else position, 1),
        "duration": round(duration, 1),
        "can_next": info.controls.is_next_enabled,
        "can_previous": info.controls.is_previous_enabled,
        "can_seek": info.controls.is_playback_position_enabled and duration > 0,
        "can_shuffle": info.controls.is_shuffle_enabled,
        "can_repeat": info.controls.is_repeat_enabled,
        "shuffle": bool(info.is_shuffle_active) if info.is_shuffle_active is not None else None,
        "repeat": _repeat_name(info.auto_repeat_mode),
        "sessions": len(sessions),
    }
    thumb = None
    if want_art and props.thumbnail is not None:
        try:
            thumb = await _read_thumbnail(props.thumbnail)
        except Exception:                        # a player may hand out a broken stream
            thumb = None
    return data, thumb


def _repeat_name(mode):
    if mode is None:
        return None
    return {0: "off", 1: "track", 2: "list"}.get(int(mode), "off")


def _run(coro):
    # a fresh event loop per call: Django serves each request in its own thread
    return asyncio.run(coro)


def _track_key(d):
    return f"{d['app_id']}|{d['title']}|{d['artist']}|{d['album']}"


def now_playing() -> dict | None:
    """{'app','title','artist','album','playing','status','position','duration','art'} or None.
    'art' is a short hash of the cover (empty if the player gives none)."""
    with _lock:
        if time.monotonic() - _cache["at"] < CACHE_SECONDS:
            return _cache["data"]
        key_before = _art["key"]
        data, _ = _run(_query(False))
        data = _with_vlc(data)
        if data and _track_key(data) != key_before:      # new track: fetch its cover once
            if data.get("fallback"):                     # VLC: no cover to fetch
                _set_art(_track_key(data), None)
            else:
                data, thumb = _run(_query(True))
                if data:
                    _set_art(_track_key(data), thumb)
        if data:
            data = _with_source(data)
            data["art"] = hashlib.sha1(_art["png"]).hexdigest()[:10] if _art["png"] else ""
        _cache.update(at=time.monotonic(), data=data)
        return data


def _set_art(key, thumb):
    png = None
    if thumb:
        try:
            im = Image.open(io.BytesIO(thumb)).convert("RGB")
            im = _crop_bars(im)
            im = ImageOps.fit(im, (300, 300), Image.LANCZOS)
            out = io.BytesIO()
            im.save(out, "PNG")
            png = out.getvalue()
        except OSError:
            png = None
    _art.update(key=key, png=png, raw={})


def _crop_bars(im):
    """Browsers hand out 16:9 video frames with the square cover in the middle: keep the square."""
    w, h = im.size
    if w > h * 1.2:
        x = (w - h) // 2
        return im.crop((x, 0, x + h, h))
    return im


def art_png() -> bytes | None:
    now_playing()
    return _art["png"]


# ---- the cover for the deck's screen ----
# The CYD is a 16-bit (RGB565) TN panel: plain rounding to 65 536 colours gives bands in soft
# gradients, and the panel crushes dark tones to black. So the cover is resized smoothly, its
# shadows are lifted a little, it is dithered (Floyd-Steinberg) to RGB565 and its corners are
# rounded and blended into the background it is drawn on.
SMALL_ART = 56                       # the clock screen's music card
CARD_BG_565 = 0x2124                 # CARD_BG in src/main.cpp
PANEL_GAMMA = 0.85                   # < 1 lifts the shadows the TN panel would crush
_GAMMA_LUT = [round(255 * (i / 255) ** PANEL_GAMMA) for i in range(256)]


def rgb_of_565(v: int):
    """The 8-bit colour an RGB565 value stands for (exactly representable again)."""
    return ((v >> 11) & 0x1F) << 3, ((v >> 5) & 0x3F) << 2, (v & 0x1F) << 3


def to565(r, g, b) -> int:
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def cover_tint(im) -> int:
    """A dark shade of the cover's main colour, as RGB565: the player's background on the deck."""
    import colorsys
    small = im.convert("RGB").resize((32, 32), Image.BILINEAR)
    q = small.quantize(6, method=Image.Quantize.MEDIANCUT)
    pal = q.getpalette()[:18]
    best, best_score = (40, 40, 48), -1.0
    for count, idx in q.getcolors() or []:
        r, g, b = pal[3 * idx:3 * idx + 3]
        h, sat, val = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if val < 0.08:                   # black is no colour to match
            continue
        score = count * (0.25 + sat) * (0.5 + val)
        if score > best_score:
            best, best_score = (r, g, b), score
    h, sat, val = colorsys.rgb_to_hsv(*(c / 255 for c in best))
    r, g, b = colorsys.hsv_to_rgb(h, min(sat, 0.75), 0.30 if sat > 0.12 else 0.22)   # dark: white text stays readable
    return to565(round(r * 255), round(g * 255), round(b * 255))


def _rounded_mask(size, radius):
    """Anti-aliased rounded-square mask (drawn 4x larger, then scaled down)."""
    from PIL import ImageDraw
    big = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, size * 4 - 1, size * 4 - 1), radius=radius * 4, fill=255)
    return big.resize((size, size), Image.LANCZOS)


def _dither565(im) -> bytes:
    """Floyd-Steinberg to RGB565, little-endian (what the deck pushes to its screen)."""
    w, h = im.size
    px = [list(map(float, im.getpixel((x, y)))) for y in range(h) for x in range(w)]
    out = bytearray(w * h * 2)
    for y in range(h):
        for x in range(w):
            i = y * w + x
            old = px[i]
            r, g, b = (min(255, max(0, round(c))) for c in old)
            v = to565(r, g, b)
            nr, ng, nb = rgb_of_565(v)
            # spread what was lost to the neighbours not drawn yet
            er, eg, eb = old[0] - (nr + (nr >> 5)), old[1] - (ng + (ng >> 6)), old[2] - (nb + (nb >> 5))
            for dx, dy, f in ((1, 0, 7 / 16), (-1, 1, 3 / 16), (0, 1, 5 / 16), (1, 1, 1 / 16)):
                xx, yy = x + dx, y + dy
                if 0 <= xx < w and yy < h:
                    n = px[yy * w + xx]
                    n[0] += er * f; n[1] += eg * f; n[2] += eb * f
            out[2 * i] = v & 0xFF
            out[2 * i + 1] = v >> 8
    return bytes(out)


def deck_cover(png: bytes, size: int, bg565: int, radius: int) -> bytes:
    im = Image.open(io.BytesIO(png)).convert("RGB")
    im = im.resize((size, size), Image.LANCZOS, reducing_gap=3.0)
    im = im.point(_GAMMA_LUT * 3)
    back = Image.new("RGB", (size, size), rgb_of_565(bg565))
    back.paste(im, (0, 0), _rounded_mask(size, radius))
    return _dither565(back)


def art_tint() -> int:
    now_playing()
    if not _art["png"]:
        return 0
    if "tint" not in _art["raw"]:
        _art["raw"]["tint"] = cover_tint(Image.open(io.BytesIO(_art["png"])))
    return _art["raw"]["tint"]


def art_deck() -> bytes | None:
    """What the deck stores in /art.raw: the 96x96 cover for the player (corners blended into the
    player's tint) followed by the 56x56 one for the clock screen's card (corners into CARD_BG)."""
    now_playing()
    if not _art["png"]:
        return None
    if "deck" not in _art["raw"]:
        tint = art_tint()
        _art["raw"]["deck"] = (deck_cover(_art["png"], ART_SIZE, tint, 8)
                               + deck_cover(_art["png"], SMALL_ART, CARD_BG_565, 6))
    return _art["raw"]["deck"]


def board_summary() -> dict:
    """What the deck downloads: short keys, ASCII text."""
    try:
        d = now_playing()
    except MediaError as e:
        return {"ok": 0, "err": str(e)[:60]}
    if not d or not (d["title"] or d["artist"]):
        return {"ok": 0}
    return {"ok": 1, "t": ascii_text(d["title"]), "a": ascii_text(d["artist"], 40),
            "al": ascii_text(d["album"], 40), "app": ascii_text(d["app"], 24),
            "src": d.get("src") or source_id(d.get("app_id", ""), d.get("app", "")),
            "st": 1 if d["playing"] else 0, "pos": int(d["position"]), "dur": int(d["duration"]),
            "art": d["art"], "bg": art_tint() if d["art"] else 0}


COMMANDS = {"play_pause": "try_toggle_play_pause_async", "next": "try_skip_next_async",
            "previous": "try_skip_previous_async", "play": "try_play_async", "pause": "try_pause_async"}
VOLUME_KEYS = {"volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}   # Windows virtual keys
# players outside the media controls (VLC) take the keyboard's media keys
MEDIA_KEYS = {"play_pause": 0xB3, "play": 0xB3, "pause": 0xB3, "next": 0xB0, "previous": 0xB1}
ALL_COMMANDS = [*COMMANDS, "seek", "shuffle", "repeat", *VOLUME_KEYS]


def _volume_key(vk):
    """Press a volume or media key on this PC (works whatever the player)."""
    import ctypes
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)          # KEYEVENTF_KEYUP


def control(command: str, value=None) -> bool:
    """play_pause / play / pause / next / previous, seek (value = seconds), shuffle (toggle),
    repeat (off -> list -> track), volume_up / volume_down / mute."""
    if command not in ALL_COMMANDS:
        raise MediaError(f"unknown command '{command}'")
    if command in VOLUME_KEYS:
        try:
            _volume_key(VOLUME_KEYS[command])
        except (AttributeError, OSError) as e:
            raise MediaError("volume keys need Windows") from e
        return True
    shown = _cache["data"]
    if shown and shown.get("fallback"):              # VLC: media keys (no seek, shuffle or repeat)
        if command not in MEDIA_KEYS:
            return False
        try:
            _volume_key(MEDIA_KEYS[command])
        except (AttributeError, OSError) as e:
            raise MediaError("media keys need Windows") from e
        _cache["at"] = 0.0
        return True
    Manager, Status = _winrt()

    async def go():
        mgr = await Manager.request_async()
        s = _pick(mgr, Status)
        if s is None:
            return False
        if command == "seek":
            return bool(await s.try_change_playback_position_async(int(float(value or 0) * 10_000_000)))
        if command == "shuffle":
            on = s.get_playback_info().is_shuffle_active
            return bool(await s.try_change_shuffle_active_async(not bool(on)))
        if command == "repeat":
            from winrt.windows.media import MediaPlaybackAutoRepeatMode as Mode
            cur = s.get_playback_info().auto_repeat_mode
            nxt = {Mode.NONE: Mode.LIST, Mode.LIST: Mode.TRACK}.get(cur, Mode.NONE)
            return bool(await s.try_change_auto_repeat_mode_async(nxt))
        return bool(await getattr(s, COMMANDS[command])())

    with _lock:
        ok = _run(go())
        _cache["at"] = 0.0                        # read the new state on the next request
    return ok


# ---- "music is playing" for the deck's bar (the purple note) ----
# The deck asks the lock state only every 15 s, so a small thread here watches the players and
# pushes the lock state the moment music starts or stops. It starts the first time the deck asks
# (lock.board_state), so a migrate or a test run never starts it.
WATCH_SECONDS = 2.0
_watch = {"started": False, "playing": None}
_watch_lock = threading.Lock()


def is_playing() -> bool:
    """True while a player Windows knows (Spotify, a browser tab, VLC...) is playing."""
    try:
        d = now_playing()
    except Exception:                       # not Windows, no winrt, a player that broke: no note
        return False
    return bool(d and d.get("playing"))


def watch(on_change):
    """Call on_change() (in a background thread) each time is_playing() changes."""
    import sys
    with _watch_lock:
        if _watch["started"] or "test" in sys.argv[1:2]:
            return
        _watch["started"] = True

    def run():
        from django.db import close_old_connections
        while True:
            p = is_playing()
            if _watch["playing"] is not None and p != _watch["playing"]:
                try:
                    on_change()
                except Exception:
                    pass
                close_old_connections()
            _watch["playing"] = p
            time.sleep(WATCH_SECONDS)

    threading.Thread(target=run, daemon=True, name="nowplaying-watch").start()
