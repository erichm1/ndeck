"""Login (web panel), the deck lock, password reset codes and wallpapers."""
import io
import shutil
import tempfile
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from . import lock, wallpapers
from .board import BoardClient
from .models import Button, Device, Page, PasswordResetCode, Wallpaper

User = get_user_model()
PASSWORD = "deck-pass-2026!"



_real_push = lock.push                      # LockPushTests checks the real one
_no_push = mock.patch("deck.lock.push")     # never a real deck (clients.py pushes when an app opens)


def setUpModule():
    _no_push.start()


def tearDownModule():
    _no_push.stop()

class LoginTestCase(TestCase):
    def setUp(self):
        p = mock.patch("deck.lock.push")          # never call a real deck
        self.push = p.start()
        self.addCleanup(p.stop)


class LoginRequiredTests(LoginTestCase):
    def test_first_start_asks_for_an_account(self):
        self.assertRedirects(self.client.get("/"), "/login/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/login/"), "/register/", fetch_redirect_response=False)
        page = self.client.get("/register/").content.decode()
        self.assertIn("NDeck locked", page)
        self.assertIn("sec-badge", page)

    def test_api_needs_login_but_the_deck_endpoints_dont(self):
        User.objects.create_user("ana", "", PASSWORD)
        self.assertEqual(self.client.get("/api/devices/").status_code, 401)
        self.assertEqual(self.client.get("/media/x.png").status_code, 401)
        dev = Device.objects.create(host="deck.test", api_key="k" * 20)
        r = self.client.get("/api/board/lock/", HTTP_X_API_KEY="k" * 20)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["l"], 1)                 # nobody logged in: locked
        self.assertEqual(self.client.get("/api/board/lock/", HTTP_X_API_KEY="wrong").status_code, 401)
        self.assertTrue(dev.pk)

    def test_register_login_logout_lock_and_unlock(self):
        r = self.client.post("/register/", {"username": "ana", "email": "ana@example.com",
                                            "password1": PASSWORD, "password2": PASSWORD})
        self.assertRedirects(r, "/", fetch_redirect_response=False)
        ana = User.objects.get(username="ana")
        self.assertTrue(ana.is_superuser)                  # the first account can open the admin
        self.assertFalse(lock.state()["locked"])
        self.assertEqual(lock.board_state()["u"], "ana")
        self.push.assert_called()
        page = self.client.get("/").content.decode()       # the unlock animation plays once
        self.assertIn('id="unlockOverlay"', page)
        self.assertNotIn('id="unlockOverlay"', self.client.get("/").content.decode())
        self.assertEqual(self.client.get("/api/lock/").json()["user"], "ana")
        self.assertRedirects(self.client.post("/logout/"), "/login/?out=1", fetch_redirect_response=False)
        self.assertTrue(lock.state()["locked"])
        r = self.client.post("/login/", {"username": "ana@example.com", "password": PASSWORD})   # email works too
        self.assertRedirects(r, "/", fetch_redirect_response=False)
        self.assertFalse(lock.state()["locked"])

    def test_logout_locks_the_deck_even_with_another_tab_logged_in(self):
        """The bug: a second browser (or the phone) of the same account kept the deck unlocked after logout."""
        from django.test import Client
        User.objects.create_user("ana", "", PASSWORD)
        other_tab, phone = Client(), Client(REMOTE_ADDR="192.168.1.50")
        for c in (self.client, other_tab, phone):
            c.post("/login/", {"username": "ana", "password": PASSWORD})
        self.assertFalse(lock.state()["locked"])
        self.assertRedirects(self.client.post("/logout/"), "/login/?out=1", fetch_redirect_response=False)
        self.assertTrue(lock.state()["locked"])
        self.assertEqual(other_tab.get("/api/lock/").status_code, 401)        # signed out too
        self.assertEqual(phone.get("/api/remote/").status_code, 401)
        self.assertIn("The deck is locked", self.client.get("/login/?out=1").content.decode())

    def test_logout_leaves_another_accounts_login_alone(self):
        from django.test import Client
        User.objects.create_user("ana", "", PASSWORD)
        User.objects.create_user("bia", "", PASSWORD)
        bia = Client()
        bia.post("/login/", {"username": "bia", "password": PASSWORD})
        self.client.post("/login/", {"username": "ana", "password": PASSWORD})
        self.assertRedirects(self.client.post("/logout/"), "/login/?out=2", fetch_redirect_response=False)
        self.assertEqual(lock.state()["user"], "bia")                          # still unlocked, for bia
        self.assertEqual(bia.get("/api/lock/").status_code, 200)
        self.assertIn("Another account is still logged in", self.client.get("/login/?out=2").content.decode())

    def test_wrong_password_and_weak_passwords(self):
        User.objects.create_user("ana", "", PASSWORD)
        r = self.client.post("/login/", {"username": "ana", "password": "nope"})
        self.assertContains(r, "Wrong username or password")
        self.assertTrue(lock.state()["locked"])
        r = self.client.post("/register/", {"username": "bob", "password1": "123", "password2": "123"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(username="bob").exists())
        r = self.client.post("/register/", {"username": "ANA", "password1": PASSWORD, "password2": PASSWORD})
        self.assertContains(r, "taken")

    def test_next_must_stay_on_this_site(self):
        User.objects.create_user("ana", "", PASSWORD)
        r = self.client.post("/login/", {"username": "ana", "password": PASSWORD, "next": "https://evil.example/"})
        self.assertRedirects(r, "/", fetch_redirect_response=False)


class ResetCodeTests(LoginTestCase):
    def setUp(self):
        super().setUp()
        self.ana = User.objects.create_user("ana", "ana@example.com", PASSWORD)

    def _ask(self):
        self.client.post("/recover/", {"ident": "ana"})
        return PasswordResetCode.active()

    def test_code_shows_on_the_deck_and_resets_the_password(self):
        code = self._ask()
        self.assertIsNotNone(code)
        s = lock.board_state()
        self.assertEqual((s["c"], s["cu"]), (code.code, "ana"))
        self.assertGreater(s["ct"], 500)
        r = self.client.post("/reset/", {"ident": "ana", "code": code.code, "password1": "new-" + PASSWORD,
                                         "password2": "new-" + PASSWORD})
        self.assertRedirects(r, "/", fetch_redirect_response=False)
        self.ana.refresh_from_db()
        self.assertTrue(self.ana.check_password("new-" + PASSWORD))
        self.assertEqual(lock.board_state()["c"], "")      # used: gone from the deck
        self.assertFalse(lock.state()["locked"])           # and logged in

    def test_wrong_codes_run_out(self):
        code = self._ask()
        for _ in range(PasswordResetCode.MAX_TRIES):
            r = self.client.post("/reset/", {"ident": "ana", "code": "000000" if code.code != "000000" else "111111",
                                             "password1": "x-" + PASSWORD, "password2": "x-" + PASSWORD})
            self.assertContains(r, "wrong or has expired")
        r = self.client.post("/reset/", {"ident": "ana", "code": code.code, "password1": "x-" + PASSWORD,
                                         "password2": "x-" + PASSWORD})
        self.assertContains(r, "wrong or has expired")     # 5 wrong tries: the code is dead
        self.ana.refresh_from_db()
        self.assertTrue(self.ana.check_password(PASSWORD))

    def test_password_typo_keeps_the_code(self):
        code = self._ask()
        r = self.client.post("/reset/", {"ident": "ana", "code": code.code, "password1": "a-" + PASSWORD,
                                         "password2": "b-" + PASSWORD})
        self.assertContains(r, "different")
        self.assertIsNotNone(PasswordResetCode.active())

    def test_unknown_account_gets_the_same_answer(self):
        r = self.client.post("/recover/", {"ident": "nobody"})
        self.assertRedirects(r, "/reset/", fetch_redirect_response=False)
        self.assertIsNone(PasswordResetCode.active())

    def test_email_only_with_smtp(self):
        self._ask()
        self.assertEqual(len(mail.outbox), 0)              # no SMTP in .env: the deck only
        smtp = {"default": {"BACKEND": "django.core.mail.backends.smtp.EmailBackend", "OPTIONS": {"host": "x"}}}
        with override_settings(MAILERS=smtp), mock.patch("deck.lock.send_mail") as send:
            self.client.post("/recover/", {"ident": "ana@example.com"})
        send.assert_called_once()
        self.assertIn(PasswordResetCode.active().code, send.call_args[0][1])


class LockPushTests(TestCase):
    def test_pushes_go_one_at_a_time_with_the_newest_state(self):
        """A login, the phone opening and music starting together: the deck gets the last state, and
        never two POSTs at once (an older one landing last left the phone's tile late)."""
        import threading
        import time as _time
        from . import lock as L
        state = {"n": 0}
        sent, busy, first_in, release = [], [], threading.Event(), threading.Event()

        def fake_send(data):
            busy.append(1)
            self.assertEqual(len(busy), 1)                   # never two at once
            sent.append(data["n"])
            if len(sent) == 1:
                first_in.set()
                release.wait(5)                              # a slow deck
            busy.pop()
            return True
        with mock.patch.object(L, "board_state", side_effect=lambda: dict(state)), \
             mock.patch.object(L, "_send", side_effect=fake_send):
            state["n"] = 1
            _real_push()
            self.assertTrue(first_in.wait(5))
            for n in (2, 3, 4):                              # asked while the first is being sent
                state["n"] = n
                _real_push()
            release.set()
            for _ in range(100):
                if len(sent) >= 2 and not L._wanted.is_set() and not busy:
                    break
                _time.sleep(0.05)
            _time.sleep(0.2)
        self.assertEqual(sent, [1, 4])                       # merged into one, with the newest state

    def test_push_tells_every_deck(self):
        Device.objects.create(host="a.test")
        Device.objects.create(host="b.test")
        with mock.patch.object(BoardClient, "_request") as req:
            _real_push(sync=True)
        self.assertEqual(req.call_count, 2)
        self.assertEqual(req.call_args[0][:2], ("POST", "/api/lock"))
        self.assertEqual(req.call_args[1]["data"]["l"], 1)

    def test_sync_carries_the_lock_state(self):
        """A deck that just started learns at once that it is unlocked (it doesn't wait for its check)."""
        from .board import build_payload
        dev = Device.objects.create(host="a.test")
        Page.objects.create(device=dev, name="P")
        self.assertEqual(build_payload(dev)[0]["lock"]["l"], 1)            # nobody logged in
        with mock.patch("deck.lock.logged_in_user", return_value=User(username="ana")):
            lk = build_payload(dev)[0]["lock"]
        self.assertEqual((lk["l"], lk["u"]), (0, "ana"))


def _picture(w=800, h=600):
    img = Image.new("RGB", (w, h))
    for x in range(w):
        for y in range(0, h, 50):
            img.putpixel((x, y), (x % 256, 120, 200))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.name = "pic.png"
    buf.seek(0)
    return buf


class WallpaperTests(LoginTestCase):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        o = override_settings(MEDIA_ROOT=self.media)
        o.enable()
        self.addCleanup(o.disable)
        User.objects.create_user("ana", "", PASSWORD)
        self.c = APIClient()
        self.c.login(username="ana", password=PASSWORD)
        self.dev = Device.objects.create(host="deck.test")

    def _create(self, **kw):
        r = self.c.post("/api/wallpapers/", {"name": "Sky", "image": _picture(), **kw}, format="multipart")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def test_crud_and_formatting(self):
        wp = self._create(brightness=-40)
        self.assertEqual(self.c.get("/api/wallpapers/").json()[0]["name"], "Sky")
        r = self.c.patch(f"/api/wallpapers/{wp['id']}/", {"fit": "contain", "zoom": 150, "blur": 3}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["fit"], "contain")
        self.assertEqual(self.c.patch(f"/api/wallpapers/{wp['id']}/", {"zoom": 50}, format="json").status_code, 400)
        png = self.c.get(f"/api/wallpapers/{wp['id']}/preview/?brightness=20&fit=stretch")
        self.assertEqual(png["Content-Type"], "image/png")
        self.assertEqual(Image.open(io.BytesIO(png.content)).size, (320, 240))
        self.assertEqual(self.c.delete(f"/api/wallpapers/{wp['id']}/").status_code, 204)
        self.assertFalse(Wallpaper.objects.exists())

    def test_use_for_keys_and_clock_then_delete_clears_the_device(self):
        wp = self._create()
        r = self.c.post(f"/api/wallpapers/{wp['id']}/use/", {"device": self.dev.pk, "slot": "both"}, format="json")
        self.assertEqual((r.json()["wallpaper_keys"], r.json()["wallpaper_clock"]), (wp["id"], wp["id"]))
        self.assertEqual(self.c.get(f"/api/wallpapers/{wp['id']}/").json()["used_for"], ["clock", "keys"])
        self.c.post("/api/wallpapers/clear/", {"device": self.dev.pk, "slot": "clock"}, format="json")
        self.dev.refresh_from_db()
        self.assertIsNone(self.dev.wallpaper_clock)
        self.c.delete(f"/api/wallpapers/{wp['id']}/")
        self.dev.refresh_from_db()
        self.assertIsNone(self.dev.wallpaper_keys)

    def test_deck_file_format(self):
        wp = Wallpaper.objects.get(pk=self._create()["id"])
        data = wallpapers.deck_bytes(wp)
        self.assertEqual(len(data), 320 * 240 * 2)
        self.assertEqual(wallpapers.file_id(data), wallpapers.file_id(wallpapers.deck_bytes(wp)))
        white = wallpapers.to_rgb565(Image.new("RGB", (320, 240), (255, 255, 255)))
        self.assertEqual(white[:2], b"\xff\xff")           # little-endian RGB565, no overflow from the dither
        self.assertEqual(wallpapers.from_rgb565(white).getpixel((5, 5)), (255, 255, 255))

    def test_sync_tells_the_deck_which_wallpapers(self):
        """The deck downloads them itself: the config names them, the sync only reports what's pending."""
        from .board import build_payload
        wp = Wallpaper.objects.get(pk=self._create()["id"])
        self.dev.wallpaper_keys = wp
        self.dev.save()
        page = Page.objects.create(device=self.dev, name="P")
        Button.objects.create(page=page, position=0, label="A", action="keys", key="a")
        fid = wallpapers.file_id(wallpapers.deck_bytes(wp))
        self.assertEqual(build_payload(self.dev)[0]["wp"], {"keys": fid, "clock": ""})
        calls = []

        def fake(have):
            def f(method, path, headers=None, timeout=None, **kw):
                calls.append((method, path))
                return have if path == "/api/wallpaper" else {}
            return f
        client = BoardClient(self.dev)
        with mock.patch.object(client, "_request", side_effect=fake({"keys": "", "clock": ""})), \
                mock.patch("deck.board.reachable", return_value=True):
            r = client.sync()
        self.assertEqual(r["wallpapers_downloading"], ["keys"])
        self.assertFalse([c for c in calls if c[0] == "POST" and "wallpaper" in c[1]])   # nothing pushed
        with mock.patch.object(client, "_request", side_effect=fake({"keys": fid, "clock": ""})), \
                mock.patch("deck.board.reachable", return_value=True):
            self.assertEqual(client.sync()["wallpapers_downloading"], [])

    def test_the_deck_downloads_its_wallpaper(self):
        wp = Wallpaper.objects.get(pk=self._create()["id"])
        self.dev.wallpaper_keys = wp
        self.dev.save()
        fid = wallpapers.file_id(wallpapers.deck_bytes(wp))
        self.dev.api_key = "deck-key"
        self.dev.save()
        c = Client(REMOTE_ADDR="192.168.1.13")               # the deck: from the LAN, no login
        self.assertEqual(c.get("/api/board/wallpaper/keys/").status_code, 401)
        r = c.get(f"/api/board/wallpaper/keys/?id={fid}", HTTP_X_API_KEY=self.dev.api_key)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.content), 320 * 240 * 2)
        self.assertEqual(r["X-Wallpaper-Id"], fid)
        part = c.get(f"/api/board/wallpaper/keys/?id={fid}&from=16384&len=16384", HTTP_X_API_KEY=self.dev.api_key)
        self.assertEqual(part.content, r.content[16384:32768])          # a chunk: resumes after a stall
        last = c.get(f"/api/board/wallpaper/keys/?id={fid}&from=147456&len=16384", HTTP_X_API_KEY=self.dev.api_key)
        self.assertEqual(len(last.content), 153600 - 147456)
        self.assertEqual(c.get("/api/board/wallpaper/keys/?id=wold", HTTP_X_API_KEY=self.dev.api_key).status_code, 409)
        self.assertEqual(c.get("/api/board/wallpaper/clock/", HTTP_X_API_KEY=self.dev.api_key).status_code, 404)


