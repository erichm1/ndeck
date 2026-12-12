"""What a prompt may do (deck/llm.py hands these to the model as Ollama tools).

A fixed list, never a free-form command:
- "read" actions (the deck's status, what plays, this PC, the deck's pages) run at once, and the model
  answers with what they return;
- "change" actions (sync, brightness, a screen on the deck, media keys, open an app or a site, lock
  the PC, the clock's position) never run on the model's word: the prompt stops in the state "ask"
  with what it would do, and runs it only after Confirm on the deck or in NUI.os (llm.confirm).
"""
import ctypes
import logging
import re
import sys
import webbrowser

log = logging.getLogger(__name__)


class ActionError(Exception):
    pass


def _device():
    from .models import Device
    d = Device.objects.first()
    if d is None:
        raise ActionError("No deck is set up yet")
    return d


def _board():
    from .board import BoardClient
    return BoardClient(_device())


def _call(fn, *args):
    from .board import BoardError
    try:
        return fn(*args)
    except BoardError as e:
        raise ActionError(f"The deck did not answer: {e}") from e


# ---------------- read ----------------
def deck_status(args):
    d = _device()
    try:
        s = _board().info() or {}
        online = True
    except Exception:
        s, online = d.last_status or {}, False
    wifi = s.get("wifi") or {}
    parts = [f"The deck {d.name} is {'online' if online else 'not answering now'}",
             f"firmware {s.get('firmware') or '?'}"]
    if isinstance(wifi, dict) and wifi.get("ssid"):
        parts.append(f"WiFi {wifi['ssid']} ({wifi.get('rssi', '?')} dBm)")
    if s.get("uptime_s") or s.get("uptime"):
        parts.append(f"up {round((s.get('uptime_s') or s.get('uptime') or 0) / 60)} min")
    parts.append(f"{d.pages.count()} pages")
    return ", ".join(parts) + "."


def now_playing(args):
    from . import nowplaying
    try:
        n = nowplaying.now_playing()
    except Exception:
        n = None
    if not n or not n.get("title"):
        return "Nothing is playing on this PC."
    return (f"{'Playing' if n.get('playing') else 'Paused'}: {n.get('title')}"
            + (f" by {n['artist']}" if n.get("artist") else "") + (f" ({n['app']})" if n.get("app") else "") + ".")


def this_pc(args):
    from django.utils import timezone

    from . import wlan
    from .models import GeoLog
    parts = [f"It is {timezone.localtime().strftime('%A %d %B %Y, %H:%M')}"]
    try:
        ssid = wlan.current()
        parts.append(f"WiFi: {ssid}" if ssid else "no WiFi")
    except Exception:
        pass
    last = GeoLog.objects.first()
    if last and last.street:
        parts.append(f"near {last.street}")
    return ", ".join(parts) + "."


def deck_pages(args):
    names = list(_device().pages.values_list("name", flat=True))
    if not names:
        return "The deck has no pages."
    return "The deck's pages: " + ", ".join(f"{i + 1}. {n}" for i, n in enumerate(names)) + "."


# ---------------- change (only after Confirm) ----------------
def sync_deck(args):
    from . import board
    d = _device()
    if d.active_profile is not None:
        d.active_profile.capture(d)
    r = _call(_board().sync, board.LAST_PORT, "api", "prompt") or {}
    return "Synced the deck." if not r.get("error") else f"The sync failed: {r['error']}"


def deck_brightness(args):
    v = _int(args, "percent", 10, 100)
    _call(_board().brightness, v)
    return f"The deck's brightness is now {v}%."


SCREENS = ("page", "clock", "player", "claude")


def deck_show(args):
    what = str(args.get("screen") or "").lower()
    b = _board()
    if what == "page":
        names = list(_device().pages.values_list("name", flat=True))
        n = _page(args, names)
        _call(b.show_page, n)
        return f"The deck shows page {n + 1} ({names[n]})."
    fn = {"clock": b.show_idle, "player": b.show_player, "claude": b.show_claude}.get(what)
    if fn is None:
        raise ActionError(f"screen must be one of {', '.join(SCREENS)}")
    _call(fn)
    return f"The deck shows the {what} screen."


MEDIA = ("play_pause", "next", "previous", "volume_up", "volume_down", "mute")


def media(args):
    from . import nowplaying
    cmd = str(args.get("command") or "")
    if cmd not in MEDIA:
        raise ActionError(f"command must be one of {', '.join(MEDIA)}")
    times = _int(args, "times", 1, 10) if cmd in ("volume_up", "volume_down") and args.get("times") else 1
    for _ in range(times):
        nowplaying.control(cmd)
    return {"play_pause": "Play / pause pressed.", "next": "Next track.", "previous": "Previous track.",
            "volume_up": f"Volume up ({times} steps).", "volume_down": f"Volume down ({times} steps).",
            "mute": "Mute pressed."}[cmd]


def _find_app(name):
    from . import programs
    hits = programs.search_programs(name, limit=1)
    if not hits:
        raise ActionError(f"No program called {name} on this PC")
    return hits[0]


def open_app(args):
    from . import programs
    app = _find_app(str(args.get("name") or "").strip())
    programs.launch(app["target"])
    return f"Opened {app['name']}."


_URL = re.compile(r"^https?://[^\s/$.?#][^\s]*$", re.I)


def _url(args):
    url = str(args.get("url") or "").strip()
    if re.match(r"^[a-z][\w+.-]*:(?!\d)", url, re.I) and not re.match(r"^https?://", url, re.I):
        raise ActionError("url must be a web address (http or https)")   # javascript:, file:, ms-settings: ...
    if url and "://" not in url:
        url = "https://" + url
    if not _URL.match(url):
        raise ActionError("url must be a web address (http or https)")
    return url


