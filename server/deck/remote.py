"""Phone remote: a web app (PWA) at /m/ to use the deck from a phone on the same WiFi.

The phone talks to the manager, never to the deck: the manager has the pages and the key pictures,
the login (logging in on the phone unlocks the deck, as on this PC) and the deck's API key, which
stays on this PC. Only what the remote needs is open to the network (middleware.LAN_ALLOWED), and
all of it needs a logged-in user (LoginRequiredMiddleware).

  GET  /m/                       the app (installable: manifest.webmanifest, sw.js, icon-*.png: the NDeck logo)
  GET  /api/remote/              device, lock state, pages and keys (with picture links)
  GET  /api/remote/key/<id>.png  a key as the deck draws it
  POST /api/remote/press/        {"page": n, "index": 0..11}  press a key on the deck
  POST /api/remote/page/         {"page": n}                  show a page on the deck
  POST /api/remote/brightness/   {"value": 10..100}
  POST /api/remote/monitor/      {id, battery, charging, net...}  the phone's numbers for the Monitor (monitor.py)
"""
import hashlib
import io
from functools import lru_cache

from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from PIL import Image, ImageDraw
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import app_tokens, lock
from .board import BoardClient, BoardError
from .icons import button_preview_png, key_opacity
from .models import Button, Device
from .serializers import BrightnessSerializer, PressSerializer


def _device():
    return Device.objects.first()


def _key_version(b):
    """Changes when anything drawn on the key changes: the phone then loads the new picture."""
    d = b.page.device
    sig = "|".join(str(getattr(b, f.attname)) for f in b._meta.concrete_fields)
    sig += f"|{d.theme}|{d.optimize}|{d.icons_only}|{d.key_opacity}|{d.wallpaper_keys_id}"
    return hashlib.md5(sig.encode()).hexdigest()[:10]


@never_cache
def app(request):
    from django.conf import settings
    panel = getattr(settings, "DECK_PHONE_PANEL", True)        # the full web panel, adapted to the phone
    return render(request, "deck/remote.html", {"user": request.user, "panel": panel})


def manifest(request):
    import json
    data = {
        "name": "NUI.os Remote", "short_name": "NUI.os", "start_url": "/m/", "scope": "/m/",
        "display": "standalone", "orientation": "any", "background_color": "#0f1511", "theme_color": "#0f1511",
        "description": "Use your NDeck from your phone",
        "icons": [{"src": f"/m/icon-{s}.png", "sizes": f"{s}x{s}", "type": "image/png", "purpose": "any"}
                  for s in (192, 512)]
                 + [{"src": f"/m/icon-maskable-{s}.png", "sizes": f"{s}x{s}", "type": "image/png", "purpose": "maskable"}
                    for s in (192, 512)]
                 + [{"src": "/static/deck/ndeck.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"}],
    }
    return HttpResponse(json.dumps(data), content_type="application/manifest+json")


SW = """// NUI.os Remote: keeps the app's shell for a quick start; everything live comes from the manager.
const CACHE = 'ndeck-remote-v1';
self.addEventListener('install', e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(['/m/'])).catch(() => {})); self.skipWaiting(); });
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.pathname !== '/m/') return;      // the API is always live
  e.respondWith(fetch(e.request).catch(() => caches.match('/m/')));
});
"""


def service_worker(request):
    r = HttpResponse(SW, content_type="application/javascript")
    r["Service-Worker-Allowed"] = "/m/"
    r["Cache-Control"] = "no-cache"
    return r


LOGO_GREEN, LOGO_INK = "#44d62c", "#0b0b0c"


def _draw_logo(d, x0, y0, k):
    """The NDeck mark from static/deck/ndeck.svg (64 x 64 units: the N and three dots), at x0, y0, k px per unit."""
    p = lambda x, y: (x0 + x * k, y0 + y * k)
    d.rectangle([p(16, 13), p(25, 44)], fill=LOGO_INK)
    d.rectangle([p(39, 13), p(48, 44)], fill=LOGO_INK)
    d.polygon([p(16, 13), p(25, 13), p(48, 44), p(39, 44)], fill=LOGO_INK)
    for cx in (24, 32, 40):
        d.ellipse([p(cx - 2.5, 49.5), p(cx + 2.5, 54.5)], fill=LOGO_INK)


