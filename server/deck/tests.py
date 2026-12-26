import io
import json
import shutil
import tempfile
from unittest import mock

from django.contrib.auth import get_user_model

from django.conf import settings as conf
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from . import keymap
from .board import BoardClient, build_payload
from .icons import ICON_FILE_SIZE, ICON_SIZE, encode_color, encode_mono, material_alpha, picture_rgba
from .importer import import_defaults
from .models import Button, Device, Page, SyncLog

# These tests use the API the way the web page does once someone is logged in: the login itself
# (and the deck lock) is tested in tests_security.py.
_no_login = override_settings(DECK_REQUIRE_LOGIN=False)


_no_push = mock.patch("deck.lock.push")     # a logged-in page tells the deck which app is open: never a real deck


def setUpModule():
    _no_login.enable()
    _no_push.start()


def tearDownModule():
    _no_login.disable()
    _no_push.stop()

N = ICON_SIZE * ICON_SIZE
MEDIA_TMP = tempfile.mkdtemp()


def png_bytes(color=(255, 0, 0, 255), size=(64, 40)):
    buf = io.BytesIO()
    Image.new("RGBA", size, color).save(buf, "PNG")
    buf.seek(0)
    buf.name = "sprite.png"
    return buf


class KeymapTests(TestCase):
    def test_key_codes_match_firmware(self):
        self.assertEqual(keymap.key_code("F1"), 0xC2)
        self.assertEqual(keymap.key_code("f12"), 0xCD)
        self.assertEqual(keymap.key_code("F13"), 0xF0)
        self.assertEqual(keymap.key_code("ESC"), 0xB1)
        self.assertEqual(keymap.key_code("A"), ord("a"))
        self.assertEqual(keymap.key_code("SPACE"), 0x20)
        with self.assertRaises(ValueError):
            keymap.key_code("NOPE")

    def test_rgb565_roundtrip(self):
        self.assertEqual(keymap.hex_to_rgb565("#ffffff"), 0xFFFF)
        self.assertEqual(keymap.hex_to_rgb565(keymap.rgb565_to_hex(0xD8A7)), 0xD8A7)


