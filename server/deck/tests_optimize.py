"""Optimize: up to 4 chosen pages, compact config, icons in one compressed upload, an unchanged
config not sent again, E-ink only, and the switch on the deck (Settings > Optimize)."""
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .board import (BUTTON_DEFAULTS, BoardClient, BoardError, build_payload, compact, config_hash,
                    icon_bundle, packbits)
from .icons import THEME_EINK
from .models import Button, Device, OptimizedPage, Page

_no_login = override_settings(DECK_REQUIRE_LOGIN=False)
_no_push = mock.patch("deck.lock.push")


def setUpModule():
    _no_login.enable()
    _no_push.start()


def tearDownModule():
    _no_login.disable()
    _no_push.stop()


def unpackbits(data, size):
    """The deck's decoder (ibFeed in src/main.cpp), for one icon."""
    out, i = bytearray(), 0
    while len(out) < size:
        n = data[i]
        i += 1
        if n < 128:
            out += data[i:i + n + 1]
            i += n + 1
        elif n > 128:
            out += bytes([data[i]]) * (257 - n)
            i += 1
    return bytes(out), i


def unbundle(blob):
    assert blob[:4] == b"NIB1"
    i, icons = 4, {}
    while i < len(blob):
        n = blob[i]
        name = blob[i + 1:i + 1 + n].decode()
        size = int.from_bytes(blob[i + 1 + n:i + 5 + n], "little")
        data, used = unpackbits(blob[i + 5 + n:], size)
        icons[name] = data
        i += 5 + n + used
    return icons


class OptimizeBase(TestCase):
    def setUp(self):
        self.dev = Device.objects.create(host="deck.test", theme=1)
        self.pages = []
        for k in range(6):
            p = Page.objects.create(device=self.dev, name=f"P{k}", order=k)
            Button.objects.create(page=p, position=0, label=f"K{k}", action="media", media="VOLUME_UP",
                                  icon_name="volume_up" if k % 2 else "volume_off")
            self.pages.append(p)
        self.c = APIClient()

    def choose(self, *idx):
        for n, k in enumerate(idx):
            OptimizedPage.objects.create(page=self.pages[k], order=n)

    def turn_on(self):
        self.dev.optimize = True
        self.dev.save()


class PackTests(TestCase):
    def test_packbits_round_trips(self):
        samples = [b"", b"a", b"ab", b"aaa", b"\x00" * 1000, bytes(range(256)) * 3,
                   b"ab" * 70 + b"\x00" * 200 + b"xyz" + b"\xff" * 129]
        for raw in samples:
            data, used = unpackbits(packbits(raw), len(raw))
            self.assertEqual(data, raw)
            self.assertEqual(used, len(packbits(raw)))

    def test_bundle_holds_every_icon_smaller(self):
        from .icons import ICON_FILE_SIZE, encode_mono, material_alpha
        icons = {f"i{n}.ic": encode_mono(material_alpha(name, ICON_FILE_SIZE))
                 for n, name in enumerate(["volume_up", "home", "mail"])}
        blob = icon_bundle(icons)
        self.assertEqual(unbundle(blob), icons)
        self.assertLess(len(blob), sum(map(len, icons.values())) * 0.6)   # see-through pixels pack well


class PayloadTests(OptimizeBase):
    def test_off_sends_every_page_in_its_theme(self):
        cfg, _ = build_payload(self.dev)
        self.assertEqual(len(cfg["pages"]), 6)
        self.assertEqual(cfg["theme"], 1)
        self.assertNotIn("opt", cfg)

    def test_on_sends_the_chosen_pages_in_list_order_in_eink(self):
        self.choose(3, 1)
        self.turn_on()
        cfg, icons = build_payload(self.dev)
        self.assertEqual([p["name"] for p in cfg["pages"]], ["P3", "P1"])
        self.assertEqual((cfg["theme"], cfg["opt"]), (THEME_EINK, True))
        self.assertEqual(len(icons), 1)                      # both pages use volume_up

    def test_on_with_an_empty_list_sends_the_first_four(self):
        self.turn_on()
        cfg, _ = build_payload(self.dev)
        self.assertEqual([p["name"] for p in cfg["pages"]], ["P0", "P1", "P2", "P3"])

    def test_compact_leaves_out_what_the_deck_defaults(self):
        cfg, _ = build_payload(self.dev)
        small = compact(cfg)
        b = small["pages"][0]["buttons"]
        self.assertEqual(len(b), 1)                          # the 11 empty keys after it are gone
        self.assertNotIn("sub", b[0])
        for k, v in b[0].items():
            self.assertFalse(k in BUTTON_DEFAULTS and v == BUTTON_DEFAULTS[k], k)
        self.assertEqual(b[0]["label"], "K0")
        self.assertEqual(small["idle"], cfg["idle"])

    def test_hash_ignores_the_lock_state(self):
        cfg, _ = build_payload(self.dev)
        self.assertEqual(config_hash(cfg), config_hash({**cfg, "lock": {"l": 0, "u": "x"}}))
        self.assertNotEqual(config_hash(cfg), config_hash({**cfg, "theme": 3}))


