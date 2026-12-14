"""The Store (deck/store.py): the checks on an add-on, the catalog (GitHub, then the copy on this PC),
install, update and remove, and the packs in store/addons."""
import copy
import json
import subprocess
import sys
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from . import store
from .models import Button, Device, InstalledAddon, Macro, Page


def pack(**over):
    a = {"id": "demo-pack", "name": "Demo pack", "version": "1.0.0", "author": "Tests", "category": "office",
         "icon": "star", "color": "#2e6bd1", "os": "", "description": "A pack for the tests.",
         "macros": [{"name": "Hello", "steps": [{"op": "text", "text": "hi"}]}],
         "pages": [{"name": "Demo A", "buttons": [
             {"position": 0, "label": "Copy", "key": "c", "ctrl": True, "icon_name": "content_copy", "color": "#2e6bd1"},
             {"position": 1, "label": "Hi", "action": "macro", "macro": "Hello", "color": "#27ae60"}]},
             {"name": "Demo B", "buttons": [{"label": "Vol +", "action": "media", "media": "VOLUME_UP", "color": "#34495e"}]}]}
    a.update(over)
    return a


def catalog_of(*addons):
    return json.dumps({"ndeck_store": 1, "addons": list(addons)}).encode()


class Checks(TestCase):
    def test_a_good_pack_passes(self):
        self.assertEqual(store.problems(pack()), [])

    def test_a_key_that_opens_programs_is_refused(self):
        a = pack()
        a["pages"][0]["buttons"].append({"position": 5, "label": "Run", "action": "app", "color": "#2e6bd1"})
        self.assertTrue(any("action 'app'" in p for p in store.problems(a)))

    def test_program_fields_are_refused_even_on_a_keys_key(self):
        a = pack()
        a["pages"][0]["buttons"][0]["app_target"] = "cmd.exe"
        self.assertTrue(any("app_target" in p for p in store.problems(a)))

    def test_bad_fields(self):
        cases = {"id": "No Caps", "version": "1.0", "category": "toys", "icon": "not_an_icon",
                 "color": "red", "os": "amiga", "description": "x" * 241}
        for field, value in cases.items():
            with self.subTest(field=field):
                self.assertTrue(any(field in p for p in store.problems(pack(**{field: value}))), field)

    def test_keys_media_and_macros_are_checked(self):
        a = pack()
        a["pages"][0]["buttons"][0]["key"] = "NOPE"
        a["pages"][1]["buttons"][0]["media"] = "LOUDER"
        a["pages"][0]["buttons"][1]["macro"] = "Missing"
        p = " ".join(store.problems(a))
        self.assertIn("unknown key", p)
        self.assertIn("unknown media key", p)
        self.assertIn("'Missing' is not in this add-on", p)

    def test_too_many_pages_and_repeated_positions(self):
        self.assertTrue(store.problems(pack(pages=[pack()["pages"][0]] * 5)))
        a = pack()
        a["pages"][0]["buttons"][1]["position"] = 0
        self.assertTrue(any("position" in p for p in store.problems(a)))


@override_settings(DECK_STORE_URL="https://example.invalid/catalog.json")
class Catalog(TestCase):
    def setUp(self):
        store._cache.update(at=0.0, data=None)

    def _github(self, body=None, error=None):
        r = mock.Mock(content=body or b"", raise_for_status=mock.Mock())
        return mock.patch("requests.get", side_effect=error, return_value=r)

    def test_from_github(self):
        with self._github(catalog_of(pack())):
            c = store.catalog(refresh=True)
        self.assertEqual((c["source"], list(c["addons"]), c["error"]), ("github", ["demo-pack"], ""))

    def test_offline_uses_the_copy_on_this_pc(self):
        with self._github(error=OSError("no internet")):
            c = store.catalog(refresh=True)
        self.assertEqual(c["source"], "local")
        self.assertIn("no internet", c["error"])
        self.assertIn("microsoft-teams", c["addons"])

    def test_a_bad_add_on_is_left_out(self):
        bad = pack(id="bad-pack")
        bad["pages"][0]["buttons"][0]["action"] = "app"
        with self._github(catalog_of(pack(), bad)):
            c = store.catalog(refresh=True)
        self.assertEqual((list(c["addons"]), c["skipped"]), (["demo-pack"], 1))

    def test_not_a_catalog_falls_back(self):
        with self._github(b'{"hello": 1}'):
            self.assertEqual(store.catalog(refresh=True)["source"], "local")

    def test_cached_until_refresh(self):
        with self._github(catalog_of(pack())) as get:
            store.catalog(refresh=True)
            store.catalog()
            self.assertEqual(get.call_count, 1)
            store.catalog(refresh=True)
            self.assertEqual(get.call_count, 2)


