"""The Store: add-ons for the deck, from a catalog in the ndeck repository on GitHub.

An add-on is a content pack: pages of keys (the Profile.layout format) and the macros its keys
play. It is only data: a pack can't hold keys that open programs on the PC ("app"), and nothing in
it runs on the PC. The packs live in store/addons/<id>.json; tools/store_build.py checks them with
problems() below and bundles them into store/catalog.json, which the manager reads:

  GitHub (DECK_STORE_URL, newest)  ->  the copy in this checkout (offline, or GitHub refused it)

Every add-on is checked again here before it is listed or installed: the catalog is never trusted."""
import json
import re
import time

from django.conf import settings
from django.db import transaction
from django.db.models import F

from . import keymap
from .icons import codepoints
from .macros import MacroError, clean_steps
from .models import Button, InstalledAddon, Macro, Page

FORMAT = 1
STORE_URL = "https://raw.githubusercontent.com/erichm1/ndeck/main/store/catalog.json"
CACHE_S = 600                       # the catalog is asked for again after 10 minutes (or with Refresh)
MAX_PAGES = 4                       # pages in one add-on
MAX_MACROS = 12
CATEGORIES = ["meetings", "chat", "browser", "creative", "office", "writing", "coding", "games",
              "media", "system"]
OS_VALUES = ["", "windows", "linux", "mac"]
# every action but "app" (opens programs, files and websites on the PC) and "pc" (serial companion)
ACTIONS = ["keys", "hold", "media", "text", "macro", "sleep", "player", "claude", "markets", "prompt", "monitor",
           "none"]
ADDON_FIELDS = {"id", "name", "version", "author", "category", "icon", "color", "os", "description",
                "pages", "macros"}
BUTTON_FIELDS = {"position", "label", "sublabel", "hide_label", "color", "icon_name", "action", "ctrl",
                 "shift", "alt", "gui", "key", "media", "text", "macro"}
MACRO_FIELDS = {"name", "steps", "play_mode", "repeat", "delay_mode", "fixed_delay_ms"}

ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{2,39}")
VERSION_RE = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,4}")
COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")


class StoreError(ValueError):
    pass


def _text(v, most, least=1):
    return isinstance(v, str) and least <= len(v.strip()) <= most and v == v.strip()


