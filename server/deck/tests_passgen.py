"""Password generator (passgen.py): 8 to 14 characters with every kind of character, sent to the deck
and to the page, kept nowhere; and the phone remote's line in the Device tab (clients.phone)."""
import re
import string
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from . import clients, lock, passgen
from .board import BoardError
from .models import Device, SyncLog

H = {"HTTP_X_NDECK_PANEL": "1"}
SEND = "deck.board.BoardClient._request"
_no_push = mock.patch("deck.lock.push")         # the middleware tells the deck an app started: not here


def setUpModule():
    _no_push.start()


def tearDownModule():
    _no_push.stop()


class GenerateTests(TestCase):
    def test_every_length_has_every_kind_of_character(self):
        for n in range(passgen.MIN_LEN, passgen.MAX_LEN + 1):
            for _ in range(200):
                pw = passgen.generate(n)
                self.assertEqual(len(pw), n)
                self.assertTrue(any(c in string.ascii_lowercase for c in pw), pw)
                self.assertTrue(any(c in string.ascii_uppercase for c in pw), pw)
                self.assertTrue(any(c in string.digits for c in pw), pw)
                self.assertTrue(any(c in passgen.SYMBOLS for c in pw), pw)

    def test_only_printable_characters_that_read_clearly_on_the_deck(self):
        seen = set("".join(passgen.generate(14) for _ in range(500)))
        self.assertTrue(seen <= set("".join(passgen.CLASSES)))
        self.assertFalse(seen & set("0O1lIo "), "easily misread characters")
        self.assertTrue(all(32 < ord(c) < 127 for c in seen))      # what the deck's firmware accepts

    def test_lengths_outside_8_to_14_are_refused(self):
        for bad in (0, 7, 15, 64, -1, "12", None, 12.0, True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                passgen.generate(bad)

    def test_not_repeating(self):
        self.assertEqual(len({passgen.generate(14) for _ in range(200)}), 200)

    def test_the_decks_own_passwords_follow_the_same_rules(self):
        """The key in the deck's bar makes them in the firmware (makePassword)."""
        src = (settings.DECK_ROOT / "src" / "main.cpp").read_text(encoding="utf-8")
        kinds = re.search(r"PW_KINDS\[4\] = \{(.+?)\};", src).group(1)
        self.assertEqual(tuple(re.findall(r'"([^"]+)"', kinds)), passgen.CLASSES)
        self.assertIn(f"PW_LEN = {passgen.DEFAULT_LEN}, PW_SECONDS = {passgen.TTL};", src)


class ApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user("boss", password="pw-12345678")
        self.dev = Device.objects.create(host="deck.test")
        lock.note_deck_seen(self.dev)                 # the deck is online
        self.c = APIClient()
        self.c.force_login(self.user)

    def post(self, data=None, **kw):
        return self.c.post("/api/password/", data or {}, format="json", **{**H, **kw})

    def test_the_page_and_the_deck_get_the_same_password(self):
        with mock.patch(SEND) as send:
            r = self.post({"length": 10, "device": self.dev.pk})
        self.assertEqual(r.status_code, 200, r.content)
        pw = r.json()["password"]
        self.assertEqual((len(pw), r.json()["ttl"], r.json()["deck"]), (10, 30, ""))
        send.assert_called_once()
        self.assertEqual(send.call_args.args[:2], ("POST", "/api/password"))
        self.assertEqual(send.call_args.kwargs["data"], {"p": pw, "t": 30})
        self.assertEqual(r["Cache-Control"], "no-store")

    def test_default_length_is_14(self):
        with mock.patch(SEND):
            self.assertEqual(len(self.post().json()["password"]), 14)

    def test_bad_length(self):
        with mock.patch(SEND) as send:
            for bad in (7, 15, "x"):
                self.assertEqual(self.post({"length": bad}).status_code, 400, bad)
        send.assert_not_called()

    def test_deck_offline_the_page_still_gets_it_and_why(self):
        with mock.patch(SEND, side_effect=BoardError("cannot reach deck.test: timed out")):
            r = self.post()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["password"]), 14)
        self.assertEqual(r.json()["deck"], "the deck didn't answer: is it on and on the same network?")

    def test_deck_offline_answers_at_once_without_calling_it(self):
        cache.clear()                                 # the deck hasn't called in
        with mock.patch(SEND) as send:
            r = self.post()
        send.assert_not_called()
        self.assertEqual(len(r.json()["password"]), 14)
        self.assertIn("offline", r.json()["deck"])

    def test_old_firmware(self):
        with mock.patch(SEND, side_effect=BoardError("board returned 404: not found")):
            self.assertIn("firmware is too old", self.post().json()["deck"])

    def test_only_the_web_panel_asks(self):
        with mock.patch(SEND) as send:
            r = self.c.post("/api/password/", {}, format="json")          # no X-NDeck-Panel
        self.assertEqual(r.status_code, 403)
        send.assert_not_called()
        anon = APIClient()
        self.assertEqual(anon.post("/api/password/", {}, format="json", **H).status_code, 401)

    def test_kept_nowhere(self):
        with mock.patch(SEND):
            pw = self.post().json()["password"]
        self.assertEqual(SyncLog.objects.count(), 0)                     # not in the Logs tab
        self.assertNotIn(pw, repr({k: cache.get(k) for k in getattr(cache, "_cache", {})}))


class PhoneRemoteTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user("boss", password="pw-12345678")
        self.dev = Device.objects.create(host="127.0.0.1", pc_url="http://192.168.1.20:8000/")
        self.c = APIClient()
        self.c.force_login(self.user)

    def lock_state(self):
        return self.c.get(f"/api/lock/?device={self.dev.pk}").json()["phone"]

    def test_not_open(self):
        self.assertEqual(self.lock_state(), {"open": False, "seen_s": None, "ip": "", "version": "", "remotes": [],
                                             "url": "http://192.168.1.20:8000/m/"})

    def test_the_phone_asking_shows_it_connected_with_its_address(self):
        self.c.get("/api/remote/", REMOTE_ADDR="192.168.1.33")
        ph = self.lock_state()
        self.assertTrue(ph["open"])
        self.assertEqual(ph["ip"], "192.168.1.33")
        self.assertLess(ph["seen_s"], 5)

    def test_closed_after_its_window(self):
        clients.note("P", "192.168.1.33")
        with mock.patch("deck.clients.time.time", return_value=clients.time.time() + clients.WINDOW["P"] + 1):
            ph = clients.phone()
        self.assertFalse(ph["open"])
        self.assertGreater(ph["seen_s"], clients.WINDOW["P"])

    def test_automatic_address(self):
        self.dev.pc_url = ""
        self.dev.save()
        with mock.patch("deck.board.BoardClient.auto_pc_url", return_value="http://10.0.0.5:8000") as auto:
            self.assertEqual(self.lock_state()["url"], "http://10.0.0.5:8000/m/")
            self.lock_state()
        auto.assert_called_once()                                        # kept, not asked every 10 s
