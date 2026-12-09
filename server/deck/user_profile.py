"""Profile & settings: each login's account, panel preferences, security and notifications.

GET    /api/me/                     the account, its settings, the last sign-ins and how many other sessions
PATCH  /api/me/                     {"email": ..., "settings": {...}}: change them
POST   /api/me/password/            {"current": ..., "new": ...}: a new password (this session stays signed in)
POST   /api/me/sign-out-others/     ends every other session of this login (other browsers, the phone)

Like the Vault, only the web panel's own page may call them (X-NDeck-Panel), from this PC.
"""
from importlib import import_module

from django.conf import settings
from django.contrib.auth import SESSION_KEY, get_user, password_validation, update_session_auth_hash
from django.contrib.auth.signals import user_logged_in
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.dispatch import receiver
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response

from .models import LoginEvent, UserSettings
from .vault_views import vault_api


def settings_of(user):
    return UserSettings.objects.get_or_create(user=user)[0]


class SettingsSerializer(serializers.ModelSerializer):
    avatar_color = serializers.RegexField(r"^#[0-9a-fA-F]{6}$")
    language = serializers.ChoiceField(choices=["", "en", "pt-BR", "es", "fr", "de", "it", "ja", "zh"],
                                       required=False, allow_blank=True)

    class Meta:
        model = UserSettings
        exclude = ["id", "user"]


# ---------------- sign-ins ----------------
@receiver(user_logged_in)
def _note_login(sender, request, user, **kwargs):
    if request is None:
        return
    from .middleware import LOCAL
    ip = request.META.get("REMOTE_ADDR", "")
    LoginEvent.objects.create(user=user, ip=ip[:45], client="desktop" if ip in LOCAL else "phone",
                              agent=_agent(request.META.get("HTTP_USER_AGENT", "")))
    old = LoginEvent.objects.filter(user=user).values_list("pk", flat=True)[LoginEvent.KEEP:]
    LoginEvent.objects.filter(pk__in=list(old)).delete()


def _agent(ua):
    """'Chrome on Windows' from a user agent (enough to recognise it, no fingerprint kept)."""
    browser = next((name for key, name in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Vivaldi", "Vivaldi"),
                                           ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari"))
                    if key in ua), "A browser")
    system = next((name for key, name in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"),
                                          ("Windows", "Windows"), ("Mac OS", "macOS"), ("Linux", "Linux"))
                   if key in ua), "")
    return f"{browser} on {system}" if system else browser


def _sessions_of(user, but=None):
    """The live sessions of this login (keys), except `but`."""
    store = import_module(settings.SESSION_ENGINE).SessionStore
    out = []
    for s in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if s.session_key == but:
            continue
        try:
            data = store().decode(s.session_data)
        except Exception:                                 # a session from another key: not readable, not ours
            continue
        if str(data.get(SESSION_KEY)) == str(user.pk):
            out.append(s.session_key)
    return out


def _who(request):
    dj = request._request
    return get_user(dj), dj.session


def _me(user, session):
    st = settings_of(user)
    return {"username": user.get_username(), "email": user.email, "is_staff": user.is_staff,
            "date_joined": user.date_joined, "last_login": user.last_login,
            "settings": SettingsSerializer(st).data,
            "vault_default_minutes": int(getattr(settings, "DECK_VAULT_MINUTES", 15)),
            "logins": [{"at": e.at, "ip": e.ip, "client": e.client, "agent": e.agent}
                       for e in LoginEvent.objects.filter(user=user)[:10]],
            "other_sessions": len(_sessions_of(user, but=session.session_key))}


@vault_api(["GET", "PATCH"])
def me(request):
    user, session = _who(request)
    if not user.is_authenticated:
        return Response({"error": "log in to the NDeck Manager first"}, status=401)
    if request.method == "PATCH":
        if "email" in request.data:
            email = str(request.data.get("email") or "").strip()
            if email:
                try:
                    validate_email(email)
                except ValidationError:
                    return Response({"error": "email: that doesn't look like an email address"}, status=400)
            user.email = email
            user.save(update_fields=["email"])
        if isinstance(request.data.get("settings"), dict):
            ser = SettingsSerializer(settings_of(user), data=request.data["settings"], partial=True)
            if not ser.is_valid():
                field, errs = next(iter(ser.errors.items()))
                return Response({"error": f"{field}: {errs[0]}"}, status=400)
            ser.save()
    return Response(_me(user, session))


@vault_api(["POST"])
def change_password(request):
    user, session = _who(request)
    if not user.is_authenticated:
        return Response({"error": "log in to the NDeck Manager first"}, status=401)
    current, new = str(request.data.get("current") or ""), str(request.data.get("new") or "")
    if not user.check_password(current):
        return Response({"error": "The current password is wrong"}, status=400)
    try:
        password_validation.validate_password(new, user)
    except ValidationError as e:
        return Response({"error": " ".join(e.messages)}, status=400)
    user.set_password(new)
    user.save()
    request._request.user = user                            # DRF left AnonymousUser here (no auth classes)
    update_session_auth_hash(request._request, user)       # this browser stays signed in; the others don't
    return Response({"result": "Password changed. Other browsers and the phone must log in again."})


@vault_api(["POST"])
def sign_out_others(request):
    user, session = _who(request)
    if not user.is_authenticated:
        return Response({"error": "log in to the NDeck Manager first"}, status=401)
    keys = _sessions_of(user, but=session.session_key)
    Session.objects.filter(session_key__in=keys).delete()
    return Response({"result": f"Signed out {len(keys)} other session{'s' if len(keys) != 1 else ''}",
                     "count": len(keys)})