def problems(addon) -> list[str]:
    """What is wrong with an add-on (empty: it can be listed and installed)."""
    if not isinstance(addon, dict):
        return ["not an object"]
    out = []
    aid = addon.get("id")
    where = f"{aid}: " if isinstance(aid, str) else ""
    bad = lambda m: out.append(where + m)
    for f in sorted(set(addon) - ADDON_FIELDS):
        bad(f"unknown field '{f}'")
    if not (isinstance(aid, str) and ID_RE.fullmatch(aid)):
        bad("id: 3 to 40 of a-z, 0-9 and -")
    if not _text(addon.get("name"), 40):
        bad("name: 1 to 40 characters")
    if not (isinstance(addon.get("version"), str) and VERSION_RE.fullmatch(addon["version"])):
        bad("version: like 1.0.0")
    if not _text(addon.get("author"), 40):
        bad("author: 1 to 40 characters")
    if addon.get("category") not in CATEGORIES:
        bad(f"category: one of {', '.join(CATEGORIES)}")
    if addon.get("icon") not in codepoints():
        bad(f"icon: unknown Material icon '{addon.get('icon')}'")
    if not (isinstance(addon.get("color"), str) and COLOR_RE.fullmatch(addon["color"])):
        bad("color: like #2e6bd1")
    if addon.get("os", "") not in OS_VALUES:
        bad("os: windows, linux, mac or empty")
    if not _text(addon.get("description"), 240):
        bad("description: 1 to 240 characters")

    macros = addon.get("macros", [])
    names = set()
    if not isinstance(macros, list) or len(macros) > MAX_MACROS:
        bad(f"macros: a list of at most {MAX_MACROS}")
        macros = []
    for i, m in enumerate(macros, 1):
        if not isinstance(m, dict):
            bad(f"macro {i}: not an object")
            continue
        for f in sorted(set(m) - MACRO_FIELDS):
            bad(f"macro {i}: unknown field '{f}'")
        if not _text(m.get("name"), 30):
            bad(f"macro {i}: name, 1 to 30 characters")
        elif m["name"] in names:
            bad(f"macro {i}: the name '{m['name']}' is used twice")
        else:
            names.add(m["name"])
        try:
            if not clean_steps(m.get("steps")):
                bad(f"macro {i}: no steps")
        except MacroError as e:
            bad(f"macro {i}: {e}")
        if m.get("play_mode", "once") not in dict(Macro.PLAY_MODES):
            bad(f"macro {i}: unknown play_mode")
        if m.get("delay_mode", "none") not in dict(Macro.DELAY_MODES):
            bad(f"macro {i}: unknown delay_mode")
        if not (isinstance(m.get("repeat", 1), int) and 1 <= m.get("repeat", 1) <= 50):
            bad(f"macro {i}: repeat, 1 to 50")
        if not (isinstance(m.get("fixed_delay_ms", 50), int) and 0 <= m.get("fixed_delay_ms", 50) <= 60000):
            bad(f"macro {i}: fixed_delay_ms, 0 to 60000")

    pages = addon.get("pages")
    if not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES:
        bad(f"pages: 1 to {MAX_PAGES}")
        pages = []
    icons = codepoints()
    for p, page in enumerate(pages, 1):
        if not isinstance(page, dict) or set(page) - {"name", "buttons"}:
            bad(f"page {p}: only name and buttons")
            continue
        if not _text(page.get("name"), 24):
            bad(f"page {p}: name, 1 to 24 characters")
        buttons = page.get("buttons")
        if not isinstance(buttons, list) or not 1 <= len(buttons) <= 12:
            bad(f"page {p}: 1 to 12 keys")
            continue
        used = set()
        for k, b in enumerate(buttons, 1):
            at = f"page {p} key {k}"
            if not isinstance(b, dict):
                bad(f"{at}: not an object")
                continue
            for f in sorted(set(b) - BUTTON_FIELDS):
                bad(f"{at}: field '{f}' is not allowed")
            pos = b.get("position", k - 1)
            if not isinstance(pos, int) or not 0 <= pos < 12 or pos in used:
                bad(f"{at}: position 0 to 11, once per page")
            used.add(pos)
            if not _text(b.get("label"), 12):
                bad(f"{at}: label, 1 to 12 characters")
            if not isinstance(b.get("sublabel", ""), str) or len(b.get("sublabel", "")) > 14:
                bad(f"{at}: sublabel, at most 14 characters")
            if not (isinstance(b.get("color"), str) and COLOR_RE.fullmatch(b["color"])):
                bad(f"{at}: color like #2e6bd1")
            if b.get("icon_name", "") and b["icon_name"] not in icons:
                bad(f"{at}: unknown Material icon '{b['icon_name']}'")
            for flag in ("ctrl", "shift", "alt", "gui", "hide_label"):
                if not isinstance(b.get(flag, False), bool):
                    bad(f"{at}: {flag} is true or false")
            action = b.get("action", "keys")
            if action not in ACTIONS:
                bad(f"{at}: action '{action}' is not allowed in an add-on")
            elif action in ("keys", "hold"):
                try:
                    keymap.key_code(b.get("key", ""))
                except ValueError as e:
                    bad(f"{at}: {e}")
            elif action == "media" and b.get("media") not in keymap.MEDIA_KEYS:
                bad(f"{at}: unknown media key '{b.get('media')}'")
            elif action == "text" and not _text(b.get("text"), 200):
                bad(f"{at}: text, 1 to 200 characters")
            elif action == "macro" and b.get("macro") not in names:
                bad(f"{at}: the macro '{b.get('macro')}' is not in this add-on")
    return out