class SyncTests(OptimizeBase):
    def sync(self, listing):
        calls = []

        def fake(method, path, headers=None, timeout=None, **kw):
            calls.append((method, path, kw))
            if path == "/api/icons" and method == "GET":
                return listing
            if path == "/api/icons/bundle" and listing.get("no_bundle"):
                raise BoardError("board answered 404: not found")
            return {}
        with mock.patch.object(BoardClient, "_request", side_effect=fake), \
                mock.patch("deck.board.reachable", return_value=True):
            r = BoardClient(self.dev).sync()
        return r, calls

    def test_new_icons_go_in_one_bundle(self):
        self.choose(0, 1)
        self.turn_on()
        r, calls = self.sync({"icons": []})
        paths = [(m, p) for m, p, _ in calls]
        self.assertIn(("POST", "/api/icons/bundle"), paths)
        self.assertNotIn(("POST", "/api/icons"), paths)
        blob = next(kw for m, p, kw in calls if p == "/api/icons/bundle")["files"]["file"][1]
        _, icons = build_payload(self.dev)
        self.assertEqual(unbundle(blob), icons)
        self.assertTrue(r["optimize"]["icons_bundled"])
        self.assertEqual(r["icon_bytes"], len(blob))
        self.assertIn(("POST", "/api/config/upload"), paths)

    def test_older_firmware_gets_the_icons_one_by_one(self):
        self.choose(0, 1)
        self.turn_on()
        r, calls = self.sync({"icons": [], "no_bundle": True})
        self.assertEqual(sum(1 for m, p, _ in calls if (m, p) == ("POST", "/api/icons")), 2)
        self.assertFalse(r["optimize"]["icons_bundled"])

    def test_a_config_the_deck_has_is_not_sent_again(self):
        self.choose(0)
        self.turn_on()
        import json
        _, icons = build_payload(self.dev)
        r, calls = self.sync({"icons": list(icons)})              # the deck stores the "h" it was sent
        sent = next(kw for m, p, kw in calls if p == "/api/config/upload")["files"]["file"][1]
        h = json.loads(sent.splitlines()[0])["h"]
        r, calls = self.sync({"icons": list(icons), "cfg": h})
        self.assertNotIn("/api/config/upload", [p for _, p, _ in calls])
        self.assertTrue(r["optimize"]["config_skipped"])
        r, calls = self.sync({"icons": list(icons), "cfg": "something-else"})
        self.assertIn("/api/config/upload", [p for _, p, _ in calls])

    def test_off_is_the_usual_sync(self):
        r, calls = self.sync({"icons": [], "cfg": ""})
        self.assertEqual(sum(1 for m, p, _ in calls if (m, p) == ("POST", "/api/icons")), 2)
        self.assertNotIn("optimize", r)
        sent = next(kw for m, p, kw in calls if p == "/api/config/upload")["files"]["file"][1]
        self.assertNotIn(b'"h":', sent)

    def test_page_numbers_follow_the_deck(self):
        self.choose(3, 1)
        self.turn_on()
        with mock.patch.object(BoardClient, "_request", return_value={}) as req:
            BoardClient(self.dev).show_page(1)
            self.assertEqual(req.call_args.kwargs["data"], {"index": 1})
            BoardClient(self.dev).press(3, 0)
            self.assertEqual(req.call_args.kwargs["data"], {"page": 0, "index": 0})
            with self.assertRaisesRegex(BoardError, "not on the deck"):
                BoardClient(self.dev).show_page(2)


