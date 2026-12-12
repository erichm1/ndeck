"""Sign-in for the Android remote app (android-remote/): a token per phone instead of a browser session.

  POST /api/app/login/   {"username", "password", "device"} -> {"token", "user", "version"}
  GET  /api/app/         who the token belongs to (the app checks its token with it)
  POST /api/app/logout/  this token ends

The app sends "Authorization: Token <token>" (AppTokenMiddleware). A token opens only the remote's API
(TOKEN_PATHS): never the web panel, the Vault, the account or the deck-only calls. Only its SHA-256 is
kept. It doesn't unlock the deck: a token lives until the phone signs out, and a deck unlocked for
months would be no lock. The deck unlocks with a sign-in on NUI.os, as before. Log out on NUI.os, or
"Sign out other sessions", ends this login's tokens too.
"""
import hashlib
import secrets

from django.contrib import auth
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import AppToken

TOKEN_PATHS = ("/api/remote/", "/api/nowplaying/", "/api/app/")
PREFIX = "Token "


def _hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


def issue(user, name=""):
    """A new token for `user` (shown once); a login keeps its newest AppToken.KEEP."""
    key = secrets.token_urlsafe(32)
    AppToken.objects.create(user=user, key_hash=_hash(key), name=name[:60])
    old = AppToken.objects.filter(user=user).values_list("pk", flat=True)[AppToken.KEEP:]
    AppToken.objects.filter(pk__in=list(old)).delete()
    return key


def user_for(key):
    """The active user of this token, or None."""
    if not key:
        return None
    t = AppToken.objects.select_related("user").filter(key_hash=_hash(key)).first()
    if t is None or not t.user.is_active:
        return None
    now = timezone.now()
    if t.last_used is None or (now - t.last_used).total_seconds() > 60:
        AppToken.objects.filter(pk=t.pk).update(last_used=now)
    return t.user


def end_all(user):
    """Every token of this login ends (Log out on NUI.os, Sign out other sessions)."""
    return AppToken.objects.filter(user=user).delete()[0]


def has_token(request):
    return request.META.get("HTTP_AUTHORIZATION", "").startswith(PREFIX)


def who(request):
    """The user of a request in a DRF view: the app token's, or the session's (DRF sets request.user to
    None here: this API has no DRF authentication)."""
    from django.contrib.auth import get_user
    dj = getattr(request, "_request", request)
    return getattr(dj, "app_user", None) or get_user(dj)


class AppTokenMiddleware:
    """A request with "Authorization: Token ..." is that token's user, and only that: its session cookie,
    if any, is ignored (so LocalOnlyMiddleware may skip the CSRF check for it, which only cookies need).
    Outside TOKEN_PATHS a token is nobody."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if has_token(request):
            user = None
            if request.path.startswith(TOKEN_PATHS):
                user = user_for(request.META["HTTP_AUTHORIZATION"][len(PREFIX):].strip())
            request.user = user or AnonymousUser()
            request.app_user = user
        return self.get_response(request)


def _version():
    from django.conf import settings
    try:
        return (settings.DECK_ROOT / "version.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


@api_view(["POST"])
def login(request):
    from .auth_views import _find_user, _note_failed_try, _too_many_tries
    dj = request._request
    if _too_many_tries(dj):
        return Response({"error": "Too many wrong passwords. Wait 10 minutes and try again."}, status=429)
    ident = str(request.data.get("username", "")).strip()
    found = _find_user(ident)                                  # a username or an email
    user = auth.authenticate(dj, username=found.get_username() if found else ident,
                             password=str(request.data.get("password", "")))
    if user is None:
        _note_failed_try(dj)
        return Response({"error": "Wrong username or password."}, status=401)
    name = str(request.data.get("device", "")).strip() or "Android"
    key = issue(user, name)
    from .models import LoginEvent
    LoginEvent.objects.create(user=user, ip=dj.META.get("REMOTE_ADDR", "")[:45], client="phone",
                              agent=f"NUI.os remote app on {name}"[:160])
    return Response({"token": key, "user": user.get_username(), "version": _version()})


@api_view(["GET"])
def me(request):
    user = who(request)
    if not user.is_authenticated:
        return Response({"error": "Sign in again"}, status=401)
    return Response({"user": user.get_username(), "version": _version()})


@api_view(["POST"])
def logout(request):
    key = request.META.get("HTTP_AUTHORIZATION", "")[len(PREFIX):].strip()
    if key:
        AppToken.objects.filter(key_hash=_hash(key)).delete()
    return Response({"result": "signed out"})