class IconTests(TestCase):
    def test_mono_format(self):
        data = encode_mono(material_alpha("volume_up", ICON_FILE_SIZE))
        self.assertEqual(data[:3], bytes([1, 56, 56]))
        self.assertEqual(len(data), 3 + 56 * 56 // 2)
        self.assertTrue(any(data[3:]))

    def test_color_format_is_row_by_row(self):
        data = encode_color(picture_rgba(png_bytes((255, 0, 0, 255)), ICON_FILE_SIZE))
        n, row = 56, 56 * 2 + 28
        self.assertEqual(data[:3], bytes([3, n, n]))
        self.assertEqual(len(data), 3 + n * row)
        # the 64x40 picture is fitted (not stretched): middle row red and opaque, top row clear
        mid = 3 + (n // 2) * row
        self.assertEqual(data[mid + n] | data[mid + n + 1] << 8, 0xF800)     # pixel 28 of the row
        self.assertEqual(data[mid + n * 2 + n // 4] >> 4, 15)
        self.assertEqual(data[3 + n * 2], 0)                                  # row 0 alpha


class ImporterTests(TestCase):
    def test_import_buttons_h(self):
        dev = import_defaults()
        self.assertGreaterEqual(dev.pages.count(), 6)
        tibia = dev.pages.get(name="Tibia")
        heal = tibia.buttons.get(position=0)
        self.assertEqual((heal.label, heal.action, heal.key, heal.icon_name), ("Heal", "keys", "F1", "healing"))
        logout = tibia.buttons.get(label="Logout")
        self.assertTrue(logout.ctrl)
        self.assertEqual(logout.key, "l")
        league = dev.pages.get(name="League")
        self.assertEqual(league.buttons.get(label="Score").action, "hold")
        self.assertEqual(league.buttons.get(label="Mute All").to_board()["text"], "\n/mute all\n")
        media = dev.pages.get(name="Media").buttons.get(label="Play")
        self.assertEqual(media.to_board()["media"], [8, 0])

    def test_payload(self):
        dev = import_defaults()
        config, icons = build_payload(dev)
        self.assertEqual(len(config["pages"]), dev.pages.count())
        self.assertTrue(all(len(p["buttons"]) == 12 for p in config["pages"]))
        used = {b["icon"] for p in config["pages"] for b in p["buttons"] if b.get("icon")}
        self.assertEqual(set(icons), used)                    # identical icons are sent once
        self.assertEqual(len(used), len(set(Button.objects.exclude(icon_name="").values_list("icon_name", flat=True))))


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class ApiTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_TMP, ignore_errors=True)

    def setUp(self):
        self.c = APIClient()
        self.dev = Device.objects.create()
        self.page = Page.objects.create(device=self.dev, name="Games")

    def test_create_validate_and_preview(self):
        r = self.c.post("/api/buttons/", {"page": self.page.id, "position": 0, "label": "Heal",
                                          "action": "keys", "key": "BAD"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("key", r.json())
        r = self.c.post("/api/buttons/", {"page": self.page.id, "position": 0, "label": "Heal",
                                          "action": "keys", "key": "F1", "icon_name": "nope_icon"},
                        format="json")
        self.assertEqual(r.status_code, 400)
        r = self.c.post("/api/buttons/", {"page": self.page.id, "position": 0, "label": "Heal",
                                          "action": "keys", "key": "F1", "icon_name": "healing",
                                          "color": "#2e8b57"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        png = self.c.get(r.json()["preview_url"])
        self.assertEqual(png["Content-Type"], "image/png")
        self.assertEqual(Image.open(io.BytesIO(png.content)).size, (74 * 3, 64 * 3))
        # same slot twice is rejected
        r = self.c.post("/api/buttons/", {"page": self.page.id, "position": 0, "label": "X",
                                          "action": "pc"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_image_upload_becomes_color_icon(self):
        r = self.c.post("/api/buttons/", {"page": self.page.id, "position": 3, "label": "Potion",
                                          "action": "keys", "key": "F3", "icon_image": png_bytes()},
                        format="multipart")
        self.assertEqual(r.status_code, 201, r.content)
        cfg, icons = build_payload(self.dev)
        data = icons[cfg["pages"][0]["buttons"][3]["icon"]]
        self.assertEqual(data[0], 3)
        r = self.c.patch(f"/api/buttons/{r.json()['id']}/", {"clear_image": "true"}, format="multipart")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Button.objects.get().icon_image)

    def test_icon_search_and_meta(self):
        names = self.c.get("/api/icons/?q=volume").json()
        self.assertIn("volume_up", names)
        self.assertEqual(self.c.get("/api/icons/volume_up.png")["Content-Type"], "image/png")
        self.assertEqual(self.c.get("/api/icons/not_a_real_icon.png").status_code, 404)
        self.assertIn("F24", self.c.get("/api/meta/").json()["keys"])

    def test_sync_pushes_icons_then_config(self):
        Button.objects.create(page=self.page, position=0, label="Heal", action="keys", key="F1",
                              icon_name="healing")
        calls = []

        def fake(method, url, headers=None, timeout=None, **kw):
            calls.append((method, url, headers, kw))
            resp = mock.Mock(status_code=200, content=b'{"result":"ok"}')
            resp.json.return_value = {"result": "ok"}
            return resp

        with mock.patch("deck.board.requests.request", side_effect=fake),              mock.patch.object(BoardClient, "auto_pc_url", return_value="http://10.0.0.5:8000"):
            r = self.c.post(f"/api/devices/{self.dev.id}/sync/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["icons"], 1)
        paths = [c[1].split("ndeck.local")[1] for c in calls]
        self.assertEqual(paths, ["/api/icons", "/api/icons", "/api/config/upload"])   # list, upload, config
        self.assertEqual([c[0] for c in calls], ["GET", "POST", "POST"])
        self.assertTrue(all(c[2]["X-Api-Key"] == conf.DECK_API_KEY for c in calls))   # from .env
        # version 3: the settings, then one JSON object per page, one per line
        settings, *pages = [json.loads(line) for line in calls[-1][3]["files"]["file"][1].splitlines()]
        self.assertEqual(settings["version"], 3)
        self.assertEqual(settings["npages"], len(pages))
        self.assertNotIn("pages", settings)
        self.assertEqual(pages[0]["buttons"][0]["key"], 0xC2)
        self.assertEqual(pages[0]["buttons"][1], {"type": 0})

    def test_offline_board_gives_502(self):
        import requests
        with mock.patch("deck.board.requests.request", side_effect=requests.ConnectionError("down")):
            r = self.c.get(f"/api/devices/{self.dev.id}/status/")
        self.assertEqual(r.status_code, 502)
        self.assertIn("cannot reach", r.json()["error"])

    def test_index_page(self):
        r = self.c.get("/")
        self.assertContains(r, "NUI.os")


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class ProgramAndIdleTests(TestCase):
    def setUp(self):
        self.c = APIClient()
        self.dev = Device.objects.create(api_key="secret")
        self.page = Page.objects.create(device=self.dev, name="Apps")

    def make_app(self, **kw):
        return Button.objects.create(page=self.page, position=0, label="Code", action="app",
                                     app_target=r"shell:AppsFolder\Microsoft.VisualStudioCode", **kw)

    def test_app_button_needs_target_and_goes_to_board_by_id(self):
        r = self.c.post("/api/buttons/", {"page": self.page.id, "position": 0, "label": "Code",
                                          "action": "app"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("app_target", r.json())
        b = self.make_app()
        self.assertEqual(b.to_board(), {"label": "Code", "sub": "", "color": keymap.hex_to_rgb565("#52555a"),
                                        "type": 6, "id": b.pk})

    def test_payload_has_pc_url_and_idle_settings(self):
        self.dev.weather_city, self.dev.latitude, self.dev.longitude = "Bolzano, Italy", 46.49, 11.34
        self.dev.idle_minutes = 7
        self.dev.save()
        config, _ = build_payload(self.dev, "http://10.0.0.5:8000")
        self.assertEqual(config["pc"], "http://10.0.0.5:8000")
        idle = config["idle"]
        self.assertEqual((idle["minutes"], idle["lat"], idle["lon"], idle["city"]), (7, 46.49, 11.34, "Bolzano"))
        self.assertIn("tz", idle)

    def test_city_is_geocoded_on_save(self):
        place = {"label": "Bolzano, Italy", "latitude": 46.49, "longitude": 11.34}
        with mock.patch("deck.serializers.geocode", return_value=place) as g:
            r = self.c.patch(f"/api/devices/{self.dev.id}/", {"weather_city": "bolzano"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        g.assert_called_once_with("bolzano")
        self.assertEqual((r.json()["weather_city"], r.json()["latitude"]), ("Bolzano, Italy", 46.49))
        r = self.c.patch(f"/api/devices/{self.dev.id}/", {"weather_city": ""}, format="json")
        self.assertIsNone(r.json()["latitude"])

    def test_launch_from_this_pc(self):
        b = self.make_app()
        with mock.patch("deck.views.programs.launch") as launch:
            r = self.c.post(f"/api/launch/{b.pk}/")
        self.assertEqual(r.status_code, 200, r.content)
        launch.assert_called_once_with(b.app_target, "")

    def test_lan_requests_need_the_api_key_and_only_reach_launch(self):
        b = self.make_app()
        lan = {"REMOTE_ADDR": "192.168.1.50"}
        self.assertEqual(self.c.get("/api/devices/", **lan).status_code, 403)          # no login required: deck calls only
        self.assertEqual(self.c.get("/", **lan).status_code, 403)
        with mock.patch("deck.views.programs.launch") as launch:
            self.assertEqual(self.c.post(f"/api/launch/{b.pk}/", **lan).status_code, 401)
            self.assertEqual(self.c.post(f"/api/launch/{b.pk}/", HTTP_X_API_KEY="wrong", **lan).status_code, 401)
            r = self.c.post(f"/api/launch/{b.pk}/", HTTP_X_API_KEY="secret", **lan)
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(launch.call_count, 1)
        # only buttons whose action is "app" can be launched
        b.action = "keys"; b.key = "F1"; b.save()
        self.assertEqual(self.c.post(f"/api/launch/{b.pk}/").status_code, 404)

    def test_sync_warns_when_board_cannot_reach_manager(self):
        self.make_app()
        ok = mock.Mock(status_code=200, content=b"{}")
        ok.json.return_value = {}
        with mock.patch("deck.board.requests.request", return_value=ok),              mock.patch.object(BoardClient, "auto_pc_url", return_value="http://10.0.0.5:8000"),              mock.patch("deck.board.reachable", return_value=False):
            r = self.c.post(f"/api/devices/{self.dev.id}/sync/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("can't reach", r.json()["warning"])

    def test_program_list_endpoint(self):
        fake = [{"name": "Discord", "target": r"shell:AppsFolder\com.squirrel.Discord.Discord",
                 "source": "app", "icon_file": ""}]
        with mock.patch("deck.programs.list_programs", return_value=fake):
            r = self.c.get("/api/programs/?q=disc")
        self.assertEqual(r.json(), [{"name": "Discord", "target": fake[0]["target"], "source": "app"}])

    def test_launch_helper(self):
        from . import programs
        with mock.patch("deck.programs.subprocess.Popen") as popen,              mock.patch("deck.programs.sys.platform", "win32"):
            programs.launch(r"shell:AppsFolder\X.Y")
            popen.assert_called_with(["explorer.exe", r"shell:AppsFolder\X.Y"])
            programs.launch(r"C:\Tools\app.exe", "--a b")
            popen.assert_called_with([r"C:\Tools\app.exe", "--a", "b"], cwd=None)


class IconsOnlyTests(TestCase):
    def setUp(self):
        self.dev = Device.objects.create()
        self.page = Page.objects.create(device=self.dev, name="P")
        self.b = Button.objects.create(page=self.page, position=0, label="Vol", action="media",
                                       media="VOLUME_UP", icon_name="volume_up")
        self.t = Button.objects.create(page=self.page, position=1, label="Text", action="keys", key="F1")

    def test_per_button_and_global_switch(self):
        self.assertFalse(self.b.icon_only)
        self.b.hide_label = True
        self.b.save()
        self.assertTrue(self.b.icon_only)
        self.assertTrue(self.b.to_board()["hide"])
        self.assertNotIn("hide", self.t.to_board())
        self.dev.icons_only = True
        self.dev.save()
        config, _ = build_payload(self.dev)
        self.assertTrue(config["icons_only"])
        self.t.refresh_from_db()
        self.assertFalse(self.t.icon_only)          # no icon: keeps its text

    def test_preview_changes_when_text_hidden(self):
        from .icons import button_preview_png
        with_text = button_preview_png(self.b)
        self.dev.icons_only = True
        self.dev.save()
        self.b.refresh_from_db()
        self.assertNotEqual(button_preview_png(self.b), with_text)

    def test_api_toggle(self):
        c = APIClient()
        r = c.patch(f"/api/devices/{self.dev.id}/", {"icons_only": True}, format="json")
        self.assertTrue(r.json()["icons_only"])
        r = c.patch(f"/api/buttons/{self.b.id}/", {"hide_label": True}, format="json")
        self.assertTrue(r.json()["hide_label"])


class ThemeTests(TestCase):
    def test_colour_maths_matches_firmware_rules(self):
        from .icons import at_least, at_most, luma565, mix565, on_color
        self.assertEqual(mix565(0xFFFF, 0x0000, 255), 0xFFFF)
        self.assertEqual(mix565(0xFFFF, 0x0000, 0), 0x0000)
        self.assertEqual(on_color(0xFFE0), 0x18E3)            # yellow key -> dark text
        self.assertEqual(on_color(0x10D2), 0xFFFF)            # navy key -> white text
        self.assertGreaterEqual(luma565(at_least(0x10D2, 120)), 120)
        self.assertLessEqual(luma565(at_most(0xFFE0, 150)), 150)

    def test_every_theme_renders_and_is_sent(self):
        from .icons import button_preview_png
        dev = Device.objects.create(theme=2)
        page = Page.objects.create(device=dev, name="P")
        b = Button.objects.create(page=page, position=0, label="Vol", sublabel="up", action="media",
                                  media="VOLUME_UP", icon_name="volume_up", color="#1e90ff")
        pngs = {button_preview_png(b, t) for t in range(4)}
        self.assertEqual(len(pngs), 4)                        # four different looks
        self.assertEqual(build_payload(dev)[0]["theme"], 2)


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class ProfileAdminTests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        self.user = User.objects.create_superuser("boss", "", "pw")
        self.c = self.client
        self.c.force_login(self.user)
        self.dev = Device.objects.create(name="Deck", theme=1, icons_only=True, idle_minutes=9)
        page = Page.objects.create(device=self.dev, name="Games")
        Button.objects.create(page=page, position=0, label="<b>Heal</b>", action="keys", key="F1",
                              icon_name="healing", hide_label=True)

    def test_profile_roundtrip(self):
        from .models import Profile
        p = Profile.from_device(self.dev, "Gaming")
        self.assertEqual((p.theme, p.icons_only, p.idle_minutes, p.button_count), (1, True, 9, 1))
        other = Device.objects.create(name="Other")
        p.apply_to(other)
        other.refresh_from_db()
        self.assertEqual((other.theme, other.icons_only), (1, True))
        b = Button.objects.get(page__device=other)
        self.assertEqual((b.label, b.icon_name, b.hide_label), ("<b>Heal</b>", "healing", True))
        # settings only keeps the device's own buttons
        p.theme = 3
        p.save()
        p.apply_to(self.dev, with_layout=False)
        self.dev.refresh_from_db()
        self.assertEqual(self.dev.theme, 3)
        self.assertEqual(self.dev.pages.count(), 1)

    def test_admin_pages_and_actions(self):
        from .models import Profile
        for url in ["/admin/deck/device/", f"/admin/deck/device/{self.dev.pk}/change/",
                    "/admin/deck/button/", "/admin/deck/profile/"]:
            self.assertEqual(self.c.get(url).status_code, 200, url)
        r = self.c.post("/admin/deck/device/", {"action": "save_as_profile", "_selected_action": [self.dev.pk]})
        self.assertEqual(r.status_code, 302)
        p = Profile.objects.get()
        page = self.c.get(f"/admin/deck/profile/{p.pk}/change/").content.decode()
        self.assertIn("&lt;b&gt;Heal&lt;/b&gt;", page)          # labels are escaped
        target = Device.objects.create(name="Second")
        r = self.c.post("/admin/deck/profile/", {"action": "apply_all", "_selected_action": [p.pk],
                                                 "device": target.pk})
        self.assertEqual(r.status_code, 302)
        target.refresh_from_db()
        self.assertEqual((target.theme, target.pages.count()), (1, 1))


def _yahoo(symbol, closes, price, prev):
    return {"chart": {"result": [{"meta": {"symbol": symbol, "regularMarketPrice": price, "chartPreviousClose": prev,
                                           "currency": "USD", "shortName": symbol},
                                  "indicators": {"quote": [{"close": closes}]}}], "error": None}}


class StockTests(TestCase):
    def setUp(self):
        from . import stocks
        stocks._cache.clear()
        self.dev = Device.objects.create(api_key="secret")
        Page.objects.create(device=self.dev, name="P")
        self.c = APIClient()

    def fake_get(self, url, **kw):
        sym = url.rsplit("/", 1)[1]
        r = mock.Mock()
        r.json.return_value = ({"chart": {"result": None, "error": {"code": "Not Found"}}} if sym == "NOPE"
                               else _yahoo(sym, [100 + i * 0.5 for i in range(78)] + [None], 140.0, 100.0))
        return r

    def test_parse_and_summary(self):
        from . import stocks
        self.assertEqual(stocks.parse_symbols("aapl, msft;petr4.sa aapl"), ["AAPL", "MSFT", "PETR4.SA"])
        with mock.patch("deck.stocks.requests.get", side_effect=self.fake_get):
            s = stocks.board_summary(["AAPL", "NOPE", "MSFT"], "1d")
        self.assertEqual([x["s"] for x in s["stocks"]], ["AAPL", "MSFT"])
        a = s["stocks"][0]
        self.assertEqual(len(a["pts"]), stocks.POINTS)
        self.assertEqual((a["p"], a["c"], a["b"]), (140.0, 40.0, 100.0))

    def test_device_validation_and_payload(self):
        with mock.patch("deck.stocks.requests.get", side_effect=self.fake_get):
            r = self.c.patch(f"/api/devices/{self.dev.pk}/", {"stocks": "aapl msft"}, format="json")
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(r.json()["stocks"], "AAPL, MSFT")
            self.assertEqual(self.c.patch(f"/api/devices/{self.dev.pk}/", {"stocks": "A,B,C,D"},
                                          format="json").status_code, 400)
            self.assertEqual(self.c.patch(f"/api/devices/{self.dev.pk}/", {"stocks": "NOPE"},
                                          format="json").status_code, 400)
        self.dev.refresh_from_db()
        self.assertTrue(build_payload(self.dev)[0]["idle"]["stocks"])

    def test_board_endpoint_needs_key_from_lan(self):
        self.dev.stocks = "AAPL"; self.dev.save()
        lan = {"REMOTE_ADDR": "192.168.1.13"}
        with mock.patch("deck.stocks.requests.get", side_effect=self.fake_get):
            self.assertEqual(self.c.get("/api/board/stocks/", **lan).status_code, 401)
            r = self.c.get("/api/board/stocks/", HTTP_X_API_KEY="secret", **lan)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["stocks"][0]["s"], "AAPL")


class ProfileApiTests(TestCase):
    def test_save_list_apply_delete(self):
        from .models import Profile
        dev = Device.objects.create(theme=2, icons_only=True, stocks="AAPL")
        page = Page.objects.create(device=dev, name="P")
        Button.objects.create(page=page, position=0, label="A", action="keys", key="F1")
        c = APIClient()
        r = c.post("/api/profiles/", {"device": dev.pk, "name": "Work", "with_layout": True}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual((r.json()["button_count"], r.json()["theme_name"], r.json()["stocks"]), (1, "Glossy", "AAPL"))
        self.assertEqual(c.post("/api/profiles/", {"device": dev.pk, "name": "Work"}, format="json").status_code, 400)
        pid = r.json()["id"]
        other = Device.objects.create()
        self.assertEqual(c.post(f"/api/profiles/{pid}/apply/", {"device": other.pk, "with_layout": True},
                                format="json").status_code, 200)
        other.refresh_from_db()
        self.assertEqual((other.theme, other.icons_only, other.stocks), (2, True, "AAPL"))
        self.assertEqual(Button.objects.filter(page__device=other).count(), 1)
        self.assertEqual(len(c.get("/api/profiles/").json()), 1)
        self.assertEqual(c.delete(f"/api/profiles/{pid}/").status_code, 204)
        self.assertFalse(Profile.objects.exists())


class StockPickerTests(TestCase):
    def test_catalog_and_search(self):
        c = APIClient()
        groups = c.get("/api/stocks/catalog/").json()
        symbols = [i["symbol"] for g in groups for i in g["items"]]
        self.assertIn("AAPL", symbols)
        self.assertIn("PETR4.SA", symbols)
        kinds = {g["kind"] for g in groups}
        self.assertEqual(kinds, {"stock", "fund", "fx", "crypto"})
        crypto = {g["group"]: [i["symbol"] for i in g["items"]] for g in groups if g["kind"] == "crypto"}
        self.assertIn("ETH-USD", crypto["Layer 1 networks (their own coin)"])
        self.assertIn("LINK-USD", crypto["Ethereum tokens (ERC-20)"])
        self.assertTrue(any(s.startswith("JUP") for s in crypto["Solana tokens (SPL)"]))
        self.assertGreater(len(symbols), 500)
        fake = mock.Mock()
        fake.json.return_value = {"quotes": [{"symbol": "NU", "longname": "Nu Holdings", "exchDisp": "NYSE",
                                              "typeDisp": "Equity", "isYahooFinance": True}]}
        with mock.patch("deck.stocks.requests.get", return_value=fake):
            self.assertEqual(c.get("/api/stocks/search/?q=nubank").json()[0]["symbol"], "NU")

    def test_admin_picker_saves_up_to_three(self):
        from django.contrib.auth.models import User
        from .admin import StocksForm
        from django.forms import modelform_factory
        dev = Device.objects.create(stocks="NU")
        Form = modelform_factory(Device, form=StocksForm, fields=["stocks", "stock_range"])
        f = Form(instance=dev)
        html = str(f["stocks"])
        self.assertEqual(html.count("<select"), 3)
        self.assertIn('value="NU" selected', html)          # a searched symbol stays selectable
        f = Form({"stocks_0": "AAPL", "stocks_1": "", "stocks_2": "PETR4.SA", "stock_range": "5d"}, instance=dev)
        self.assertTrue(f.is_valid(), f.errors)
        self.assertEqual(f.save().stocks, "AAPL, PETR4.SA")
        User.objects.create_superuser("adm", "", "pw")
        c = APIClient(); c.login(username="adm", password="pw")
        self.assertEqual(c.get(f"/admin/deck/device/{dev.pk}/change/").status_code, 200)
        self.assertEqual(c.get("/admin/deck/profile/add/").status_code, 200)



class IncrementalSyncTests(TestCase):
    def test_only_new_icons_are_sent_and_old_ones_pruned(self):
        from .board import icon_name_for
        dev = Device.objects.create(host="deck.test")
        page = Page.objects.create(device=dev, name="P")
        Button.objects.create(page=page, position=0, label="Vol", action="media", media="VOLUME_UP",
                              icon_name="volume_up")
        Button.objects.create(page=page, position=1, label="Mute", action="media", media="MUTE",
                              icon_name="volume_off")
        Button.objects.create(page=page, position=2, label="Vol2", action="media", media="VOLUME_UP",
                              icon_name="volume_up")
        cfg, icons = build_payload(dev)
        self.assertEqual(len(icons), 2)                       # same icon twice -> sent once
        vol = cfg["pages"][0]["buttons"][0]["icon"]
        self.assertEqual(vol, cfg["pages"][0]["buttons"][2]["icon"])
        self.assertEqual(vol, icon_name_for(icons[vol]))
        calls = []

        def fake(method, path, headers=None, timeout=None, **kw):
            calls.append((method, path, kw))
            return {"icons": [vol, "iold000000000.ic"]} if path == "/api/icons" and method == "GET" else {}
        client = BoardClient(dev)
        with mock.patch.object(client, "_request", side_effect=fake), mock.patch("deck.board.reachable", return_value=True):
            r = client.sync()
        uploads = [c for c in calls if c[1] == "/api/icons" and c[0] == "POST"]
        self.assertEqual(len(uploads), 1)                     # volume_up was already on the board
        self.assertEqual((r["icons"], r["icons_sent"]), (2, 1))
        prune = [c for c in calls if c[1] == "/api/icons/prune"]
        self.assertEqual(prune[0][2]["data"]["keep"].count(","), 1)
        self.assertNotIn("/api/icons/clear", [c[1] for c in calls])


class MacroTests(TestCase):
    def setUp(self):
        self.dev = Device.objects.create(host="deck.test")
        self.page = Page.objects.create(device=self.dev, name="P")
        self.c = APIClient()

    def test_encoding(self):
        from .macros import board_ops, clean_steps, MacroError
        steps = clean_steps([{"op": "down", "key": "CTRL"}, {"op": "tap", "key": "c"}, {"op": "up", "key": "CTRL"},
                             {"op": "delay", "ms": 250}, {"op": "text", "text": "hi\n"}, {"op": "media", "media": "MUTE"}])
        self.assertEqual(board_ops(steps), [[1, 0x80], [1, ord("c")], [3, 20], [2, ord("c")], [2, 0x80], [3, 250],
                                            [5, ord("h")], [5, ord("i")], [5, 10], [4, 16]])
        for bad in ([{"op": "tap", "key": "NOPE"}], [{"op": "jump"}], [{"op": "text", "text": ""}], "x"):
            with self.assertRaises(MacroError):
                clean_steps(bad)
        with self.assertRaises(MacroError):
            clean_steps([{"op": "tap", "key": "a"}] * 200)          # 600 deck events: too long

    def test_api_and_button(self):
        r = self.c.post("/api/macros/", {"name": "Combo", "repeat": 2, "play_mode": "repeat",
                                         "steps": [{"op": "tap", "key": "F1"}, {"op": "delay", "ms": "100"}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        mid = r.json()["id"]
        self.assertEqual(r.json()["steps"][1], {"op": "delay", "ms": 100})
        self.assertEqual(self.c.post("/api/macros/", {"name": "Bad", "steps": [{"op": "tap", "key": "??"}]},
                                     format="json").status_code, 400)
        # a button needs a macro for the macro action
        r = self.c.post("/api/buttons/", {"page": self.page.id, "position": 0, "label": "M", "action": "macro"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.c.post("/api/buttons/", {"page": self.page.id, "position": 0, "label": "M", "action": "macro", "macro": mid},
                        format="json")
        self.assertEqual(r.status_code, 201, r.content)
        cfg, _ = build_payload(self.dev)
        b = cfg["pages"][0]["buttons"][0]
        self.assertEqual((b["type"], b["rep"], b["mode"]), (8, 2, 1))
        self.assertEqual(b["macro"], [[1, 0xC2], [3, 20], [2, 0xC2], [3, 100]])
        self.assertEqual(self.c.get(f"/api/macros/{mid}/").json()["used_by"], ["P #1 M"])
        # deleting the macro leaves a harmless label
        self.c.delete(f"/api/macros/{mid}/")
        self.assertEqual(build_payload(self.dev)[0]["pages"][0]["buttons"][0]["type"], 0)

    def test_delay_modes(self):
        from .macros import board_ops
        steps = [{"op": "tap", "key": "a"}, {"op": "delay", "ms": 300}, {"op": "tap", "key": "b"}]
        tap_a, tap_b = [[1, ord("a")], [3, 20], [2, ord("a")]], [[1, ord("b")], [3, 20], [2, ord("b")]]
        self.assertEqual(board_ops(steps, "record"), tap_a + [[3, 300]] + tap_b)
        self.assertEqual(board_ops(steps, "none"), tap_a + tap_b)
        self.assertEqual(board_ops(steps, "fixed", 40), tap_a + [[3, 40]] + tap_b)     # no pause after the last
        self.assertEqual(board_ops(steps, "record", sequence=True), tap_a + [[6, 0]] + tap_b + [[6, 0]])

    def test_play_modes_reach_the_deck(self):
        from .models import Button, Macro
        steps = [{"op": "tap", "key": "a"}, {"op": "delay", "ms": 300}, {"op": "tap", "key": "b"}]
        expect = {"once": 0, "repeat": 1, "toggle": 2, "hold": 3, "sequence": 4}
        for i, (mode, n) in enumerate(expect.items()):
            m = Macro.objects.create(name=f"M{mode}", steps=steps, repeat=3, play_mode=mode, delay_mode="none")
            Button.objects.update_or_create(page=self.page, position=i, defaults={"label": mode, "action": "macro", "macro": m})
        buttons = build_payload(self.dev)[0]["pages"][0]["buttons"]
        for i, (mode, n) in enumerate(expect.items()):
            b = buttons[i]
            self.assertEqual((b["mode"], b["rep"]), (n, 3 if mode == "repeat" else 1), mode)
            self.assertNotIn([3, 300], b["macro"])                     # "No delays"
        self.assertIn([6, 0], buttons[4]["macro"])                    # sequence marks

    def test_fixed_delay_must_fit_on_the_deck(self):
        steps = [{"op": "tap", "key": "a"}] * 120                    # 360 events: fits
        r = self.c.post("/api/macros/", {"name": "Long", "steps": steps}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        r = self.c.patch(f"/api/macros/{r.json()['id']}/", {"delay_mode": "fixed", "fixed_delay_ms": 30}, format="json")
        self.assertEqual(r.status_code, 400)                          # +119 pauses: too long

    def test_play_now(self):
        with mock.patch.object(BoardClient, "_request", return_value={"result": "playing"}) as req:
            r = self.c.post(f"/api/devices/{self.dev.id}/play-macro/",
                            {"steps": [{"op": "tap", "key": "SHIFT"}], "repeat": 1}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(json.loads(req.call_args.kwargs["data"]), {"macro": [[1, 0x81], [3, 20], [2, 0x81]], "rep": 1})
        self.assertEqual(self.c.post(f"/api/devices/{self.dev.id}/play-macro/", {"steps": []}, format="json").status_code, 400)

    def test_page_and_admin_render(self):
        from django.contrib.auth.models import User
        html = self.c.get("/").content.decode()
        self.assertIn("bootstrap@5.3.0", html)
        self.assertIn('id="tabMacros"', html)
        User.objects.create_superuser("adm", "", "pw")
        self.c.login(username="adm", password="pw")
        self.assertEqual(self.c.get("/admin/deck/macro/add/").status_code, 200)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class SyncLogTests(TestCase):
    """Every sync is logged; the logs are searched with ante's Grafana/Loki-style query syntax."""
    def setUp(self):
        self.c = APIClient()
        self.dev = Device.objects.create(name="Desk deck", host="ndeck.local")
        self.page = Page.objects.create(device=self.dev, name="Main", order=0)
        Button.objects.create(page=self.page, position=0, label="A", action="keys", key="F1", icon_name="healing")

    def _sync(self, fail_on=None, status=200, source=""):
        import requests

        def fake(method, url, headers=None, timeout=None, **kw):
            if fail_on and url.endswith(fail_on):
                if status is None:
                    raise requests.ReadTimeout("Read timed out. (read timeout=40)")
                resp = mock.Mock(status_code=status, content=b'{"error":"bad JSON: NoMemory"}', text="")
                resp.json.return_value = {"error": "bad JSON: NoMemory"}
                return resp
            resp = mock.Mock(status_code=200, content=b'{"icons":[]}')
            resp.json.return_value = {"icons": []}
            return resp

        with mock.patch("deck.board.requests.request", side_effect=fake), \
             mock.patch.object(BoardClient, "auto_pc_url", return_value="http://10.0.0.5:8000"), \
             mock.patch("deck.board.time.sleep"):
            return self.c.post(f"/api/devices/{self.dev.id}/sync/" + (f"?source={source}" if source else ""))

    def test_ok_sync_is_logged_with_its_requests(self):
        r = self._sync(source="web")
        self.assertEqual(r.status_code, 200, r.content)
        log = SyncLog.objects.get()
        self.assertEqual(r.json()["log_id"], log.pk)
        self.assertTrue(log.ok)
        self.assertEqual((log.source, log.status_code, log.pages, log.icons, log.icons_sent), ("web", 200, 1, 1, 1))
        self.assertEqual([s["path"] for s in log.steps], ["/api/icons", "/api/icons", "/api/config/upload"])
        self.assertGreater(log.bytes_sent, 0)

    def test_failed_sync_is_logged(self):
        self.assertEqual(self._sync("/api/config/upload", status=None).status_code, 502)
        log = SyncLog.objects.get()
        self.assertFalse(log.ok)
        self.assertIsNone(log.status_code)                      # the deck never answered
        self.assertIn("Read timed out", log.error)
        self.assertIn("Read timed out", log.steps[-1]["error"])

    def test_query_syntax(self):
        self._sync()                                             # ok
        self._sync("/api/config/upload", status=400)             # deck answered 400
        self._sync("/api/config/upload", status=None)            # no answer
        get = lambda q: self.c.get("/api/sync-logs/", {"q": q}).json()

        def count(q):
            d = get(q)
            self.assertNotIn("error", d, q)
            return d["count"]
        self.assertEqual(count(""), 3)
        self.assertEqual(count("error:true"), 2)
        self.assertEqual(count("error:false"), 1)
        self.assertEqual(count("status:>=400"), 1)
        self.assertEqual(count("status:400"), 1)
        self.assertEqual(count("status:!=400 error:true"), 1)
        self.assertEqual(count("status:none"), 1)
        self.assertEqual(count("device:desk since:1h"), 3)
        self.assertEqual(count('device:"desk deck"'), 3)
        self.assertEqual(count("device:other"), 0)
        self.assertEqual(count("NoMemory"), 1)                   # bare word: free text
        self.assertEqual(count("step:/api/config/upload"), 3)
        self.assertEqual(count("sent:>0 pages:1"), 1)            # only the ok sync has a result
        self.assertEqual(count("source:api"), 3)
        self.assertEqual(count("json.pc_url:10.0.0.5"), 1)       # stored result, matched in Python
        self.assertEqual(count("json.steps.0.path:/api/icons"), 3)
        self.assertEqual(count("duration:>=0"), 3)
        self.assertIn("must be a number", get("status:abc")["error"])
        self.assertIn("since must look like", get("since:yesterday")["error"])
        self.assertIn("Could not parse", get('device:"open')["error"])

    def test_paging_device_filter_delete_and_admin(self):
        for _ in range(3):
            self._sync()
        d = self.c.get("/api/sync-logs/", {"page_size": 10, "device": self.dev.id}).json()
        self.assertEqual((d["count"], d["pages"], len(d["results"])), (3, 1, 3))
        self.assertEqual(self.c.get("/api/sync-logs/", {"device": 999}).json()["count"], 0)
        from django.contrib.auth.models import User
        User.objects.create_superuser("admin", "a@example.com", "pw")
        self.client.login(username="admin", password="pw")
        r = self.client.get("/admin/deck/synclog/", {"q": "error:false since:1h"})
        self.assertContains(r, "3 sync logs")
        r = self.client.get(f"/admin/deck/synclog/{SyncLog.objects.first().pk}/change/")
        self.assertContains(r, "/api/config/upload")
        self.assertEqual(self.c.delete(f"/api/sync-logs/?device={self.dev.id}").json()["deleted"], 3)
        self.assertFalse(SyncLog.objects.exists())


class NowPlayingTests(TestCase):
    """Audio player: what plays on the PC, for the deck and the web page (Windows is mocked)."""
    TRACK = {"app": "Spotify", "app_id": "Spotify.exe", "title": "Café – Song", "artist": "Beyoncé", "album": "Álbum",
             "playing": True, "status": "playing", "position": 61.5, "duration": 200.0, "can_next": True,
             "can_previous": True, "can_seek": True, "can_shuffle": True, "can_repeat": True, "shuffle": False,
             "repeat": "off", "sessions": 1, "art": "abc123"}

    def setUp(self):
        self.c = APIClient()
        self.dev = Device.objects.create(api_key="k1")
        Page.objects.create(device=self.dev, name="Main")

    def test_the_deck_hears_when_music_plays(self):
        """The purple note in the deck's bar: "m" in the lock state, only while someone is logged in."""
        from . import lock, nowplaying
        get_user_model().objects.create_user("ana", "", "pw-123456789")
        with mock.patch.object(lock, "logged_in_user", return_value=get_user_model().objects.get()):
            with mock.patch.object(nowplaying, "now_playing", return_value=dict(self.TRACK)):
                self.assertEqual(lock.board_state()["m"], 1)
            with mock.patch.object(nowplaying, "now_playing", return_value={**self.TRACK, "playing": False}):
                self.assertEqual(lock.board_state()["m"], 0)                     # paused
            with mock.patch.object(nowplaying, "now_playing", side_effect=RuntimeError("no winrt")):
                self.assertEqual(lock.board_state()["m"], 0)                     # no player API: no note
        with mock.patch.object(nowplaying, "now_playing", return_value=dict(self.TRACK)):
            self.assertNotIn("m", lock.board_state())                           # locked: nothing about the PC

    def test_board_summary_is_ascii_and_needs_the_key(self):
        from . import nowplaying
        with mock.patch.object(nowplaying, "now_playing", return_value=dict(self.TRACK)):
            r = self.c.get("/api/board/nowplaying/", REMOTE_ADDR="192.168.1.13", HTTP_X_API_KEY="k1")
            bad = self.c.get("/api/board/nowplaying/", REMOTE_ADDR="192.168.1.13", HTTP_X_API_KEY="nope")
        self.assertEqual(bad.status_code, 401)
        self.assertEqual(r.json(), {"ok": 1, "t": "Cafe - Song", "a": "Beyonce", "al": "Album", "app": "Spotify",
                                    "src": "spotify", "st": 1, "pos": 61, "dur": 200, "art": "abc123", "bg": 0})
        with mock.patch.object(nowplaying, "now_playing", return_value=None):
            self.assertEqual(self.c.get("/api/board/nowplaying/", HTTP_X_API_KEY="k1").json(), {"ok": 0})

    def test_art_is_rgb565(self):
        from . import nowplaying
        png = io.BytesIO()
        Image.new("RGB", (300, 300), (255, 0, 0)).save(png, "PNG")
        with mock.patch.object(nowplaying, "now_playing", return_value=dict(self.TRACK)):
            nowplaying._art.update(key="x", png=png.getvalue(), raw={})
            r = self.c.get("/api/board/nowplaying/art/", HTTP_X_API_KEY="k1")
            self.assertEqual(len(r.content), 96 * 96 * 2 + 56 * 56 * 2)    # player cover, then the card's
            mid = (48 * 96 + 48) * 2
            self.assertEqual(r.content[mid:mid + 2], bytes([0x00, 0xF8]))  # red, little-endian RGB565
            tint = nowplaying.art_tint()
            self.assertEqual(r.content[:2], bytes([tint & 0xFF, tint >> 8]))   # rounded corner = background
            r, g, b = nowplaying.rgb_of_565(tint)
            self.assertTrue(r > g and r > b and max(r, g, b) < 110)        # a dark red
            self.assertEqual(self.c.get("/api/board/nowplaying/", HTTP_X_API_KEY="k1").json()["bg"], tint)
            self.assertEqual(self.c.get("/api/nowplaying/art.png").status_code, 200)
            nowplaying._art.update(key=None, png=None, raw={})
            self.assertEqual(self.c.get("/api/board/nowplaying/art/", HTTP_X_API_KEY="k1").status_code, 404)

    def test_controls(self):
        from . import nowplaying
        with mock.patch.object(nowplaying, "control", return_value=True) as ctl:
            r = self.c.post("/api/nowplaying/control/", {"command": "seek", "value": 42}, format="json")
            self.assertEqual(r.json()["result"], "ok")
            ctl.assert_called_with("seek", 42)
            r = self.c.post("/api/board/media/next/", HTTP_X_API_KEY="k1")
            self.assertEqual(r.json()["result"], "ok")
            ctl.assert_called_with("next")
        r = self.c.post("/api/nowplaying/control/", {"command": "explode"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_settings_reach_the_deck_and_profiles(self):
        from .models import Profile
        self.dev.music_on_idle, self.dev.player_after_minutes = False, 7
        self.dev.save()
        idle = build_payload(self.dev)[0]["idle"]
        self.assertEqual((idle["music"], idle["player"]), (False, 7))
        p = Profile.from_device(self.dev, "quiet")
        self.assertEqual((p.music_on_idle, p.player_after_minutes), (False, 7))
        b = Button.objects.create(page=self.dev.pages.first(), position=0, label="Music", action="player")
        self.assertEqual(b.to_board()["type"], 9)
        r = self.c.patch(f"/api/devices/{self.dev.id}/", {"player_after_minutes": 300}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_sources_name_the_badge(self):
        """The deck's player shows a badge for where the music comes from."""
        from .nowplaying import source_id
        self.assertEqual(source_id("Spotify.exe"), "spotify")
        self.assertEqual(source_id("AppleInc.AppleMusicWin_nzyj5cx40ttey!App"), "apple")
        self.assertEqual(source_id("vlc.exe", "VLC"), "vlc")
        self.assertEqual(source_id("Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic"), "media")
        self.assertEqual(source_id("Brave"), "browser")
        self.assertEqual(source_id(r"C:\Tools\mpv.exe", "mpv"), "other")

    def test_a_browser_tab_shows_its_site(self):
        from . import nowplaying, winaudio
        self.assertEqual(winaudio.site_in("Lofi beats - YouTube - Brave"), ("YouTube", "youtube"))
        self.assertEqual(winaudio.site_in("Song | SoundCloud - Google Chrome"), ("SoundCloud", "soundcloud"))
        self.assertIsNone(winaudio.site_in("Watch Godzilla | Online HD - Brave"))
        wins = [("brave.exe", "Lofi beats - YouTube - Brave"), ("code.exe", "Lofi beats - notes.txt")]
        with mock.patch.object(winaudio, "window_titles", return_value=wins), \
                mock.patch.object(winaudio.sys, "platform", "win32"):
            d = nowplaying._with_source({**self.TRACK, "app": "Brave", "app_id": "Brave", "title": "Lofi beats"})
        self.assertEqual((d["src"], d["app"]), ("youtube", "YouTube - Brave"))

    def test_vlc_is_read_from_its_window_and_sound(self):
        """VLC 3 isn't in Windows' media controls: its window title says what is open, its audio
        session whether it plays; the deck's buttons press the media keys."""
        from . import nowplaying, winaudio
        self.assertEqual(winaudio.vlc_title("Movie.Night.mkv - VLC media player"), "Movie.Night")
        self.assertEqual(winaudio.vlc_title("Song - Live - Lecteur multimédia VLC"), "Song - Live")
        self.assertIsNone(winaudio.vlc_title("VLC media player"))               # nothing open
        self.assertIsNone(winaudio.vlc_title("notes - Notepad"))
        winaudio._heard.clear()
        self.assertTrue(winaudio.heard("vlc.exe", [("vlc.exe", True, 0.2)], now=100.0))
        self.assertTrue(winaudio.heard("vlc.exe", [("vlc.exe", True, 0.0)], now=103.0))   # a quiet moment
        self.assertFalse(winaudio.heard("vlc.exe", [("vlc.exe", False, 0.0)], now=106.0))  # paused
        vlc = {**self.TRACK, "app": "VLC", "app_id": "vlc.exe", "title": "Movie", "artist": "", "album": "",
               "playing": True, "position": 0.0, "duration": 0.0, "fallback": True}
        with mock.patch.object(winaudio, "vlc_now", return_value=vlc):
            self.assertIs(nowplaying._with_vlc(None), vlc)
            self.assertEqual(nowplaying._with_vlc(dict(self.TRACK))["app"], "Spotify")   # Spotify plays: it wins
            self.assertIs(nowplaying._with_vlc({**self.TRACK, "playing": False}), vlc)
        with mock.patch.object(nowplaying, "now_playing", return_value=nowplaying._with_source(dict(vlc))):
            r = self.c.get("/api/board/nowplaying/", HTTP_X_API_KEY="k1").json()
        self.assertEqual((r["src"], r["app"], r["dur"]), ("vlc", "VLC", 0))
        nowplaying._cache.update(at=0.0, data=vlc)
        try:
            with mock.patch.object(nowplaying, "_volume_key") as key:
                self.assertTrue(nowplaying.control("next"))
                key.assert_called_with(0xB0)                                    # the media key, not SMTC
                self.assertFalse(nowplaying.control("seek", 10))
        finally:
            nowplaying._cache.update(at=0.0, data=None)

    def test_names(self):
        from .nowplaying import app_name, ascii_text
        self.assertEqual(app_name("AppleInc.AppleMusicWin_nzyj5cx40ttey!App"), "Apple Music")
        self.assertEqual(app_name("Deezer.62021768415AF_q7m17pa7q8kj0!Deezer.Music"), "Deezer")
        self.assertEqual(app_name(r"C:\Tools\mpv.exe"), "mpv")
        self.assertEqual(ascii_text("Sigur Rós — Hoppípolla…"), "Sigur Ros - Hoppipolla...")
        self.assertEqual(ascii_text("残酷な天使のテーゼ"), "?")


class ActiveProfileTests(TestCase):
    """The active profile is what the web page edits; switching keeps the edits of the old one."""
    def setUp(self):
        self.c = APIClient()
        self.dev = Device.objects.create(name="Deck")
        page = Page.objects.create(device=self.dev, name="Work")
        Button.objects.create(page=page, position=0, label="Copy", action="keys", key="c", ctrl=True)

    def create(self, name, start="current", activate=True):
        r = self.c.post("/api/profiles/", {"device": self.dev.id, "name": name, "start": start, "activate": activate},
                        format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def labels(self):
        return [b.label for p in self.dev.pages.all() for b in p.buttons.all()]

    def test_create_switch_and_keep_edits(self):
        self.assertIsNone(self.c.get(f"/api/devices/{self.dev.id}/").json()["active_profile"])
        work = self.create("Work")
        d = self.c.get(f"/api/devices/{self.dev.id}/").json()
        self.assertEqual((d["active_profile"], d["active_profile_name"]), (work["id"], "Work"))
        game = self.create("Gaming", start="empty")
        self.assertEqual(self.labels(), [])                      # empty profile: one blank page
        self.assertEqual([p.name for p in self.dev.pages.all()], ["Main"])
        Button.objects.create(page=self.dev.pages.first(), position=3, label="Heal", action="keys", key="F1")
        self.dev.refresh_from_db()
        self.dev.theme = 2
        self.dev.save()
        # back to Work: Gaming keeps "Heal" and theme 2, Work's keys come back
        r = self.c.post(f"/api/profiles/{work['id']}/activate/", {"device": self.dev.id}, format="json")
        self.assertEqual(r.json()["active_profile_name"], "Work")
        self.dev.refresh_from_db()
        self.assertEqual((self.labels(), self.dev.theme), (["Copy"], 0))
        self.c.post(f"/api/profiles/{game['id']}/activate/", {"device": self.dev.id}, format="json")
        self.dev.refresh_from_db()
        self.assertEqual((self.labels(), self.dev.theme), (["Heal"], 2))

    def test_copy_rename_delete(self):
        work = self.create("Work")
        Button.objects.create(page=self.dev.pages.first(), position=1, label="Paste", action="keys", key="v")
        copy = self.create("Work 2", start=str(work["id"]), activate=False)   # copies the latest edits
        self.assertEqual(copy["button_count"], 2)
        self.assertEqual(self.c.patch(f"/api/profiles/{copy['id']}/", {"name": "Home"}, format="json").json()["name"], "Home")
        self.assertEqual(self.c.patch(f"/api/profiles/{copy['id']}/", {"name": "  "}, format="json").status_code, 400)
        self.assertEqual(self.c.delete(f"/api/profiles/{work['id']}/").status_code, 400)   # in use
        self.assertEqual(self.c.delete(f"/api/profiles/{copy['id']}/").status_code, 204)

    def test_sync_and_save_store_into_the_profile(self):
        from .models import Profile
        work = self.create("Work")
        Button.objects.create(page=self.dev.pages.first(), position=2, label="Cut", action="keys", key="x")
        self.assertEqual(self.c.post(f"/api/devices/{self.dev.id}/save-profile/").json()["button_count"], 2)
        Button.objects.create(page=self.dev.pages.first(), position=4, label="Undo", action="keys", key="z")
        with mock.patch.object(BoardClient, "sync", return_value={"pages": 1}):
            self.c.post(f"/api/devices/{self.dev.id}/sync/")
        self.assertEqual(Profile.objects.get(pk=work["id"]).button_count, 3)


class PageTemplateTests(TestCase):
    """Game page templates and copy / paste of pages between profiles."""
    def setUp(self):
        self.c = APIClient()
        self.dev = Device.objects.create(name="Deck")
        page = Page.objects.create(device=self.dev, name="Work")
        Button.objects.create(page=page, position=2, label="Copy", action="keys", key="c", ctrl=True, color="#123456")

    def add(self, **body):
        return self.c.post(f"/api/devices/{self.dev.id}/add-page/", body, format="json")

    def test_templates_are_valid(self):
        from .icons import codepoints
        from .page_templates import TEMPLATES, catalog
        icons = codepoints()
        self.assertGreaterEqual(len(TEMPLATES), 10)
        names = {t["name"] for t in catalog()}
        for game in ("Tibia", "League of Legends", "Dota 2", "Counter-Strike 2", "Valorant"):
            self.assertIn(game, names)
        for t in catalog():
            self.assertIn(t["icon"], icons)
            self.assertLessEqual(len(t["page"]["buttons"]), 12)
            for b in t["page"]["buttons"]:
                self.assertIn(b["icon_name"], icons, (t["id"], b["label"]))
                self.assertLessEqual(len(b["label"]), 12)
                self.assertLessEqual(len(b["sublabel"]), 14)
                if b["action"] in ("keys", "hold"):
                    keymap.key_code(b["key"])
                else:
                    self.assertIn(b["media"], keymap.MEDIA_KEYS)

    def test_add_template_page(self):
        cat = self.c.get("/api/page-templates/").json()
        self.assertEqual(len([x for x in cat if x["kind"] == "game"]), 22)
        stream = {x["name"] for x in cat if x["kind"] == "stream"}
        self.assertEqual(len(stream), 10)
        self.assertTrue({"YouTube", "Twitch", "OBS Studio", "Spotify", "Discord"} <= stream)
        self.assertEqual(len({x["id"] for x in cat}), len(cat))              # ids are unique
        work = [x for x in cat if x["kind"] == "work"]
        self.assertEqual(sorted((x["os"], x["name"]) for x in work),
                         sorted((o, n) for o in ("linux", "windows") for n in ("Coding", "Desktop", "Meetings", "Office & web")))
        r = self.add(source="template", template="tibia")
        self.assertEqual(r.status_code, 201, r.content)
        page = Page.objects.get(pk=r.json()["id"])
        self.assertEqual((page.name, page.order, page.buttons.count()), ("Tibia", 1, 12))
        logout = page.buttons.get(position=11)
        self.assertEqual((logout.key, logout.ctrl), ("l", True))
        build_payload(self.dev)                                   # it goes to the deck as is
        self.assertEqual(self.add(source="template", template="nope").status_code, 400)
        r = self.add(source="template", template="cs2", name="My CS")
        self.assertEqual(r.json()["name"], "My CS")
        score = Page.objects.get(pk=r.json()["id"]).buttons.get(label="Score")
        self.assertEqual((score.action, score.key), ("hold", "TAB"))
        r = self.add(source="template", template="work-desktop-linux")
        self.assertEqual(r.json()["name"], "Desktop Linux")
        lock = Page.objects.get(pk=r.json()["id"]).buttons.get(label="Lock")
        self.assertEqual((lock.key, lock.gui), ("l", True))
        r = self.add(source="template", template="work-office-windows")
        redo = Page.objects.get(pk=r.json()["id"]).buttons.get(label="Redo")
        self.assertEqual((redo.key, redo.ctrl, redo.shift), ("y", True, False))

    def test_copy_paste_page(self):
        src = self.dev.pages.first()
        data = self.c.get(f"/api/pages/{src.id}/export/").json()
        self.assertEqual(data["ndeck_page"], 1)
        r = self.add(source="clipboard", data=data)
        self.assertEqual(r.status_code, 201, r.content)
        b = Page.objects.get(pk=r.json()["id"]).buttons.get()
        self.assertEqual((b.position, b.label, b.key, b.ctrl, b.color), (2, "Copy", "c", True, "#123456"))
        # hand-edited / broken clipboard text is fitted to the model, never stored as is
        bad = {"name": "x" * 40, "buttons": [
            {"position": 0, "label": "L" * 30, "color": "red", "action": "rm -rf", "key": "NOPE", "macro_id": 999},
            {"position": 0, "label": "dup"}, {"position": 12, "label": "out"}, {"label": "no pos"},
            {"position": 1, "label": "Pic", "icon_image": "../../settings.py"}]}
        r = self.add(source="clipboard", data=bad)
        self.assertEqual(r.status_code, 201, r.content)
        page = Page.objects.get(pk=r.json()["id"])
        self.assertEqual(len(page.name), 24)
        first, pic = page.buttons.order_by("position")
        self.assertEqual((first.label, first.color, first.action, first.key, first.macro_id),
                         ("L" * 12, "#52555a", "none", "", None))
        self.assertEqual(pic.icon_image.name, "")
        self.assertEqual(self.add(source="clipboard", data={"nothing": 1}).status_code, 400)

    def test_copy_from_other_profile(self):
        r = self.c.post("/api/profiles/", {"device": self.dev.id, "name": "Work", "activate": True}, format="json")
        work = r.json()["id"]
        self.add(source="template", template="valorant")
        r = self.c.post("/api/profiles/", {"device": self.dev.id, "name": "Games", "start": "empty", "activate": True},
                        format="json")
        # Work's saved pages (captured when switching away): Work and Valorant
        pages = self.c.get(f"/api/profiles/{work}/pages/?device={self.dev.id}").json()
        self.assertEqual([p["name"] for p in pages["pages"]], ["Work", "Valorant"])
        self.assertFalse(pages["live"])
        r = self.add(source="profile", profile=work, page=1)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual([p.name for p in self.dev.pages.all()], ["Main", "Valorant"])
        self.assertEqual(self.add(source="profile", profile=work, page=9).status_code, 400)
        # the profile in use shows its live pages
        games = r = self.c.get(f"/api/devices/{self.dev.id}/").json()["active_profile"]
        live = self.c.get(f"/api/profiles/{games}/pages/?device={self.dev.id}").json()
        self.assertTrue(live["live"])
        self.assertEqual(len(live["pages"]), 2)

    def test_page_limit(self):
        for _ in range(Page.MAX_PER_DEVICE - 1):
            self.assertEqual(self.add(source="blank").status_code, 201)
        self.assertEqual(self.add(source="template", template="lol").status_code, 400)
        r = self.c.post("/api/pages/", {"device": self.dev.id, "name": "Eleven"}, format="json")
        self.assertEqual(r.status_code, 400)

    @override_settings(MEDIA_ROOT=MEDIA_TMP)
    def test_shared_picture_survives_clear(self):
        from django.core.files.base import ContentFile
        src = self.dev.pages.first().buttons.get()
        buf = io.BytesIO(); Image.new("RGBA", (8, 8), (255, 0, 0, 255)).save(buf, "PNG")
        src.icon_image.save("pic.png", ContentFile(buf.getvalue()))
        data = self.c.get(f"/api/pages/{self.dev.pages.first().id}/export/").json()
        copy = Page.objects.get(pk=self.add(source="clipboard", data=data).json()["id"]).buttons.get()
        self.assertEqual(copy.icon_image.name, src.icon_image.name)
        r = self.c.patch(f"/api/buttons/{src.id}/", {"clear_image": True}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(copy.icon_image.storage.exists(copy.icon_image.name))     # the copy still uses it
        r = self.c.patch(f"/api/buttons/{copy.id}/", {"clear_image": True}, format="json")
        self.assertFalse(copy.icon_image.storage.exists(copy.icon_image.name))


class HelpAndFirmwareTests(TestCase):
    def test_meta_reports_project_firmware(self):
        import re
        from django.conf import settings
        src = (settings.DECK_ROOT / "src" / "main.cpp").read_text(errors="ignore")
        want = re.search(r'#define\s+FW_VERSION\s+"([^"]+)"', src).group(1)
        self.assertEqual(APIClient().get("/api/meta/").json()["firmware_latest"], want)
        self.assertRegex(want, r"^\d+\.\d+\.\d+$", "FW_VERSION is MAJOR.MINOR.PATCH")

    def test_help_pictures_exist(self):
        from pathlib import Path
        page = (Path(__file__).parent / "templates" / "deck" / "index.html").read_text(encoding="utf-8")
        import re
        names = set(re.findall(r"fig\('([a-z]+)'", page))
        self.assertGreaterEqual(len(names), 8)
        for n in names:
            self.assertTrue((Path(__file__).parent / "static" / "deck" / "help" / f"{n}.png").exists(), n)

    def test_eink_theme_preview(self):
        from .icons import THEME_EINK, button_preview_png, page_bg_hex
        dev = Device.objects.create(name="Deck", theme=THEME_EINK)
        b = Button.objects.create(page=Page.objects.create(device=dev, name="P"), position=0, label="Go",
                                  color="#ff0000", action="keys", key="g")
        img = Image.open(io.BytesIO(button_preview_png(b))).convert("RGB")
        colours = {c for _, c in img.getcolors(1 << 16)}
        self.assertTrue(all(abs(r - g) < 8 and abs(g - b_) < 8 for r, g, b_ in colours))   # no colour at all
        self.assertEqual(page_bg_hex(THEME_EINK), "#ffffff")


class ServicesTests(TestCase):
    """Device tab: what the ESP32 runs, and what WiFi / Bluetooth are used for."""
    def setUp(self):
        self.c = APIClient()
        self.dev = Device.objects.create(name="Deck")

    def test_catalogue_matches_firmware_ids(self):
        import re
        from django.conf import settings
        from .services import SERVICES
        src = (settings.DECK_ROOT / "src" / "main.cpp").read_text(errors="ignore")
        fw_ids = re.findall(r'"([a-z_]+)"', re.search(r"SV_IDS\[SV_COUNT\] = \{(.*?)\};", src, re.S).group(1))
        self.assertEqual(sorted(fw_ids), sorted(s["id"] for s in SERVICES))
        self.assertTrue({"wifi", "ble"} <= {s["link"] for s in SERVICES})

    def test_live_numbers_are_merged(self):
        live = {"uptime_ms": 60000, "wifi": {"connected": True, "rssi": -50}, "ble": {"connected": False},
                "services": [{"id": "weather", "on": True, "n": 3, "ago_ms": 1000, "code": 200},
                             {"id": "ble_keys", "on": False, "n": 0}]}
        with mock.patch("deck.board.BoardClient._request", return_value=live):
            d = self.c.get(f"/api/devices/{self.dev.id}/services/").json()
        self.assertTrue(d["live"])
        by = {s["id"]: s for s in d["services"]}
        self.assertEqual((by["weather"]["runs"], by["weather"]["code"], by["weather"]["link_name"]), (3, 200, "WiFi"))
        self.assertEqual((by["ble_keys"]["on"], by["ble_keys"]["link_name"]), (False, "Bluetooth"))
        self.assertIsNone(by["touch"]["runs"])            # the deck did not report it

    def test_flash_test_plays_the_update_screens(self):
        with mock.patch("deck.board.BoardClient._request", return_value={"ok": True}) as req:
            r = self.c.post(f"/api/devices/{self.dev.id}/flash-test/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(req.call_args[0][:2], ("POST", "/api/flashtest"))

    def test_reset_network_calls_the_deck(self):
        with mock.patch("deck.board.BoardClient._request", return_value={"ok": True}) as req:
            r = self.c.post(f"/api/devices/{self.dev.id}/reset-network/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(req.call_args[0][:2], ("POST", "/api/network/reset"))

    def test_old_firmware_still_lists_services(self):
        from .board import BoardError
        with mock.patch("deck.board.BoardClient._request", side_effect=BoardError("board answered 404: nope")):
            d = self.c.get(f"/api/devices/{self.dev.id}/services/").json()
        self.assertFalse(d["live"])
        self.assertIn("older than 2.5", d["error"])
        self.assertGreater(len(d["services"]), 10)


class RenameTests(TestCase):
    def test_pages_copied_before_the_rename_still_paste(self):
        dev = Device.objects.create(name="Deck")
        r = APIClient().post(f"/api/devices/{dev.id}/add-page/", {"source": "clipboard", "data": {
            "cyd_page": 1, "page": {"name": "Old", "buttons": [{"position": 0, "label": "A", "action": "keys", "key": "a"}]}}},
            format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["name"], "Old")

    def test_new_defaults(self):
        d = Device.objects.create()
        self.assertEqual((d.name, d.host, d.api_key), ("NDeck", f"{conf.DECK_HOSTNAME}.local", conf.DECK_API_KEY))

    def test_no_secret_in_the_code(self):
        """The API key, Django's secret key and the setup password live only in .env."""
        import os
        from pathlib import Path
        root = Path(conf.DECK_ROOT)
        secrets_ = [os.environ[k] for k in ("DECK_API_KEY", "DJANGO_SECRET_KEY", "AP_PASSWORD", "WIFI_PASSWORD", "EMAIL_HOST_PASSWORD")
                    if len(os.environ.get(k, "")) >= 8]
        files = [p for d in ("src", "server/deck", "server/deckmanager", "tools", "companion")
                 for p in (root / d).rglob("*") if p.suffix in (".py", ".h", ".cpp", ".html", ".js", ".ini", ".bat")]
        files += [root / "platformio.ini", root / ".env.example", *root.glob("*.md"), *root.glob(".github/**/*.y*ml"),
                  *root.glob(".github/*.md")]
        app = root / "android-remote"                     # the Android app's own code (not node_modules)
        files += [*app.glob("*.[jt]s*"), *app.glob("src/**/*.ts*"), *app.glob("scripts/*.js")]
        for f in files:
            text = f.read_text(encoding="utf-8", errors="ignore")
            for secret in secrets_:
                self.assertFalse(secret in text, f"a secret from .env is written in {f.relative_to(root)}")


ASSISTANT_LINE = ('{"type":"assistant","timestamp":"%s","sessionId":"%s","requestId":"r%s",'
                  '"message":{"id":"m%s","model":"claude-opus-5-5","usage":{"input_tokens":10,"output_tokens":%d,'
                  '"cache_creation_input_tokens":100,"cache_read_input_tokens":1000}}}')


class ClaudeUsageTests(TestCase):
    def setUp(self):
        from . import claude_usage
        self.cu = claude_usage
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = mock.patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": self.tmp})
        self.env.start()
        self.addCleanup(self.env.stop)
        claude_usage._files.clear()
        claude_usage._cache.update(at=0.0, data=None)

    def write(self, rows):
        import os
        from datetime import datetime
        d = os.path.join(self.tmp, "projects", "p")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "s.jsonl"), "w", encoding="utf-8") as fh:
            for i, (dt, out) in enumerate(rows):
                utc = dt.astimezone().astimezone(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
                line = ASSISTANT_LINE % (utc, "s1", i, i, out)
                fh.write(line + "\n")
                if i == 0:
                    fh.write(line + "\n")              # the same reply split over two lines: counted once
            fh.write('{"type":"user","message":{"content":"hi"}}\n')
        return datetime

    def test_block_and_today_totals(self):
        from datetime import datetime, timedelta
        now = datetime.now().replace(second=0, microsecond=0)
        if now.hour < 1:
            now = now.replace(hour=1)
        self.write([(now - timedelta(minutes=30), 50), (now - timedelta(minutes=5), 20)])
        s = self.cu.summary(now)
        self.assertTrue(s["ok"])
        self.assertTrue(s["block"]["active"])
        self.assertEqual(s["block"]["replies"], 2)
        self.assertEqual(s["block"]["output"], 70)
        self.assertEqual(s["block"]["tokens"], 2 * 1110 + 70)
        self.assertEqual(s["model"], "Opus 5.5")
        self.assertEqual(s["today"]["sessions"], 1)
        start = (now - timedelta(minutes=30)).replace(minute=0)
        self.assertEqual(s["block"]["resets"], (start + timedelta(hours=5)).strftime("%H:%M"))

    def test_every_model_of_the_last_30_days(self):
        import os
        from datetime import datetime, timedelta, timezone as tz
        now = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
        d = os.path.join(self.tmp, "projects", "p")
        os.makedirs(d)
        with open(os.path.join(d, "s.jsonl"), "w", encoding="utf-8") as fh:
            for i, (days, model, out) in enumerate([(40, "claude-fable-5-1", 9), (29, "claude-sonnet-5-5", 5), (3, "claude-opus-5-5", 9_000_000),
                                                    (3, "claude-opus-5-5", 90), (0, "claude-opus-5-6", 1_000_000)]):
                utc = (now - timedelta(days=days, minutes=5)).astimezone(tz.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
                fh.write((ASSISTANT_LINE % (utc, "s1", i, i, out)).replace("claude-opus-5-5", model) + "\n")
        s = self.cu.summary(now)
        self.assertEqual([(m["name"], m["share"], m["replies"]) for m in s["models_30d"]],
                         [("Opus 5.5", 90, 2), ("Opus 5.6", 10, 1), ("Sonnet 5.5", 0, 1)])       # 40 days ago: not in it
        self.assertEqual([m["name"] for m in s["models"]], ["Opus 5.6"])                          # the deck: today's
        self.assertEqual(s["model"], "Opus 5.6")

    def test_old_block_is_not_active(self):
        from datetime import datetime, timedelta
        now = datetime.now()
        self.write([(now - timedelta(hours=6), 5)])
        s = self.cu.summary(now)
        self.assertFalse(s["block"]["active"])
        self.assertEqual(s["block"]["tokens"], 0)

    def test_no_claude_folder(self):
        self.assertFalse(self.cu.summary()["ok"])
        self.assertEqual(self.cu.board_summary()["ok"], 0)

    def test_board_endpoint_needs_key_or_this_pc(self):
        Device.objects.create(api_key="secret")
        c = APIClient()
        r = c.get("/api/board/claude/", HTTP_X_API_KEY="wrong", REMOTE_ADDR="10.0.0.9")
        self.assertEqual(r.status_code, 401)
        r = c.get("/api/board/claude/", HTTP_X_API_KEY="secret", REMOTE_ADDR="10.0.0.9")
        self.assertEqual(r.status_code, 200)
        self.assertLessEqual({"ok", "act", "bt", "bo", "bn", "bl", "br", "td", "to", "tn", "ts", "m", "last",
                              "dt", "dc", "wt", "wc", "mt", "mc", "gbt", "gdt", "gwt", "cm", "cf", "pl", "pu"}, set(r.json()))

    def test_idle_payload_carries_the_switch(self):
        dev = Device.objects.create(claude_on_idle=True)
        Page.objects.create(device=dev, name="Apps")
        config, _ = build_payload(dev)
        self.assertIs(config["idle"]["claude"], True)


class VersionTrackerTests(TestCase):
    def test_sightings_and_versions_endpoint(self):
        from .changelog import releases
        from .models import FirmwareSighting
        dev = Device.objects.create(last_status={"firmware": "2.8"})   # an old deck: two-part version
        FirmwareSighting.note(dev, "2.7")
        FirmwareSighting.note(dev, "2.8")
        FirmwareSighting.note(dev, "2.8.0")
        FirmwareSighting.note(dev, "")
        self.assertEqual(FirmwareSighting.objects.filter(device=dev).count(), 2)
        r = APIClient().get(f"/api/devices/{dev.id}/versions/")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["current"], "2.8.0")
        self.assertEqual(d["latest"], releases()[0]["version"])
        self.assertFalse(d["up_to_date"])
        by = {v["version"]: v for v in d["versions"]}
        self.assertTrue(by["2.8.0"]["on_deck"])
        self.assertIsNotNone(by["2.7.0"]["first_seen"])
        self.assertIsNone(by["3.0.0"]["first_seen"])
        self.assertTrue(by["3.0.0"]["sections"][0]["items"][0]["scope"])

    def test_changelog_has_the_firmware_version(self):
        from .changelog import entry
        from .views import firmware_latest
        self.assertIsNotNone(entry(firmware_latest()), "CHANGELOG.md has no entry for FW_VERSION")

    def test_one_version_everywhere(self):
        """The release bumps FW_VERSION, version.txt and the release-please manifest together."""
        import json
        from django.conf import settings
        from .views import firmware_latest
        root = settings.DECK_ROOT
        manifest = json.loads((root / ".release-please-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["."], firmware_latest())
        self.assertEqual((root / "version.txt").read_text(encoding="utf-8").strip(), firmware_latest())

    def test_readme_shows_the_firmware_and_manager_version(self):
        """README.md's version, firmware, NUI.os and Android app versions (updated by the release) match FW_VERSION."""
        import re
        from django.conf import settings
        from .views import firmware_latest
        lines = [l for l in (settings.DECK_ROOT / "README.md").read_text(encoding="utf-8").splitlines()
                 if "x-release-please-version" in l]
        self.assertEqual(len(lines), 7, "the version badge, and firmware, NUI.os and Android app: one badge and one table row each")
        for line in lines:
            self.assertEqual(re.findall(r"\d+\.\d+\.\d+", line), [firmware_latest()], line)


class ChangelogTests(TestCase):
    MD = """# Changelog

## [3.5.0](https://github.com/o/r/compare/v3.4.1...v3.5.0) (2026-12-20)


### ⚠ BREAKING CHANGES

* **manager:** profiles need a migration

### Features

* **firmware:** Matrix speed setting ([#14](https://github.com/o/r/issues/14)) ([abcdef1](https://github.com/o/r/commit/abcdef1234567))
* a change without scope ([1234567](https://github.com/o/r/commit/1234567890))


### Bug Fixes

* **ui:** chart labels no longer overlap, also when the window
  is very narrow ([9abcdef](https://github.com/o/r/commit/9abcdef))

## [3.4.1](https://github.com/o/r/compare/v3.4.0...v3.4.1) (2026-12-12)

### Bug Fixes

* **firmware:** fix a crash

## 3.4 (2026-12-10)

> A named release

### Features

* something new
"""

    def test_parse_release_please_format(self):
        from .changelog import parse
        r = parse(self.MD)
        self.assertEqual([x["version"] for x in r], ["3.5.0", "3.4.1", "3.4.0"])
        top = r[0]
        self.assertEqual(top["date"], "2026-12-20")
        self.assertEqual(top["url"], "https://github.com/o/r/compare/v3.4.1...v3.5.0")
        self.assertTrue(top["breaking"])
        self.assertEqual([s["kind"] for s in top["sections"]], ["breaking", "feat", "fix"])
        feat = top["sections"][1]["items"][0]
        self.assertEqual((feat["scope"], feat["text"], feat["sha"], feat["issue"]),
                         ("firmware", "Matrix speed setting", "abcdef1", 14))
        self.assertIsNone(top["sections"][1]["items"][1]["scope"])
        self.assertEqual(top["sections"][2]["items"][0]["text"],
                         "chart labels no longer overlap, also when the window is very narrow")
        self.assertEqual([x["bump"] for x in r], ["minor", "patch", None])
        self.assertEqual(r[2]["title"], "A named release")
        self.assertEqual(r[1]["changes"], ["fix a crash"])

    def test_normalize_and_bump(self):
        from .changelog import bump, normalize
        self.assertEqual(normalize("3.3"), "3.3.0")
        self.assertEqual(normalize("v3.3.1"), "3.3.1")
        self.assertEqual(normalize("4.0.0-rc.1"), "4.0.0-rc.1")
        self.assertIsNone(normalize(""))
        self.assertEqual(bump("4.0.0", "3.9.9"), "major")
        self.assertEqual(bump("3.4.0", "3.3.2"), "minor")
        self.assertEqual(bump("3.3.1", "3.3"), "patch")


class ClaudeViewTests(TestCase):
    def setUp(self):
        from . import claude_usage
        self.cu = claude_usage
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": self.tmp})
        env.start()
        self.addCleanup(env.stop)
        claude_usage._files.clear()
        claude_usage._cache.update(at=0.0, data=None)

    def write(self, rows):
        import os
        from datetime import timezone
        d = os.path.join(self.tmp, "projects", "p")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "s.jsonl"), "w", encoding="utf-8") as fh:
            for i, (dt, out) in enumerate(rows):
                utc = dt.astimezone().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
                fh.write(ASSISTANT_LINE % (utc, "s1", i, i, out) + "\n")

    def test_periods_change_and_gauges(self):
        from datetime import datetime, timedelta
        now = datetime(2026, 12, 9, 12, 0)                  # a Wednesday
        self.write([(now - timedelta(days=1, hours=2), 0),     # yesterday 10:00 (before the same time)
                    (now - timedelta(days=1) + timedelta(hours=3), 0),   # yesterday 15:00 (after it: not compared)
                    (now - timedelta(hours=1), 0), (now - timedelta(minutes=30), 0)])
        s = self.cu.summary(now)
        day = s["periods"]["day"]
        self.assertEqual(day["tokens"], 2 * 1110)
        self.assertEqual(day["prev"], 1110)
        self.assertEqual(day["change"], 100)
        self.assertIsNone(s["periods"]["month"]["change"])     # nothing last month
        self.assertTrue(s["block"]["active"])
        self.assertEqual(s["block"]["resets"], "16:00")         # block from 11:00
        self.assertEqual(s["block"]["time_pct"], 20)
        self.assertEqual(s["day"]["time_pct"], 50)
        self.assertEqual(s["day"]["peak"], 2 * 1110)            # yesterday's whole day
        self.assertTrue(s["week"]["active"])
        self.assertEqual(s["current_model"], {"id": "claude-opus-5-5", "name": "Opus 5.5", "family": "opus"})
        self.assertEqual(len(s["daily"]), 30)
        self.assertEqual(s["daily"][-1]["tokens"], 2 * 1110)

    def test_subscription_reads_only_the_plan(self):
        import json as j
        import os
        with open(os.path.join(self.tmp, ".credentials.json"), "w") as fh:
            j.dump({"claudeAiOauth": {"accessToken": "SECRET-A", "refreshToken": "SECRET-R",
                                      "subscriptionType": "max", "rateLimitTier": "default_claude_max_20x"}}, fh)
        with open(os.path.join(self.tmp, ".claude.json"), "w") as fh:
            j.dump({"oauthAccount": {"emailAddress": "someone@example.com", "billingType": "stripe_subscription",
                                     "subscriptionCreatedAt": "2026-01-02T00:00:00Z", "hasExtraUsageEnabled": True}}, fh)
        sub = self.cu.subscription()
        sub.pop("paid_until")
        self.assertEqual(sub, {"plan": "Max 20x", "status": "Active", "active": True, "billing": "Card",
                               "since": "2026-01-02", "extra_usage": True})
        from datetime import date
        self.assertEqual(self.cu.paid_until("2026-08-28", date(2026, 12, 7)), "2026-12-28")
        self.assertEqual(self.cu.paid_until("2026-08-28", date(2026, 12, 28)), "2027-01-28")
        self.assertEqual(self.cu.paid_until("2026-01-31", date(2027, 2, 3)), "2027-02-28")
        os.makedirs(os.path.join(self.tmp, "projects"))
        board = j.dumps(self.cu.board_summary())
        for secret in ("SECRET", "someone@"):
            self.assertNotIn(secret, board)
        self.assertIn('"pl": "Max 20x"', board)

    def test_show_claude_and_key_action(self):
        dev = Device.objects.create(host="10.0.0.9")
        with mock.patch.object(BoardClient, "_request", return_value={"result": "ok"}) as req:
            r = APIClient().post(f"/api/devices/{dev.id}/show-claude/")
        self.assertEqual(r.status_code, 200)
        req.assert_called_with("POST", "/api/claude")
        page = Page.objects.create(device=dev, name="Apps")
        b = Button.objects.create(page=page, position=0, label="Claude", action="claude")
        self.assertEqual(b.to_board()["type"], keymap.ACTION_TYPES["claude"])
        self.assertEqual(keymap.ACTION_TYPES["claude"], 10)


class HdThemeTests(TestCase):
    def test_vivid_keeps_colours_readable(self):
        from .icons import luma565, vivid565
        for c in (0x0000, 0xFFFF, 0x3C9F, 0xC0E3, 0x8410):
            self.assertTrue(70 <= luma565(vivid565(c)) <= 200, hex(c))
        self.assertEqual(vivid565(0x8410), vivid565(0x8410))          # grey stays grey-ish, stable

    def test_hd_preview_renders(self):
        from .icons import THEME_HD, button_preview_png
        dev = Device.objects.create(theme=THEME_HD)
        page = Page.objects.create(device=dev, name="Work")
        for kw in ({"icon_name": "save", "sublabel": "Ctrl+S"}, {}):
            b = Button.objects.create(page=page, position=len(kw), label="Save", key="s", ctrl=True, color="#3f6fd8", **kw)
            self.assertTrue(button_preview_png(b).startswith(b"\x89PNG"))
        self.assertEqual(dict(Device.THEMES)[THEME_HD], "HD")


class MatrixAndRestartTests(TestCase):
    def test_matrix_time_reaches_the_deck(self):
        dev = Device.objects.create(matrix_seconds=60)
        Page.objects.create(device=dev, name="Apps")
        config, _ = build_payload(dev)
        self.assertEqual((config["idle"]["matrix"], config["idle"]["mx"]), (True, 60))   # older firmware: the switch
        r = APIClient().patch(f"/api/devices/{dev.id}/", {"matrix_seconds": 0}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["matrix_seconds"], 0)
        config, _ = build_payload(Device.objects.get(pk=dev.pk))
        self.assertEqual((config["idle"]["matrix"], config["idle"]["mx"]), (False, 0))

    def test_only_the_offered_matrix_times(self):
        dev = Device.objects.create()
        for ok in (0, 30, 60, 180):
            self.assertEqual(APIClient().patch(f"/api/devices/{dev.id}/", {"matrix_seconds": ok}, format="json").status_code, 200)
        self.assertEqual(APIClient().patch(f"/api/devices/{dev.id}/", {"matrix_seconds": 45}, format="json").status_code, 400)

    def test_timeout_says_the_deck_restarted(self):
        import requests
        from .board import BoardError
        dev = Device.objects.create(host="10.0.0.9")
        info = mock.Mock()
        info.json.return_value = {"cpu": {"uptime_s": 12, "reset_reason": "power-on"}}
        with mock.patch("deck.board.requests.request", side_effect=requests.ReadTimeout("Read timed out")), \
                mock.patch("deck.board.requests.get", return_value=info):
            with self.assertRaises(BoardError) as e:
                BoardClient(dev).info()
        self.assertIn("restarted during the request", str(e.exception))
        self.assertIn("USB", str(e.exception))
        info.json.return_value = {"cpu": {"uptime_s": 5000}}
        with mock.patch("deck.board.requests.request", side_effect=requests.ReadTimeout("Read timed out")), \
                mock.patch("deck.board.requests.get", return_value=info):
            with self.assertRaises(BoardError) as e:
                BoardClient(dev).info()
        self.assertNotIn("restarted", str(e.exception))


class SymbolCatalogTests(TestCase):
    def test_groups_are_clean(self):
        from deck import stocks, symbols
        kinds = {k for k, _ in symbols.KINDS}
        names = [g for _, g, _ in symbols.GROUPS]
        self.assertEqual(len(names), len(set(names)))                  # one entry per group
        for kind, group, items in symbols.GROUPS:
            self.assertIn(kind, kinds)
            self.assertTrue(items, group)
            syms = [s for s, _ in items]
            self.assertEqual(len(syms), len(set(syms)), group)            # no symbol twice in a group
            for s, n in items:
                self.assertEqual(s, s.strip().upper(), s)                 # as markets.py looks them up
                self.assertTrue(n.strip(), s)
        self.assertEqual(stocks.CATALOG_NAMES["BTC-USD"], "Bitcoin")
        self.assertEqual(len(stocks.CATALOG), len(symbols.GROUPS))