class InstallTests(TestCase):
    def setUp(self):
        self.device = Device.objects.create(name="Deck", host="ndeck.local")
        Page.objects.create(device=self.device, name="Home", order=0)
        Page.objects.create(device=self.device, name="Last", order=1)
        self.addons = {"demo-pack": pack()}
        p = mock.patch.object(store, "catalog", lambda refresh=False: {"addons": self.addons, "source": "github", "error": "", "skipped": 0, "at": 0})
        p.start()
        self.addCleanup(p.stop)

    def names(self):
        return list(self.device.pages.order_by("order").values_list("name", flat=True))

    def test_install_adds_the_pages_and_the_macro(self):
        inst = store.install(self.device, "demo-pack")
        self.assertEqual(self.names(), ["Home", "Last", "Demo A", "Demo B"])
        hi = Button.objects.get(page__name="Demo A", position=1)
        self.assertEqual((hi.action, hi.macro.name, hi.macro.steps), ("macro", "Hello", [{"op": "text", "text": "hi"}]))
        copy_key = Button.objects.get(page__name="Demo A", position=0)
        self.assertEqual((copy_key.key, copy_key.ctrl, copy_key.app_target), ("c", True, ""))
        self.assertEqual((inst.version, len(inst.pages), len(inst.macros)), ("1.0.0", 2, 1))

    def test_a_macro_name_you_use_already_gets_a_number(self):
        Macro.objects.create(name="Hello", steps=[])
        store.install(self.device, "demo-pack")
        self.assertEqual(Button.objects.get(page__name="Demo A", position=1).macro.name, "Hello (2)")

    def test_no_room_on_the_deck(self):
        for i in range(Page.MAX_PER_DEVICE - 3):
            Page.objects.create(device=self.device, name=f"P{i}", order=10 + i)
        with self.assertRaisesRegex(store.StoreError, "room for 1 more"):
            store.install(self.device, "demo-pack")
        self.assertFalse(InstalledAddon.objects.exists())

    def test_update_replaces_the_pages_where_they_were(self):
        store.install(self.device, "demo-pack")
        Page.objects.filter(name="Last").update(order=99)          # you moved a page of yours below
        new = pack(version="1.1.0")
        new["pages"][0]["name"] = "Demo A2"
        self.addons["demo-pack"] = new
        listing = store.listing(self.device)
        self.assertTrue(next(a for a in listing["addons"] if a["id"] == "demo-pack")["update"])
        store.install(self.device, "demo-pack")
        self.assertEqual(self.names(), ["Home", "Demo A2", "Demo B", "Last"])
        self.assertEqual(Macro.objects.count(), 1)
        self.assertEqual(InstalledAddon.objects.get().version, "1.1.0")

    def test_remove_takes_its_pages_and_unused_macros(self):
        store.install(self.device, "demo-pack")
        self.assertEqual(store.remove(self.device, "demo-pack"), 2)
        self.assertEqual(self.names(), ["Home", "Last"])
        self.assertFalse(Macro.objects.exists())
        self.assertFalse(InstalledAddon.objects.exists())

    def test_remove_keeps_a_macro_you_put_on_your_own_key(self):
        store.install(self.device, "demo-pack")
        hello = Macro.objects.get()
        Button.objects.create(page=Page.objects.get(name="Home"), position=0, label="Mine", action="macro", macro=hello)
        store.remove(self.device, "demo-pack")
        self.assertTrue(Macro.objects.filter(pk=hello.pk).exists())

    def test_an_add_on_gone_from_the_store_can_still_be_removed(self):
        store.install(self.device, "demo-pack")
        self.addons.clear()
        gone = store.listing(self.device)["addons"]
        self.assertEqual([(a["id"], a.get("gone")) for a in gone], [("demo-pack", True)])
        store.remove(self.device, "demo-pack")


class Api(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("u", password="pw-12345-long"))
        self.device = Device.objects.create(name="Deck", host="ndeck.local")
        store._cache.update(at=0.0, data=None)
        p = mock.patch("requests.get", side_effect=OSError("offline"))
        p.start()
        self.addCleanup(p.stop)

    def test_list_install_remove(self):
        r = self.client.get(f"/api/store/?device={self.device.pk}").json()
        self.assertEqual(r["source"], "local")
        self.assertIn("discord", [a["id"] for a in r["addons"]])
        r = self.client.post("/api/store/install/", {"device": self.device.pk, "id": "discord"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(self.device.pages.values_list("name", flat=True)), ["Discord"])
        listed = self.client.get(f"/api/store/?device={self.device.pk}").json()["addons"]
        self.assertEqual(next(a for a in listed if a["id"] == "discord")["installed"], "1.0.0")
        r = self.client.post("/api/store/remove/", {"device": self.device.pk, "id": "discord"},
                             content_type="application/json")
        self.assertEqual(r.json(), {"removed": 1})

    def test_unknown_add_on(self):
        r = self.client.post("/api/store/install/", {"device": self.device.pk, "id": "nope"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("not in the Store", r.json()["error"])


class Packs(TestCase):
    def test_the_store_folder_is_valid_and_the_catalog_up_to_date(self):
        """store/addons/*.json edited without running tools/store_build.py leaves GitHub on the old catalog."""
        r = subprocess.run([sys.executable, str(settings.DECK_ROOT / "tools" / "store_build.py"), "--check"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_catalog_version_goes_up_when_an_add_on_changes(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("store_build", settings.DECK_ROOT / "tools" / "store_build.py")
        sb = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sb)
        with mock.patch.object(sb, "current", return_value=("1.3.0", [pack()])):
            self.assertEqual(sb.next_version([pack()]), "1.3.0")                  # nothing changed
            self.assertEqual(sb.next_version([pack(version="1.0.1")]), "1.4.0")
        with mock.patch.object(sb, "current", return_value=("", [])):
            self.assertEqual(sb.next_version([pack()]), "1.0.0")
        block = sb.readme_block([pack()], "1.4.0")
        self.assertIn("**Catalog version 1.4.0** · 1 add-on", block)
        self.assertIn("| Demo pack | 1.0.0 | office |", block)
