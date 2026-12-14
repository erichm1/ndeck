"""The icon helper of the key editor: icons that fit what a key does and says.

GET /api/icons/suggest/?label=Mute&sublabel=&action=keys&key=m&ctrl=1&shift=1&gui=&media=&text=&target=
    -> {"names": ["mic_off", "volume_off", ...]}      at most 12 Material icon names, best first

The suggestions come, in this order, from: the shortcut (Ctrl+C -> content_copy), the media key
(VOLUME_UP -> volume_up), the words of the label, sub-label and program (a word list of common
apps and tasks, then the icon names that contain the word), and last the action's own icon.
Only names the deck can draw (in the Material Icons font) are returned.
"""
import re
from pathlib import PurePath

from rest_framework.decorators import api_view
from rest_framework.response import Response

from .icons import codepoints

LIMIT = 12

# the action itself, when nothing more specific is known
ACTION = {
    "keys": ["keyboard", "keyboard_alt"], "hold": ["touch_app", "keyboard"], "macro": ["smart_button", "play_circle"],
    "app": ["launch", "apps"], "media": ["music_note", "graphic_eq"], "text": ["text_fields", "edit"],
    "sleep": ["bedtime", "schedule"], "player": ["library_music", "headphones"], "claude": ["bolt", "code"], "markets": ["show_chart", "trending_up"], "prompt": ["smart_toy", "chat"], "monitor": ["monitor_heart", "speed"],
    "pc": ["computer", "usb"], "none": ["label", "info"],
}

MEDIA = {
    "NEXT_TRACK": ["skip_next"], "PREVIOUS_TRACK": ["skip_previous"], "STOP": ["stop"],
    "PLAY_PAUSE": ["play_arrow", "pause", "play_circle"], "MUTE": ["volume_off", "volume_mute"],
    "VOLUME_UP": ["volume_up"], "VOLUME_DOWN": ["volume_down"], "WWW_HOME": ["home", "public"],
    "LOCAL_MACHINE_BROWSER": ["computer", "folder"], "CALCULATOR": ["calculate"], "WWW_BOOKMARKS": ["bookmarks"],
    "WWW_SEARCH": ["search"], "WWW_STOP": ["cancel"], "WWW_BACK": ["arrow_back"],
    "CONSUMER_CONTROL_CONFIGURATION": ["settings"], "EMAIL_READER": ["mail"],
}

# shortcuts: "ctrl+c", "win+shift+s", a bare key ("f5", "esc")
SHORTCUT = {
    "ctrl+c": ["content_copy"], "ctrl+v": ["content_paste"], "ctrl+x": ["content_cut"], "ctrl+z": ["undo"],
    "ctrl+y": ["redo"], "ctrl+shift+z": ["redo"], "ctrl+s": ["save"], "ctrl+f": ["search"], "ctrl+p": ["print"],
    "ctrl+a": ["select_all"], "ctrl+n": ["note_add", "add"], "ctrl+t": ["tab", "add"], "ctrl+w": ["close", "tab"],
    "ctrl+shift+t": ["restore_page", "tab"], "ctrl+r": ["refresh"], "ctrl+o": ["folder_open"], "ctrl+b": ["format_bold"],
    "ctrl+i": ["format_italic"], "ctrl+u": ["format_underlined"], "ctrl+k": ["link"], "ctrl+plus": ["zoom_in"],
    "ctrl+-": ["zoom_out"], "ctrl+=": ["zoom_in"], "ctrl+shift+esc": ["monitor_heart", "memory"],
    "ctrl+alt+delete": ["lock", "security"], "alt+f4": ["close", "cancel"], "alt+tab": ["swap_horiz"],
    "win+d": ["desktop_windows"], "win+l": ["lock"], "win+e": ["folder"], "win+r": ["terminal"],
    "win+v": ["content_paste"], "win+shift+s": ["screenshot_monitor", "screenshot"], "win+tab": ["view_carousel"],
    "win+i": ["settings"], "win+a": ["tune"], "win+.": ["mood"], "win+g": ["sports_esports"],
    "win+alt+r": ["fiber_manual_record"], "win+alt+m": ["mic_off"], "win+printscreen": ["screenshot_monitor"],
    "ctrl+shift+m": ["mic_off", "mic"], "ctrl+shift+o": ["videocam_off", "videocam"], "ctrl+d": ["bookmark_add"],
    "printscreen": ["screenshot_monitor", "screenshot"], "f5": ["refresh"], "f11": ["fullscreen"],
    "esc": ["cancel"], "enter": ["keyboard_return"], "space": ["space_bar"], "tab": ["keyboard_tab"],
    "backspace": ["backspace"], "delete": ["delete"], "home": ["first_page"], "end": ["last_page"],
    "up": ["arrow_upward"], "down": ["arrow_downward"], "left": ["arrow_back"], "right": ["arrow_forward"],
    "pageup": ["keyboard_double_arrow_up"], "pagedown": ["keyboard_double_arrow_down"],
}

