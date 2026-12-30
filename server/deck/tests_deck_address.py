"""The deck's address is looked up once and kept: Windows stalls ~2.7 s on a ".local" name every
few seconds, and the lock push (the phone tile) waited for it."""
from unittest import mock

from django.test import Client, SimpleTestCase, TestCase, override_settings

from . import board


@override_settings(DECK_ADDRESS_CACHE=True)
class DeckAddressTests(SimpleTestCase):
    def setUp(self):
        board._addrs.clear()
        board._last_ip.clear()

    def test_a_name_that_is_not_found_gives_the_last_known_address(self):
        board.note_deck_ip("ndeck.local", "192.168.1.2")
        board.forget_address("ndeck.local", "192.168.1.2")          # it restarts: no answer
        with mock.patch.object(board.socket, "gethostbyname", side_effect=OSError):
            self.assertEqual(board.deck_address("ndeck.local"), "192.168.1.2")
            board._addrs.clear(); board._last_ip.clear()            # NUI.os just started
            self.assertEqual(board.deck_address("ndeck.local", "192.168.1.5"), "192.168.1.5")

    def test_a_failed_request_does_not_erase_a_newer_address(self):
        """The deck called in while a request to its name, or its old address, was still waiting."""
        board.note_deck_ip("ndeck.local", "192.168.1.9")
        for tried in ("ndeck.local", "192.168.1.2"):
            board.forget_address("ndeck.local", tried)
            self.assertEqual(board._addrs["ndeck.local"][0], "192.168.1.9")
        board.forget_address("ndeck.local", "192.168.1.9")
        self.assertNotIn("ndeck.local", board._addrs)

    def test_a_name_is_looked_up_once_and_kept(self):
        with mock.patch.object(board.socket, "gethostbyname", return_value="192.168.1.13") as look:
            self.assertEqual(board.deck_address("ndeck.local"), "192.168.1.13")
            self.assertEqual(board.deck_address("ndeck.local:8080"), "192.168.1.13:8080")
        self.assertEqual(look.call_count, 1)

    def test_an_ip_or_a_name_not_found_stays(self):
        self.assertEqual(board.deck_address("10.0.0.7"), "10.0.0.7")
        with mock.patch.object(board.socket, "gethostbyname", side_effect=OSError):
            self.assertEqual(board.deck_address("ndeck.local"), "ndeck.local")

    def test_an_old_address_is_used_while_it_is_looked_up_again(self):
        board._addrs["ndeck.local"] = ("192.168.1.13", -1e9)
        with mock.patch.object(board.threading, "Thread") as th:
            self.assertEqual(board.deck_address("ndeck.local"), "192.168.1.13")
        th.return_value.start.assert_called_once()

    def test_an_unreachable_address_is_forgotten(self):
        board._addrs["ndeck.local"] = ("192.168.1.13", 1e12)
        board.forget_address("ndeck.local")
        self.assertNotIn("ndeck.local", board._addrs)

    def test_the_address_the_deck_calls_from_is_used(self):
        """mDNS on Windows can stop finding 'ndeck.local' while the deck is fine: its lock check tells
        where it is."""
        board.note_deck_ip("ndeck.local", "192.168.1.2")
        with mock.patch.object(board.socket, "gethostbyname", side_effect=OSError) as look:
            self.assertEqual(board.deck_address("ndeck.local"), "192.168.1.2")
        look.assert_not_called()
        board.note_deck_ip("ndeck.local", "192.168.1.9")          # a new address from the router
        self.assertEqual(board.deck_address("ndeck.local"), "192.168.1.9")

    def test_a_local_or_odd_caller_or_a_device_set_to_an_ip_changes_nothing(self):
        for ip in ("127.0.0.1", "::1", "", "nope"):
            board.note_deck_ip("ndeck.local", ip)
        board.note_deck_ip("10.0.0.7", "192.168.1.2")
        self.assertEqual(board._addrs, {})


class LockCheckAddressTests(TestCase):
    def setUp(self):
        board._addrs.clear()
        self.addCleanup(board._addrs.clear)

    @override_settings(DECK_ADDRESS_CACHE=True)
    def test_the_lock_check_notes_the_deck_address(self):
        from .models import Device
        dev = Device.objects.create(name="NDeck", api_key="k" * 20, host="ndeck.local")
        Client(REMOTE_ADDR="192.168.1.2", HTTP_X_API_KEY=dev.api_key).get("/api/board/lock/")
        self.assertEqual(board._addrs["ndeck.local"][0], "192.168.1.2")
