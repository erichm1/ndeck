"""Vault: admins only, from the web panel only, while the deck is online, opened with the code the
deck shows; entries encrypted at rest; the green locker state for the deck (lock.board_state)."""
import tempfile
from pathlib import Path
from unittest import mock

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from . import lock, vault
from .models import Device, VaultCode, VaultEntry

KEY = Fernet.generate_key().decode()
_key = override_settings(DECK_VAULT_KEY=KEY, DECK_VAULT_MINUTES=15)
_no_push = mock.patch("deck.lock.push")
H = {"HTTP_X_NDECK_PANEL": "1"}


def setUpModule():
    _key.enable()
    _no_push.start()


def tearDownModule():
    _key.disable()
    _no_push.stop()


class VaultBase(TestCase):
    def setUp(self):
        cache.clear()
        User = get_user_model()
        self.admin = User.objects.create_user("boss", password="pw-12345678", is_staff=True)
        self.user = User.objects.create_user("guest", password="pw-12345678")
        self.dev = Device.objects.create(host="deck.test")
        lock.note_deck_seen(self.dev)                 # the deck is online
        self.c = APIClient()
        self.c.force_login(self.admin)

    def get(self, path, **kw):
        return self.c.get("/api/vault/" + path, **H, **kw)

    def post(self, path, data=None):
        return self.c.post("/api/vault/" + path, data or {}, format="json", **H)

    def deck_code(self):
        return lock.board_state()["vc"]

    def open_vault(self):
        self.post("code/")
        r = self.post("unlock/", {"code": self.deck_code()})
        self.assertEqual(r.status_code, 200, r.content)


class AccessTests(VaultBase):
    def test_admins_only(self):
        c = APIClient()
        c.force_login(self.user)
        r = c.get("/api/vault/", **H)
        self.assertFalse(r.json()["admin"])
        self.assertEqual(c.post("/api/vault/code/", {}, format="json", **H).status_code, 403)
        self.assertEqual(c.get("/api/vault/entries/", **H).status_code, 403)

    def test_only_the_web_panel(self):
        self.assertEqual(self.c.get("/api/vault/").status_code, 403)      # no X-NDeck-Panel
        self.assertEqual(self.c.post("/api/vault/code/").status_code, 403)

    def test_never_from_the_network(self):
        with override_settings(DECK_REQUIRE_LOGIN=True):
            r = self.c.get("/api/vault/", REMOTE_ADDR="192.168.1.50", **H)
        self.assertIn(r.status_code, (401, 403, 404))
        self.assertNotIn("admin", r.content.decode())

    def test_nothing_is_cached(self):
        self.assertEqual(self.get("")["Cache-Control"], "no-store")

    def test_needs_the_deck_online(self):
        cache.clear()
        st = self.get("").json()
        self.assertEqual((st["admin"], st["deck_online"], st["open"]), (True, False, False))
        r = self.post("code/")
        self.assertEqual(r.status_code, 423)
        self.assertIn("Plug in", r.json()["error"])

    def test_entries_need_it_open(self):
        r = self.get("entries/")
        self.assertEqual(r.status_code, 423)
        self.assertIn("locked", r.json()["error"])