def open_website(args):
    url = _url(args)
    webbrowser.open(url)
    return f"Opened {url}."


def lock_pc(args):
    if sys.platform != "win32":
        raise ActionError("Locking needs Windows")
    ctypes.windll.user32.LockWorkStation()
    return "This PC is locked."


def show_position(args):
    from . import lock
    d = _device()
    d.show_position = bool(args.get("on"))
    d.save(update_fields=["show_position"])
    lock.push()
    return f"The clock screen {'shows' if d.show_position else 'no longer shows'} this PC's position."


# ---------------- what the model sees ----------------
def _int(args, key, lo, hi):
    try:
        return max(lo, min(hi, int(float(args.get(key)))))
    except (TypeError, ValueError):
        raise ActionError(f"{key} must be a number from {lo} to {hi}") from None


def _page(args, names):
    p = args.get("page")
    if p is None or p == "":
        raise ActionError("page: the page's number or name")
    try:
        n = int(p) - 1
    except (TypeError, ValueError):
        low = str(p).strip().lower()
        n = next((i for i, x in enumerate(names) if x.lower() == low), None)
        if n is None:
            n = next((i for i, x in enumerate(names) if low in x.lower()), None)
        if n is None:
            raise ActionError(f"No page called {p}") from None
    if not 0 <= n < len(names):
        raise ActionError(f"The deck has pages 1 to {len(names)}")
    return n


def _p(kind, desc, **extra):
    return {"type": kind, "description": desc, **extra}


# name: (read or change, description, parameters, run, what it will do: a sentence for Confirm)
ACTIONS = {
    "deck_status": ("read", "The NDeck device's status: online, firmware, WiFi, pages.", {}, deck_status, None),
    "now_playing": ("read", "What music plays on this PC now.", {}, now_playing, None),
    "this_pc": ("read", "This PC now: date and time, WiFi network, the street it is near.", {}, this_pc, None),
    "deck_pages": ("read", "The names and numbers of the deck's pages.", {}, deck_pages, None),
    "sync_deck": ("change", "Send the pages, keys and settings from NUI.os to the deck (Sync to deck).", {},
                  sync_deck, lambda a: "Sync the deck with NUI.os"),
    "deck_brightness": ("change", "Set the deck screen's brightness.",
                        {"percent": _p("integer", "10 to 100")}, deck_brightness,
                        lambda a: f"Set the deck's brightness to {_int(a, 'percent', 10, 100)}%"),
    "deck_show": ("change", "Show a screen on the deck: a page (its number or name), the clock, the music player "
                            "or Claude Code usage.",
                  {"screen": _p("string", "page, clock, player or claude", enum=list(SCREENS)),
                   "page": _p("string", "for screen page: its number or name")}, deck_show,
                  lambda a: f"Show {'page ' + str(a.get('page')) if a.get('screen') == 'page' else 'the ' + str(a.get('screen')) + ' screen'} on the deck"),
    "media": ("change", "Media and volume keys on this PC.",
              {"command": _p("string", "play_pause, next, previous, volume_up, volume_down or mute", enum=list(MEDIA)),
               "times": _p("integer", "for volume_up / volume_down: how many steps (1 to 10)")}, media,
              lambda a: {"play_pause": "Press play / pause", "next": "Skip to the next track",
                         "previous": "Go back to the previous track", "mute": "Press mute"}.get(
                  a.get("command"), f"Turn the volume {'up' if a.get('command') == 'volume_up' else 'down'}"
                                    f" {a.get('times') or 1} step(s)")),
    "open_app": ("change", "Open a program installed on this PC, by its name.",
                 {"name": _p("string", "the program's name, e.g. Spotify")}, open_app,
                 lambda a: f"Open {_find_app(str(a.get('name') or '').strip())['name']}"),
    "open_website": ("change", "Open a web site in this PC's browser.",
                     {"url": _p("string", "the address, e.g. https://www.wikipedia.org")}, open_website,
                     lambda a: f"Open {_url(a)} in the browser"),
    "lock_pc": ("change", "Lock this Windows PC (the lock screen).", {}, lock_pc, lambda a: "Lock this PC"),
    "show_position": ("change", "Show or hide this PC's position and minimap on the deck's clock screen.",
                      {"on": _p("boolean", "true to show, false to hide")}, show_position,
                      lambda a: f"{'Show' if a.get('on') else 'Hide'} the position on the deck's clock screen"),
}


def tools():
    """The actions as Ollama tools (function calling)."""
    out = []
    for name, (_, desc, params, _, _) in ACTIONS.items():
        out.append({"type": "function", "function": {
            "name": name, "description": desc,
            "parameters": {"type": "object", "properties": params,
                           "required": [k for k in params if k not in ("times", "page")]}}})
    return out


def kind(name):
    return ACTIONS[name][0] if name in ACTIONS else None


def describe(name, args):
    """The sentence shown before Confirm. ActionError when the arguments are wrong."""
    if name not in ACTIONS:
        raise ActionError(f"Unknown action {name}")
    return ACTIONS[name][4](args or {})


def run(name, args):
    """Run an action and return what happened (a sentence). ActionError when it can't."""
    if name not in ACTIONS:
        raise ActionError(f"Unknown action {name}")
    try:
        return ACTIONS[name][3](args or {})
    except ActionError:
        raise
    except Exception as e:                       # never a traceback in an answer
        log.exception("action %s", name)
        raise ActionError(f"{name} failed: {str(e)[:120] or type(e).__name__}") from e
