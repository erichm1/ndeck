"""The Vault API (see vault.py). Admins only, from this PC only (the network never reaches /api/vault/),
and only while the deck is plugged in. Entries need the vault opened with the code shown on the deck.

GET    /api/vault/                 state: admin, deck online, open (and for how long), a code waiting
POST   /api/vault/code/            {"via": "deck"}: a code on the deck's screen, typed here
                                   {"via": "pc"}: a code here (in the answer), typed on the deck's keypad
POST   /api/vault/unlock/          {"code": "123456"}: opens the vault for this login (via "deck")
POST   /api/board/vault/           code=123456 (the deck, X-Api-Key): typed on its keypad (via "pc")
POST   /api/vault/lock/            closes it
GET    /api/vault/entries/         every entry (no passwords)          POST: a new one
GET    /api/vault/entries/<id>/    one entry, with its password         PUT / PATCH: change it, DELETE
POST   /api/vault/entries/<id>/launch/   {"submit": true, "delay": 4}: open its address and type the
                                   login there (autologin.py)  -> {"job": id}
GET    /api/vault/launch/<job>/    how that went: opening, waiting, typing, done or failed
"""
import functools
import logging
import time

from django.contrib.auth import get_user
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import lock, vault
from .models import VaultCode, VaultEntry

log = logging.getLogger(__name__)
PANEL_HEADER = "X-NDeck-Panel"          # sent by the web panel's own page: another site can't add it


def vault_api(methods):
    """An /api/vault/ view: only the web panel's page may call it, and nothing it answers is cached."""
    def wrap(fn):
        @api_view(methods)
        @functools.wraps(fn)
        def view(request, *args, **kwargs):
            if request.headers.get(PANEL_HEADER) != "1":
                r = Response({"error": "The Vault answers only the NDeck web panel"}, status=403)
            else:
                r = fn(request, *args, **kwargs)
            r["Cache-Control"] = "no-store"
            return r
        return view
    return wrap


def _who(request):
    """(user, session). From the session: DRF set request.user to None (no DRF authentication)."""
    dj = getattr(request, "_request", request)        # a DRF Request, or a plain Django view's own
    return get_user(dj), dj.session


def _push(session):
    """Tell the deck now. Save the session first: Django saves it only after the response, and the
    deck's state (vault.active) is read from the saved sessions, so it would hear the old state."""
    session.save()
    lock.push()


PREMIUM = {"vault": "The Vault is a premium feature: only admins can use it for now",
           "trading": "Trading is a premium feature: only admins can use it for now",
           "prompts": "Prompts is a premium feature: only admins can use it for now"}
OFFLINE = {"vault": "Plug in your NDeck: the Vault opens only while the deck is online",
           "trading": "Plug in your NDeck: Trading opens only while the deck is online",
           "prompts": "Plug in your NDeck: Prompts opens only while the deck is online"}
LOCKED = {"vault": "The Vault is locked: send a code to the deck and type it here",
          "trading": "Trading is locked: send a code to the deck and type it here",
          "prompts": "Prompts is locked: send a code to the deck and type it here"}


def _guard(request, need_open=True, purpose="vault"):
    """(user, session) or a Response saying why not."""
    user, session = _who(request)
    if not vault.is_admin(user):
        return Response({"error": PREMIUM[purpose]}, status=403)
    if not vault.deck_online():
        if vault.close(session, purpose):
            _push(session)
        return Response({"error": OFFLINE[purpose], "deck_online": False}, status=423)
    if need_open and not vault.is_open(session, purpose):
        return Response({"error": LOCKED[purpose], "open": False}, status=423)
    if need_open:
        vault.touch(session, purpose)
    return user, session


def _fail(e):
    return Response({"error": str(e)}, status=e.status)