class RunserverTests(TestCase):
    def test_runserver_listens_on_the_lan(self):
        """`manage.py runserver 8000` must reach the deck: 0.0.0.0, not Django's 127.0.0.1."""
        from django.core.management import get_commands, load_command_class
        cmd = load_command_class(get_commands()["runserver"], "runserver")
        self.assertEqual(cmd.default_addr, "0.0.0.0")
        from django.contrib.staticfiles.management.commands.runserver import Command as Static
        self.assertIsInstance(cmd, Static)            # still serves /static/ while developing


class KeyOpacityTests(TestCase):
    def test_key_opacity_goes_to_the_deck(self):
        from .board import build_payload as build_config
        dev = Device.objects.create(name="Deck", api_key="k")
        Page.objects.create(device=dev, name="Main")
        self.assertEqual(build_config(dev)[0]["key_opacity"], 100)      # solid by default
        dev.key_opacity = 60
        dev.save()
        self.assertEqual(build_config(dev)[0]["key_opacity"], 60)

    def test_key_opacity_is_checked(self):
        from .serializers import DeviceSerializer
        dev = Device.objects.create(name="Deck", api_key="k")
        for bad in (5, 101):
            s = DeviceSerializer(dev, data={"key_opacity": bad}, partial=True)
            self.assertFalse(s.is_valid(), bad)
        s = DeviceSerializer(dev, data={"key_opacity": 40}, partial=True)
        self.assertTrue(s.is_valid(), s.errors)


