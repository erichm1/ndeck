"""Web panel login: log in, register, forgot password (code on the deck / by email), reset.
Logging in unlocks the deck; logging out locks it (see lock.py)."""
from django import forms
from django.contrib import auth
from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import lock

User = get_user_model()


def _lan(request):
    from .middleware import LOCAL
    return request.META.get("REMOTE_ADDR") not in LOCAL


def _next(request, default="/"):
    if default == "/" and _lan(request):
        default = "/m/"                              # from the phone: only the remote is open
    nxt = request.POST.get("next") or request.GET.get("next") or default
    return nxt if url_has_allowed_host_and_scheme(nxt, {request.get_host()}) else default


def _sign_in(request, user):
    auth.login(request, user)
    request.session["ndeck_unlocked"] = True      # the web panel plays the unlock animation once
    lock.push()


def _page(request, template, **ctx):
    ctx.setdefault("has_users", User.objects.exists())
    ctx.setdefault("lan", _lan(request))             # from the phone: register / recover are on the PC only
    ctx.setdefault("next", _next(request, ""))
    return render(request, f"deck/auth/{template}", ctx)


def login_view(request):
    if request.user.is_authenticated:
        return redirect(_next(request))
    error = ""
    if request.method == "POST" and _too_many_tries(request):
        error = "Too many wrong passwords. Wait 10 minutes and try again."
    elif request.method == "POST":
        ident = request.POST.get("username", "").strip()
        found = _find_user(ident)                  # a username or an email
        user = auth.authenticate(request, username=found.get_username() if found else ident,
                                 password=request.POST.get("password", ""))
        if user is None:
            _note_failed_try(request)
            error = "Wrong username or password."
        else:
            _sign_in(request, user)
            return redirect(_next(request))
    if not User.objects.exists():
        return redirect("/register/")              # first start: make the first account
    return _page(request, "login_phone.html" if _lan(request) else "login.html", error=error, username=request.POST.get("username", ""),
                 reset_done=request.GET.get("reset") == "1", logged_out=request.GET.get("out") == "1", others_in=request.GET.get("out") == "2")


@require_POST
def logout_view(request):
    """"Log out and lock the deck": every session of this login ends (other browsers, the phone), or a
    forgotten tab would keep the deck unlocked. Another account's login is left alone."""
    from django.contrib.sessions.models import Session
    from .user_profile import _sessions_of
    user = request.user
    if user.is_authenticated:
        Session.objects.filter(session_key__in=_sessions_of(user, but=request.session.session_key)).delete()
        from .app_tokens import end_all
        end_all(user)                                  # and the Android remote app on its phones
    auth.logout(request)
    still = lock.logged_in_user()                      # someone else is logged in: the deck stays open for them
    lock.push()
    return redirect(f"/login/?out={2 if still else 1}" + ("&next=/m/" if _lan(request) else ""))


LOGIN_TRIES = 8                 # wrong passwords from one address ...
LOGIN_WINDOW = 10 * 60          # ... within this many seconds: wait that long


def _tries_key(request):
    return "login-fails:" + request.META.get("REMOTE_ADDR", "?")


def _too_many_tries(request):
    from django.core.cache import cache
    return cache.get(_tries_key(request), 0) >= LOGIN_TRIES


def _note_failed_try(request):
    from django.core.cache import cache
    key = _tries_key(request)
    cache.add(key, 0, LOGIN_WINDOW)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, LOGIN_WINDOW)


class RegisterForm(forms.Form):
    username = forms.CharField(max_length=150)
    email = forms.EmailField(required=False)
    password1 = forms.CharField(widget=forms.PasswordInput)
    password2 = forms.CharField(widget=forms.PasswordInput)

    def clean_username(self):
        name = self.cleaned_data["username"].strip()
        User.username_validator(name)
        if User.objects.filter(username__iexact=name).exists():
            raise ValidationError("That username is taken.")
        return name

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if email and User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account already uses that email.")
        return email

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "The two passwords are different.")
        elif p1:
            try:
                password_validation.validate_password(p1, User(username=data.get("username", ""),
                                                             email=data.get("email", "")))
            except ValidationError as e:
                self.add_error("password1", e)
        return data


def register_view(request):
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        first = not User.objects.exists()
        user = User.objects.create_user(d["username"], d["email"], d["password1"])
        if first:                                   # the first account can also open the admin
            user.is_staff = user.is_superuser = True
            user.save(update_fields=["is_staff", "is_superuser"])
        _sign_in(request, user)
        return redirect("/")
    return _page(request, "register.html", form=form)


def _find_user(ident):
    ident = (ident or "").strip()
    if not ident:
        return None
    return User.objects.filter(Q(username__iexact=ident) | Q(email__iexact=ident), is_active=True).first()


def recover_view(request):
    """Step 1: who are you? The code goes to the deck's screen (and your email when SMTP is set)."""
    if request.method == "POST":
        ident = request.POST.get("ident", "")
        user = _find_user(ident)
        sent_email = ""
        if user:
            code, emailed = lock.new_reset_code(user)
            if emailed:
                sent_email = lock.mask_email(user.email)
        # the same answer whether the account exists or not
        request.session["ndeck_reset"] = {"ident": ident.strip(), "email": sent_email}
        return redirect("/reset/")
    return _page(request, "recover.html", email_on=lock.email_configured())


def reset_view(request):
    """Step 2: the code and a new password."""
    info = request.session.get("ndeck_reset", {})
    error = ""
    if request.method == "POST":
        user = _find_user(request.POST.get("ident") or info.get("ident"))
        p1, p2 = request.POST.get("password1", ""), request.POST.get("password2", "")
        if p1 != p2:                                # passwords first: a right code is used up once checked
            error = "The two passwords are different."
        else:
            try:
                password_validation.validate_password(p1, user)
            except ValidationError as e:
                error = " ".join(e.messages)
        if not error and (not user or not lock.check_reset_code(user, request.POST.get("code"))):
            error = "That code is wrong or has expired. Ask for a new one if needed."
        if not error:
            user.set_password(p1)
            user.save(update_fields=["password"])
            request.session.pop("ndeck_reset", None)
            _sign_in(request, user)
            return redirect("/")
    return _page(request, "reset.html", error=error, ident=info.get("ident", ""), email=info.get("email", ""),
                 email_on=lock.email_configured())
