"""The manager listens on the network only so the deck can ask it to open programs.
Everything except the launch endpoint stays reachable from this PC only."""
from django.http import JsonResponse

LOCAL = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
LAN_ALLOWED = ("/api/launch/", "/api/board/")       # deck -> manager calls (API key)


class LocalOnlyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.META.get("REMOTE_ADDR") not in LOCAL and not request.path.startswith(LAN_ALLOWED):
            return JsonResponse({"error": "the Deck Manager only accepts this from the PC it runs on"},
                                status=403)
        return self.get_response(request)


class LoginRequiredMiddleware:
    """The web panel and its API need a logged-in user (DECK_REQUIRE_LOGIN, on by default).
    Open: the login / register / password-reset pages, static files, the admin (own login) and the
    endpoints the deck calls (they check the deck's API key instead)."""
    OPEN = ("/login/", "/register/", "/recover/", "/reset/", "/static/", "/admin/",
            "/api/board/", "/api/launch/", "/favicon.ico")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.conf import settings
        from django.shortcuts import redirect
        from urllib.parse import quote
        if (getattr(settings, "DECK_REQUIRE_LOGIN", True) and not request.user.is_authenticated
                and not request.path.startswith(self.OPEN)):
            if request.path.startswith("/api/") or request.path.startswith("/media/"):
                return JsonResponse({"error": "log in to the NDeck Manager first", "login": "/login/"}, status=401)
            nxt = request.get_full_path()
            return redirect("/login/" + (f"?next={quote(nxt)}" if nxt not in ("/", "") else ""))
        return self.get_response(request)