# words of a label or a program -> icons (Material has a few brands: discord, ...)
WORDS = {
    "mute": ["mic_off", "volume_off"], "unmute": ["mic", "volume_up"], "mic": ["mic", "mic_off"],
    "microphone": ["mic"], "deafen": ["headset_off", "headphones"], "headset": ["headset_mic"],
    "volume": ["volume_up", "volume_down"], "vol": ["volume_up", "volume_down"], "sound": ["volume_up"],
    "play": ["play_arrow", "play_circle"], "pause": ["pause"], "next": ["skip_next"], "prev": ["skip_previous"],
    "previous": ["skip_previous"], "skip": ["skip_next"], "stop": ["stop"], "music": ["music_note", "library_music"],
    "song": ["music_note"], "spotify": ["music_note", "library_music"], "deezer": ["music_note"], "playlist": ["queue_music"],
    "shuffle": ["shuffle"], "repeat": ["repeat"], "podcast": ["podcasts"], "radio": ["radio"],
    "discord": ["discord", "headset_mic", "forum"], "teams": ["groups", "video_call"], "zoom": ["video_call"],
    "meet": ["video_call"], "skype": ["call"], "slack": ["forum", "chat"], "whatsapp": ["chat", "call"],
    "telegram": ["send", "chat"], "chat": ["chat", "forum"], "call": ["call"], "camera": ["videocam", "photo_camera"],
    "cam": ["videocam"], "webcam": ["videocam"], "video": ["videocam", "movie"],
    "obs": ["videocam", "fiber_manual_record", "live_tv"], "record": ["fiber_manual_record", "videocam"],
    "rec": ["fiber_manual_record"], "stream": ["live_tv", "cast", "podcasts"], "live": ["live_tv", "sensors"],
    "scene": ["movie", "view_quilt"], "twitch": ["live_tv", "videogame_asset"], "youtube": ["smart_display", "play_circle"],
    "netflix": ["movie", "tv"], "clip": ["movie_creation", "content_cut"], "replay": ["replay"],
    "screenshot": ["screenshot_monitor", "screenshot"], "print": ["print", "screenshot_monitor"], "snip": ["screenshot_monitor"],
    "chrome": ["public"], "edge": ["public"], "firefox": ["public"], "browser": ["public", "language"], "web": ["public"],
    "google": ["search", "public"], "search": ["search"], "site": ["public"], "url": ["link"], "link": ["link"],
    "code": ["code", "terminal"], "vscode": ["code"], "visual": ["code"], "terminal": ["terminal"], "cmd": ["terminal"],
    "powershell": ["terminal"], "shell": ["terminal"], "git": ["merge_type", "code"], "github": ["code"],
    "build": ["build", "construction"], "debug": ["bug_report"], "bug": ["bug_report"], "deploy": ["rocket_launch"],
    "run": ["play_arrow", "rocket_launch"], "test": ["science", "check_circle"], "claude": ["bolt", "smart_toy"],
    "ai": ["smart_toy", "auto_awesome"], "gpt": ["smart_toy"], "bot": ["smart_toy"],
    "steam": ["sports_esports", "videogame_asset"], "game": ["sports_esports", "videogame_asset"], "games": ["sports_esports"],
    "gaming": ["sports_esports"], "epic": ["sports_esports"], "xbox": ["sports_esports"], "minecraft": ["landscape"],
    "valorant": ["gps_fixed"], "cs": ["gps_fixed"], "aim": ["gps_fixed"], "sword": ["sports_martial_arts"],
    "mail": ["mail"], "email": ["mail"], "outlook": ["mail", "calendar_month"], "gmail": ["mail"],
    "calendar": ["calendar_month", "event"], "agenda": ["event"], "meeting": ["groups", "event"], "todo": ["checklist"],
    "task": ["task_alt", "checklist"], "tasks": ["checklist"], "note": ["sticky_note_2", "note_add"], "notes": ["sticky_note_2"],
    "notion": ["description"], "word": ["description"], "doc": ["description"], "docs": ["description"],
    "excel": ["table_chart"], "sheet": ["table_chart"], "sheets": ["table_chart"], "powerpoint": ["slideshow"],
    "slides": ["slideshow"], "pdf": ["picture_as_pdf"], "photoshop": ["brush", "image"], "paint": ["brush"],
    "photo": ["photo_camera", "image"], "photos": ["photo_library"], "image": ["image"], "design": ["design_services"],
    "figma": ["design_services"], "blender": ["view_in_ar"], "3d": ["view_in_ar"],
    "calc": ["calculate"], "calculator": ["calculate"], "explorer": ["folder"], "folder": ["folder", "folder_open"],
    "files": ["folder"], "file": ["description"], "downloads": ["download"], "download": ["download"],
    "upload": ["upload"], "documents": ["folder"], "desktop": ["desktop_windows"], "home": ["home"],
    "settings": ["settings"], "config": ["settings", "tune"], "control": ["tune"], "task manager": ["monitor_heart"],
    "taskmgr": ["monitor_heart"], "lock": ["lock"], "unlock": ["lock_open"], "sleep": ["bedtime"], "night": ["dark_mode"],
    "shutdown": ["power_settings_new"], "power": ["power_settings_new"], "off": ["power_settings_new"],
    "restart": ["restart_alt"], "reboot": ["restart_alt"], "logout": ["logout"], "sign out": ["logout"],
    "wifi": ["wifi"], "bluetooth": ["bluetooth"], "network": ["lan", "wifi"], "vpn": ["vpn_key"],
    "password": ["password", "key"], "key": ["key"], "vault": ["lock", "shield"], "security": ["security"],
    "light": ["lightbulb"], "lights": ["lightbulb"], "lamp": ["lightbulb"], "bright": ["brightness_high"],
    "brightness": ["brightness_high", "brightness_low"], "dark": ["dark_mode"], "theme": ["palette"],
    "timer": ["timer"], "clock": ["schedule"], "time": ["schedule"], "alarm": ["alarm"], "weather": ["wb_sunny", "cloud"],
    "copy": ["content_copy"], "paste": ["content_paste"], "cut": ["content_cut"], "undo": ["undo"], "redo": ["redo"],
    "save": ["save"], "open": ["folder_open", "launch"], "close": ["close"], "new": ["add"], "add": ["add"],
    "delete": ["delete"], "remove": ["remove"], "edit": ["edit"], "refresh": ["refresh"], "reload": ["refresh"],
    "zoom in": ["zoom_in"], "zoom out": ["zoom_out"], "full": ["fullscreen"], "fullscreen": ["fullscreen"],
    "back": ["arrow_back"], "forward": ["arrow_forward"], "up": ["arrow_upward"], "down": ["arrow_downward"],
    "translate": ["translate"], "emoji": ["mood"], "shop": ["shopping_cart"], "cart": ["shopping_cart"],
    "bank": ["account_balance"], "money": ["payments"], "stocks": ["show_chart"], "chart": ["show_chart"],
    "coffee": ["coffee"], "food": ["restaurant"], "car": ["directions_car"], "map": ["map"], "maps": ["map"],
    "phone": ["smartphone"], "tv": ["tv"], "macro": ["smart_button"], "text": ["text_fields"], "type": ["keyboard"],
    "hello": ["waving_hand"], "hi": ["waving_hand"], "thanks": ["favorite"], "love": ["favorite"], "star": ["star"],
    "fire": ["local_fire_department"], "rocket": ["rocket_launch"], "star wars": ["rocket"],
}