class ApiTests(OptimizeBase):
    def url(self, pk=""):
        return f"/api/optimize-pages/{pk}/" if pk else "/api/optimize-pages/"

    def test_crud(self):
        ids = [self.c.post(self.url(), {"page": self.pages[k].id}, format="json").json()["id"] for k in (2, 0, 5)]
        listed = self.c.get(self.url(), {"device": self.dev.id}).json()
        self.assertEqual([o["name"] for o in listed], ["P2", "P0", "P5"])
        self.assertEqual([o["order"] for o in listed], [0, 1, 2])
        self.c.patch(self.url(ids[2]), {"order": 0}, format="json")                 # move to the top
        self.assertEqual([o["name"] for o in self.c.get(self.url(), {"device": self.dev.id}).json()],
                         ["P5", "P2", "P0"])
        r = self.c.patch(self.url(ids[1]), {"page": self.pages[3].id}, format="json")  # another page there
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.c.delete(self.url(ids[0])).status_code, 204)
        listed = self.c.get(self.url(), {"device": self.dev.id}).json()
        self.assertEqual([(o["name"], o["order"]) for o in listed], [("P5", 0), ("P3", 1)])

    def test_at_most_four_and_no_twice(self):
        for k in range(4):
            self.assertEqual(self.c.post(self.url(), {"page": self.pages[k].id}, format="json").status_code, 201)
        r = self.c.post(self.url(), {"page": self.pages[4].id}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("at most 4", str(r.json()))
        OptimizedPage.objects.filter(page=self.pages[3]).delete()
        r = self.c.post(self.url(), {"page": self.pages[0].id}, format="json")
        self.assertIn("already in the list", str(r.json()))

    def test_turning_it_on_needs_a_chosen_page(self):
        r = self.c.patch(f"/api/devices/{self.dev.id}/", {"optimize": True}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("choose the pages", str(r.json()))
        self.choose(1)
        r = self.c.patch(f"/api/devices/{self.dev.id}/", {"optimize": True}, format="json")
        self.assertTrue(r.json()["optimize"])

    def test_the_last_page_stays_while_it_is_on(self):
        self.choose(1)
        self.turn_on()
        item = OptimizedPage.objects.get()
        self.assertEqual(self.c.delete(self.url(item.id)).status_code, 400)
        self.dev.optimize = False
        self.dev.save()
        self.assertEqual(self.c.delete(self.url(item.id)).status_code, 204)

    def test_phone_remote_lists_only_the_deck_pages(self):
        self.choose(5, 2)
        self.turn_on()
        state = self.c.get("/api/remote/").json()
        self.assertEqual([(p["index"], p["name"]) for p in state["pages"]], [(2, "P2"), (5, "P5")])
        self.assertEqual(state["device"]["theme"], THEME_EINK)


class DeckSwitchTests(OptimizeBase):
    """Settings > Optimize on the deck: POST /api/board/optimize/?on=1 with the deck's key."""

    def post(self, on, key=None):
        with mock.patch("deck.views._sync_later") as later:
            r = self.c.post(f"/api/board/optimize/?on={on}", HTTP_X_API_KEY=key or self.dev.api_key,
                            REMOTE_ADDR="192.168.1.50")
        return r, later

    def test_needs_the_key(self):
        r, later = self.post(1, key="wrong")
        self.assertEqual(r.status_code, 401)
        later.assert_not_called()

    def test_needs_a_chosen_page(self):
        r, later = self.post(1)
        self.assertEqual(r.status_code, 409)
        self.dev.refresh_from_db()
        self.assertFalse(self.dev.optimize)

    def test_on_and_off_save_and_sync(self):
        self.choose(0)
        r, later = self.post(1)
        self.assertEqual(r.status_code, 200)
        self.dev.refresh_from_db()
        self.assertTrue(self.dev.optimize)
        later.assert_called_once()
        r, later = self.post(0)
        self.dev.refresh_from_db()
        self.assertFalse(self.dev.optimize)
        later.assert_called_once()
