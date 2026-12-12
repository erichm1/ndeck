"""The Android remote app's sign-in (app_tokens.py): a token per phone, for the remote's API only."""
import hashlib
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase

from .models import AppToken, Button, Device, LoginEvent, Page

PASSWORD = "deck-pass-2026!"
PHONE = "192.168.1.50"


class AppTestCase(TestCase):
    def setUp(self):
        p = mock.patch("deck.lock.push")                 # never call a real deck
        p.start()
        self.addCleanup(p.stop)
        cache.clear()
        self.user = get_user_model().objects.create_user("ana", "ana@example.com", PASSWORD)
        self.dev = Device.objects.create(name="Deck", api_key="deck-key", host="deck.test")
        page = Page.objects.create(device=self.dev, name="Main", order=0)
        Button.objects.create(page=page, position=0, label="Mute", action="keys", key="a")
        self.app = Client(REMOTE_ADDR=PHONE, enforce_csrf_checks=True)   # like the app: no cookie, no CSRF

    def sign_in(self, username="ana", password=PASSWORD):
        return self.app.post("/api/app/login/", {"username": username, "password": password, "device": "Pixel 9"},
                             content_type="application/json")

    def token(self):
        r = self.sign_in()
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["token"]

    def get(self, path, token):
        return self.app.get(path, HTTP_AUTHORIZATION=f"Token {token}")

    def post(self, path, token, body):
        return self.app.post(path, body, content_type="application/json", HTTP_AUTHORIZATION=f"Token {token}")


class AppTokenTests(AppTestCase):

    def test_signing_in_gives_a_token_for_the_remote(self):
        key = self.token()
        self.assertEqual(self.get("/api/app/", key).json()["user"], "ana")
        s = self.get("/api/remote/", key).json()
        self.assertEqual((s["you"], s["device"]["name"], s["pages"][0]["name"]), ("ana", "Deck", "Main"))
        self.assertEqual(self.app.get("/api/remote/").status_code, 401)            # and nothing without it
        e = LoginEvent.objects.get(user=self.user)
        self.assertEqual((e.client, e.agent), ("phone", "NUI.os remote app on Pixel 9"))

    def test_an_email_signs_in_too_and_a_wrong_password_does_not(self):
        self.assertEqual(self.sign_in("ana@example.com").status_code, 200)
        r = self.sign_in(password="nope")
        self.assertEqual(r.status_code, 401)
        self.assertNotIn("token", r.json())

    def test_too_many_wrong_passwords_wait(self):
        for _ in range(8):
            self.sign_in(password="nope")
        self.assertEqual(self.sign_in().status_code, 429)

    def test_only_the_tokens_hash_is_kept(self):
        key = self.token()
        t = AppToken.objects.get()
        self.assertEqual(t.key_hash, hashlib.sha256(key.encode()).hexdigest())
        self.assertNotIn(key, t.key_hash)

    def test_a_token_opens_only_the_remotes_api(self):
        key = self.token()
        for path in ("/api/devices/", f"/api/pages/?device={self.dev.pk}", "/"):
            self.assertIn(self.get(path, key).status_code, (302, 401), path)
        for path in ("/api/vault/", "/api/me/", "/api/prompts/"):
            self.assertEqual(self.get(path, key).status_code, 403, path)          # PC only, whoever asks

    def test_changes_need_no_csrf_with_a_token(self):
        key = self.token()
        with mock.patch("deck.board.BoardClient._request", return_value={"result": "ok"}) as req:
            r = self.post("/api/remote/brightness/", key, {"value": 40})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(req.called)

    def test_a_wrong_token_is_nobody_even_with_a_session(self):
        self.app.force_login(self.user)                  # a session cookie can't ride along a bad token
        self.assertEqual(self.get("/api/remote/", "not-a-token").status_code, 401)
        with mock.patch("deck.board.BoardClient._request", return_value={}) as req:
            self.assertEqual(self.post("/api/remote/brightness/", "not-a-token", {"value": 40}).status_code, 401)
        req.assert_not_called()

    def test_a_disabled_login_ends_its_tokens(self):
        key = self.token()
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.get("/api/remote/", key).status_code, 401)

    def test_signing_out_ends_the_token(self):
        key, other = self.token(), self.token()
        self.assertEqual(self.post("/api/app/logout/", key, {}).status_code, 200)
        self.assertEqual(self.get("/api/remote/", key).status_code, 401)
        self.assertEqual(self.get("/api/remote/", other).status_code, 200)      # the other phone stays in

    def test_log_out_on_nuios_ends_every_token(self):
        key = self.token()
        pc = Client()
        pc.force_login(self.user)
        pc.post("/logout/")
        self.assertEqual(self.get("/api/remote/", key).status_code, 401)

    def test_a_login_keeps_its_newest_tokens(self):
        keys = [self.token() for _ in range(AppToken.KEEP + 2)]
        self.assertEqual(AppToken.objects.count(), AppToken.KEEP)
        self.assertEqual(self.get("/api/remote/", keys[0]).status_code, 401)
        self.assertEqual(self.get("/api/remote/", keys[-1]).status_code, 200)


class RemoteVersionTests(AppTestCase):
    """The Device tab tells the phone remotes apart: v1 the browser remote (/m/), v2 the Android app."""
    def status(self):
        pc = Client()
        pc.force_login(self.user)
        return pc.get(f"/api/lock/?device={self.dev.pk}").json()["phone"]

    def test_the_android_app_is_v2(self):
        self.get("/api/remote/", self.token())
        ph = self.status()
        self.assertEqual(ph["version"], "v2")
        self.assertEqual([(r["version"], r["label"], r["open"], r["ip"]) for r in ph["remotes"]],
                         [("v2", "Android app", True, PHONE)])

    def test_the_browser_remote_is_v1(self):
        browser = Client(REMOTE_ADDR=PHONE)
        browser.force_login(self.user)
        browser.get("/api/remote/")
        ph = self.status()
        self.assertEqual((ph["version"], [r["version"] for r in ph["remotes"]]), ("v1", ["v1"]))

    def test_both_remotes_the_latest_first(self):
        browser = Client(REMOTE_ADDR=PHONE)
        browser.force_login(self.user)
        browser.get("/api/remote/")
        with mock.patch("deck.clients.time.time", return_value=__import__("time").time() + 5):
            self.get("/api/remote/", self.token())
            ph = self.status()
        self.assertEqual([r["version"] for r in ph["remotes"]], ["v2", "v1"])
        self.assertEqual(ph["version"], "v2")

    def test_no_remote_yet(self):
        ph = self.status()
        self.assertEqual((ph["version"], ph["remotes"], ph["open"]), ("", [], False))