def summary(addon) -> dict:
    """The add-on as the Store lists it: everything, plus counts."""
    keys = sum(len(p["buttons"]) for p in addon["pages"])
    return {**{f: addon.get(f, "") for f in ADDON_FIELDS - {"pages", "macros"}},
            "pages": [_layout(p, {}) for p in addon["pages"]],
            "macros": [{"name": m["name"], "steps": len(m["steps"])} for m in addon.get("macros", [])],
            "keys": keys}


def _layout(page, macro_ids) -> dict:
    """A pack's page in the Profile.layout format (what Page.from_layout and the previews take)."""
    buttons = []
    for i, b in enumerate(page["buttons"]):
        fields = {"position": b.get("position", i), "label": b["label"], "sublabel": b.get("sublabel", ""),
                  "hide_label": b.get("hide_label", False), "color": b["color"],
                  "icon_name": b.get("icon_name", ""), "action": b.get("action", "keys"),
                  "ctrl": b.get("ctrl", False), "shift": b.get("shift", False), "alt": b.get("alt", False),
                  "gui": b.get("gui", False), "key": b.get("key", ""), "media": b.get("media", ""),
                  "text": b.get("text", ""), "app_target": "", "app_args": "", "icon_image": "",
                  "macro_id": macro_ids.get(b.get("macro"))}
        if fields["action"] == "macro":
            fields["macro"] = b.get("macro", "")             # for the preview's "plays ..." line
        buttons.append(fields)
    return {"name": page["name"], "buttons": buttons}


