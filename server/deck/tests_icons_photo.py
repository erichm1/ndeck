"""The key editor's icon helper (icon_helper.py) and the profile photo (user_profile.photo)."""
import io
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image
from rest_framework.test import APIClient

from .icon_helper import suggest
from .icons import codepoints

H = {"HTTP_X_NDECK_PANEL": "1"}
PASSWORD = "Correct-Horse-42"


class IconHelperTests(TestCase):
    def test_a_shortcut_suggests_what_it_does(self):
        self.assertEqual(suggest({"action": "keys", "key": "c", "ctrl": "1"})[0], "content_copy")
        self.assertEqual(suggest({"action": "keys", "key": "s", "gui": "1", "shift": "1"})[0], "screenshot_monitor")

    def test_a_media_key_and_a_label(self):
        self.assertEqual(suggest({"action": "media", "media": "VOLUME_UP"})[0], "volume_up")
        self.assertEqual(suggest({"action": "keys", "label": "Mute"})[0], "mic_off")

    def test_a_program_is_known_by_its_folder_when_its_file_is_a_launcher(self):
        names = suggest({"action": "app", "target": r"C:\Users\x\AppData\Local\Discord\Update.exe"})
        self.assertEqual(names[0], "discord")
        self.assertNotIn("system_update", names)

    def test_only_icons_the_deck_can_draw_and_never_too_many(self):
        names = suggest({"action": "text", "label": "copy paste cut undo redo save open close new add", "text": "hello"})
        self.assertLessEqual(len(names), 12)
        self.assertTrue(set(names) <= set(codepoints()))
        self.assertEqual(len(names), len(set(names)))

    def test_the_api(self):
        u = get_user_model().objects.create_user("ana", "", PASSWORD)
        c = APIClient()
        c.force_login(u)
        r = c.get("/api/icons/suggest/", {"action": "keys", "key": "z", "ctrl": "1"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["names"][0], "undo")


def picture(fmt="PNG", size=(400, 200), mode="RGBA"):
    buf = io.BytesIO()
    Image.new(mode, size, (200, 30, 30, 128) if mode == "RGBA" else (200, 30, 30)).save(buf, fmt)
    return SimpleUploadedFile("me." + fmt.lower(), buf.getvalue(), content_type="image/" + fmt.lower())


class PhotoTests(TestCase):
    def setUp(self):
        p = mock.patch("deck.lock.push")
        p.start()
        self.addCleanup(p.stop)
        self.user = get_user_model().objects.create_user("ana", "", PASSWORD)
        self.c = APIClient()
        self.assertTrue(self.c.login(username="ana", password=PASSWORD))

    def test_upload_show_and_remove(self):
        self.assertIsNone(self.c.get("/api/me/", **H).json()["photo"])
        r = self.c.post("/api/me/photo/", {"photo": picture()}, format="multipart", **H)
        self.assertEqual(r.status_code, 200, r.content)
        url = r.json()["photo"]
        self.assertTrue(url.startswith("/api/me/photo.jpg?v="))
        img = self.c.get(url)
        self.assertEqual((img.status_code, img["Content-Type"]), (200, "image/jpeg"))
        self.assertEqual(Image.open(io.BytesIO(img.content)).size, (256, 256))     # a centred square
        self.assertNotIn("photo", r.json()["settings"])                            # never inside the settings
        r = self.c.delete("/api/me/photo/", **H)
        self.assertIsNone(r.json()["photo"])
        self.assertEqual(self.c.get("/api/me/photo.jpg").status_code, 404)

    def test_not_a_picture(self):
        bad = SimpleUploadedFile("x.png", b"not a picture", content_type="image/png")
        r = self.c.post("/api/me/photo/", {"photo": bad}, format="multipart", **H)
        self.assertEqual(r.status_code, 400)
        self.assertIn("isn't a picture", r.json()["error"])

    def test_only_the_web_panel_may_set_it_and_only_its_login_sees_it(self):
        r = self.c.post("/api/me/photo/", {"photo": picture("JPEG", mode="RGB")}, format="multipart")
        self.assertEqual(r.status_code, 403)
        self.c.post("/api/me/photo/", {"photo": picture("JPEG", mode="RGB")}, format="multipart", **H)
        other = get_user_model().objects.create_user("bia", "", PASSWORD)
        c2 = APIClient()
        c2.force_login(other)
        self.assertEqual(c2.get("/api/me/photo.jpg").status_code, 404)              # bia has none; ana's isn't hers
        self.assertEqual(APIClient().get("/api/me/photo.jpg").status_code in (302, 401, 403, 404), True)


class LogoTests(TestCase):
    """The logo is drawn on request (no image files in the repository), open without a login."""

    def test_pngs_favicon_and_unknown_sizes(self):
        c = APIClient()
        r = c.get("/logo/ndeck-180.png")
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/png"))
        self.assertEqual(Image.open(io.BytesIO(r.content)).size, (180, 180))
        self.assertEqual(c.get("/logo/ndeck-maskable-512.png").status_code, 200)
        self.assertEqual(c.get("/logo/ndeck-7.png").status_code, 404)
        r = c.get("/favicon.ico")
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/x-icon"))
