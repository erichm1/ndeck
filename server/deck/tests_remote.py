"""Phone remote (remote.py): what the phone may reach over the WiFi, and what it does."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase

from .board import BoardError
from .models import Button, Device, Page

PASSWORD = "deck-pass-2026!"
PHONE = "192.168.1.50"


class RemoteTestCase(TestCase):
    def setUp(self):
        p = mock.patch("deck.lock.push")             # never call a real deck
        p.start()
        self.addCleanup(p.stop)
        cache.clear()
        self.user = get_user_model().objects.create_user("ana", password=PASSWORD)
        self.dev = Device.objects.create(name="Deck", api_key="deck-key", host="deck.test")
        self.p1 = Page.objects.create(device=self.dev, name="Main", order=0)
        self.p2 = Page.objects.create(device=self.dev, name="Games", order=1)
        self.btn = Button.objects.create(page=self.p2, position=4, label="Mute", action="keys", key="a")
        self.phone = Client(REMOTE_ADDR=PHONE)

    def login(self):
        self.phone.force_login(self.user)


class AccessTests(RemoteTestCase):
    def test_the_phone_must_log_in_first(self):
        r = self.phone.get("/m/")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r["Location"].startswith("/login/"))
        self.assertEqual(self.phone.get("/api/remote/").status_code, 401)

    def test_logging_in_on_the_phone_opens_the_remote(self):
        r = self.phone.post("/login/", {"username": "ana", "password": PASSWORD})
        self.assertRedirects(r, "/m/", fetch_redirect_response=False)
        self.assertEqual(self.phone.get("/m/").status_code, 200)

    def test_the_web_panel_opens_on_the_phone(self):
        self.login()
        self.assertEqual(self.phone.get("/").status_code, 200)
        self.assertEqual(self.phone.get("/api/devices/").status_code, 200)
        self.assertEqual(self.phone.get(f"/api/pages/?device={self.dev.pk}").status_code, 200)

    def test_the_vault_and_the_account_stay_on_the_pc(self):
        self.user.is_staff = True
        self.user.save()
        self.login()
        for path in ("/api/vault/", "/api/vault/entries/", "/api/me/", "/api/me/password/", "/api/me/sign-out-others/",
                     "/register/", "/recover/", "/reset/", "/admin/"):
            self.assertEqual(self.phone.get(path).status_code, 403, path)
        html = self.phone.get("/").content.decode()
        for pc_only in ('id="tabVault"', 'id="vaultNav"', 'id="btnMe"', 'href="/admin/"'):
            self.assertNotIn(pc_only, html)
        self.assertIn('href="/m/"', html)                                     # back to the remote
        pc = Client()
        pc.force_login(self.user)
        html = pc.get("/").content.decode()
        for pc_only in ('id="tabVault"', 'id="btnMe"', 'href="/admin/"'):
            self.assertIn(pc_only, html)

    def test_changes_from_the_phone_need_the_pages_csrf_token(self):
        phone = Client(REMOTE_ADDR=PHONE, enforce_csrf_checks=True)
        phone.force_login(self.user)
        url = f"/api/pages/{self.p1.pk}/"
        r = phone.patch(url, {"name": "Home"}, content_type="application/json")
        self.assertEqual(r.status_code, 403)                                  # another site can't send it
        html = phone.get("/").content.decode()
        token = html.split('name="csrf-token" content="')[1].split('"')[0]
        r = phone.patch(url, {"name": "Home"}, content_type="application/json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(r.status_code, 200, r.content)
        self.p1.refresh_from_db()
        self.assertEqual(self.p1.name, "Home")

    def test_the_panel_on_the_phone_can_be_switched_off(self):
        from django.test import override_settings
        self.login()
        self.assertIn('id="fullPanel"', self.phone.get("/m/").content.decode())
        with override_settings(DECK_PHONE_PANEL=False):
            self.assertEqual(self.phone.get("/").status_code, 403)
            self.assertEqual(self.phone.get("/api/devices/").status_code, 403)
            self.assertEqual(self.phone.get("/m/").status_code, 200)            # the remote stays
            self.assertNotIn('id="fullPanel"', self.phone.get("/m/").content.decode())

    def test_the_login_page_hides_pc_only_links_on_the_phone(self):
        html = self.phone.get("/login/?next=/m/").content.decode()
        self.assertNotIn('href="/register/"', html)
        self.assertIn("NUI.os Remote", html)                                   # the phone's own login page
        self.assertIn('href="/register/"', Client().get("/login/").content.decode())

    def test_too_many_wrong_passwords_wait(self):
        for _ in range(8):
            self.phone.post("/login/", {"username": "ana", "password": "nope"})
        r = self.phone.post("/login/", {"username": "ana", "password": PASSWORD})
        self.assertEqual(r.status_code, 200)                       # not logged in: the page again
        self.assertIn("Too many wrong passwords", r.content.decode())
        self.assertEqual(Client().post("/login/", {"username": "ana", "password": PASSWORD}).status_code, 302)

    def test_the_remote_can_be_switched_off(self):
        from django.test import override_settings
        self.login()
        with override_settings(DECK_PHONE_REMOTE=False):
            self.assertEqual(self.phone.get("/m/").status_code, 403)
            self.assertEqual(self.phone.get("/login/").status_code, 403)
        with override_settings(DECK_REQUIRE_LOGIN=False):                # never open without a login
            self.assertEqual(self.phone.get("/m/").status_code, 403)

    def test_the_app_files(self):
        self.login()
        self.assertEqual(self.phone.get("/m/manifest.webmanifest").json()["start_url"], "/m/")
        self.assertEqual(self.phone.get("/m/sw.js").status_code, 200)
        for path in ("/m/icon-192.png", "/m/icon-512.png", "/m/icon-maskable-192.png", "/m/icon-maskable-512.png"):
            r = self.phone.get(path)
            self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/png"), path)
        from io import BytesIO
        from PIL import Image
        img = Image.open(BytesIO(self.phone.get("/m/icon-maskable-192.png").content)).convert("RGB")
        self.assertEqual(img.getpixel((2, 2)), (0x44, 0xd6, 0x2c))      # maskable: logo green to the edges
        purposes = {i["purpose"] for i in self.phone.get("/m/manifest.webmanifest").json()["icons"]}
        self.assertEqual(purposes, {"any", "maskable"})


class RemoteApiTests(RemoteTestCase):
    def setUp(self):
        super().setUp()
        self.login()

    def test_state_lists_pages_and_keys(self):
        d = self.phone.get("/api/remote/").json()
        self.assertEqual([p["name"] for p in d["pages"]], ["Main", "Games"])
        keys = d["pages"][1]["keys"]
        self.assertEqual(len(keys), 12)
        self.assertEqual(keys[4]["label"], "Mute")
        self.assertIsNone(keys[0])
        self.assertEqual(self.phone.get(keys[4]["img"]).status_code, 200)
        self.assertEqual(d["you"], "ana")

    def test_a_key_picture_link_changes_with_the_key(self):
        img = self.phone.get("/api/remote/").json()["pages"][1]["keys"][4]["img"]
        self.btn.label = "Unmute"
        self.btn.save()
        self.assertNotEqual(self.phone.get("/api/remote/").json()["pages"][1]["keys"][4]["img"], img)

    def test_press_page_brightness(self):
        with mock.patch("deck.board.BoardClient._request", return_value={"result": "ok"}) as req:
            self.assertEqual(self.phone.post("/api/remote/press/", {"page": 1, "index": 4}, content_type="application/json").status_code, 200)
            self.phone.post("/api/remote/page/", {"page": 1}, content_type="application/json")
            self.phone.post("/api/remote/brightness/", {"value": 60}, content_type="application/json")
        sent = [(c.args[0], c.args[1], c.kwargs.get("data")) for c in req.call_args_list]
        self.assertEqual(sent, [("POST", "/api/press", {"page": 1, "index": 4}),
                                ("POST", "/api/page", {"index": 1}),
                                ("POST", "/api/brightness", {"value": 60})])

    def test_a_locked_deck_is_explained(self):
        with mock.patch("deck.board.BoardClient._request", side_effect=BoardError("board answered 423: locked")):
            r = self.phone.post("/api/remote/press/", {"page": 0, "index": 0}, content_type="application/json")
        self.assertEqual(r.status_code, 502)
        self.assertIn("locked", r.json()["error"])

    def test_a_post_without_the_page_token_is_refused(self):
        """Another site open on the phone can't press keys with the phone's login (CSRF)."""
        strict = Client(REMOTE_ADDR=PHONE, enforce_csrf_checks=True)
        strict.force_login(self.user)
        with mock.patch("deck.board.BoardClient._request", return_value={}) as req:
            r = strict.post("/api/remote/press/", {"page": 0, "index": 0}, content_type="application/json")
            self.assertEqual(r.status_code, 403)
            strict.get("/m/")                                        # the page sets the token cookie
            token = strict.cookies["csrftoken"].value
            r = strict.post("/api/remote/press/", {"page": 0, "index": 0}, content_type="application/json",
                            HTTP_X_CSRFTOKEN=token)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(req.call_count, 1)

    def test_bad_input(self):
        r = self.phone.post("/api/remote/press/", {"page": 0, "index": 12}, content_type="application/json")
        self.assertEqual(r.status_code, 400)


class ConnectedAppsTests(RemoteTestCase):
    """The deck shows which apps are in use: D web panel, P phone, B both (clients.py)."""

    def board(self):
        r = Client(REMOTE_ADDR="192.168.1.20").get("/api/board/lock/", HTTP_X_API_KEY="deck-key")
        return r.json()["a"]

    def test_none_then_phone_then_both(self):
        self.login()
        self.assertEqual(self.board(), "")
        self.phone.get("/api/remote/")
        self.assertEqual(self.board(), "P")
        pc = Client()
        pc.force_login(self.user)
        pc.get("/api/devices/")
        self.assertEqual(self.board(), "B")

    def test_desktop_alone(self):
        pc = Client()
        pc.force_login(self.user)
        pc.get("/api/devices/")
        self.assertEqual(self.board(), "D")

    def test_an_app_that_stops_asking_goes_away(self):
        from . import clients
        self.login()
        self.phone.get("/api/remote/")
        with mock.patch("deck.clients.time.time", return_value=clients.time.time() + clients.WINDOW["P"] + 1):
            self.assertEqual(self.board(), "")

    def test_an_app_that_starts_is_pushed_to_the_deck(self):
        from . import lock
        self.login()
        lock.push.reset_mock()
        self.phone.get("/api/remote/")
        self.phone.get("/api/remote/")
        self.assertEqual(lock.push.call_count, 1)             # once, when it appeared

    def test_not_logged_in_or_the_deck_itself_is_no_app(self):
        self.phone.get("/m/")                                  # sent to the login page
        Client().get("/login/")
        self.board()
        self.assertEqual(self.board(), "")

    def test_a_locked_deck_shows_no_app(self):
        from . import clients
        clients.note("P")
        self.assertEqual(self.board(), "")                    # nobody logged in: locked


class CallLogTests(RemoteTestCase):
    """The Logs tab keeps every call to the deck with the app that made it (SyncLog.client / action)."""

    def setUp(self):
        super().setUp()
        p = mock.patch("deck.board.BoardClient._request", side_effect=lambda *a, **k: {"result": "ok"})
        p.start()
        self.addCleanup(p.stop)

    def logs(self):
        from .models import SyncLog
        return list(SyncLog.objects.order_by("pk").values_list("action", "client", "ok", "details"))

    def test_the_phone_is_logged_as_the_phone(self):
        self.login()
        self.phone.post("/api/remote/press/", {"page": 1, "index": 4}, content_type="application/json")
        self.phone.post("/api/remote/brightness/", {"value": 60}, content_type="application/json")
        self.assertEqual(self.logs(), [("press", "phone", True, {"page": 1, "index": 4, "result": "ok"}),
                                       ("brightness", "phone", True, {"value": 60, "result": "ok"})])

    def test_the_web_panel_is_logged_as_desktop(self):
        pc = Client()
        pc.force_login(self.user)
        pc.post(f"/api/devices/{self.dev.pk}/press/", {"page": 0, "index": 2}, content_type="application/json")
        pc.post(f"/api/devices/{self.dev.pk}/show-page/", {"page": 1}, content_type="application/json")
        self.assertEqual([(a, c) for a, c, *_ in self.logs()], [("press", "desktop"), ("page", "desktop")])

    def test_a_failed_call_is_logged_too(self):
        from .board import BoardError
        self.login()
        with mock.patch("deck.board.BoardClient._request", side_effect=BoardError("cannot reach the deck")):
            r = self.phone.post("/api/remote/page/", {"page": 0}, content_type="application/json")
        self.assertEqual(r.status_code, 502)
        action, client, ok, details = self.logs()[0]
        self.assertEqual((action, client, ok, details), ("page", "phone", False, {"page": 0}))

    def test_the_logs_tab_can_filter_by_app(self):
        self.login()
        self.phone.post("/api/remote/press/", {"page": 1, "index": 4}, content_type="application/json")
        pc = Client()
        pc.force_login(self.user)
        pc.post(f"/api/devices/{self.dev.pk}/press/", {"page": 0, "index": 2}, content_type="application/json")
        for q, want in (("client:phone", ["phone"]), ("client:desktop", ["desktop"]), ("action:press", ["desktop", "phone"])):
            rows = pc.get("/api/sync-logs/", {"q": q}).json()["results"]
            self.assertEqual(sorted(r["client"] for r in rows), want, q)