@lru_cache(maxsize=8)
def _icon(size, maskable=False):
    """The app icon: the NDeck logo, drawn here (no image file or SVG renderer needed).
    any: the logo's rounded green tile on transparent corners. maskable: green to the edges with the
    mark inside Android's safe zone (the launcher cuts it to a circle, squircle...)."""
    s = size * 4                                            # drawn large, scaled down: smooth edges
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if maskable:
        d.rectangle([0, 0, s, s], fill=LOGO_GREEN)
        k = s * 0.62 / 64                                   # the mark at 62%: well inside the 80% safe circle
        _draw_logo(d, (s - 64 * k) / 2, (s - 64 * k) / 2 + k * 1.5, k)
    else:
        k = s / 64
        d.rounded_rectangle([0, 0, s - 1, s - 1], radius=14 * k, fill=LOGO_GREEN)
        _draw_logo(d, 0, 0, k)
    img = img.resize((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


LOGO_SIZES = (16, 32, 48, 64, 128, 180, 192, 256, 512, 1024)


def logo(request, size, kind=""):
    """The web panel's logo files, drawn on request (no image files in the repository):
    /logo/ndeck-<size>.png, /logo/ndeck-maskable-512.png. tools/export_logo.py saves the same ones to disk."""
    if size not in LOGO_SIZES or kind not in ("", "maskable"):
        return HttpResponse(status=404)
    return HttpResponse(_icon(size, kind == "maskable"), content_type="image/png",
                        headers={"Cache-Control": "max-age=604800"})


@lru_cache(maxsize=1)
def _ico():
    from PIL import Image
    buf = io.BytesIO()
    Image.open(io.BytesIO(_icon(256))).save(buf, "ICO", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    return buf.getvalue()


def favicon(request):
    return HttpResponse(_ico(), content_type="image/x-icon", headers={"Cache-Control": "max-age=604800"})


def icon(request, size, kind=""):
    if size not in (192, 512):
        return HttpResponse(status=404)
    return HttpResponse(_icon(size, kind == "maskable"), content_type="image/png",
                        headers={"Cache-Control": "max-age=86400"})


@api_view(["GET"])
def state(request):
    """Everything the phone shows: the device, the lock, and its pages with their keys."""
    device = _device()
    if device is None:
        return Response({"device": None, "pages": []})
    s = lock.state()
    seen = lock.deck_seen_seconds(device)
    pages = []
    on_deck = {p.id for p in device.deck_pages()}         # Optimize: only the pages the deck has
    for i, page in enumerate(device.pages.prefetch_related("buttons")):
        if page.id not in on_deck:
            continue
        keys = {}
        for b in page.buttons.all():
            if b.position < 12:
                keys[b.position] = {"id": b.id, "label": b.label, "action": b.action,
                                    "img": f"/api/remote/key/{b.id}.png?v={_key_version(b)}"}
        pages.append({"index": i, "name": page.name, "keys": [keys.get(p) for p in range(12)]})
    return Response({
        "device": {"id": device.id, "name": device.name, "theme": 4 if device.optimize else device.theme,
                   "optimize": device.optimize,
                   "firmware": (device.last_status or {}).get("firmware"),
                   "last_sync": device.last_sync},
        "lock": {"locked": s["locked"], "user": s["user"], "deck_online": seen is not None and seen < 60},
        "you": app_tokens.who(request).get_username(),      # the session's or the Android app token's
        "pages": pages,
    })


def key_png(request, button_id):
    b = Button.objects.select_related("page__device").filter(pk=button_id).first()
    if b is None:
        return HttpResponse(status=404)
    png = button_preview_png(b, opacity=key_opacity(b.page.device))
    return HttpResponse(png, content_type="image/png", headers={"Cache-Control": "max-age=604800"})


def _call(request, action, info, fn, *args):
    """Call the deck and keep it in the Logs tab, with the phone as the app that asked."""
    from . import clients
    try:
        r = fn.__self__.logged(action, fn, *args, source="web", client=clients.client_of(request), info=info)
        return Response(r or {"result": "ok"})
    except BoardError as e:
        msg = str(e)
        if "423" in msg:
            msg = "The deck is locked: log in on the manager"
        elif "cannot reach" in msg:
            msg = "Can't reach the deck: is it on, and on this WiFi?"
        return Response({"error": msg}, status=502)


@api_view(["POST"])
def press(request):
    s = PressSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    p, i = s.validated_data["page"], s.validated_data["index"]
    return _call(request, "press", {"page": p, "index": i}, BoardClient(_device()).press, p, i)


@api_view(["POST"])
def page(request):
    s = PressSerializer(data={"page": request.data.get("page"), "index": 0})
    s.is_valid(raise_exception=True)
    p = s.validated_data["page"]
    return _call(request, "page", {"page": p}, BoardClient(_device()).show_page, p)


@api_view(["POST"])
def brightness(request):
    s = BrightnessSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    v = s.validated_data["value"]
    return _call(request, "brightness", {"value": v}, BoardClient(_device()).brightness, v)


@api_view(["POST"])
def monitor(request):
    """POST {id, name, battery (0..1), charging, net, type, downlink, rtt, memory, cores}: what this
    phone's browser knows, for the Monitor (deck/monitor.py). The phone remote and the panel on a
    phone send it every 15 s while they are open."""
    from . import monitor as mon
    data = request.data if isinstance(request.data, dict) else {}
    if not mon.note_phone(data.get("id"), data, getattr(request.user, "username", "")):
        return Response({"error": "id is required"}, status=400)
    return Response({"ok": True, "every": mon.PHONE_EVERY_S})
