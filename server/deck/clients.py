"""Which apps are using the deck right now. The deck shows it as a letter in its top bar:
D = the web panel on this PC, P = the phone remote (/m/), B = both, nothing = neither.

An app counts while it keeps asking the manager: the web panel checks the lock every 10 s (once a
minute in a background tab), the phone remote asks every 3 to 8 s while it is on screen. The letter
rides along with the deck's lock check (lock.board_state); an app that starts is also pushed to the
deck at once, an app that stops shows at the deck's next check.
"""
import time

from django.core.cache import cache

SEEN_KEY = "ndeck-client-{}"
PHONE_IP_KEY = "ndeck-client-phone-ip"
WINDOW = {"D": 75, "P": 30}            # seconds without a request before the app counts as closed
PHONE_PATHS = ("/m/", "/api/remote/")
NOT_AN_APP = ("/api/board/", "/api/launch/", "/static/", "/login/", "/logout/", "/favicon.ico",
              "/m/sw.js", "/m/manifest.webmanifest", "/m/icon-")
LOCAL = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}


def active():
    """"D", "P", "B" or ""."""
    now = time.time()
    on = {k for k, w in WINDOW.items() if now - (cache.get(SEEN_KEY.format(k)) or 0) < w}
    return "B" if len(on) == 2 else next(iter(on), "")


def kind_of(request):
    """"D", "P" or None (not an app's request: the deck's own calls, files, the login page)."""
    path = request.path
    if path.startswith(NOT_AN_APP):
        return None
    if path.startswith(PHONE_PATHS) or request.META.get("REMOTE_ADDR") not in LOCAL:
        return "P"                     # from the network only the phone's paths get this far
    return "D"


def client_of(request):
    """The app that makes this call, for the Logs tab: "desktop" (the web panel, or anything else
    on this PC), "phone" (the phone remote) or "" (no request: the manager by itself)."""
    if request is None:
        return ""
    return {"D": "desktop", "P": "phone"}.get(kind_of(request), "")


def phone():
    """The phone remote, for the Device tab: open now?, seconds since its last request (None = not
    in the last 10 min) and the address it called from."""
    t = cache.get(SEEN_KEY.format("P"))
    ago = None if t is None else max(0, int(time.time() - t))
    return {"open": ago is not None and ago < WINDOW["P"], "seen_s": ago, "ip": cache.get(PHONE_IP_KEY) or ""}


def phone_url(device, port):
    """Where the phone opens the remote: this manager's address on the network + /m/. The automatic
    address asks the operating system for the route to the deck, so it is kept for 10 minutes."""
    if device is None:
        return ""
    base = (device.pc_url or "").rstrip("/")
    if not base:
        key = f"ndeck-phone-url-{device.pk}-{device.host}-{port}"
        base = cache.get(key)
        if base is None:
            from .board import BoardClient
            base = BoardClient(device).auto_pc_url(port)
            cache.set(key, base, 600)
    return base + "/m/"


def note(kind, ip=""):
    before = active()
    cache.set(SEEN_KEY.format(kind), time.time(), 600)
    if kind == "P" and ip:
        cache.set(PHONE_IP_KEY, ip, 600)
    if active() != before:             # an app started: the deck shows it now, not at its next check
        from . import lock
        lock.push()


class ClientSeenMiddleware:
    """Notes each logged-in request from the web panel or the phone remote."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)          # read before the view: DRF replaces it
        logged_in = user is not None and user.is_authenticated
        response = self.get_response(request)
        if logged_in and response.status_code < 400:
            kind = kind_of(request)
            if kind:
                note(kind, request.META.get("REMOTE_ADDR", ""))
        return response
