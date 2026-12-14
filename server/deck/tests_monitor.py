"""The resource monitor (deck/monitor.py): this PC's samples, the deck's numbers sent with its lock
check, what phones report, and what the panel (GET /api/monitor/) and the deck (GET /api/board/monitor/) read."""
from unittest import mock

from django.contrib.auth.models import User
from django.test import Client, TestCase

from . import monitor
from .models import Button, Device

PHONE = "192.168.1.50"


class Base(TestCase):
    def setUp(self):
        monitor.reset()
        self.addCleanup(monitor.reset)
        p = mock.patch("deck.lock.push")                 # a login pushes the lock to the deck: not here
        p.start()
        self.addCleanup(p.stop)


class ThisPC(Base):
    def test_a_sample_has_cpu_memory_and_network(self):
        row = monitor.sample_pc(1000.0)
        self.assertIsNotNone(row)
        t, cpu, ram, disk, up, down, bat = row
        self.assertEqual(t, 1000.0)
        self.assertTrue(0 <= cpu <= 100 and 0 < ram <= 100)
        self.assertEqual((up, down), (0.0, 0.0))          # the first sample has nothing to compare with
        snap = monitor.snapshot(300, now=1001.0)
        self.assertGreater(snap["pc"]["cores"], 0)
        self.assertGreater(snap["pc"]["ram_total"], 0)
        self.assertEqual(snap["pc"]["series"]["t"], [1000.0])

    def test_network_speed_is_the_change_between_two_samples(self):
        counters = [mock.Mock(bytes_sent=0, bytes_recv=0), mock.Mock(bytes_sent=10240, bytes_recv=30720)]
        with mock.patch("psutil.net_io_counters", side_effect=counters):
            monitor.sample_pc(100.0)
            row = monitor.sample_pc(110.0)
        self.assertEqual((row[4], row[5]), (1.0, 3.0))       # KB/s up, down

    def test_long_windows_are_averaged_down(self):
        rows = [(float(i), i % 2 * 100) for i in range(1000)]
        s = monitor._series(rows, [1], 0, ["cpu"])
        self.assertLessEqual(len(s["t"]), monitor.SERIES_MAX)
        self.assertTrue(all(35 <= v <= 65 for v in s["cpu"]))      # 0 and 100 averaged
        self.assertEqual(monitor._series(rows, [1], 990, ["cpu"])["t"][0], 990.0)   # only the window


class TheDeck(Base):
    def test_its_numbers_come_with_the_lock_check(self):
        monitor.note_deck(1, {"hp": "60000", "hs": "200000", "rs": "-55", "up": "300", "tc": "512",
                              "bt": "1", "fw": "8.6.1"}, now=50.0)
        d = monitor.snapshot(300, 1, now=53.0)["deck"]
        self.assertEqual(d["heap"], 70.0)                   # % in use
        self.assertEqual((d["rssi"], d["temp"], d["uptime"], d["ble"], d["age"]), (-55, 51.2, 300, True, 3))
        self.assertEqual(d["series"]["heap"], [70.0])

    def test_an_older_firmware_sends_nothing_and_breaks_nothing(self):
        monitor.note_deck(1, {"fw": "8.6.1"})
        self.assertIsNone(monitor.snapshot(300, 1)["deck"])

    def test_wrong_numbers_are_dropped(self):
        monitor.note_deck(1, {"hp": "5", "hs": "10", "rs": "40", "tc": "x"}, now=1.0)
        d = monitor.snapshot(300, 1, now=2.0)["deck"]
        self.assertEqual(d["heap"], 50.0)
        self.assertIsNone(d["rssi"])
        self.assertIsNone(d["temp"])

    def test_another_deck_is_not_mixed_in(self):
        monitor.note_deck(1, {"hp": "5", "hs": "10"})
        self.assertIsNone(monitor.snapshot(300, 2)["deck"])


class Phones(Base):
    def test_a_phone_report(self):
        self.assertTrue(monitor.note_phone("a1", {"battery": 0.42, "charging": True, "type": "wifi",
                                                  "rtt": 50, "name": "Pixel"}, "erich", now=10.0))
        p = monitor.snapshot(300, now=20.0)["phones"][0]
        self.assertEqual((p["battery"], p["charging"], p["type"], p["name"], p["away"]), (42, True, "wifi", "Pixel", False))
        self.assertFalse(monitor.note_phone("", {}))

    def test_a_silent_phone_is_away_then_the_oldest_makes_room(self):
        monitor.note_phone("old", {"battery": 0.9}, now=0.0)
        self.assertTrue(monitor.snapshot(300, now=monitor.PHONE_GONE_S + 1)["phones"][0]["away"])
        for i in range(monitor.MAX_PHONES):
            monitor.note_phone(f"p{i}", {}, now=10.0 + i)
        ids = [p["id"] for p in monitor.snapshot(300, now=20.0)["phones"]]
        self.assertEqual(len(ids), monitor.MAX_PHONES)
        self.assertNotIn("old", ids)


