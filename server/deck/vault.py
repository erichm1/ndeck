"""NDeck Vault: a password vault in the web panel, for admins only (a premium feature, limited for now).

Opening it takes two steps, and the deck must be plugged in (online):
1. The admin is logged in to the web panel (that also unlocks the deck).
2. "Send a code to the deck": a random 6-digit code shows on the deck's screen (it rides along with
   the deck's lock check, lock.board_state, so it never reaches a browser). Typing it into the
   Vault tab opens the vault for that login session. It closes after VAULT_MINUTES without use,
   on "Lock", on logout, and as soon as the deck is offline.

While a vault is open the deck shows a green locker tile in its top bar and on the clock screen.

Entries are encrypted with Fernet (AES-128-CBC + HMAC-SHA256) using DECK_VAULT_KEY from .env. When
.env has no key the first use makes one and writes it there: back up .env, without that key the
vault can't be read.
"""
import json
import os
import secrets
import time
from datetime import timedelta
from importlib import import_module

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.sessions.models import Session
from django.utils import timezone

from .models import Device, VaultCode, VaultEntry

SESSION_KEY = "ndeck_vault_until"          # in the login session: the vault is open until this time
DECK_ONLINE_S = 60                         # the deck counts as plugged in when it asked this recently
FIELDS = ("title", "username", "password", "url", "notes", "folder", "fields")
SECRET_FIELDS = ("password",)              # left out of the list: sent only when an entry is opened


