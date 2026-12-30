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


SCAN_PT = """
Nome da interface : Wi-Fi
Há 3 redes visíveis no momento.

SSID 1 : Casa
    Tipo de rede            : Infraestrutura
    BSSID 1                 : aa:bb:cc:00:00:01
         Sinal              : 80%
         Banda              : 2,4 GHz
         Canal              : 6
    BSSID 2                 : aa:bb:cc:00:00:02
         Banda              : 5 GHz
         Canal              : 44

SSID 2 : Escritorio
    BSSID 1                 : aa:bb:cc:00:00:03
         Banda              : 5 GHz

SSID 3 : Cafe
    BSSID 1                 : aa:bb:cc:00:00:04
         Band               : 2.4 GHz
"""


def fake_netsh(profiles, current="Casa", scan=SCAN_PT):
    """netsh as Windows answers it: interfaces, the networks in range, and profiles exported into the folder given."""
    def run(*args, timeout=20):
        r = mock.Mock(returncode=0)
        if args[:2] == ("show", "networks"):
            r.stdout = scan.encode(OEM)
            return r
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


    def test_the_bands_each_network_is_seen_on(self):
        with mock.patch("deck.wlan._netsh", side_effect=fake_netsh(NETS)):
            self.assertEqual(wlan.bands(), {"Casa": {"2.4", "5"}, "Escritorio": {"5"}, "Cafe": {"2.4"}})
            self.assertEqual(wlan.no_24(["Casa", "Escritorio", "Vizinho"]), ["Escritorio"])   # not in range: unknown


class FakeSerial:
    """The deck on its USB cable: answers each line it is sent like serialTick does."""
    sent = []

    def __init__(self):
        self.out = b""

    def open(self):
        pass

    def close(self):
        pass

    def reset_input_buffer(self):
        pass

    def write(self, data):
        FakeSerial.sent.append(data.decode())
        line = data.decode().strip()
        self.out += {"WIFI FORGET": b"WIFI FORGOTTEN - rebooting\n"}.get(line, b"boot noise\nWIFI SAVED 'x' - rebooting\n")

    def read(self, n):
        chunk, self.out = self.out[:n], self.out[n:]
        return chunk


