"""Import the built-in pages from the firmware's src/buttons.h into the database."""
import re

from django.conf import settings
from django.db import transaction

from . import keymap
from .models import Button, Device, Page

PAGE_RE = re.compile(r'^\s*\{\s*"([^"]*)"\s*,\s*\{\s*$')
BTN_RE = re.compile(
    r'^\s*\{\s*"([^"]*)"\s*,\s*"([^"]*)"\s*,\s*(\w+)\s*,\s*(\w+)\s*,\s*'
    r'(KEYS|HOLD|MEDIA|TEXT|PC|SLEEP)\((.*)\)\s*\}\s*,?\s*$')
COLOR_RE = re.compile(r'#define\s+(C_\w+)\s+(0x[0-9A-Fa-f]+)')
KEY_ALIASES = {"RETURN": "ENTER", "UP_ARROW": "UP", "DOWN_ARROW": "DOWN",
               "LEFT_ARROW": "LEFT", "RIGHT_ARROW": "RIGHT", "PAGE_UP": "PAGEUP",
               "PAGE_DOWN": "PAGEDOWN", "CAPS_LOCK": "CAPSLOCK"}


def _key(token: str) -> str:
    token = token.strip()
    if token.startswith("'"):
        ch = token[1:-1].encode().decode("unicode_escape")
        return "SPACE" if ch == " " else ch
    if token.startswith("KEY_"):
        name = token[4:]
        return KEY_ALIASES.get(name, name)
    raise ValueError(f"unsupported key {token}")


def parse_buttons_h(text: str):
    colors = {name: keymap.rgb565_to_hex(int(v, 16)) for name, v in COLOR_RE.findall(text)}
    pages, current = [], None
    for line in text.splitlines():
        m = PAGE_RE.match(line)
        if m:
            current = {"name": m.group(1), "buttons": []}
            pages.append(current)
            continue
        m = BTN_RE.match(line)
        if not (m and current is not None):
            continue
        label, sub, color, icon, kind, args = m.groups()
        b = {"position": len(current["buttons"]), "label": label, "sublabel": sub,
             "color": colors.get(color, "#52555a"),
             "icon_name": "" if icon == "NO_ICON" else icon.removeprefix("I_")}
        if kind in ("KEYS", "HOLD"):
            mods, key = args.split(",", 1)
            b["action"] = kind.lower()
            for flag in ("CTRL", "SHIFT", "ALT", "GUI"):
                b[flag.lower()] = f"M_{flag}" in mods
            b["key"] = _key(key)
        elif kind == "MEDIA":
            b["action"] = "media"
            b["media"] = args.strip().removeprefix("KEY_MEDIA_")
        elif kind == "TEXT":
            b["action"] = "text"
            b["text"] = args.strip()[1:-1]           # keep \n escapes as typed
        elif kind == "SLEEP":
            b["action"] = "sleep"
        else:
            b["action"] = "pc"
        current["buttons"].append(b)
    return pages


@transaction.atomic
def import_defaults(device: Device | None = None, replace: bool = True) -> Device:
    pages = parse_buttons_h(settings.DECK_BUTTONS_H.read_text(encoding="utf-8"))
    if device is None:
        device = Device.objects.first() or Device.objects.create()
    if replace:
        device.pages.all().delete()
    start = device.pages.count()
    for i, p in enumerate(pages):
        page = Page.objects.create(device=device, name=p["name"], order=start + i)
        for b in p["buttons"]:
            Button.objects.create(page=page, **b)
    return device