class CodeTests(VaultBase):
    def test_the_code_goes_to_the_deck_only(self):
        r = self.post("code/")
        self.assertEqual(r.status_code, 200)
        code = self.deck_code()
        self.assertRegex(code, r"^\d{6}$")
        self.assertGreater(lock.board_state()["vt"], 250)
        self.assertNotIn(code, self.get("").content.decode())             # never to a browser
        self.assertNotIn(code, self.c.get("/api/lock/").content.decode())
        st = self.get("").json()
        self.assertGreater(st["code_s"], 0)
        self.assertEqual(st["code_tries"], 5)

    def test_right_code_opens_it_and_the_deck_shows_the_locker(self):
        self.assertEqual(lock.board_state()["v"], 0)
        self.post("code/")
        code = self.deck_code()
        r = self.post("unlock/", {"code": code[:3] + " " + code[3:]})       # "123 456" as typed
        self.assertEqual(r.status_code, 200)
        st = self.get("").json()
        self.assertTrue(st["open"])
        self.assertGreater(st["open_s"], 800)
        bs = lock.board_state()
        self.assertEqual((bs["v"], bs["vc"]), (1, ""))                     # the code leaves the deck
        self.assertTrue(self.c.get("/api/lock/").json()["vault"])

    def test_the_deck_is_told_the_new_state_at_once(self):
        """The push reads the saved sessions: the login's session must be saved before it, or the deck
        hears the old state and shows the locker only at its next check (15 s or more)."""
        seen = []
        with mock.patch("deck.lock.push", side_effect=lambda *a, **k: seen.append(lock.board_state()["v"])):
            self.post("code/")
            self.post("unlock/", {"code": self.deck_code()})
            self.post("lock/")
        self.assertEqual(seen[-2:], [1, 0])                                 # open, then locked

    def test_wrong_codes(self):
        self.post("code/")
        code = self.deck_code()
        wrong = "000000" if code != "000000" else "111111"
        for left in (4, 3, 2, 1):
            r = self.post("unlock/", {"code": wrong})
            self.assertEqual((r.status_code, r.json()["code_tries"]), (400, left))
        r = self.post("unlock/", {"code": wrong})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.deck_code(), "")                             # gone from the deck
        self.assertEqual(self.post("unlock/", {"code": code}).status_code, 409)

    def test_a_new_code_replaces_the_old_one(self):
        self.post("code/")
        first = VaultCode.objects.get()
        self.post("code/")
        self.assertEqual(VaultCode.objects.filter(used=False).count(), 1)
        if first.code != self.deck_code():
            self.assertEqual(self.post("unlock/", {"code": first.code}).status_code, 400)

    def test_another_login_cant_use_my_code(self):
        self.post("code/")
        code = self.deck_code()
        other = APIClient()
        other.force_login(self.admin)                    # same admin, another browser
        self.assertEqual(other.post("/api/vault/unlock/", {"code": code}, format="json", **H).status_code, 409)

    def test_expired_code(self):
        self.post("code/")
        VaultCode.objects.update(expires_at="2000-01-01T00:00Z")
        self.assertEqual(self.deck_code(), "")
        self.assertEqual(self.post("unlock/", {"code": "123456"}).status_code, 409)

    def test_lock_and_logout_close_it(self):
        self.open_vault()
        self.assertEqual(self.post("lock/").status_code, 200)
        self.assertFalse(self.get("").json()["open"])
        self.assertFalse(vault.active())
        self.open_vault()
        self.assertTrue(vault.active())
        self.c.logout()
        self.assertFalse(vault.active())

    def test_it_closes_when_the_deck_goes_offline(self):
        self.open_vault()
        cache.clear()
        self.assertEqual(self.get("entries/").status_code, 423)
        lock.note_deck_seen(self.dev)
        self.assertFalse(self.get("").json()["open"])

    def test_it_closes_after_the_minutes_without_use(self):
        self.open_vault()
        with mock.patch("deck.vault.time.time", return_value=vault.time.time() + 16 * 60):
            self.assertEqual(self.get("entries/").status_code, 423)
            self.assertFalse(vault.active())


class EntryTests(VaultBase):
    def setUp(self):
        super().setUp()
        self.open_vault()

    def new(self, **kw):
        data = {"kind": "login", "title": "Mail", "username": "me@example.com", "password": "s3cret-PW!",
                "url": "https://mail.example.com", "folder": "Work", "notes": "2FA on",
                "fields": [{"label": "PIN", "value": "4321", "hidden": True}, {"label": "Recovery", "value": "abc"}], **kw}
        r = self.post("entries/", data)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def test_crud(self):
        e = self.new()
        self.assertEqual((e["password"], e["fields"][0]["value"]), ("s3cret-PW!", "4321"))
        listed = self.get("entries/").json()
        self.assertEqual(len(listed), 1)
        self.assertNotIn("password", listed[0])
        self.assertTrue(listed[0]["has_password"])
        self.assertEqual(listed[0]["fields"][0]["value"], "")                # hidden field: not in the list
        self.assertEqual(listed[0]["fields"][1]["value"], "abc")
        full = self.get(f"entries/{e['id']}/").json()
        self.assertEqual(full["password"], "s3cret-PW!")
        r = self.c.patch(f"/api/vault/entries/{e['id']}/", {"password": "new-pw", "favorite": True}, format="json", **H)
        self.assertEqual((r.json()["password"], r.json()["title"], r.json()["favorite"]), ("new-pw", "Mail", True))
        r = self.c.put(f"/api/vault/entries/{e['id']}/", {"kind": "server", "title": "Box"}, format="json", **H)
        self.assertEqual((r.json()["kind"], r.json()["title"], r.json()["password"]), ("server", "Box", ""))
        self.assertEqual(self.c.delete(f"/api/vault/entries/{e['id']}/", **H).status_code, 204)
        self.assertEqual(self.get("entries/").json(), [])

    def test_encrypted_at_rest(self):
        self.new()
        raw = VaultEntry.objects.get().data
        for plain in ("s3cret-PW!", "Mail", "me@example.com", "mail.example.com", "4321", "Work"):
            self.assertNotIn(plain, raw)
        self.assertEqual(vault.unseal(raw)["password"], "s3cret-PW!")

    def test_checks(self):
        self.assertEqual(self.post("entries/", {"title": "  "}).status_code, 400)
        self.assertEqual(self.post("entries/", {"title": "x", "kind": "bank"}).status_code, 400)
        self.assertEqual(self.post("entries/", {"title": "x", "fields": "nope"}).status_code, 400)
        self.assertEqual(self.post("entries/", {"title": "x", "fields": [{}] * 21}).status_code, 400)
        e = self.new(title="t" * 300, password=" spaced ")
        self.assertEqual((len(e["title"]), e["password"]), (100, " spaced "))   # passwords keep their spaces

    def test_each_admin_sees_only_their_own(self):
        e = self.new()
        other = get_user_model().objects.create_user("boss2", password="pw-12345678", is_staff=True)
        c = APIClient()
        c.force_login(other)
        c.post("/api/vault/code/", {}, format="json", **H)
        c.post("/api/vault/unlock/", {"code": self.deck_code()}, format="json", **H)
        self.assertEqual(c.get("/api/vault/entries/", **H).json(), [])
        self.assertEqual(c.get(f"/api/vault/entries/{e['id']}/", **H).status_code, 404)

    def test_wrong_key(self):
        self.new()
        with override_settings(DECK_VAULT_KEY=Fernet.generate_key().decode()):
            r = self.get("entries/")
        self.assertEqual(r.status_code, 500)
        self.assertIn("DECK_VAULT_KEY", r.json()["error"])