class VaultError(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


# ---------------- who may use it ----------------
def is_admin(user):
    return bool(user and user.is_authenticated and user.is_active and user.is_staff)


def deck_online():
    from . import lock
    return any((s := lock.deck_seen_seconds(d)) is not None and s < DECK_ONLINE_S for d in Device.objects.all())


# ---------------- open / closed (per login session) ----------------
def minutes():
    return int(getattr(settings, "DECK_VAULT_MINUTES", 15))


def open_until(session):
    return float(session.get(SESSION_KEY) or 0)


def is_open(session):
    return open_until(session) > time.time()


def open_for(session):
    session[SESSION_KEY] = time.time() + minutes() * 60


def touch(session):
    """Each use keeps it open for another VAULT_MINUTES."""
    if is_open(session):
        open_for(session)


def close(session):
    was = is_open(session)
    session.pop(SESSION_KEY, None)
    return was


def active():
    """True while any login session has the vault open (the deck shows the green locker)."""
    from .lock import _session_data
    store = import_module(settings.SESSION_ENGINE).SessionStore()
    now = time.time()
    for s in Session.objects.filter(expire_date__gt=timezone.now()).order_by("-expire_date")[:50]:
        data = _session_data(s, store)
        if data and float(data.get(SESSION_KEY) or 0) > now:
            return True
    return False


# ---------------- the 2FA code on the deck ----------------
def new_code(user, session_key):
    """A new code for this session (older ones stop working), shown on the deck at once."""
    from . import lock
    VaultCode.objects.filter(used=False).update(used=True)
    code = VaultCode.objects.create(user=user, session_key=session_key,
                                    code=f"{secrets.randbelow(1_000_000):06d}",
                                    expires_at=timezone.now() + timedelta(minutes=VaultCode.TTL_MINUTES))
    lock.push()
    return code


def check_code(user, session_key, typed):
    """True if typed is this session's live code. Each wrong try counts: after 5 the code is gone."""
    from . import lock
    code = VaultCode.objects.filter(user=user, session_key=session_key, used=False, expires_at__gt=timezone.now(),
                                    tries__lt=VaultCode.MAX_TRIES).first()
    if not code:
        raise VaultError("No code is waiting: send a new one to the deck", 409)
    typed = "".join(ch for ch in str(typed or "") if ch.isdigit())
    if secrets.compare_digest(code.code, typed):
        code.used = True
        code.save(update_fields=["used"])
        return True
    code.tries += 1
    code.save(update_fields=["tries"])
    if code.tries >= VaultCode.MAX_TRIES:
        lock.push()                          # the code leaves the deck's screen
        raise VaultError("Wrong code 5 times: send a new one to the deck", 403)
    return False


def pending(session_key):
    """(seconds left, tries left) of this session's code, or None."""
    code = VaultCode.active()
    if not code or code.session_key != session_key:
        return None
    return max(0, int((code.expires_at - timezone.now()).total_seconds())), VaultCode.MAX_TRIES - code.tries


def board_code():
    """For the deck: the code to show and its seconds left ("" when none)."""
    code = VaultCode.active()
    if not code:
        return "", 0
    return code.code, max(0, int((code.expires_at - timezone.now()).total_seconds()))


# ---------------- encryption ----------------
def _fernet():
    key = getattr(settings, "DECK_VAULT_KEY", "") or os.environ.get("DECK_VAULT_KEY", "")
    if not key:
        key = _make_key()
    try:
        return Fernet(key.encode() if isinstance(key, str) else key)
    except (ValueError, TypeError) as e:
        raise VaultError("DECK_VAULT_KEY in .env is not a valid vault key", 500) from e


def _make_key():
    """First use: a new key, written to .env (and kept for this run)."""
    key = Fernet.generate_key().decode()
    path = getattr(settings, "DECK_ENV_FILE", None)
    if path is None:
        raise VaultError("DECK_VAULT_KEY is not set in .env", 500)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(("" if not text or text.endswith("\n") else "\n") +
                "\n# NDeck Vault: the key that encrypts the vault (made on first use). Back it up with .env:\n"
                "# without it the vault can't be read. Never change it once the vault has entries.\n"
                f"DECK_VAULT_KEY={key}\n")
    os.environ["DECK_VAULT_KEY"] = key
    settings.DECK_VAULT_KEY = key
    return key


def seal(values):
    return _fernet().encrypt(json.dumps(values, separators=(",", ":")).encode()).decode()


def unseal(token):
    try:
        return json.loads(_fernet().decrypt(token.encode()))
    except InvalidToken as e:
        raise VaultError("This entry can't be read: DECK_VAULT_KEY in .env is not the key it was saved with", 500) from e


# ---------------- entries ----------------
LIMITS = {"title": 100, "username": 200, "password": 500, "url": 500, "notes": 5000, "folder": 60}
MAX_FIELDS = 20


def clean(data, partial_of=None):
    """The entry's values from what the web panel sent (checked, trimmed to their limits)."""
    out = dict(partial_of or {f: "" for f in FIELDS if f != "fields"})
    out.setdefault("fields", [])
    for f, n in LIMITS.items():
        if f in data:
            v = data[f]
            if v is not None and not isinstance(v, str):
                raise VaultError(f"{f}: text expected")
            out[f] = (v or "")[:n] if f in ("password", "notes") else (v or "").strip()[:n]
    if "fields" in data:
        fields = data["fields"] or []
        if not isinstance(fields, list) or len(fields) > MAX_FIELDS:
            raise VaultError(f"fields: a list of up to {MAX_FIELDS}")
        out["fields"] = []
        for x in fields:
            if not isinstance(x, dict):
                raise VaultError("fields: each one is {label, value, hidden}")
            label, value = str(x.get("label") or "").strip()[:60], str(x.get("value") or "")[:1000]
            if label or value:
                out["fields"].append({"label": label, "value": value, "hidden": bool(x.get("hidden"))})
    if not out["title"]:
        raise VaultError("title: give the entry a name")
    return out


def kind_of(data, default="login"):
    kind = data.get("kind", default)
    if kind not in dict(VaultEntry.KINDS):
        raise VaultError("kind: one of " + ", ".join(k for k, _ in VaultEntry.KINDS))
    return kind


def as_dict(entry, full=False):
    """An entry for the web panel. The list (full=False) leaves the password and hidden fields out."""
    v = unseal(entry.data)
    d = {"id": entry.id, "kind": entry.kind, "favorite": entry.favorite,
         "created_at": entry.created_at, "updated_at": entry.updated_at,
         **{f: v.get(f, "") for f in FIELDS if f not in SECRET_FIELDS and f != "fields"},
         "has_password": bool(v.get("password"))}
    fields = v.get("fields") or []
    if full:
        d["password"] = v.get("password", "")
        d["fields"] = fields
    else:
        d["fields"] = [{**x, "value": "" if x.get("hidden") else x.get("value", "")} for x in fields]
    return d
