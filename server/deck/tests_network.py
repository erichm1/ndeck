"""Quick network change (deck/wlan.py, DeviceViewSet.networks / ble_forget) and the PC's address in lock pushes."""
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import User
from django.test import Client, TestCase

from deck import lock, wlan
from deck.models import Device

try:                                         # the console code page: on Windows only (CI also runs on Linux)
    "".encode("oem")
    OEM = "oem"
except LookupError:
    OEM = "utf-8"

PROFILE = """<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
  <name>{name}</name>
  <SSIDConfig><SSID><name>{name}</name></SSID></SSIDConfig>
  <MSM><security><authEncryption><authentication>{auth}</authentication></authEncryption>
  {key}</security></MSM>
</WLANProfile>"""


def fake_netsh(profiles, current="Casa"):
    """netsh as Windows answers it: interfaces, and profiles exported into the folder given."""
    def run(*args, timeout=20):
        r = mock.Mock(returncode=0)
        if args[:2] == ("show", "interfaces"):
            r.stdout = f"    Nome                   : Wi-Fi\n    SSID                   : {current}\n    BSSID                  : aa:bb\n".encode(OEM)
            return r
        folder = Path(next(a for a in args if a.startswith("folder="))[7:])
        clear = "key=clear" in args
        for name, auth, key in profiles:
            k = f"<sharedKey><keyMaterial>{key}</keyMaterial></sharedKey>" if clear and key else ""
            (folder / f"Wi-Fi-{name}.xml").write_text(PROFILE.format(name=name, auth=auth, key=k), encoding="utf-8")
        r.stdout = b""
        return r
    return run


NETS = [("Casa", "WPA2PSK", "senha-casa"), ("Escritorio", "WPA3SAE", "senha-trab"), ("Empresa", "WPA2", ""),
        ("Cafe", "open", "")]


class WlanTests(TestCase):
    def test_saved_networks_without_their_passwords(self):
        with mock.patch("deck.wlan._netsh", side_effect=fake_netsh(NETS)):
            self.assertEqual(wlan.current(), "Casa")
            saved = wlan.saved()
        self.assertEqual([(n["ssid"], n["ok"]) for n in saved],
                         [("Cafe", True), ("Casa", True), ("Empresa", False), ("Escritorio", True)])
        self.assertNotIn("key", saved[0])

    def test_the_passwords_of_the_ones_chosen(self):
        with mock.patch("deck.wlan._netsh", side_effect=fake_netsh(NETS)):
            self.assertEqual(wlan.with_keys(["Escritorio", "Cafe"]), [("Escritorio", "senha-trab"), ("Cafe", "")])
            with self.assertRaises(wlan.WlanError):
                wlan.with_keys(["Empresa"])               # Enterprise (802.1X): the deck can't
            with self.assertRaises(wlan.WlanError):
                wlan.with_keys(["Vizinho"])


class NetworksViewTests(TestCase):
    def setUp(self):
        p = mock.patch("deck.lock.push")
        p.start()
        self.addCleanup(p.stop)
        self.dev = Device.objects.create(api_key="k" * 20)
        self.admin = User.objects.create_user("ana", password="pw-123456", is_staff=True)
        self.c = Client()
        self.c.force_login(self.admin)
        self.url = f"/api/devices/{self.dev.pk}/networks/"

    def test_send_the_pcs_networks_to_the_deck(self):
        calls = []

        def deck(self_, method, path, **kw):
            calls.append((method, path, kw.get("data")))
            return {"current": "Casa", "connected": True, "saved": ["Escritorio", "Casa"]}
        with mock.patch("deck.wlan._netsh", side_effect=fake_netsh(NETS)), \
                mock.patch("deck.board.BoardClient._request", deck):
            r = self.c.get(self.url)
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(r.json()["current"], "Casa")
            r = self.c.post(self.url, {"ssids": ["Escritorio", "Casa"]}, content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(calls[-1], ("POST", "/api/networks", {"n": 2, "s0": "Escritorio", "p0": "senha-trab",
                                                               "s1": "Casa", "p1": "senha-casa"}))
        self.assertNotIn("senha", r.content.decode())               # passwords go to the deck only

    def test_admins_on_this_pc_only(self):
        bob = User.objects.create_user("bob", password="pw-123456")
        c = Client()
        c.force_login(bob)
        self.assertEqual(c.get(self.url).status_code, 403)
        with mock.patch("deck.views.LOCAL", ()):
            self.assertEqual(self.c.get(self.url).status_code, 403)

    def test_an_enterprise_network_is_refused(self):
        with mock.patch("deck.wlan._netsh", side_effect=fake_netsh(NETS)):
            r = self.c.post(self.url, {"ssids": ["Empresa"]}, content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_re_pair_bluetooth(self):
        with mock.patch("deck.board.BoardClient._request", return_value={"result": "ok"}) as req:
            r = self.c.post(f"/api/devices/{self.dev.pk}/ble-forget/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(req.call_args.args[:2], ("POST", "/api/ble/forget"))


class LockPushTests(TestCase):
    def test_a_push_tells_the_deck_where_the_pc_is_now(self):
        Device.objects.create(api_key="k" * 20)
        with mock.patch("deck.board.BoardClient._request") as req, \
                mock.patch("deck.board.BoardClient.auto_pc_url", return_value="http://10.0.0.9:8000"):
            lock._send({"l": 1})
        self.assertEqual(req.call_args.kwargs["data"], {"l": 1, "pc": "http://10.0.0.9:8000"})