class KeyTests(TestCase):
    def test_first_use_writes_a_key_to_env(self):
        with tempfile.TemporaryDirectory() as d:
            env = Path(d) / ".env"
            env.write_text("DJANGO_DEBUG=1", encoding="utf-8")
            with override_settings(DECK_VAULT_KEY="", DECK_ENV_FILE=env), mock.patch.dict("os.environ", {}, clear=False):
                import os
                os.environ.pop("DECK_VAULT_KEY", None)
                token = vault.seal({"password": "x"})
                text = env.read_text(encoding="utf-8")
                self.assertTrue(text.startswith("DJANGO_DEBUG=1\n"))
                key = [l for l in text.splitlines() if l.startswith("DECK_VAULT_KEY=")][0].split("=", 1)[1]
                self.assertEqual(Fernet(key.encode()).decrypt(token.encode()), b'{"password":"x"}')
                vault.seal({})                            # the same key again: written once
                self.assertEqual(env.read_text(encoding="utf-8").count("DECK_VAULT_KEY="), 1)


class KeypadTests(VaultBase):
    """The other way: the code shows in the web panel and is typed on the deck's keypad."""

    def deck_types(self, code, key=None):
        return self.c.post(f"/api/board/vault/?code={code}", HTTP_X_API_KEY=key or self.dev.api_key,
                           REMOTE_ADDR="192.168.1.50")

    def ask(self):
        r = self.post("code/", {"via": "pc"})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["code"]

    def test_the_code_shows_here_and_the_deck_opens_its_keypad(self):
        code = self.ask()
        self.assertRegex(code, r"^\d{6}$")
        bs = lock.board_state()
        self.assertEqual(bs["vc"], "")                                     # nothing to show on the deck
        self.assertGreater(bs["vk"], 250)                                  # the keypad opens
        self.assertEqual(bs["vu"], "boss")
        st = self.get("").json()
        self.assertEqual((st["code_via"], st["pc_code"]), ("pc", code))
        self.assertEqual(self.post("unlock/", {"code": code}).status_code, 409)   # not typed here

    def test_typed_on_the_deck_opens_this_login(self):
        code = self.ask()
        r = self.deck_types(code)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["user"], "boss")
        st = self.get("").json()
        self.assertTrue(st["open"])
        bs = lock.board_state()
        self.assertEqual((bs["v"], bs["vk"]), (1, 0))                      # keypad closes, locker shows
        self.assertEqual(self.get("entries/").status_code, 200)

    def test_wrong_and_missing_codes(self):
        self.assertEqual(self.deck_types("123456").status_code, 409)        # nothing asked yet
        code = self.ask()
        wrong = "000000" if code != "000000" else "111111"
        self.assertEqual(self.deck_types(wrong).status_code, 400)
        self.assertEqual(self.get("").json()["code_tries"], 4)
        for _ in range(3):
            self.deck_types(wrong)
        self.assertEqual(self.deck_types(wrong).status_code, 403)          # 5th: the code is gone
        self.assertEqual(lock.board_state()["vk"], 0)
        self.assertEqual(self.deck_types(code).status_code, 409)

    def test_needs_the_decks_key(self):
        code = self.ask()
        self.assertEqual(self.deck_types(code, key="wrong").status_code, 401)
        self.assertFalse(self.get("").json()["open"])

    def test_a_login_that_ended(self):
        code = self.ask()
        self.c.logout()
        self.assertEqual(self.deck_types(code).status_code, 409)

    def test_only_one_way_at_a_time(self):
        self.ask()
        self.post("code/", {"via": "deck"})
        bs = lock.board_state()
        self.assertEqual(bs["vk"], 0)
        self.assertRegex(bs["vc"], r"^\d{6}$")
        self.assertEqual(self.post("code/", {"via": "fax"}).status_code, 400)

    def test_each_code_is_a_new_request_for_the_deck(self):
        self.assertEqual(lock.board_state()["vn"], 0)
        self.ask()
        first = lock.board_state()["vn"]
        self.ask()                                         # "New code": the deck shows its keypad again
        self.assertNotEqual(lock.board_state()["vn"], first)
        self.assertGreater(lock.board_state()["vn"], 0)