GENERIC = {"update", "launcher", "launch", "setup", "app", "start", "run", "main", "client", "bin"}


def _words(*texts):
    """Lowercase words (and two-word phrases) of the texts, in order, without repeats."""
    out = []
    for t in texts:
        ws = re.findall(r"[a-z0-9]+", (t or "").lower())
        for i, w in enumerate(ws):
            for p in ((w + " " + ws[i + 1]) if i + 1 < len(ws) else None, w):
                if p and p not in out:
                    out.append(p)
    return out


def _combo(q):
    on = lambda m: q.get(m) in ("1", "true", "on")
    mods = [m for m in ("ctrl", "alt", "shift") if on(m)] + (["win"] if on("gui") else [])   # gui: the Win key
    key = (q.get("key") or "").strip().lower().replace(" ", "")
    key = {"escape": "esc", "return": "enter", "del": "delete", "prtsc": "printscreen", "print": "printscreen",
           "+": "plus"}.get(key, key)
    order = [m for m in ("ctrl", "win", "alt", "shift") if m in mods]      # as SHORTCUT writes them
    return "+".join(order + [key]) if key else ""


def suggest(q) -> list[str]:
    known = codepoints()
    out = []

    def add(names):
        for n in names:
            if n in known and n not in out:
                out.append(n)

    action = q.get("action") or "keys"
    if action in ("keys", "hold"):
        add(SHORTCUT.get(_combo(q), []))
    if action == "media":
        add(MEDIA.get(q.get("media") or "", []))
    target = q.get("target") or ""
    program = ""
    if target and "://" not in target:                       # C:/.../Discord/Update.exe: the folder says more
        path = PurePath(target.replace("\\", "/"))
        program = path.parent.name if path.stem.lower() in GENERIC and path.parent.name else path.stem
    site = re.sub(r"^www\.", "", target.split("://", 1)[1].split("/")[0]).split(".")[0] if "://" in target else ""
    words = _words(q.get("label"), q.get("sublabel"), program, site, q.get("text") if action == "text" else "")
    for w in words:
        add(WORDS.get(w, []))
    for w in words:                                           # icon names with the word in them
        if len(w) >= 3 and " " not in w:
            add(sorted((n for n in known if w in n.split("_")), key=len)[:3])
    add(ACTION.get(action, []))
    return out[:LIMIT]


@api_view(["GET"])
def icon_suggest(request):
    return Response({"names": suggest(request.query_params)})