def version_tuple(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


# ---------------- the catalog ----------------
_cache = {"at": 0.0, "data": None}


def _local_path():
    return settings.DECK_ROOT / "store" / "catalog.json"


def _read(raw: bytes, source: str) -> dict:
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or data.get("ndeck_store") != FORMAT or not isinstance(data.get("addons"), list):
        raise StoreError(f"the {source} catalog is not an NDeck store catalog (format {FORMAT})")
    good, skipped = {}, 0
    for a in data["addons"]:
        if problems(a) or a["id"] in good:
            skipped += 1
            continue
        good[a["id"]] = a
    return {"addons": good, "skipped": skipped}


def _fetch_github():
    import requests
    url = getattr(settings, "DECK_STORE_URL", "") or STORE_URL
    r = requests.get(url, timeout=8, headers={"User-Agent": "NDeck-Manager", "Accept": "application/json"})
    r.raise_for_status()
    if len(r.content) > 2_000_000:
        raise StoreError("the catalog is too big")
    return _read(r.content, "GitHub")


def catalog(refresh=False) -> dict:
    """{"source": "github" | "local", "error": why GitHub wasn't used, "addons": {id: add-on},
    "skipped": add-ons left out (they failed the checks), "at": when it was read}."""
    now = time.time()
    if not refresh and _cache["data"] and now - _cache["at"] < CACHE_S:
        return _cache["data"]
    error = ""
    try:
        data = {**_fetch_github(), "source": "github"}
    except Exception as e:                                   # offline, GitHub down, a bad file
        error = str(e)[:200]
        try:
            data = {**_read(_local_path().read_bytes(), "local"), "source": "local"}
        except FileNotFoundError:
            data = {"addons": {}, "skipped": 0, "source": "none"}
        except (StoreError, ValueError) as e2:
            data = {"addons": {}, "skipped": 0, "source": "none"}
            error = f"{error}; {e2}"[:300]
    data.update(error=error, at=now)
    _cache.update(at=now, data=data)
    return data


def listing(device, refresh=False) -> dict:
    """What the Store tab shows: the add-ons, which are installed on this deck, and updates."""
    cat = catalog(refresh)
    installed = {i.addon_id: i for i in InstalledAddon.objects.filter(device=device)} if device else {}
    addons = []
    for a in sorted(cat["addons"].values(), key=lambda a: a["name"].lower()):
        s = summary(a)
        i = installed.get(a["id"])
        s["installed"] = i.version if i else ""
        s["update"] = bool(i and version_tuple(a["version"]) > version_tuple(i.version))
        addons.append(s)
    # installed add-ons the catalog no longer has: still listed, so they can be removed
    for aid, i in installed.items():
        if aid not in cat["addons"]:
            addons.append({"id": aid, "name": i.name, "version": i.version, "installed": i.version,
                           "update": False, "gone": True, "pages": [], "macros": [], "keys": 0,
                           "author": "", "category": "", "icon": "extension", "color": "#52555a",
                           "os": "", "description": ""})
    return {"source": cat["source"], "error": cat["error"], "skipped": cat["skipped"],
            "at": cat["at"], "addons": addons, "categories": CATEGORIES,
            "pages_used": device.pages.count() if device else 0, "pages_max": Page.MAX_PER_DEVICE}


# ---------------- install, update, remove ----------------
def _macro_name(name):
    """A free macro name: the pack's own, or with (2), (3)... when one of yours has it."""
    base, n = name[:34], 1
    candidate = name[:40]
    while Macro.objects.filter(name=candidate).exists():
        n += 1
        candidate = f"{base} ({n})"
    return candidate


def _drop(device, inst):
    """Take out what an installed add-on added (pages and macros still there)."""
    Page.objects.filter(device=device, pk__in=inst.pages or []).delete()
    # a macro goes only if no other key uses it (you may have put it on a key of your own)
    for m in Macro.objects.filter(pk__in=inst.macros or []):
        if not Button.objects.filter(macro=m).exists():
            m.delete()


@transaction.atomic
def install(device, addon_id) -> InstalledAddon:
    """Add (or update to the catalog's version) an add-on's pages and macros on this deck."""
    addon = catalog()["addons"].get(addon_id)
    if addon is None:
        raise StoreError("That add-on is not in the Store")
    if problems(addon):                                       # (never: the catalog was checked)
        raise StoreError("That add-on failed the Store's checks")
    old = InstalledAddon.objects.filter(device=device, addon_id=addon_id).first()
    still = Page.objects.filter(device=device, pk__in=(old.pages if old else []))
    order = still.order_by("order").values_list("order", flat=True).first()   # an update keeps the place
    free = Page.MAX_PER_DEVICE - device.pages.count() + still.count()
    if len(addon["pages"]) > free:
        raise StoreError(f"{addon['name']} has {len(addon['pages'])} pages and the deck has room for "
                         f"{max(free, 0)} more: delete a page first")
    if old:
        _drop(device, old)
    macro_ids = {}
    for m in addon.get("macros", []):
        macro_ids[m["name"]] = Macro.objects.create(
            name=_macro_name(m["name"]), steps=clean_steps(m["steps"]),
            play_mode=m.get("play_mode", "once"), repeat=m.get("repeat", 1),
            delay_mode=m.get("delay_mode", "none"), fixed_delay_ms=m.get("fixed_delay_ms", 50)).pk
    page_ids = []
    for n, p in enumerate(addon["pages"]):
        if order is not None:                                 # back where the old version was
            Page.objects.filter(device=device, order__gte=order + n).exclude(pk__in=page_ids) \
                .update(order=F("order") + 1)
            page = Page.from_layout(device, _layout(p, macro_ids), order=order + n)
        else:
            page = Page.from_layout(device, _layout(p, macro_ids))
        page_ids.append(page.pk)
    inst, _ = InstalledAddon.objects.update_or_create(
        device=device, addon_id=addon_id,
        defaults={"name": addon["name"], "version": addon["version"], "pages": page_ids,
                  "macros": list(macro_ids.values())})
    return inst


@transaction.atomic
def remove(device, addon_id) -> int:
    """Take an add-on off this deck: its pages (those still there) and its unused macros.
    Returns how many pages went."""
    inst = InstalledAddon.objects.filter(device=device, addon_id=addon_id).first()
    if inst is None:
        raise StoreError("That add-on is not installed on this deck")
    n = Page.objects.filter(device=device, pk__in=inst.pages or []).count()
    _drop(device, inst)
    inst.delete()
    return n
