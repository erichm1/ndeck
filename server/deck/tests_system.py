"""The badge with the system NUI.os runs on: Device tab, the deck's lock check, the Android app."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from . import lock, system_info
from .models import Device


class Names(SimpleTestCase):
    def setUp(self):
        system_info.current.cache_clear()
        self.addCleanup(system_info.current.cache_clear)

    def on(self, system, **parts):
        """current() on another system; parts: the platform functions' answers."""
        system_info.current.cache_clear()
        values = {"system": system, "machine": "x86_64", "release": "", "version": "", **parts}
        with mock.patch.multiple(system_info.platform, create=True,
                                 **{k: mock.Mock(**({"side_effect": v} if isinstance(v, Exception) else {"return_value": v}))
                                    for k, v in values.items()}):
            return system_info.current()

    def test_windows(self):
        s = self.on("Windows", release="11", version="10.0.26300", win32_edition="Professional", machine="AMD64")
        self.assertEqual((s["kind"], s["name"], s["icon"]), ("windows", "Windows 11", "bi-windows"))
        self.assertEqual(s["detail"], "Professional, build 26300, AMD64")
        self.assertEqual(self.on("Windows", release="10", version="10.0.22631", win32_edition=None)["name"], "Windows 11")
        self.assertEqual(self.on("Windows", release="10", version="10.0.19045", win32_edition=None)["name"], "Windows 10")

    def test_mac(self):
        s = self.on("Darwin", mac_ver=("15.2", ("", "", ""), "arm64"), machine="arm64")
        self.assertEqual((s["name"], s["icon"]), ("macOS 15.2", "bi-apple"))
        self.assertIn("Apple silicon", s["detail"])

    def test_linux(self):
        s = self.on("Linux", release="6.8.0-51-generic", freedesktop_os_release={"NAME": "Ubuntu", "VERSION_ID": "24.04"})
        self.assertEqual((s["name"], s["icon"]), ("Ubuntu 24.04", "bi-ubuntu"))
        s = self.on("Linux", release="6.8.0-51-generic", freedesktop_os_release={"NAME": "Arch Linux"})
        self.assertEqual((s["name"], s["icon"]), ("Arch Linux", "bi-pc-display"))                 # no version, not Ubuntu's logo
        self.assertEqual(self.on("Linux", release="6.8.0-51-generic", freedesktop_os_release=OSError())["name"], "Linux 6.8.0")

    def test_another_system(self):
        self.assertEqual(self.on("FreeBSD", release="14.2")["name"], "FreeBSD 14.2")

    def test_the_deck_gets_a_short_name(self):
        self.on("Linux", release="6", freedesktop_os_release={"NAME": "Red Hat Enterprise Linux", "VERSION_ID": "9.4"})
        self.assertEqual(system_info.for_deck(), "Red Hat Enterprise L")                         # char os[21] in the firmware


class Shown(TestCase):
    def setUp(self):
        p = mock.patch("deck.lock.push")                 # a login pushes the lock to the deck: not here
        p.start()
        self.addCleanup(p.stop)
        self.dev = Device.objects.create(name="Deck", host="ndeck.local", api_key="k")

    def test_only_while_the_deck_is_unlocked(self):
        self.assertNotIn("os", lock.board_state())
        self.client.force_login(get_user_model().objects.create_user("ana", password="x-pass-2026!"))
        self.assertEqual(lock.board_state()["os"], system_info.for_deck())
        r = self.client.get("/api/board/lock/", headers={"X-Api-Key": "k"})
        self.assertEqual(r.json()["os"], system_info.for_deck())

    def test_the_device_tab(self):
        self.client.force_login(get_user_model().objects.create_user("ana", password="x-pass-2026!"))
        html = self.client.get("/").content.decode()
        s = system_info.current()
        self.assertRegex(html, rf'(?s)id="tabDevice".*id="sysBadge".*{s["icon"]}"></i>{s["name"]}</b>')

    def test_the_android_app(self):
        from django.core.cache import cache

        from .board import BoardClient
        cache.clear()
        self.addCleanup(cache.clear)
        self.client.force_login(get_user_model().objects.create_user("ana", password="x-pass-2026!"))
        with mock.patch.object(BoardClient, "info", return_value={"firmware": "10.5.2"}):
            r = self.client.get("/api/remote/deck/")
        self.assertEqual((r.status_code, r.json()["system"], r.json()["firmware"]), (200, system_info.current()["name"], "10.5.2"))