class DeckView(Base):
    def test_short_keys_and_60_points_over_the_window(self):
        for i in range(70):
            monitor.sample_pc(100.0 + i * 3)
        b = monitor.board(now=310.0)
        self.assertEqual((b["ok"], b["win"]), (1, 300))
        self.assertEqual(len(b["h"]), 60)
        self.assertEqual(len(b["m"]), 60)
        self.assertTrue(all(isinstance(v, int) for v in b["h"] + b["m"]))
        self.assertEqual(b["p"], -2)                         # no phone

    def test_5_min_30_min_or_1_h_with_gaps_where_nothing_was_sampled(self):
        rows = [(t, 50.0) for t in range(1000, 1600, 3)]    # 10 minutes of samples, then nothing
        h = monitor._buckets(rows, 1, 0, 3600)               # an hour from t=0: slices of 60 s
        self.assertEqual(h[16:28], [50] * 11 + [-1])
        self.assertEqual(h[0], -1)
        monitor.sample_pc(5000.0)
        self.assertEqual(monitor.board(1800, now=5001.0)["win"], 1800)
        self.assertEqual(monitor.board(999, now=5001.0)["win"], 300)     # anything else: 5 min

    def test_the_phone_shown_is_the_last_one_heard(self):
        monitor.note_phone("a", {"battery": 0.2}, now=100.0)
        monitor.note_phone("b", {"battery": 0.8, "charging": True, "name": "Tab"}, now=110.0)
        b = monitor.board(now=115.0)
        self.assertEqual((b["p"], b["pc"], b["pm"], b["pa"]), (80, 1, "Tab", 5))
        self.assertEqual(monitor.board(now=110.0 + monitor.PHONE_GONE_S + 1)["p"], -2)


class DeckViewSources(Base):
    def test_the_deck_and_the_phone_series_for_the_deck_s_own_buttons(self):
        for i in range(20):
            t = 1000.0 + i * 15
            monitor.note_deck(7, {"hp": "50000", "hs": "200000", "rs": "-60"}, now=t)
        monitor.note_phone("a", {"battery": 0.5, "downlink": 2.35, "rtt": 80, "memory": 4, "type": "wifi"}, now=1290.0)
        monitor.sample_pc(1295.0)
        b = monitor.board(300, 7, now=1300.0)
        self.assertEqual(len(b["dh"]), 60)
        self.assertIn(75, b["dh"])                              # 75 % of the memory in use
        self.assertIn(80, b["dq"])                              # -60 dBm: 80 % quality
        self.assertEqual((b["p"], b["pl"], b["pt"], b["pg"], b["pn"]), (50, 24, 80, 4, "wifi"))
        self.assertIn(50, b["pb"])
        self.assertEqual(monitor.board(300, 99, now=1300.0)["dh"], [-1] * 60)   # another deck: nothing

    def test_wifi_quality(self):
        self.assertEqual([monitor.wifi_quality(r) for r in (-30, -50, -75, -100, -110, None)], [100, 100, 50, 0, 0, None])


class Api(Base):
    def setUp(self):
        super().setUp()
        self.dev = Device.objects.create(name="NDeck", api_key="k" * 20)
        self.user = User.objects.create_user("u", password="pw")
        self.c = Client()
        self.c.force_login(self.user)

    def test_the_lock_check_records_the_deck(self):
        deck = Client(HTTP_X_API_KEY=self.dev.api_key)
        self.assertEqual(deck.get("/api/board/lock/?hp=1000&hs=4000&rs=-60&tc=400&bt=0").status_code, 200)
        r = self.c.get(f"/api/monitor/?device={self.dev.pk}&window=99999").json()
        self.assertEqual(r["window"], 3600)
        self.assertEqual((r["deck"]["heap"], r["deck"]["rssi"], r["deck"]["temp"]), (75.0, -60, 40.0))
        self.assertIsNotNone(r["pc"])

    def test_the_deck_view_needs_the_api_key(self):
        self.assertEqual(Client(REMOTE_ADDR=PHONE).get("/api/board/monitor/").status_code, 401)
        r = Client(REMOTE_ADDR=PHONE, HTTP_X_API_KEY=self.dev.api_key).get("/api/board/monitor/?w=3600")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["win"], 3600)
        Client(REMOTE_ADDR=PHONE, HTTP_X_API_KEY=self.dev.api_key).get("/api/board/monitor/?hp=1000&hs=4000&rs=-50")
        self.assertEqual(monitor.snapshot(300, self.dev.pk)["deck"]["heap"], 75.0)   # the view's own numbers

    def test_the_panel_needs_a_login(self):
        self.assertEqual(Client().get("/api/monitor/").status_code, 401)

    def test_a_phone_reports_from_the_network(self):
        phone = Client(REMOTE_ADDR=PHONE)
        phone.force_login(self.user)
        r = phone.post("/api/remote/monitor/", {"id": "x1", "battery": 0.5, "type": "cellular"},
                       content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["every"], monitor.PHONE_EVERY_S)
        self.assertEqual(self.c.get("/api/monitor/").json()["phones"][0]["battery"], 50)
        self.assertEqual(phone.post("/api/remote/monitor/", {}, content_type="application/json").status_code, 400)

    def test_show_on_the_deck(self):
        from .board import BoardClient
        with mock.patch.object(BoardClient, "_request", return_value={"result": "ok"}) as req:
            r = self.c.post(f"/api/devices/{self.dev.pk}/show-monitor/")
        self.assertEqual(r.status_code, 200, r.content)
        req.assert_called_with("POST", "/api/monitor")

    def test_a_key_can_open_it(self):
        self.assertIn("monitor", dict(Button.ACTIONS))
        from .keymap import ACTION_TYPES
        self.assertEqual(ACTION_TYPES["monitor"], 13)
