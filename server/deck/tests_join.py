"""Connect the deck here (deck/deck_join.py): the network over WiFi, the USB cable or the deck's setup network."""
import os
from unittest import mock

import requests
from django.contrib.auth.models import User
from django.test import Client, TestCase

from deck import deck_join, wlan
from deck.board import BoardError
from deck.models import Device

from .tests_network import NETS, SCAN_PT, fake_netsh

AP = """
SSID 4 : NDeck
    BSSID 1                 : aa:bb:cc:00:00:09
         Banda              : 2,4 GHz
"""


class Reply:
    def __init__(self, data=None, status=200):
        self.data, self.status_code, self.ok = data, status, status < 400

    def json(self):
        return self.data

    def raise_for_status(self):
        if not self.ok:
            raise requests.HTTPError(str(self.status_code))


class JoinTests(TestCase):
    def setUp(self):
        self.dev = Device.objects.create(api_key="k" * 20)
        self.pc = {"on": "Casa"}               # the WiFi this PC is on
        self.calls = []                        # netsh connect / add / delete, and what the deck got
        self.scan = SCAN_PT + AP
        self.nets = NETS
        self.board = [BoardError("cannot reach ndeck.local"), {"current": "Casa", "saved": ["Casa"]}]
        self.deck_nets = {"current": "Velha", "saved": ["Velha"]}
        self.setup_joins = True
        self.wifi_fails = [requests.ConnectionError("it restarted")]
        for p in (mock.patch("deck.wlan._netsh", side_effect=self.netsh), mock.patch("deck.wlan._ask_scan"),
                  mock.patch("time.sleep"), mock.patch("deck.deck_join.lock.push"),
                  mock.patch("deck.usb.find_port", side_effect=lambda: self.port),
                  mock.patch("deck.board.BoardClient._request", side_effect=self.request),
                  mock.patch("requests.Session.get", side_effect=self.get),
                  mock.patch("requests.Session.post", side_effect=self.post),
                  mock.patch.dict(os.environ, {"AP_SSID": "NDeck", "AP_PASSWORD": "senha-do-deck"})):
            p.start()
            self.addCleanup(p.stop)
        self.port = None
        deck_join._set(state="idle", step="", via="", ssid="", here=False, error="")

    def netsh(self, *args, timeout=20):
        if args[0] == "add":
            self.calls.append("add")
            return mock.Mock(returncode=0)
        if args[0] == "delete":
            self.calls.append("delete " + args[2])
            return mock.Mock(returncode=0)
        if args[0] == "connect":
            name = args[1][5:]
            if name == wlan.SETUP_PROFILE:
                self.pc["on"] = "NDeck" if self.setup_joins else ""
            else:
                self.pc["on"] = name
            self.calls.append("on " + self.pc["on"])
            return mock.Mock(returncode=0)
        return fake_netsh(self.nets, current=self.pc["on"], scan=self.scan)(*args)

    def request(self, method, path, **kw):
        if method == "POST":
            self.calls.append(("list", kw["data"]))
            return {}
        r = self.board.pop(0) if len(self.board) > 1 else self.board[0]
        if isinstance(r, Exception):
            raise r
        return r

    def get(self, url, **kw):
        self.assertEqual((self.pc["on"], url), ("NDeck", "http://192.168.4.1/api/networks"))
        return Reply(self.deck_nets)

    def post(self, url, data=None, **kw):
        self.assertEqual(self.pc["on"], "NDeck")        # a password never goes out on another network
        self.calls.append((url.rsplit("/", 1)[1], data))
        if url.endswith("/wifi"):
            raise self.wifi_fails.pop(0)
        return Reply({})

    def run_it(self, *args):
        deck_join._run(self.dev, *(args or ("", None)))
        return deck_join.state()

    def test_over_the_decks_setup_network_and_back(self):
        s = self.run_it()
        self.assertEqual((s["state"], s["via"], s["ssid"], s["here"], s["error"]), ("done", "setup", "Casa", True, ""))
        self.assertEqual(self.calls, ["add", "on NDeck", ("wifi", {"ssid": "Casa", "password": "senha-casa"}), "on Casa",
                                      f"delete name={wlan.SETUP_PROFILE}"])     # "Velha" isn't on this PC: its list stays
        deck_join.lock.push.assert_called_once()
        self.assertNotIn("senha", str(s))

    def test_the_decks_other_networks_stay_in_its_list(self):
        self.deck_nets = {"current": "Cafe", "saved": ["Escritorio"]}
        self.run_it()
        self.assertIn(("networks", {"n": 3, "s0": "Casa", "p0": "senha-casa", "s1": "Cafe", "p1": "",
                                    "s2": "Escritorio", "p2": "senha-trab"}), self.calls)

    def test_a_deck_that_answers_already(self):
        self.board = [{"current": "Casa", "connected": True, "saved": []}]
        s = self.run_it()
        self.assertEqual((s["state"], s["via"], s["here"]), ("done", "wifi", True))
        self.assertEqual(self.calls, [("list", {"n": 1, "s0": "Casa", "p0": "senha-casa"})])      # the PC's WiFi untouched

    def test_the_cable_first(self):
        self.port = "COM4"
        with mock.patch("deck.usb.set_wifi") as set_wifi:
            s = self.run_it()
        set_wifi.assert_called_once_with("Casa", "senha-casa")
        self.assertEqual((s["state"], s["via"], self.calls), ("done", "usb", []))

    def test_the_pc_comes_back_when_it_cant_join_the_deck(self):
        self.setup_joins = False
        with mock.patch("deck.wlan._wait_for", side_effect=lambda ssid, s: self.pc["on"] == ssid):
            s = self.run_it()
        self.assertEqual(s["state"], "failed")
        self.assertIn("couldn't join", s["error"])
        self.assertEqual((self.pc["on"], self.calls[-1]), ("Casa", f"delete name={wlan.SETUP_PROFILE}"))

    def test_the_pc_comes_back_when_the_deck_doesnt_answer(self):
        with mock.patch("requests.Session.get", side_effect=requests.ConnectionError("x")), \
                mock.patch("deck.deck_join.time.monotonic", side_effect=iter(range(0, 9000, 10))):
            s = self.run_it()
        self.assertIn("didn't answer on its setup network", s["error"])
        self.assertEqual(self.pc["on"], "Casa")

    def test_its_network_drops_out_and_is_joined_again(self):
        self.wifi_fails.insert(0, requests.ConnectTimeout("lost"))       # never got there: once more
        s = self.run_it()
        self.assertEqual((s["state"], s["here"], self.pc["on"]), ("done", True, "Casa"))
        self.assertEqual([c for c in self.calls if isinstance(c, str)],
                         ["add", "on NDeck", "add", "on NDeck", "on Casa", f"delete name={wlan.SETUP_PROFILE}"])

    def test_its_network_shows_up_late(self):
        scans = [SCAN_PT] * 9 + [SCAN_PT + AP]
        with mock.patch("deck.wlan._ask_scan", side_effect=lambda: setattr(self, "scan", scans.pop(0))):
            self.assertEqual(self.run_it()["state"], "done")
        self.assertEqual(scans, [])

    def test_no_deck_in_range(self):
        self.scan = SCAN_PT
        s = self.run_it()
        self.assertIn("wasn't found", s["error"])
        self.assertEqual(self.calls, [])                 # the PC stayed on its WiFi

    def test_a_5_ghz_only_network(self):
        self.pc["on"] = "Escritorio"
        s = self.run_it()
        self.assertIn("2.4 GHz only", s["error"])
        self.assertEqual(self.calls, [])

    def test_an_enterprise_network(self):
        self.pc["on"] = "Empresa"
        self.assertIn("needs a password network", self.run_it()["error"])

    def test_no_wifi_on_this_pc(self):
        with mock.patch("deck.wlan.current", return_value=""):
            self.assertIn("isn't on a WiFi network", self.run_it()["error"])

    def test_a_network_typed_in_the_panel(self):
        s = self.run_it("Praia & Mar", "outra-senha")
        self.assertIn(("wifi", {"ssid": "Praia & Mar", "password": "outra-senha"}), self.calls)
        self.assertEqual((s["state"], s["here"], self.pc["on"]), ("done", False, "Casa"))

    def test_the_deck_doesnt_come_back(self):
        self.board = [BoardError("cannot reach ndeck.local")]
        with mock.patch("deck.deck_join.time.monotonic", side_effect=iter(range(0, 9000, 10))):
            s = self.run_it()
        self.assertIn("doesn't answer on Casa", s["error"])

    def test_an_unexpected_error_shows_no_password(self):
        with mock.patch("deck.deck_join._tell", side_effect=RuntimeError("senha-casa")), \
                self.assertLogs("deck.deck_join", "ERROR") as logs:
            s = self.run_it()
        self.assertEqual((s["state"], self.pc["on"]), ("failed", "Casa"))
        self.assertNotIn("senha", s["error"] + "".join(logs.output))

    def test_the_scan_is_waited_for_before_its_handle_closes(self):
        import ctypes
        order = []
        api = mock.MagicMock()
        api.WlanOpenHandle.return_value = 0

        def enum(h, r, out):                            # one WiFi adapter
            info = type(out._obj)._type_
            self.adapters = info(n=1)
            out._obj.contents = self.adapters
            return 0
        api.WlanEnumInterfaces.side_effect = enum
        api.WlanScan.side_effect = lambda *a: order.append("scan") or 0
        api.WlanCloseHandle.side_effect = lambda *a: order.append("close")
        mock.patch.stopall()
        with mock.patch.object(ctypes, "WinDLL", return_value=api, create=True), mock.patch("deck.wlan.sys.platform", "win32"), \
                mock.patch("deck.wlan.time.sleep", side_effect=lambda s: order.append("wait")):
            self.assertTrue(wlan._ask_scan())
        self.assertEqual(order, ["scan", "wait", "close"])

    def test_the_setup_profile_is_escaped_and_our_own(self):
        import xml.etree.ElementTree as ET
        from xml.sax.saxutils import escape
        x = ET.fromstring(wlan._PROFILE_XML.format(name=escape(wlan.SETUP_PROFILE), ssid=escape("a&b"), key=escape("p<1&2>")))
        self.assertEqual((x.findtext(".//w:SSID/w:name", namespaces=wlan.NS), x.findtext(".//w:keyMaterial", namespaces=wlan.NS)),
                         ("a&b", "p<1&2>"))

    def test_the_profile_name_in_each_language(self):
        for line in ("    Profile                : Casa 2", "    Perfil                  : Casa 2", "    Profil                 : Casa 2",
                     "    Profilo                : Casa 2"):
            out = mock.Mock(stdout=f"    SSID                   : Casa\n{line} \n".encode())
            with mock.patch("deck.wlan._netsh", side_effect=None, return_value=out):
                self.assertEqual(wlan.current_profile(), "Casa 2")

    def test_the_api(self):
        url = f"/api/devices/{self.dev.pk}/connect-here/"
        admin = User.objects.create_user("ana", password="pw-123456", is_staff=True)
        bob = User.objects.create_user("bob", password="pw-123456")
        c, b = Client(), Client()
        c.force_login(admin)
        b.force_login(bob)
        self.assertEqual((b.get(url).status_code, b.post(url).status_code), (403, 403))
        with mock.patch("deck.views.LOCAL", ()):
            self.assertEqual(c.post(url).status_code, 403)
        with mock.patch("deck.deck_join.threading.Thread") as t:
            r = c.post(url, {}, content_type="application/json")
            self.assertEqual((r.status_code, r.json()["state"]), (202, "running"))
            self.assertEqual(t.call_args.kwargs["args"][1:], ("", None))
            self.assertEqual(c.post(url, {}, content_type="application/json").status_code, 409)     # one at a time
            deck_join._set(state="idle")
            r = c.post(url, {"ssid": "Praia", "password": "outra-senha"}, content_type="application/json")
            self.assertEqual(t.call_args.kwargs["args"][1:], ("Praia", "outra-senha"))
        self.assertNotIn("outra-senha", r.content.decode() + c.get(url).content.decode())