def _status(request, purpose):
    user, session = _who(request)
    admin, online = vault.is_admin(user), vault.deck_online()
    if admin and not online and vault.close(session, purpose):
        _push(session)
    is_open = admin and online and vault.is_open(session, purpose)
    waiting = (vault.pending(session.session_key, purpose)
               if admin and online and session.session_key and not is_open else None)
    out = {"admin": admin, "deck_online": online, "open": is_open,
           "open_s": max(0, int(vault.open_until(session, purpose) - time.time())) if is_open else 0,
           "minutes": vault.minutes(session),
           "code_s": waiting["s"] if waiting else 0, "code_tries": waiting["tries"] if waiting else 0,
           "code_via": waiting["via"] if waiting else "",
           "pc_code": waiting["code"] if waiting else ""}      # via "pc": the code to type on the deck
    if purpose == "vault":
        out["entries"] = VaultEntry.objects.filter(owner=user).count() if is_open else None
    return Response(out)


def _send_code(request, purpose):
    g = _guard(request, need_open=False, purpose=purpose)
    if isinstance(g, Response):
        return g
    user, session = g
    if not session.session_key:
        session.save()
    via = str(request.data.get("via") or "deck")
    try:
        code = vault.new_code(user, session.session_key, via, purpose)
    except vault.VaultError as e:
        return _fail(e)
    log.info("%s: a code (via %s) for %s", purpose, via, user.get_username())
    if via == "pc":
        return Response({"result": "Type this code on your deck's keypad", "via": via, "code": code.code,
                         "code_s": VaultCode.TTL_MINUTES * 60})
    return Response({"result": "A code is on your deck's screen", "via": via, "code_s": VaultCode.TTL_MINUTES * 60})


def _unlock(request, purpose):
    g = _guard(request, need_open=False, purpose=purpose)
    if isinstance(g, Response):
        return g
    user, session = g
    try:
        ok = vault.check_code(user, session.session_key, request.data.get("code"), purpose)
    except vault.VaultError as e:
        return _fail(e)
    if not ok:
        left = vault.pending(session.session_key, purpose)
        return Response({"error": "Wrong code: look at the deck and try again",
                         "code_tries": left["tries"] if left else 0}, status=400)
    vault.open_for(session, purpose)
    _push(session)                            # the code leaves the deck, the green locker shows
    log.info("%s: opened by %s", purpose, user.get_username())
    return Response({"result": f"{vault.NAMES[purpose]} open", "open": True, "open_s": vault.minutes(session) * 60})


def _lock(request, purpose):
    session = request._request.session
    if vault.close(session, purpose):
        _push(session)
    return Response({"result": f"{vault.NAMES[purpose]} locked", "open": False})


@vault_api(["GET"])
def status(request):
    return _status(request, "vault")


@vault_api(["POST"])
def send_code(request):
    return _send_code(request, "vault")


@vault_api(["POST"])
def unlock(request):
    return _unlock(request, "vault")


@vault_api(["POST"])
def lock_vault(request):
    return _lock(request, "vault")


# ---- Trading (the Markets tab): the same lock, its own time (markets.py) ----
@vault_api(["GET"])
def trading_status(request):
    return _status(request, "trading")


@vault_api(["POST"])
def trading_code(request):
    return _send_code(request, "trading")


@vault_api(["POST"])
def trading_unlock(request):
    return _unlock(request, "trading")


@vault_api(["POST"])
def trading_lock(request):
    return _lock(request, "trading")


def trading_guard(request):
    """None when this login may use the Markets data now (premium, deck online, Trading open), else
    the Response saying why not. Used by the candle and Market Watch views."""
    if request.headers.get(PANEL_HEADER) != "1":
        return Response({"error": "Trading answers only the NDeck web panel"}, status=403)
    g = _guard(request, purpose="trading")
    return g if isinstance(g, Response) else None


# ---- Prompts (the Prompts tab): the same lock, its own time (deck/llm.py) ----
@vault_api(["GET"])
def prompts_status(request):
    return _status(request, "prompts")


@vault_api(["POST"])
def prompts_code(request):
    return _send_code(request, "prompts")


