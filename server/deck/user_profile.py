"""Profile & settings: each login's account, panel preferences, security and notifications.

GET    /api/me/                     the account, its settings, the last sign-ins and how many other sessions
PATCH  /api/me/                     {"email": ..., "settings": {...}}: change them
POST   /api/me/password/            {"current": ..., "new": ...}: a new password (this session stays signed in)
POST   /api/me/sign-out-others/     ends every other session of this login (other browsers, the phone)
POST   /api/me/photo/               multipart "photo": a profile photo (cropped square, 256 px JPEG)
DELETE /api/me/photo/               back to the initial on the avatar colour
GET    /api/me/photo.jpg            the photo (an <img> can't send X-NDeck-Panel: only the login's own)

Like the Vault, only the web panel's own page may call them (X-NDeck-Panel), from this PC.
"""
import io
from importlib import import_module

from django.conf import settings
from django.contrib.auth import SESSION_KEY, get_user, password_validation, update_session_auth_hash
from django.contrib.auth.signals import user_logged_in
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.dispatch import receiver
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response

from .models import LoginEvent, UserSettings
from .vault_views import vault_api


def settings_of(user):
    return UserSettings.objects.get_or_create(user=user)[0]


class SettingsSerializer(serializers.ModelSerializer):
    avatar_color = serializers.RegexField(r"^#[0-9a-fA-F]{6}$")
    language = serializers.ChoiceField(choices=["", "en", "pt-BR", "es", "fr", "de", "it", "ja", "zh", "ru", "ar"],
                                       required=False, allow_blank=True)

    class Meta:
        model = UserSettings
        exclude = ["id", "user", "photo", "photo_at"]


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
            "photo": f"/api/me/photo.jpg?v={int(st.photo_at.timestamp())}" if st.photo and st.photo_at else None,
            "vault_default_minutes": int(getattr(settings, "DECK_VAULT_MINUTES", 15)),
            "logins": [{"at": e.at, "ip": e.ip, "client": e.client, "agent": e.agent}
                       for e in LoginEvent.objects.filter(user=user)[:10]],
            "other_sessions": len(_sessions_of(user, but=session.session_key))}


@vault_api(["GET", "PATCH"])
def me(request):
    user, session = _who(request)
    if not user.is_authenticated:
        return Response({"error": "log in to NUI.os first"}, status=401)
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
        return Response({"error": "log in to NUI.os first"}, status=401)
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
        return Response({"error": "log in to NUI.os first"}, status=401)
    keys = _sessions_of(user, but=session.session_key)
    Session.objects.filter(session_key__in=keys).delete()
    from .app_tokens import end_all
    n = len(keys) + end_all(user)                         # the Android remote app's phones too
    return Response({"result": f"Signed out {n} other session{'s' if n != 1 else ''}", "count": n})


# ---------------- profile photo ----------------
PHOTO_PX = 256
PHOTO_MAX_BYTES = 8 * 1024 * 1024
PHOTO_MAX_PIXELS = 40_000_000             # a decompression bomb is refused before it is decoded


def _photo_jpeg(upload):
    """The upload as a centred square, PHOTO_PX wide, JPEG; ValueError when it isn't a picture."""
    from PIL import Image, ImageOps
    try:
        img = Image.open(upload)
        if img.width * img.height > PHOTO_MAX_PIXELS:
            raise ValueError("That picture is too big")
        img.load()
    except ValueError:
        raise
    except Exception:
        raise ValueError("That file isn't a picture (JPG, PNG, WebP or GIF)")
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):                        # transparency: on white
        rgba = img.convert("RGBA")
        img = Image.new("RGB", rgba.size, (255, 255, 255))
        img.paste(rgba, mask=rgba.getchannel("A"))
    img = ImageOps.fit(img.convert("RGB"), (PHOTO_PX, PHOTO_PX), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=88, optimize=True)
    return out.getvalue()


@vault_api(["POST", "DELETE"])
def photo(request):
    user, session = _who(request)
    if not user.is_authenticated:
        return Response({"error": "log in to NUI.os first"}, status=401)
    st = settings_of(user)
    if request.method == "DELETE":
        st.photo, st.photo_at = None, None
    else:
        upload = request.FILES.get("photo")
        if not upload:
            return Response({"error": "Choose a picture first"}, status=400)
        if upload.size > PHOTO_MAX_BYTES:
            return Response({"error": "That picture is too big (8 MB at most)"}, status=400)
        try:
            st.photo = _photo_jpeg(upload)
        except ValueError as e:
            return Response({"error": str(e)}, status=400)
        st.photo_at = timezone.now()
    st.save(update_fields=["photo", "photo_at"])
    return Response(_me(user, session))


def photo_image(request):
    """The signed-in login's own photo (404 without one)."""
    if not request.user.is_authenticated:
        return HttpResponse(status=404)
    st = UserSettings.objects.filter(user=request.user).only("photo").first()
    if not st or not st.photo:
        return HttpResponse(status=404)
    r = HttpResponse(bytes(st.photo), content_type="image/jpeg")
    r["Cache-Control"] = "private, max-age=31536000"        # the URL changes with the photo (?v=)
    return r