class UsbTests(TestCase):
    def setUp(self):
        FakeSerial.sent = []
        serial = mock.Mock(Serial=FakeSerial, SerialException=OSError)
        p = mock.patch("deck.usb._serial", return_value=(serial, None))
        p.start()
        self.addCleanup(p.stop)

    def test_the_network_goes_over_the_cable(self):
        from deck import usb
        with mock.patch("deck.usb.find_port", return_value="COM4"), mock.patch("deck.usb.time.sleep"):
            usb.set_wifi("Cafe", "")
            usb.forget_wifi()
        self.assertEqual(FakeSerial.sent, ['WIFI {"ssid": "Cafe", "password": ""}\n', "WIFI FORGET\n"])

    def test_no_deck_plugged_in(self):
        from deck import usb
        with mock.patch("deck.usb.find_port", return_value=None), self.assertRaises(usb.UsbError):
            usb.set_wifi("Cafe", "")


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

    def test_a_deck_off_the_wifi_and_not_plugged_in(self):
        from deck.board import BoardError
        with mock.patch("deck.wlan._netsh", side_effect=fake_netsh(NETS)), \
                mock.patch("deck.board.BoardClient._request", side_effect=BoardError("cannot reach ndeck.local")), \
                mock.patch("deck.usb.find_port", return_value=None):
            r = self.c.post(self.url, {"ssids": ["Casa"]}, content_type="application/json")
        self.assertEqual(r.status_code, 502)
        self.assertIn("USB cable", r.json()["error"])

    def test_a_deck_off_the_wifi_gets_it_over_usb(self):
        from deck.board import BoardError
        with mock.patch("deck.wlan._netsh", side_effect=fake_netsh(NETS, current="Escritorio")), \
                mock.patch("deck.board.BoardClient._request", side_effect=BoardError("cannot reach ndeck.local")), \
                mock.patch("deck.usb.find_port", return_value="COM4"), \
                mock.patch("deck.usb.set_wifi") as set_wifi, mock.patch("deck.views.threading.Thread") as thread:
            r = self.c.post(self.url, {"ssids": ["Escritorio", "Casa"]}, content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        # the PC is on Escritorio, but that one is 5 GHz only here: Casa (2.4 GHz in range) goes over the cable
        set_wifi.assert_called_once_with("Casa", "senha-casa")
        self.assertEqual((r.json()["usb"], r.json()["no24"]), ("Casa", ["Escritorio"]))
        self.assertEqual(thread.call_args.kwargs["args"], (self.dev.pk, ["Escritorio", "Casa"]))
        self.assertNotIn("senha", r.content.decode())

    def test_only_5_ghz_networks_are_not_sent_over_usb(self):
        from deck.board import BoardError
        with mock.patch("deck.wlan._netsh", side_effect=fake_netsh(NETS)), \
                mock.patch("deck.board.BoardClient._request", side_effect=BoardError("cannot reach ndeck.local")), \
                mock.patch("deck.usb.find_port", return_value="COM4"), mock.patch("deck.usb.set_wifi") as set_wifi:
            r = self.c.post(self.url, {"ssids": ["Escritorio"]}, content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("2.4 GHz only", r.json()["error"])
        set_wifi.assert_not_called()

    def test_the_whole_list_follows_when_the_deck_is_back(self):
        from deck import views
        from deck.board import BoardError
        answers = [BoardError("restarting"), {"saved": ["Casa"]}]
        with mock.patch("deck.wlan._netsh", side_effect=fake_netsh(NETS)), \
                mock.patch("deck.board.BoardClient._request", side_effect=answers) as req, \
                mock.patch("deck.views.lock.push") as push, mock.patch("time.sleep"):
            views._send_nets_when_back(self.dev.pk, ["Casa", "Cafe"])
        self.assertEqual(req.call_args.kwargs["data"], {"n": 2, "s0": "Casa", "p0": "senha-casa", "s1": "Cafe", "p1": ""})
        push.assert_called_once()

    def test_reset_network_over_usb_when_the_deck_is_off_the_wifi(self):
        from deck.board import BoardError
        url = f"/api/devices/{self.dev.pk}/reset-network/"
        with mock.patch("deck.board.BoardClient._request", side_effect=BoardError("cannot reach ndeck.local")), \
                mock.patch("deck.usb.find_port", return_value="COM4"), mock.patch("deck.usb.forget_wifi") as forget:
            r = self.c.post(url)
        self.assertEqual(r.status_code, 200, r.content)
        forget.assert_called_once()
        with mock.patch("deck.board.BoardClient._request", side_effect=BoardError("cannot reach ndeck.local")), \
                mock.patch("deck.usb.find_port", return_value=None):
            self.assertEqual(self.c.post(url).status_code, 502)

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


class FindSilentDeckTests(TestCase):
    """A deck that joined another WiFi on its own screen asks at the PC's old address: NUI.os finds it."""
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.dev = Device.objects.create(api_key="k" * 20)

    def find(self, reachable):
        with mock.patch("deck.board.reachable", return_value=reachable) as r, mock.patch("deck.lock.push") as push:
            found = lock.find_silent_decks()
        self.assertEqual(found, push.called)
        return found, r.called

    def test_found_and_told(self):
        self.assertEqual(self.find(True), (True, True))

    def test_not_on_this_network(self):
        self.assertEqual(self.find(False), (False, True))

    def test_a_deck_that_asks_is_left_alone(self):
        lock.note_deck_seen(self.dev)
        self.assertEqual(self.find(True), (False, False))

    def test_not_during_a_firmware_update(self):
        with mock.patch("deck.firmware.running", return_value=True):
            self.assertEqual(self.find(True), (False, False))


class TellTheDeckAtOnceTests(TestCase):
    """NUI.os starting, this PC waking up or getting another address: the deck hears it without asking."""
    def look(self, watch, now, address):
        with mock.patch("deck.lock.push") as push, mock.patch("deck.lock.find_silent_decks") as find:
            watch.look(now, address)
        return push.called, find.called

    def test_starting_tells_the_deck_and_the_port(self):
        from deck import board
        self.addCleanup(setattr, board, "LAST_PORT", board.LAST_PORT)
        with mock.patch("deck.lock.push") as push, mock.patch("deck.lock.start_finder"):
            lock.hello(9000)
        push.assert_called_once()
        self.assertEqual(lock.board_port(), 9000)

    def test_only_a_manager_the_deck_can_reach_says_hello(self):
        from deck.management.commands.runserver import Command
        for addr, told in (("0.0.0.0", True), ("192.168.1.3", True), ("127.0.0.1", False), ("localhost", False)):
            c = Command()
            c.addr, c._raw_ipv6, c.protocol = addr, False, "http"
            with mock.patch("deck.lock.hello") as hello, \
                    mock.patch("django.core.management.commands.runserver.Command.on_bind"):
                c.on_bind(8000)
            self.assertEqual(hello.called, told, addr)

    def test_waking_up(self):
        w = lock.Watch(1000)
        self.assertEqual(self.look(w, 1003, "10.0.0.2"), (False, False))
        self.assertEqual(self.look(w, 5000, "10.0.0.2"), (True, True))
        self.assertEqual(self.look(w, 5003, "10.0.0.2"), (False, False))

    def test_another_address_also_after_a_moment_without_network(self):
        w = lock.Watch(1000)
        self.assertFalse(self.look(w, 1003, "10.0.0.2")[0])
        self.assertFalse(self.look(w, 1006, None)[0])
        self.assertTrue(self.look(w, 1009, "10.0.0.7")[0])
        self.assertFalse(self.look(w, 1012, "10.0.0.7")[0])

    def test_a_silent_deck_is_looked_for_now_and_then(self):
        w = lock.Watch(1000)
        found = [self.look(w, 1000 + 3 * i, "10.0.0.2")[1] for i in range(1, 9)]
        self.assertEqual(found, [False, False, False, True] * 2)


class SetWifiReachTests(TestCase):
    def test_never_reached_is_told_from_restarted_before_answering(self):
        import requests
        from deck.board import BoardClient
        c = BoardClient(Device.objects.create(api_key="k" * 20))
        with mock.patch("deck.board.requests.post", side_effect=requests.ConnectionError("NameResolutionError: getaddrinfo failed")):
            self.assertFalse(c.set_wifi("Casa", "x"))
        with mock.patch("deck.board.requests.post", side_effect=requests.ReadTimeout("read timed out")):
            self.assertTrue(c.set_wifi("Casa", "x"))