class SessionNoiseTests(TestCase):
    def test_unreadable_sessions_are_dropped_quietly(self):
        """A session signed with another SECRET_KEY: no 'Session data corrupted' every few seconds."""
        from datetime import timedelta
        from django.contrib.sessions.models import Session
        from django.utils import timezone
        Session.objects.create(session_key="x" * 32, session_data="not-signed:garbage",
                               expire_date=timezone.now() + timedelta(hours=1))
        with self.assertNoLogs("django.security", level="WARNING"):
            self.assertIsNone(lock.logged_in_user())
        self.assertFalse(Session.objects.filter(session_key="x" * 32).exists())


class KeyOpacityPreviewTests(TestCase):
    def setUp(self):
        self.dev = Device.objects.create(name="Deck", api_key="k", theme=0)
        self.page = Page.objects.create(device=self.dev, name="Main")
        self.b = Button.objects.create(page=self.page, position=0, label="", color="#2060ff")

    def _alpha(self, png, xy=(20, 30)):
        from PIL import Image
        return Image.open(io.BytesIO(png)).convert("RGBA").getpixel(xy)[3]

    def test_face_is_see_through_over_a_wallpaper(self):
        from .icons import button_preview_png
        for theme in range(6):
            self.assertEqual(self._alpha(button_preview_png(self.b, theme, 100)), 255, theme)
        self.assertLess(self._alpha(button_preview_png(self.b, 0, 50)), 140)
        self.assertGreater(self._alpha(button_preview_png(self.b, 0, 50)), 110)

    def test_only_with_a_keys_wallpaper(self):
        from .icons import key_opacity
        self.dev.key_opacity = 50
        self.dev.save()
        self.assertEqual(key_opacity(self.dev), 100)             # no wallpaper: solid
        self.dev.wallpaper_keys = Wallpaper.objects.create(name="w", image="x.png")
        self.dev.save()
        self.assertEqual(key_opacity(self.dev), 50)
        self.assertEqual(key_opacity(self.dev, 4), 100)          # E-ink: solid

    def test_preview_endpoint_takes_an_unsaved_opacity(self):
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_user("u", password="x"))
        self.dev.wallpaper_keys = Wallpaper.objects.create(name="w", image="x.png")
        self.dev.save()
        solid = self.client.get(f"/api/buttons/{self.b.pk}/preview/").content
        glass = self.client.get(f"/api/buttons/{self.b.pk}/preview/?opacity=40").content
        self.assertEqual(self._alpha(solid), 255)
        self.assertLess(self._alpha(glass), 120)


