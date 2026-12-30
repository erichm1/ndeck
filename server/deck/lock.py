"""NDeck lock: the deck works only while someone is logged in to this manager.

- Unlocked = at least one logged-in session that hasn't expired (DECK_SESSION_HOURS in .env).
- The deck asks GET /api/board/lock/ every few seconds. When the manager doesn't answer (it isn't
  running, the PC is off) the deck locks itself.
- Logging in or out, and asking for a password-reset code, also tell the deck at once
  (POST /api/lock on the deck), so it unlocks without waiting for its next question.
- "Forgot password": the 6-digit code is shown on the deck's lock screen, and emailed when SMTP is set.
"""
import logging
import secrets
import threading
import time
from datetime import timedelta
from importlib import import_module

from django.conf import settings
from django.core import signing
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.mail import send_mail
from django.utils import timezone

from .models import Device, PasswordResetCode

log = logging.getLogger(__name__)
DECK_SEEN_KEY = "ndeck-lock-seen-{}"      # cache: when each deck last asked (web panel badge)


def _session_data(s, store):
    """A session's data, or None when it can't be read. Session.get_decoded() would log
    "Session data corrupted" each time, and the deck asks every few seconds."""
    try:
        return signing.loads(s.session_data, salt=store.key_salt, serializer=store.serializer)
    except Exception:       # signed with another SECRET_KEY, or damaged: it can never log anyone in
        return None


def logged_in_user():
    """The most recent user with a live session, or None (the deck is then locked)."""
    ids, unreadable = [], []
    store = import_module(settings.SESSION_ENGINE).SessionStore()
    for s in Session.objects.filter(expire_date__gt=timezone.now()).order_by("-expire_date")[:50]:
        data = _session_data(s, store)
        if data is None:
            unreadable.append(s.pk)
            continue
        uid = data.get("_auth_user_id")
        if uid:
            ids.append(uid)
    if unreadable:
        Session.objects.filter(pk__in=unreadable).delete()
    if not ids:
        return None
    users = {str(u.pk): u for u in get_user_model().objects.filter(pk__in=ids, is_active=True)}
    return next((users[i] for i in ids if i in users), None)


def state():
    """What the deck needs: locked or not, who unlocked it, and a reset code to show."""
    user = logged_in_user()
    code = PasswordResetCode.active()
    left = int((code.expires_at - timezone.now()).total_seconds()) if code else 0
    return {
        "locked": user is None,
        "user": user.get_username() if user else "",
        "code": code.code if code else "",
        "code_user": code.user.get_username() if code else "",
        "code_ttl": max(0, left),
    }


def board_state():
    """Short keys for the deck (little RAM)."""
    from . import clients
    s = state()
    out = {"l": int(s["locked"]), "u": s["user"][:16], "c": s["code"], "cu": s["code_user"][:16], "ct": s["code_ttl"],
           "a": "" if s["locked"] else clients.active()}      # the apps in use: D, P, B (clients.py)
    if not s["locked"]:                       # the Vault (vault.py): open -> green locker; a 2FA code to show
        from . import system_info, vault
        out["os"] = system_info.for_deck()    # the system NUI.os runs on (the deck's About screen)
        code, ttl, pad, who, n = vault.board_code()
        out.update(v=int(vault.active()), vc=code, vt=ttl, vk=pad, vu=who[:16], vn=n)   # vk: open the keypad
        vp = {"trading": 1, "prompts": 2}.get(vault.board_purpose()) if (code or pad) else None
        if vp:
            out["vp"] = vp                     # the deck says "Trading code" or "Prompts code" (and "... open")
        from . import nowplaying              # music playing on this PC: the purple note in the deck's bar
        out["m"] = int(nowplaying.is_playing())
        nowplaying.watch(push)                # from now on, a change is pushed at once (not in 15 s)
        from . import geo                     # this PC's position and the minimap's version (clock screen)
        from .models import Device
        out.update(geo.board_fields(Device.objects.first()))
    return out


def note_deck_seen(device):
    cache.set(DECK_SEEN_KEY.format(device.pk), timezone.now().timestamp(), 600)


def deck_seen_seconds(device):
    t = cache.get(DECK_SEEN_KEY.format(device.pk))
    return None if t is None else max(0, int(timezone.now().timestamp() - t))


def board_port():
    """The port this manager is served on, as the last sync saw it (8000 at first)."""
    from . import board
    return board.LAST_PORT


def _send(data):
    """POST the state to every deck. True when every deck took it."""
    from .board import BoardClient, BoardError
    ok = True
    for d in Device.objects.all():
        try:
            c = BoardClient(d)                   # pc: this PC's address now (the deck asks it after a WiFi change)
            pc = d.pc_url or c.auto_pc_url(board_port())
            c._request("POST", "/api/lock", data={**data, "pc": pc}, timeout=4)
        except BoardError as e:              # offline, or firmware without the lock: it asks by itself
            log.info("lock push to %s: %s", d, e)
            ok = False
        except Exception:                     # never break a login because of the deck
            log.exception("lock push to %s", d)
            ok = False
    return ok