@vault_api(["POST"])
def prompts_unlock(request):
    return _unlock(request, "prompts")


@vault_api(["POST"])
def prompts_lock(request):
    return _lock(request, "prompts")


def prompts_guard(request):
    """None when this login may use the Prompts tab now (deck online, Prompts open), else the Response
    saying why not. The deck's own Prompt key needs only an admin logged in (deck/prompt_views.py)."""
    g = _guard(request, purpose="prompts")
    return g if isinstance(g, Response) else None


@vault_api(["GET", "POST"])
def entries(request):
    g = _guard(request)
    if isinstance(g, Response):
        return g
    user, _ = g
    try:
        if request.method == "POST":
            values = vault.clean(request.data)
            e = VaultEntry.objects.create(owner=user, kind=vault.kind_of(request.data),
                                          favorite=bool(request.data.get("favorite")), data=vault.seal(values))
            return Response(vault.as_dict(e, full=True), status=201)
        return Response([vault.as_dict(e) for e in VaultEntry.objects.filter(owner=user)])
    except vault.VaultError as e:
        return _fail(e)


@vault_api(["GET", "PUT", "PATCH", "DELETE"])
def entry(request, pk):
    g = _guard(request)
    if isinstance(g, Response):
        return g
    user, _ = g
    e = VaultEntry.objects.filter(owner=user, pk=pk).first()
    if e is None:
        return Response({"error": "No such entry"}, status=404)
    try:
        if request.method == "DELETE":
            e.delete()
            return Response(status=204)
        if request.method in ("PUT", "PATCH"):
            old = vault.unseal(e.data) if request.method == "PATCH" else None
            e.data = vault.seal(vault.clean(request.data, partial_of=old))
            e.kind = vault.kind_of(request.data, e.kind)
            if "favorite" in request.data:
                e.favorite = bool(request.data.get("favorite"))
            e.save()
        return Response(vault.as_dict(e, full=True))
    except vault.VaultError as err:
        return _fail(err)


@vault_api(["POST"])
def launch(request, pk):
    """Open the entry's website in the default browser and type its username and password there."""
    from . import autologin
    g = _guard(request)
    if isinstance(g, Response):
        return g
    user, _ = g
    e = VaultEntry.objects.filter(owner=user, pk=pk).first()
    if e is None:
        return Response({"error": "No such entry"}, status=404)
    try:
        values = vault.unseal(e.data)
        job = autologin.start(values.get("url", ""), values.get("username", ""), values.get("password", ""),
                              submit=bool(request.data.get("submit", True)),
                              delay=_int(request.data.get("delay"), autologin.DEFAULT_DELAY))
    except autologin.LaunchError as err:
        return Response({"error": str(err)}, status=400)
    except vault.VaultError as err:
        return _fail(err)
    log.info("vault: launch of entry %s by %s", e.pk, user)
    return Response({"job": job}, status=202)


@vault_api(["GET"])
def launch_state(request, job):
    from . import autologin
    g = _guard(request, need_open=False)
    if isinstance(g, Response):
        return g
    st = autologin.state(job)
    return Response(st or {"state": "unknown", "message": "no such launch (they are kept 5 minutes)"},
                    status=200 if st else 404)


def _int(v, default):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


@api_view(["POST"])
def board_vault(request):
    """The deck's keypad sends the code typed on it (X-Api-Key): the code shown in the Vault tab opens it."""
    from .views import _board_device
    if _board_device(request) is None:
        return Response({"error": "missing or wrong X-Api-Key"}, status=401)
    if not vault.deck_online():
        return Response({"error": "the deck is not online"}, status=423)
    try:
        who, purpose = vault.check_pad_code(request.query_params.get("code") or request.data.get("code"))
    except vault.VaultError as e:
        return _fail(e)
    lock.push()                               # the keypad closes, the green locker shows
    log.info("%s: opened from the deck's keypad for %s", purpose, who)
    return Response({"result": f"{vault.NAMES[purpose]} open", "user": who})