class LaunchTests(VaultBase):
    """Launch (autologin.py): open the entry's site and type the login there; the manager types only
    into a browser page that is not the web panel."""

    def setUp(self):
        super().setUp()
        self.open_vault()
        r = self.post("entries/", {"title": "Mail", "username": "boss@example.com", "password": "s3cr€t!",
                                   "url": "mail.example.com"})
        self.id = r.json()["id"]

    def test_launch_types_the_login_into_the_browser(self):
        from . import autologin
        typed, pressed = [], []
        shown = iter([("chrome.exe", "NDeck Manager - Google Chrome")] * 3 + [("chrome.exe", "Mail - Sign in")] * 200)
        with mock.patch.object(autologin, "supported", return_value=True), \
             mock.patch.object(autologin, "webbrowser") as wb, \
             mock.patch.object(autologin, "_foreground", side_effect=lambda: next(shown)), \
             mock.patch.object(autologin, "_type_text", side_effect=typed.append), \
             mock.patch.object(autologin, "_press", side_effect=pressed.append), \
             mock.patch.object(autologin.time, "sleep"), \
             mock.patch.object(autologin, "MIN_DELAY", 0), mock.patch.object(autologin, "SETTLE", 0), \
             mock.patch.object(autologin.threading, "Thread", side_effect=lambda target, args, daemon: mock.Mock(start=lambda: target(*args))):
            r = self.post(f"entries/{self.id}/launch/", {"delay": 0})
        self.assertEqual(r.status_code, 202, r.content)
        wb.open.assert_called_once_with("https://mail.example.com", new=2)
        self.assertEqual(typed, ["boss@example.com", "s3cr€t!"])
        self.assertEqual(pressed, [autologin.VK_TAB, autologin.VK_RETURN])
        st = self.get(f"launch/{r.json()['job']}/").json()
        self.assertEqual(st["state"], "done")
        self.assertNotIn("s3cr", str(st))

    def test_never_types_into_the_panel_or_another_program(self):
        from . import autologin
        for front in (("chrome.exe", "NDeck Manager - Google Chrome"), ("discord.exe", "Discord"), ("", "")):
            with mock.patch.object(autologin, "_foreground", return_value=front), \
                 mock.patch.object(autologin, "EXTRA_WAIT", 0), mock.patch.object(autologin.time, "sleep"):
                self.assertFalse(autologin._wait_for_page(autologin.time.monotonic(), 0), front)

    def test_only_web_addresses(self):
        from . import autologin
        self.assertEqual(autologin.clean_url("example.com/login"), "https://example.com/login")
        for bad in ("", "javascript:alert(1)", "file:///C:/Windows/System32/calc.exe", "C:\\x.exe", "ftp://x.com"):
            with self.assertRaises(autologin.LaunchError, msg=bad):
                autologin.clean_url(bad)

    def test_needs_an_open_vault_and_the_panel(self):
        self.post("lock/")
        self.assertEqual(self.post(f"entries/{self.id}/launch/").status_code, 423)
        self.open_vault()
        r = self.c.post(f"/api/vault/entries/{self.id}/launch/", {}, format="json")      # no panel header
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.post("entries/99999/launch/").status_code, 404)

    def test_an_entry_without_an_address(self):
        from . import autologin
        r = self.post("entries/", {"title": "Note", "username": "x", "password": "y"})
        with mock.patch.object(autologin, "supported", return_value=True):
            r = self.post(f"entries/{r.json()['id']}/launch/")
        self.assertEqual(r.status_code, 400)
        self.assertIn("no address", r.json()["error"])