class FlakyNetworkTests(TestCase):
    def setUp(self):
        self.dev = Device.objects.create(name="Deck", api_key="deck-key", host="deck.test")
        page = Page.objects.create(device=self.dev, name="P")
        Button.objects.create(page=page, position=0, label="A", action="keys", key="a")

    def test_sync_asks_again_after_a_dropped_connection(self):
        import requests as rq
        calls = []

        def fake(method, url, **kw):
            calls.append(url)
            if len(calls) == 1:
                raise rq.ConnectTimeout("lost")              # the first try is lost on the WiFi
            r = mock.Mock(status_code=200, content=b"{}")
            r.json.return_value = {}
            return r
        client = BoardClient(self.dev)
        with mock.patch("deck.board.requests.request", side_effect=fake), \
                mock.patch.object(BoardClient, "RETRY_PAUSE", 0), \
                mock.patch("deck.board.reachable", return_value=True):
            client.sync()
        self.assertEqual(calls[0], calls[1])                  # the same request, again
        self.assertEqual(BoardClient(self.dev).retries, 0)    # outside a sync: no retries (status stays quick)

    def test_a_config_upload_cut_off_is_sent_again(self):
        """The deck answers 503 when the upload stopped half way: the manager sends it once more."""
        from .board import BoardError
        calls = []

        def fake(method, path, headers=None, timeout=None, **kw):
            calls.append(path)
            if path == "/api/config/upload" and calls.count(path) == 1:
                raise BoardError("board answered 503: the upload was cut off: send it again")
            return {}
        client = BoardClient(self.dev)
        with mock.patch.object(client, "_request", side_effect=fake), \
                mock.patch("deck.board.time.sleep"), \
                mock.patch("deck.board.reachable", return_value=True):
            client.sync()
        self.assertEqual(calls.count("/api/config/upload"), 2)

    def test_any_call_from_the_deck_shows_it_online(self):
        from django.core.cache import cache
        cache.delete(lock.DECK_SEEN_KEY.format(self.dev.pk))
        self.assertIsNone(lock.deck_seen_seconds(self.dev))
        Client(REMOTE_ADDR="192.168.1.13").get("/api/board/nowplaying/", HTTP_X_API_KEY="deck-key")
        self.assertEqual(lock.deck_seen_seconds(self.dev), 0)


