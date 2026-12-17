"""Rotate the deck's screen from NUI.os: POST /api/devices/<id>/rotate/ -> the deck's POST /api/rotate."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .board import BoardError
from .models import Device, Profile, SyncLog


class RotateTests(TestCase):
    def setUp(self):
        self.c = APIClient()
        self.c.force_login(get_user_model().objects.create_user("ana", password="pw-12345678", is_staff=True))
        self.d = Device.objects.create(active_profile=Profile.objects.create(name="Test"))
        self.url = f"/api/devices/{self.d.pk}/rotate/"

    def test_turns_the_deck_and_is_logged(self):
        with mock.patch("deck.board.BoardClient._request", return_value={"ok": True}) as req:
            r = self.c.post(self.url, {"value": 180}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(req.call_args.args[:2], ("POST", "/api/rotate"))
        self.assertEqual(req.call_args.kwargs["data"], {"value": 180})
        log = SyncLog.objects.latest("pk")
        self.assertEqual((log.action, log.details.get("value")), ("rotate", 180))

    def test_only_0_or_180(self):
        with mock.patch("deck.board.BoardClient._request") as req:
            for v in (90, 270, "x"):
                self.assertEqual(self.c.post(self.url, {"value": v}, format="json").status_code, 400)
        req.assert_not_called()

    def test_a_deck_that_cant_be_reached_is_502(self):
        with mock.patch("deck.board.BoardClient._request", side_effect=BoardError("no answer")):
            self.assertEqual(self.c.post(self.url, {"value": 0}, format="json").status_code, 502)

    def test_an_older_firmware_says_to_update(self):
        with mock.patch("deck.board.BoardClient._request", side_effect=BoardError("board answered 404: not found")):
            r = self.c.post(self.url, {"value": 180}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertIn("update it", r.data["error"])
