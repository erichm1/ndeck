"""Firmware updates over WiFi (firmware.py): the button, the automatic update and the deck's download."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from . import firmware
from .models import Device

IMG = bytes(range(256)) * 40          # a fake firmware image


class FirmwareTestCase(TestCase):
    def setUp(self):
        self.dev = Device.objects.create(name="Deck", api_key="deck-key", host="deck.test",
                                         last_status={"firmware": "3.3.2", "ota_slot": 0x180000})
        firmware._jobs.clear()
        firmware._auto_failed.clear()
        firmware._image.clear()
        p = mock.patch("deck.firmware.latest", return_value="3.4.0")
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch("deck.version_report.after_update")      # never a real report from a test update
        self.report = p.start()
        self.addCleanup(p.stop)
        self.deck = Client(REMOTE_ADDR="192.168.1.13", HTTP_X_API_KEY="deck-key")


class AutoUpdateTests(FirmwareTestCase):
    def lock_check(self, fw="3.3.2", ota="1"):
        with mock.patch("deck.firmware.start") as start:
            r = self.deck.get(f"/api/board/lock/?fw={fw}&ota={ota}")
        self.assertEqual(r.status_code, 200)
        return start

    def test_an_older_deck_is_updated_by_itself(self):
        start = self.lock_check()
        start.assert_called_once()
        self.assertTrue(start.call_args.kwargs["auto"])

    def test_not_when_up_to_date_or_without_a_second_slot(self):
        self.lock_check(fw="3.4.0").assert_not_called()
        self.lock_check(ota="0").assert_not_called()

    def test_not_when_switched_off(self):
        self.dev.firmware_auto_update = False
        self.dev.save()
        self.lock_check().assert_not_called()

    def test_a_failed_automatic_update_waits_before_trying_again(self):
        firmware._auto_failed[(self.dev.pk, "3.4.0")] = __import__("time").monotonic()
        self.lock_check().assert_not_called()

    def test_older_firmware_without_the_version_is_left_alone(self):
        with mock.patch("deck.firmware.start") as start:
            self.deck.get("/api/board/lock/")
        start.assert_not_called()


class DownloadTests(FirmwareTestCase):
    def test_the_deck_downloads_the_built_firmware_in_chunks(self):
        firmware._image.update(version="3.4.0", data=IMG, md5="x")
        r = self.deck.get("/api/board/firmware/?v=3.4.0&from=100&len=50")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content, IMG[100:150])
        self.assertEqual(int(r["X-Firmware-Size"]), len(IMG))

    def test_another_version_or_nothing_built(self):
        self.assertEqual(self.deck.get("/api/board/firmware/?v=3.4.0").status_code, 404)
        self.assertEqual(self.deck.get("/api/board/firmware/").status_code, 404)        # no version asked
        firmware._image.update(version="3.4.0", data=IMG, md5="x")
        self.assertEqual(self.deck.get("/api/board/firmware/?v=3.3.9").status_code, 409)

    def test_needs_the_api_key(self):
        firmware._image.update(version="3.4.0", data=IMG, md5="x")
        r = Client(REMOTE_ADDR="192.168.1.13").get("/api/board/firmware/?v=3.4.0")
        self.assertEqual(r.status_code, 401)


class UpdateFlowTests(FirmwareTestCase):
    def fake_deck(self, ota_slot=0x180000, end_code=200):
        calls = []
        state = {"restarted": False}

        def request(method, path, headers=None, timeout=None, **kw):
            calls.append((method, path, kw.get("data")))
            if path == "/api/info":
                if state["restarted"]:
                    return {"firmware": "3.4.0", "ota_slot": ota_slot, "cpu": {"uptime_s": 3}}
                return {"firmware": "3.3.2", "ota_slot": ota_slot, "cpu": {"uptime_s": 900}}
            if path == "/api/ota" and method == "GET":
                state["restarted"] = end_code in (0, 200)
                return {"busy": False, "got": len(IMG), "size": len(IMG), "code": end_code, "error": "MD5 Check Failed"}
            return {}
        return calls, request

    def run_update(self, **kw):
        calls, request = self.fake_deck(**kw)
        firmware._jobs[self.dev.pk] = {"stage": "building", "progress": 0, "error": "", "version": "3.4.0", "auto": False}

        def build():
            firmware._image.update(version="3.4.0", data=IMG, md5="abc")
            return "3.4.0", IMG
        with mock.patch("deck.firmware.build", side_effect=build), \
                mock.patch("deck.board.BoardClient._request", side_effect=request), \
                mock.patch("deck.firmware.time.sleep"):
            firmware._run(self.dev.pk)
        return calls, firmware.job(self.dev)

    def test_build_send_download_restart(self):
        calls, job = self.run_update()
        self.assertEqual(job["stage"], "done", job.get("error"))
        self.report.assert_called_once_with("3.4.0")              # the Version & UI report, right after
        post = [c for c in calls if c[:2] == ("POST", "/api/ota")][0]
        self.assertEqual(post[2], {"v": "3.4.0", "size": len(IMG), "md5": "abc"})

    def test_a_deck_without_a_second_slot_is_told_to_flash_by_usb(self):
        calls, job = self.run_update(ota_slot=0)
        self.assertEqual(job["stage"], "failed")
        self.assertIn("USB", job["error"])
        self.report.assert_not_called()                          # no report for an update that did not happen
        self.assertFalse([c for c in calls if c[1] == "/api/ota"])

    def test_the_deck_restarted_before_the_manager_saw_it_written(self):
        """The deck restarts 1.5 s after the write: the next status is a fresh one (code 0)."""
        calls, job = self.run_update(end_code=0)
        self.assertEqual(job["stage"], "done", job.get("error"))

    def test_the_deck_calls_in_with_the_new_firmware_while_it_can_not_be_reached(self):
        """NUI.os kept saying "downloading 100%" and the old version: it had lost the deck's address."""
        from .board import BoardError
        calls, request = self.fake_deck()
        sent = []

        def lost(method, path, **kw):
            if sent:
                raise BoardError("cannot reach ndeck.local")
            if (method, path) == ("POST", "/api/ota"):
                sent.append(1)
            return request(method, path, **kw)

        def sleep(s):                                           # the deck's lock check comes in
            job = firmware._jobs[self.dev.pk]
            if "back" in job:
                return
            job["sent"] -= 60
            firmware.heard(self.dev, "3.4.0", 900)              # it runs since before the update: not it
            self.assertNotIn("back", job)
            firmware.heard(self.dev, "3.4.0", 5)
        firmware._jobs[self.dev.pk] = {"stage": "building", "progress": 0, "error": "", "version": "3.4.0", "auto": False}

        def build():
            firmware._image.update(version="3.4.0", data=IMG, md5="abc")
            return "3.4.0", IMG
        with mock.patch("deck.firmware.build", side_effect=build), \
                mock.patch("deck.board.BoardClient._request", side_effect=lost), \
                mock.patch("deck.firmware.time.sleep", side_effect=sleep):
            firmware._run(self.dev.pk)
        job = firmware.job(self.dev)
        self.assertEqual(job["stage"], "done", job.get("error"))
        self.assertNotIn("sent", job)

    def test_the_lock_check_tells_the_version(self):
        self.dev.last_status = {"firmware": "3.3.2", "ota_slot": 1}
        self.dev.save()
        with mock.patch("deck.firmware.maybe_auto_update"):
            self.client.get("/api/board/lock/?fw=3.4.0&up=12", HTTP_X_API_KEY=self.dev.api_key)
        self.dev.refresh_from_db()
        self.assertEqual(self.dev.last_status, {"firmware": "3.4.0", "ota_slot": 1})

    def update_with_pc_url(self, have, sync_error=None):
        calls, request = self.fake_deck()

        def info_with_url(method, path, **kw):
            r = request(method, path, **kw)
            if path == "/api/info":
                r = {**r, "deck": {"pc_url": have}}
            return r
        firmware._jobs[self.dev.pk] = {"stage": "building", "progress": 0, "error": "", "version": "3.4.0", "auto": False}

        def build():
            firmware._image.update(version="3.4.0", data=IMG, md5="abc")
            return "3.4.0", IMG
        sync = mock.Mock(side_effect=sync_error)
        with mock.patch("deck.firmware.build", side_effect=build), \
                mock.patch("deck.board.BoardClient._request", side_effect=info_with_url), \
                mock.patch("deck.board.BoardClient.auto_pc_url", return_value="http://192.168.1.3:8000"), \
                mock.patch("deck.board.BoardClient.sync", sync), \
                mock.patch("deck.firmware.time.sleep"):
            firmware._run(self.dev.pk)
        return calls, sync, firmware.job(self.dev)

    def test_a_deck_with_an_old_address_of_this_pc_is_synced_first(self):
        """The PC moved to 192.168.1.3; the deck would download from .4 and get nothing."""
        calls, sync, job = self.update_with_pc_url("http://192.168.1.4:8000")
        self.assertEqual(job["stage"], "done", job.get("error"))
        sync.assert_called_once_with(8000, source="api")

    def test_no_sync_when_the_deck_has_this_pcs_address(self):
        calls, sync, job = self.update_with_pc_url("http://192.168.1.3:8000/")
        self.assertEqual(job["stage"], "done", job.get("error"))
        sync.assert_not_called()

    def test_a_failed_sync_stops_the_update_with_the_reason(self):
        from .board import BoardError
        calls, sync, job = self.update_with_pc_url("http://192.168.1.4:8000", sync_error=BoardError("timeout"))
        self.assertEqual(job["stage"], "failed")
        self.assertIn("old address", job["error"])
        self.assertFalse([c for c in calls if c[:2] == ("POST", "/api/ota")])

    def test_a_bad_download_is_reported(self):
        calls, job = self.run_update(end_code=-12)
        self.assertEqual(job["stage"], "failed")
        self.assertIn("MD5", job["error"])


class PanelTests(FirmwareTestCase):
    def setUp(self):
        super().setUp()
        p = mock.patch("deck.lock.push")
        p.start()
        self.addCleanup(p.stop)
        user = get_user_model().objects.create_user("ana", password="deck-pass-2026!")
        self.client.force_login(user)

    def test_status_and_the_update_button(self):
        r = self.client.get(f"/api/devices/{self.dev.pk}/firmware/").json()
        self.assertEqual((r["latest"], r["deck"], r["auto"], r["job"]), ("3.4.0", "3.3.2", True, None))
        with mock.patch("deck.firmware.threading.Thread"):
            r = self.client.post(f"/api/devices/{self.dev.pk}/firmware/").json()
        self.assertEqual(r["job"]["stage"], "building")
        self.assertFalse(r["job"]["auto"])

    def test_the_automatic_switch(self):
        r = self.client.patch(f"/api/devices/{self.dev.pk}/", {"firmware_auto_update": False}, content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.dev.refresh_from_db()
        self.assertFalse(self.dev.firmware_auto_update)