class WallpaperPresetTests(LoginTestCase):
    """Ready-made wallpapers (wallpaper_presets.py): drawn here, added as ordinary wallpapers."""

    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        o = override_settings(MEDIA_ROOT=self.media)
        o.enable()
        self.addCleanup(o.disable)
        User.objects.create_user("ana", "", PASSWORD)
        self.c = APIClient()
        self.c.login(username="ana", password=PASSWORD)
        self.dev = Device.objects.create(host="deck.test")

    def test_every_preset_is_a_deck_sized_picture(self):
        cat = self.c.get("/api/wallpaper-presets/").json()
        names = {p["name"] for p in cat}
        for want in ("Dandelion", "Roses", "Sky", "Mountains", "Snow", "Bubbles", "Black"):
            self.assertIn(want, names)
        self.assertEqual({p["group"] for p in cat}, {"nature", "gradient", "solid"})
        for p in cat:
            r = self.c.get(p["preview_url"])
            self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/png"), p["id"])
            self.assertEqual(Image.open(io.BytesIO(r.content)).size, (320, 240), p["id"])

    def test_adding_one_makes_an_ordinary_wallpaper(self):
        r = self.c.post("/api/wallpaper-presets/roses/add/")
        self.assertEqual(r.status_code, 201, r.content)
        wp = r.json()
        self.assertEqual(wp["name"], "Roses")
        self.assertEqual(self.c.get(f"/api/wallpapers/{wp['id']}/preview/").status_code, 200)
        r = self.c.post(f"/api/wallpapers/{wp['id']}/use/", {"device": self.dev.id, "slot": "clock"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.c.delete(f"/api/wallpapers/{wp['id']}/").status_code, 204)

    def test_unknown_preset(self):
        self.assertEqual(self.c.post("/api/wallpaper-presets/nope/add/").status_code, 404)
        self.assertEqual(self.c.get("/api/wallpaper-presets/nope.png").status_code, 404)
        self.assertEqual(self.c.get("/api/wallpaper-presets/../x.png").status_code, 404)

    def test_needs_login(self):
        anon = APIClient()
        self.assertEqual(anon.get("/api/wallpaper-presets/").status_code, 401)
        self.assertEqual(anon.post("/api/wallpaper-presets/sky/add/").status_code, 401)
