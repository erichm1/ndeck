"""The deck's address is looked up once and kept: Windows stalls ~2.7 s on a ".local" name every
few seconds, and the lock push (the phone tile) waited for it."""
from unittest import mock

from django.test import SimpleTestCase, override_settings

from . import board


@override_settings(DECK_ADDRESS_CACHE=True)
class DeckAddressTests(SimpleTestCase):
    def setUp(self):
        board._addrs.clear()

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
