"""The deck's own screens in the Android app (remote_deck.py): what they get, and who may ask."""
from unittest import mock

from django.contrib.sessions.models import Session
from django.test import Client

from . import monitor
from .board import BoardError
from .models import OptimizedPage, Page
from .tests_app import AppTestCase

INFO = {"firmware": "10.1.0", "cpu": {"model": "ESP32-D0WD-V3", "mhz": 240, "cores": 2, "uptime_s": 60},
        "memory": {"heap_total": 300000, "heap_free": 100000}, "storage": {"flash_size": 4194304},
        "sd": {"present": True}, "wifi": {"connected": True, "ssid": "HomeNet", "rssi": -50, "ip": "192.168.1.9"},
        "bluetooth": {"connected": True, "paired": 1},
        "deck": {"brightness": 70, "rotation": 0, "pages": 1, "pc_url": "http://192.168.1.10:8000"}}
TRACK = {"title": "Song", "artist": "Ana", "album": "One", "app": "Spotify", "src": "spotify", "playing": True,
         "art": "", "position": 12.5, "duration": 200, "app_id": "x"}
GETS = ("deck/", "clock/", "map.png", "wallpaper/clock.png", "claude/", "monitor/", "player/")


class RemoteDeckTests(AppTestCase):
    def setUp(self):
        super().setUp()
        monitor.reset()
        self.addCleanup(monitor.reset)
        for target, value in (("deck.nowplaying.now_playing", None), ("deck.views._sync_later", None)):
            p = mock.patch(target, return_value=value)
            m = p.start()
            self.addCleanup(p.stop)
        self.sync = m
        self.pc = Client()
        self.pc.force_login(self.user)                   # someone is logged in on NUI.os: the deck is unlocked
        self.key = self.token()

    def ask(self, path):
        return self.get("/api/remote/" + path, self.key)

    def send(self, path, body):
        return self.post("/api/remote/" + path, self.key, body)

    # ---- who may ask ----
    def test_without_a_sign_in_nothing_opens(self):
        for path in GETS:
            self.assertEqual(self.app.get("/api/remote/" + path).status_code, 401, path)

    def test_a_locked_deck_shows_nothing_and_takes_no_change(self):
        Session.objects.all().delete()
        for path in GETS:
            self.assertEqual(self.ask(path).status_code, 423, path)
        with mock.patch("deck.board.BoardClient._request") as req:
            for path, body in (("show/", {"screen": "clock"}), ("rotate/", {"value": 180}), ("settings/", {"theme": 2})):
                self.assertEqual(self.send(path, body).status_code, 423, path)
        req.assert_not_called()
        self.sync.assert_not_called()

    def test_vault_trading_and_prompts_stay_closed_to_the_app(self):
        for path in ("/api/vault/", "/api/trading/", "/api/prompts/", "/api/stocks/candles/"):
            self.assertIn(self.get(path, self.key).status_code, (401, 403), path)

    # ---- the deck's figures ----
    def test_the_decks_figures_come_without_the_wifis_name(self):
        with mock.patch("deck.board.BoardClient._request", return_value=INFO) as req:
            r = self.ask("deck/")
            self.ask("deck/")
        self.assertEqual(req.call_count, 1)              # the second phone look is answered from the cache
        d = r.json()
        self.assertEqual((d["online"], d["firmware"], d["deck"]["brightness"], d["wifi"]["rssi"]), (True, "10.1.0", 70, -50))
        for secret in ("HomeNet", "ssid", "deck-key", "pc_url"):
            self.assertNotIn(secret, r.content.decode())

    def test_a_deck_that_is_off_shows_what_it_said_last(self):
        self.dev.last_status = INFO
        self.dev.save()
        with mock.patch("deck.board.BoardClient._request", side_effect=BoardError("cannot reach")):
            d = self.ask("deck/").json()
        self.assertEqual((d["online"], d["firmware"]), (False, "10.1.0"))

    def test_the_bar_says_what_the_deck_said(self):
        monitor.note_deck(self.dev.pk, {"hp": "100", "hs": "200", "rs": "-60", "bt": "1"})
        s = self.ask("").json()
        self.assertEqual((s["bar"]["bt"], s["bar"]["rssi"], s["bar"]["sd"], s["bar"]["music"]), (True, -60, False, False))
        self.assertEqual((s["device"]["icons_only"], s["device"]["idle_minutes"]), (False, 5))

    # ---- the screens ----
    def test_the_clock_without_a_city(self):
        c = self.ask("clock/").json()
        self.assertEqual((c["located"], c["weather"], c["stocks"], c["wallpaper"]), (False, None, [], ""))

    def test_the_clocks_weather_and_four_days(self):
        self.dev.latitude, self.dev.longitude, self.dev.weather_city = 48.85, 2.35, "Paris, France"
        self.dev.save()
        days = [{"t": 86400 * i, "code": 3, "hi": 20 + i, "lo": 10} for i in range(10)]
        f = {"offset": 3600, "current": {"temp": 18.4, "feels": 17, "hum": 60, "wind": 9, "code": 0, "day": 1}, "daily": days}
        with mock.patch("deck.weather.forecast", return_value=f):
            c = self.ask("clock/").json()
        self.assertEqual((c["city"], c["weather"]["temp"], len(c["weather"]["days"])), ("Paris", 18.4, 4))
        self.assertEqual(c["weather"]["days"][1], {"t": 90000, "code": 3, "hi": 21, "lo": 10})

    def test_the_position_only_when_the_clock_shows_it(self):
        with mock.patch("deck.geo.state", return_value={"lat": 48.85, "lon": 2.35, "ver": 7, "acc": 10}):
            self.assertEqual(self.ask("clock/").json()["position"], {"lat": 48.85, "lon": 2.35, "map": 7})
            self.dev.show_position = False
            self.dev.save()
            self.assertIsNone(self.ask("clock/").json()["position"])
            self.assertEqual(self.ask("map.png").status_code, 404)

    def test_the_player(self):
        self.assertEqual(self.ask("player/").json(), {"ok": False})
        with mock.patch("deck.nowplaying.now_playing", return_value=TRACK):
            p = self.ask("player/").json()
        self.assertEqual((p["title"], p["src"], p["position"], p["tint"]), ("Song", "spotify", 12.5, None))

    def test_the_monitor_has_this_pc_and_the_deck(self):
        monitor.note_deck(self.dev.pk, {"hp": "50", "hs": "200", "rs": "-60", "tc": "455", "fs": "30", "bt": "0"})
        with mock.patch("deck.monitor.sample_pc"):
            m = self.ask("monitor/?w=1800").json()
        self.assertEqual((m["win"], m["deck"]["heap"], m["deck"]["wifi"], m["deck"]["temp"]), (1800, 75, 80, 45.5))
        self.assertEqual(len(m["dh"]), 60)

    # ---- changes ----
    def test_show_opens_a_screen_on_the_deck(self):
        with mock.patch("deck.board.BoardClient._request", return_value={}) as req:
            self.assertEqual(self.send("show/", {"screen": "monitor"}).status_code, 200)
            self.assertEqual(req.call_args[0][:2], ("POST", "/api/monitor"))
            self.assertEqual(self.send("show/", {"screen": "markets"}).status_code, 400)
            self.assertEqual(req.call_count, 1)

    def test_rotate(self):
        with mock.patch("deck.board.BoardClient._request", return_value={}) as req:
            self.assertEqual(self.send("rotate/", {"value": 180}).status_code, 200)
            self.assertEqual(self.send("rotate/", {"value": 90}).status_code, 400)
        self.assertEqual(req.call_count, 1)
        with mock.patch("deck.board.BoardClient._request", side_effect=BoardError("board answered 404: not found")):
            self.assertEqual(self.send("rotate/", {"value": 0}).status_code, 409)

    def test_theme_and_labels_are_kept_and_synced(self):
        self.assertEqual(self.send("settings/", {"theme": 5}).status_code, 200)
        self.assertEqual(self.send("settings/", {"icons_only": True}).status_code, 200)
        self.dev.refresh_from_db()
        self.assertEqual((self.dev.theme, self.dev.icons_only), (5, True))
        self.assertEqual(self.sync.call_count, 2)
        self.send("settings/", {"theme": 5})                              # the same again: no sync
        self.assertEqual(self.sync.call_count, 2)
        for bad in ({"theme": 6}, {"theme": True}, {"theme": "1"}, {"icons_only": 1}, {}, {"api_key": "x"}):
            self.assertEqual(self.send("settings/", bad).status_code, 400, bad)

    def test_optimize_needs_its_pages_and_allows_e_ink_only(self):
        self.assertEqual(self.send("settings/", {"optimize": True}).status_code, 409)
        OptimizedPage.objects.create(page=Page.objects.get())
        self.assertEqual(self.send("settings/", {"optimize": True}).status_code, 200)
        self.assertEqual(self.send("settings/", {"theme": 1}).status_code, 409)
        self.assertEqual(self.ask("").json()["device"]["theme"], 4)
