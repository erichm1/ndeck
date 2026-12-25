"""The manager listens on the network for the deck (it opens programs, checks the lock...), for the
phone remote (remote.py, /m/) and for the web panel on a phone (/, adapted to small screens). The Vault,
the account settings, the admin and the register / password-reset pages stay on this PC only."""
from django.http import JsonResponse

LOCAL = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
DECK_ONLY = ("/api/launch/", "/api/board/")         # deck -> manager calls (API key)
# the phone remote (all of it needs a login: LoginRequiredMiddleware); off with DECK_PHONE_REMOTE=0
PHONE = ("/m/", "/api/remote/", "/api/nowplaying/", "/api/app/", "/login/", "/logout/", "/static/")
LAN_ALLOWED = DECK_ONLY + PHONE
# the web panel on the phone (all of it needs a login too); off with DECK_PHONE_PANEL=0
PANEL = ("/api/", "/media/", "/favicon.ico")
PC_ONLY = ("/api/vault/", "/api/me/", "/api/report/",   # the Vault, Profile & settings, the version report: never from the network
           "/api/trading/", "/api/stocks/candles/", "/api/stocks/watch/", "/api/stocks/seasonals/",   # Trading (the Markets tab), like the Vault
           "/api/prompts/")                                 # Prompts (premium, and the PC's microphone and speakers)


def lan_allowed(path, phone, panel):
    """May a device on the network (not this PC) open this path?"""
    if path.startswith(DECK_ONLY):
        return True
    if not phone:
        return False
    if path.startswith(PHONE):
        return True
    return panel and not path.startswith(PC_ONLY) and (path == "/" or path.startswith(PANEL))


class LocalOnlyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.META.get("REMOTE_ADDR") not in LOCAL:
            from django.conf import settings
            phone = getattr(settings, "DECK_PHONE_REMOTE", True) and getattr(settings, "DECK_REQUIRE_LOGIN", True)
            panel = getattr(settings, "DECK_PHONE_PANEL", True)
            if not lan_allowed(request.path, phone, panel):      # never without a login
                return JsonResponse({"error": "the Deck Manager only accepts this from the PC it runs on"},
                                    status=403)
            # From the network, a change needs the page's CSRF token (the deck's calls use its API key).
            # DRF checks CSRF only with SessionAuthentication, which this API doesn't use: another
            # site open on the phone could otherwise send a POST with the phone's login.
            # The Android app (app_tokens.py) needs none: with its token the session is ignored, and its
            # sign-in makes no cookie (its token is only in the answer, which another site can't read).
            from .app_tokens import has_token
            if (request.method not in ("GET", "HEAD", "OPTIONS") and not has_token(request)
                    and not request.path.startswith(("/api/board/", "/api/launch/", "/api/app/login/"))):
                from django.middleware.csrf import CsrfViewMiddleware
                refused = CsrfViewMiddleware(self.get_response).process_view(request, None, (), {})
                if refused is not None:
                    return JsonResponse({"error": "refused: reload the page and try again (CSRF)"}, status=403)
        return self.get_response(request)


class LoginRequiredMiddleware:
    """The web panel and its API need a logged-in user (DECK_REQUIRE_LOGIN, on by default).
    Open: the login / register / password-reset pages, static files, the admin (own login) and the
    endpoints the deck calls (they check the deck's API key instead)."""
    OPEN = ("/login/", "/register/", "/recover/", "/reset/", "/static/", "/admin/",
            "/api/board/", "/api/launch/", "/favicon.ico", "/logo/", "/api/app/login/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.conf import settings
        from django.shortcuts import redirect
        from urllib.parse import quote
        if (getattr(settings, "DECK_REQUIRE_LOGIN", True) and not request.user.is_authenticated
                and not request.path.startswith(self.OPEN)):
            if request.path.startswith("/api/") or request.path.startswith("/media/"):
                return JsonResponse({"error": "log in to NUI.os first", "login": "/login/"}, status=401)
            nxt = request.get_full_path()
            return redirect("/login/" + (f"?next={quote(nxt)}" if nxt not in ("/", "") else ""))
        return self.get_response(request)


class TradingBotMiddleware:
    """Starts the Markets bot's thread (deck/bot.py) with the manager's first request, so a bot left on
    keeps trading after a restart even before the panel is opened (the deck asks every few seconds)."""
    def __init__(self, get_response):
        self.get_response = get_response
        self.started = False

    def __call__(self, request):
        if not self.started:
            self.started = True
            from .bot import ensure_running
            ensure_running()
            from django.conf import settings
            if getattr(settings, "GEO_THREAD", True):
                from . import geo                 # this PC's position for the clock screen (deck/geo.py)
                geo.start()
            if getattr(settings, "MONITOR_THREAD", True):
                from . import monitor             # this PC's CPU, memory... for the Monitor (deck/monitor.py)
                monitor.start()
            if getattr(settings, "DECK_FIND_THREAD", True):
                from . import lock                # a deck that changed its WiFi hears where this PC is (deck/lock.py)
                lock.start_finder()
        return self.get_response(request)