# One worker sends the pushes, one at a time, each with the state as it is when it is sent. Several
# things often change together (a login, the phone remote opening, music starting): sent from
# separate threads, their POSTs raced to the deck (it serves one request at a time), an older state
# could land last or time out, and the deck kept it until its next check (15 s), e.g. the phone's
# tile came late. Pushes asked while one is being sent are merged into one more push.
PUSH_RETRY_S = (1, 3)                      # a push the deck didn't take is tried again after these waits
_wanted = threading.Event()
_worker_lock = threading.Lock()
_worker = None


def _push_worker():
    from django.db import connection
    while True:
        _wanted.wait()
        _wanted.clear()
        try:
            ok = _send(board_state())
            for wait in PUSH_RETRY_S:
                if ok or _wanted.wait(wait):        # a newer push is asked: that one goes instead
                    break
                ok = _send(board_state())
        except Exception:
            log.exception("lock push")
        finally:
            connection.close()                      # this thread lives on: no connection left open


def push(sync=False):
    """Tell every deck the new state now (in the background: login must not wait for the deck)."""
    global _worker
    if sync:
        _send(board_state())
        return
    _wanted.set()
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_push_worker, name="ndeck-lock-push", daemon=True)
            _worker.start()


# A deck that changed its WiFi (on its own screen, or by itself) asks this PC at its old address, gets no answer and
# stays locked. So a deck that hasn't asked for a while is looked for, and told the state and the address when found.
# The same thread notices when this PC wakes up from sleep or gets another address, and tells the deck at once.
LOOK_EVERY_S, FIND_EVERY_S, SILENT_S = 3, 12, 30
_finding = False


def find_silent_decks():
    """Push the state when a deck that has gone quiet answers on this network. Returns True when it did."""
    from . import board, firmware
    for d in Device.objects.all():
        seen = deck_seen_seconds(d)
        if (seen is not None and seen <= SILENT_S) or firmware.running(d):
            continue
        board.forget_address(d.host)             # it may have a new one
        if board.reachable(board.BoardClient(d).base, timeout=2.0):
            push()
            return True
    return False


class Watch:
    """What the finder thread remembers between two looks, LOOK_EVERY_S apart."""
    def __init__(self, now):
        self.looked = self.found = now
        self.address = None

    def look(self, now, address):
        """now: time.time(), address: this PC's on the network now (None: no network)."""
        woke = now - self.looked > LOOK_EVERY_S * 4
        moved = bool(address and self.address and address != self.address)
        self.looked, self.address = now, address or self.address
        if woke or moved:
            log.info("this PC %s: telling the deck", "woke up" if woke else f"is now at {address}")
            push()
        if now - self.found >= FIND_EVERY_S:
            self.found = now
            find_silent_decks()


def _find_loop():
    from django.db import connection
    from .board import my_address
    watch = Watch(time.time())
    while True:
        time.sleep(LOOK_EVERY_S)
        try:
            watch.look(time.time(), my_address())
        except Exception:                        # never let it die
            log.exception("looking for the deck")
        finally:
            connection.close()


def hello(port):
    """NUI.os has just started and listens on this port: the deck hears it now (with where this PC is)."""
    from . import board
    board.LAST_PORT = port
    push()
    if getattr(settings, "DECK_FIND_THREAD", True):
        start_finder()


def start_finder():
    """Look for a silent deck in the background (once per process)."""
    global _finding
    with _worker_lock:
        if _finding:
            return
        _finding = True
    threading.Thread(target=_find_loop, name="ndeck-find", daemon=True).start()


def email_configured():
    backend = getattr(settings, "MAILERS", {}).get("default", {}).get("BACKEND", "")
    return backend.endswith("smtp.EmailBackend")


def new_reset_code(user):
    """Make a code (the older ones stop working), show it on the deck, email it. Returns (code, emailed)."""
    PasswordResetCode.objects.filter(user=user, used=False).update(used=True)
    code = PasswordResetCode.objects.create(
        user=user, code=f"{secrets.randbelow(1_000_000):06d}",
        expires_at=timezone.now() + timedelta(minutes=PasswordResetCode.TTL_MINUTES))
    push()
    emailed = False
    if email_configured() and user.email:
        try:
            send_mail("NDeck password reset code",
                      f"Your NDeck password reset code is {code.code}.\n\n"
                      f"It works for {PasswordResetCode.TTL_MINUTES} minutes. The same code is on your deck's screen.\n"
                      "If you didn't ask for it, ignore this email: your password stays the same.",
                      None, [user.email])
            emailed = True
        except Exception:
            log.exception("reset code email")
    return code, emailed


def check_reset_code(user, typed):
    """True if typed is the user's live code (each wrong try counts; 5 and the code is gone)."""
    code = PasswordResetCode.objects.filter(user=user, used=False, expires_at__gt=timezone.now(),
                                            tries__lt=PasswordResetCode.MAX_TRIES).first()
    if not code:
        return False
    if secrets.compare_digest(code.code, (typed or "").strip().replace(" ", "")):
        code.used = True
        code.save(update_fields=["used"])
        push()                               # the code leaves the deck's screen
        return True
    code.tries += 1
    code.save(update_fields=["tries"])
    return False


def mask_email(email):
    name, _, domain = email.partition("@")
    return (name[:1] + "***@" + domain) if domain else ""
