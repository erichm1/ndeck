"""The photo library of the standby screen (photos.py): sizes, what the deck is told, its downloads."""
import io
import random
import shutil
import tempfile
from unittest import mock

from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.test import override_settings
from PIL import Image
from rest_framework.test import APIClient

from . import photos
from .board import BoardClient, build_payload
from .models import Button, Device, Page, Photo
from .tests_app import AppTestCase


def picture(w=900, h=600, color=None, noise=False, exif=None, fmt="JPEG"):
    if noise:                                            # the worst picture to compress
        img = Image.frombytes("RGB", (w, h), random.Random(1).randbytes(w * h * 3))
    else:
        img = Image.new("RGB", (w, h), color or (200, 90, 40))
    buf = io.BytesIO()
    img.save(buf, fmt, **({"exif": exif} if exif else {}))
    buf.name = "photo." + fmt.lower()
    buf.seek(0)
    return buf


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])     # quick sign-ins
class PhotoCase(AppTestCase):
    def setUp(self):
        super().setUp()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        o = override_settings(MEDIA_ROOT=media)
        o.enable()
        self.addCleanup(o.disable)
        cache.clear()
        self.addCleanup(cache.clear)
        self.pc = APIClient()
        self.pc.force_login(self.user)
        self.dev = Device.objects.first()
        self.key = self.dev.api_key

    def add(self, name="Beach", **kw):
        r = self.pc.post("/api/photos/", {"name": name, "image": picture(**kw)}, format="multipart")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def turn_on(self, mode=1, seconds=30):
        r = self.pc.patch(f"/api/devices/{self.dev.pk}/", {"photos_mode": mode, "photo_seconds": seconds}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.dev.refresh_from_db()


class PhotoFileTests(PhotoCase):
    def test_every_photo_is_a_small_jpeg_the_decks_decoder_reads(self):
        """Even noise fits. The decoder in the ESP32's ROM: baseline (SOF0), 3 components, 4:2:0."""
        for kw in ({}, {"noise": True}, {"w": 600, "h": 1200}, {"w": 40, "h": 30, "fmt": "PNG"}):
            fid, data = photos.deck_file(Photo.objects.get(pk=self.add(**kw)["id"]))
            self.assertLessEqual(len(data), photos.MAX_BYTES)
            self.assertRegex(fid, r"^p[0-9a-f]{12}$")            # 13 characters: char id[14] on the deck
            img = Image.open(io.BytesIO(data))
            self.assertEqual((img.format, img.size, img.mode), ("JPEG", (320, 240), "RGB"))
            self.assertNotIn("progressive", img.info)
            self.assertEqual([c[1:3] for c in img.layer], [(2, 2), (1, 1), (1, 1)])

    def test_the_place_a_photo_was_taken_in_never_reaches_the_deck(self):
        exif = Image.Exif()
        exif[0x010E] = "at home"
        exif.get_ifd(0x8825)[1] = "N"
        data = photos.deck_file(Photo.objects.get(pk=self.add(exif=exif)["id"]))[1]
        self.assertEqual(dict(Image.open(io.BytesIO(data)).getexif()), {})
        self.assertNotIn(b"at home", data)

    def test_a_file_that_is_no_picture_is_refused(self):
        f = io.BytesIO(b"not a picture")
        f.name = "x.jpg"
        self.assertEqual(self.pc.post("/api/photos/", {"name": "x", "image": f}, format="multipart").status_code, 400)


class PhotoLibraryTests(PhotoCase):
    def test_add_edit_order_and_delete(self):
        a, b = self.add("A"), self.add("B", color=(0, 0, 250))
        self.assertEqual([p["name"] for p in self.pc.get("/api/photos/").json()], ["A", "B"])
        self.assertTrue(a["on_deck"] and b["on_deck"])
        r = self.pc.post("/api/photos/order/", {"ids": [b["id"], a["id"]]}, format="json")
        self.assertEqual([p["name"] for p in r.json()], ["B", "A"])
        r = self.pc.patch(f"/api/photos/{a['id']}/", {"fit": "contain", "position": "top"}, format="json")
        self.assertEqual((r.json()["fit"], r.json()["position"]), ("contain", "top"))
        self.assertNotEqual(r.json()["preview_url"], a["preview_url"])           # the browser loads the new one
        jpg = self.pc.get(r.json()["preview_url"])
        self.assertEqual(jpg["Content-Type"], "image/jpeg")
        self.assertEqual(Image.open(io.BytesIO(jpg.content)).getpixel((5, 235)), (0, 0, 0))      # the bar
        photo = Photo.objects.get(pk=a["id"])
        storage, path = photo.image.storage, photo.image.name
        self.assertTrue(storage.exists(path))
        self.assertEqual(self.pc.delete(f"/api/photos/{a['id']}/").status_code, 204)
        self.assertFalse(storage.exists(path))

    def test_the_deck_gets_at_most_twelve(self):
        for i in range(photos.MAX_PHOTOS + 1):
            last = self.add(str(i), color=(i * 15, 0, 0))
        self.assertFalse(last["on_deck"])                                        # kept in the library, not on the deck
        url = f"/api/photos/{last['id']}/"
        self.assertEqual(self.pc.patch(url, {"on_deck": True}, format="json").status_code, 400)
        self.assertEqual(self.pc.patch(url, {"name": "Still editable"}, format="json").status_code, 200)
        first = Photo.objects.first()
        self.pc.patch(f"/api/photos/{first.pk}/", {"on_deck": False}, format="json")
        self.assertEqual(self.pc.patch(url, {"on_deck": True}, format="json").status_code, 200)
        self.turn_on()
        self.assertEqual(len(photos.board_fields(self.dev)["l"]), photos.MAX_PHOTOS)

    def test_what_fits_on_the_deck(self):
        for i in range(3):
            self.add(str(i), color=(i * 80, 0, 0))
        ask = lambda: self.pc.get(f"/api/photos/deck/?device={self.dev.pk}").json()
        self.dev.last_status = {}
        self.dev.save()
        self.assertEqual((ask()["room"], ask()["fit"], ask()["stored"]), (None, 3, None))      # it never answered
        each = photos.cost(len(photos.on_deck()[0][1]))
        free = photos.RESERVE + 2 * each + 100
        self.dev.last_status = {"storage": {"fs_total": 917504, "fs_used": 917504 - free, "photos": 0, "photo_bytes": 0}}
        self.dev.save()
        self.assertEqual((ask()["chosen"], ask()["fit"]), (3, 2))
        # what its photos take now is theirs already
        self.dev.last_status["storage"].update(fs_used=917504 - free + 2 * each, photos=2, photo_bytes=2 * each)
        self.dev.save()
        self.assertEqual((ask()["fit"], ask()["stored"]), (2, 2))

    def test_a_wallpaper_still_to_be_sent_takes_its_room_first(self):
        from .models import Wallpaper
        self.dev.last_status = {"storage": {"fs_total": 917504, "fs_used": 500000}, "deck": {"wallpaper_keys": ""}}
        before = photos.room(self.dev)
        self.dev.wallpaper_keys = Wallpaper.objects.create(name="W", image="wallpapers/x.png")
        self.assertEqual(before - photos.room(self.dev), 153600)
        self.dev.last_status["deck"]["wallpaper_keys"] = "w1"                      # it is there now: counted in fs_used
        self.assertEqual(photos.room(self.dev), before)


class PhotoDeckTests(PhotoCase):
    def test_the_config_names_the_photos_only_when_they_are_on(self):
        self.add("A")
        self.add("B", color=(1, 2, 250))
        Page.objects.filter(device=self.dev).exists() or Page.objects.create(device=self.dev, name="P")
        self.assertEqual(build_payload(self.dev)[0]["ph"], {"m": 0, "s": 30, "x": 0, "l": []})
        self.turn_on(2, 60)
        ph = build_payload(self.dev)[0]["ph"]
        self.assertEqual((ph["m"], ph["s"], len(ph["l"])), (2, 60, 2))
        for fid, size in ph["l"]:
            self.assertEqual(len(photos.by_id(fid)), size)
        self.assertEqual(self.pc.patch(f"/api/devices/{self.dev.pk}/", {"photo_seconds": 7}, format="json").status_code, 400)

    def test_the_transition_reaches_the_deck_and_the_app(self):
        """Its numbers are the firmware's FX_ list, in the same order, and the preview's too."""
        import pathlib
        import re
        root = pathlib.Path(__file__).resolve().parent
        self.add()
        self.turn_on(2)
        url = f"/api/devices/{self.dev.pk}/"
        self.assertEqual(self.pc.patch(url, {"photo_effect": 9}, format="json").json()["photo_effect"], 9)
        self.assertEqual(self.pc.patch(url, {"photo_effect": 11}, format="json").status_code, 400)
        self.dev.refresh_from_db()
        self.assertEqual(photos.board_fields(self.dev)["x"], 9)
        self.assertEqual(self.get("/api/remote/clock/", self.token()).json()["photos"]["effect"], 9)
        cpp = (root.parent.parent / "src" / "photo_fx.h").read_text(encoding="utf-8")
        js = (root / "static" / "deck" / "photo_fx.js").read_text(encoding="utf-8")
        names = re.findall(r"FX_(\w+)", re.search(r"enum : uint8_t \{ (FX_NONE[^}]+)\}", cpp)[1])
        self.assertEqual(len(names), len(Device.PHOTO_EFFECTS))
        self.assertEqual([(n, str(i)) for i, n in enumerate(names)], re.findall(r"(\w+) = (\d+)", js.split("const ")[1]))

    def test_the_same_picture_twice_and_a_lost_file_are_no_trouble(self):
        self.add("A")
        self.add("A again")
        lost = Photo.objects.get(pk=self.add("Lost", color=(0, 200, 0))["id"])
        lost.image.storage.delete(lost.image.name)
        self.turn_on()
        self.assertEqual(len(photos.board_fields(self.dev)["l"]), 1)

    def test_the_deck_downloads_a_photo_in_parts(self):
        self.add(noise=True)
        self.turn_on()
        (fid, size), = photos.board_fields(self.dev)["l"]
        url = f"/api/board/wallpaper/photo/?id={fid}"
        got = b""
        while len(got) < size:
            r = self.app.get(f"{url}&from={len(got)}&len=16384", headers={"X-Api-Key": self.key})
            self.assertEqual(r.status_code, 200)
            got += r.content
        self.assertEqual(got, photos.by_id(fid))
        self.assertEqual(self.app.get(url).status_code, 401)
        self.assertEqual(self.app.get(url, headers={"X-Api-Key": "wrong"}).status_code, 401)
        Photo.objects.all().delete()                                              # gone since the sync
        self.assertEqual(self.app.get(url, headers={"X-Api-Key": self.key}).status_code, 404)

    def test_a_sync_says_how_many_photos_are_on_their_way(self):
        self.add("A")
        self.add("B", color=(1, 2, 250))
        self.turn_on()
        page = Page.objects.filter(device=self.dev).first() or Page.objects.create(device=self.dev, name="P")
        Button.objects.filter(page=page).exists() or Button.objects.create(page=page, position=0, label="A", action="keys", key="a")
        client = BoardClient(self.dev)
        for have, left in (({"photos": 0}, 2), ({"photos": 2}, 0), ({"keys": ""}, 0)):     # the last: an older firmware
            with mock.patch.object(client, "_request", side_effect=lambda m, path, *a, **k: have if path == "/api/wallpaper" else {}), \
                    mock.patch("deck.board.reachable", return_value=True):
                self.assertEqual(client.sync()["photos_downloading"], left)


class PhotoAccessTests(PhotoCase):
    def test_the_app_sees_the_photos_only_while_the_deck_is_unlocked(self):
        self.add()
        self.turn_on(2, 20)
        key = self.token()
        clock = self.get("/api/remote/clock/", key).json()["photos"]
        self.assertEqual((clock["mode"], clock["seconds"], len(clock["ids"])), (2, 20, 1))
        path = f"/api/remote/photo/{clock['ids'][0]}.jpg"
        r = self.get(path, key)
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/jpeg"))
        self.assertEqual(self.get("/api/remote/photo/p0.jpg", key).status_code, 404)
        self.assertEqual(self.app.get(path).status_code, 401)
        self.assertIn(self.get("/api/photos/", key).status_code, (401, 403))       # the library itself: the panel only
        Session.objects.all().delete()
        self.assertEqual(self.get(path, key).status_code, 423)

    def test_the_library_needs_a_login(self):
        self.assertIn(APIClient().get("/api/photos/").status_code, (401, 403))
