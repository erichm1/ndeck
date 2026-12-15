"""The Version & UI report from the web panel (version_report.py) and its runner's bookkeeping
(tools/version_report/run.py): admins only, this PC only, one run at a time, only new releases."""
import ast
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase
from rest_framework.test import APIClient

from . import version_report

PASSWORD = "Correct-Horse-42"
TAGS = ["v1.0.0", "v1.1.0", "v1.2.0"]


class ReportTests(TestCase):
    def setUp(self):
        self.R = version_report.runner()
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        paths = {"REPORTS": self.dir, "CACHE": self.dir / "cache", "WORK": self.dir / "work",
                 "PROGRESS": self.dir / "progress.json", "PDF": self.dir / "report.pdf"}
        for k, v in paths.items():
            p = mock.patch.object(self.R, k, v)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(self.R, "tags", return_value=list(TAGS))
        p.start()
        self.addCleanup(p.stop)
        self.popen = mock.patch("deck.version_report.subprocess.Popen").start()
        self.addCleanup(mock.patch.stopall)
        User = get_user_model()
        self.admin = User.objects.create_user("boss", "", PASSWORD, is_staff=True)
        User.objects.create_user("ana", "", PASSWORD)
        self.c = APIClient()
        self.assertTrue(self.c.login(username="boss", password=PASSWORD))

    def cache(self, *tags):
        for t in tags:
            (self.dir / "cache" / t).mkdir(parents=True, exist_ok=True)
            (self.dir / "cache" / t / "meta.json").write_text(json.dumps({"tag": t, "group": t}))

    def test_status_lists_the_new_releases(self):
        self.cache("v1.0.0")
        s = self.c.get("/api/report/").json()
        self.assertEqual((s["releases"], s["in_report"], s["pending"]), (3, 1, ["v1.1.0", "v1.2.0"]))
        self.assertFalse(s["running"])
        self.assertFalse(s["up_to_date"])
        self.assertIsNone(s["pdf"])

    def test_build_starts_one_run_for_the_new_releases_only(self):
        self.cache("v1.0.0")
        r = self.c.post("/api/report/build/")
        self.assertEqual(r.status_code, 202, r.content)
        self.popen.assert_called_once()
        self.assertTrue(str(self.popen.call_args[0][0][1]).endswith("run.py"))
        mark = json.loads((self.dir / "progress.json").read_text())
        self.assertEqual((mark["versions"], mark["total"]), (["v1.1.0", "v1.2.0"], 4 * 2 + 1))
        self.assertTrue(r.json()["running"])
        again = self.c.post("/api/report/build/")              # a second press while it runs: refused
        self.assertEqual(again.status_code, 409)
        self.popen.assert_called_once()

    def test_nothing_new_means_up_to_date_and_no_run(self):
        self.cache(*TAGS)
        self.R.PDF.write_bytes(b"%PDF-1.7 test")
        s = self.c.get("/api/report/").json()
        self.assertTrue(s["up_to_date"])
        self.assertEqual(s["pdf"]["size"], 13)
        r = self.c.post("/api/report/build/")
        self.assertEqual(r.status_code, 400)
        self.popen.assert_not_called()

    def test_all_cached_but_no_pdf_builds_only_the_pdf(self):
        self.cache(*TAGS)
        self.assertEqual(self.c.post("/api/report/build/").status_code, 202)
        self.assertEqual(json.loads((self.dir / "progress.json").read_text())["total"], 1)

    def test_a_run_whose_heartbeat_stopped_is_not_running(self):
        (self.dir / "progress.json").write_text(json.dumps({"running": True, "beat": time.time() - 120, "step": 3,
                                                            "total": 9, "error": ""}))
        s = self.c.get("/api/report/").json()
        self.assertFalse(s["running"])
        self.assertIn("stopped", s["progress"]["error"])
        self.assertEqual(self.c.post("/api/report/build/").status_code, 202)   # it can be started again

    def test_the_pdf_is_served(self):
        self.assertEqual(self.c.get("/api/report/pdf/").status_code, 404)
        self.R.PDF.write_bytes(b"%PDF-1.7 test")
        r = self.c.get("/api/report/pdf/")
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "application/pdf"))
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1.7 test")
        self.assertIn("attachment", self.c.get("/api/report/pdf/?download=1")["Content-Disposition"])

    def test_admins_only(self):
        c = APIClient()
        self.assertTrue(c.login(username="ana", password=PASSWORD))
        for url in ("/api/report/", "/api/report/pdf/"):
            self.assertEqual(c.get(url).status_code, 403)
        self.assertEqual(c.post("/api/report/build/").status_code, 403)
        self.popen.assert_not_called()

    def test_never_from_the_network(self):
        lan = Client(REMOTE_ADDR="192.168.1.50")
        lan.force_login(self.admin)
        self.assertEqual(lan.get("/api/report/").status_code, 403)
        self.assertEqual(lan.post("/api/report/build/").status_code, 403)
        self.popen.assert_not_called()


class RunnerTests(TestCase):
    """tools/version_report/run.py: what it keeps away from the releases it builds and runs."""
    def setUp(self):
        self.R = version_report.runner()

    def test_old_releases_never_see_the_managers_secrets(self):
        with mock.patch.dict(os.environ, {"DECK_API_KEY": "sentinel-k-91", "WIFI_PASSWORD": "sentinel-p-92",
                                          "DJANGO_SECRET_KEY": "sentinel-s-93", "DJANGO_SETTINGS_MODULE": "x"}):
            env = self.R.child_env()
        for k in ("DECK_API_KEY", "WIFI_PASSWORD", "DJANGO_SECRET_KEY", "DJANGO_SETTINGS_MODULE"):
            self.assertNotIn(k, env)
        self.assertIn("PATH", env)
        for v in ("sentinel-k-91", "sentinel-p-92", "sentinel-s-93"):
            self.assertNotIn(v, self.R.PLACEHOLDER_ENV)

    def test_a_release_is_extracted_and_its_tar_removed(self):
        # git archive writes to a file: read from its pipe, the tar reader stopped at the end marker with
        # git's padding still in the pipe, and v8.4.0 waited on git for ever (it depends on how the reads split)
        import subprocess
        import threading
        repo, out = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, repo, True)
        self.addCleanup(shutil.rmtree, out, True)
        g = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                      check=True, capture_output=True)
        g("init", "-q")
        (repo / "a.txt").write_text("x")
        g("add", "a.txt")
        g("commit", "-q", "-m", "one")
        g("tag", "v1.0.0")
        dest = out / "v1.0.0"
        with mock.patch.object(self.R, "REPO", repo):
            t = threading.Thread(target=self.R.extract, args=("v1.0.0", dest), daemon=True)
            t.start()
            t.join(60)
        self.assertFalse(t.is_alive(), "git archive and the tar reader waited on each other")
        self.assertEqual((dest / "a.txt").read_text(), "x")
        self.assertTrue((dest / ".env").is_file())
        self.assertFalse((out / "v1.0.0.tar").exists())

    def test_the_managers_starting_mark_is_not_another_run(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.object(self.R, "PROGRESS", d / "progress.json"):
            (d / "progress.json").write_text(json.dumps({"running": True, "starting": True, "beat": time.time()}))
            self.assertTrue(self.R.running()["starting"])     # running() sees it; main() lets itself start
            (d / "progress.json").write_text(json.dumps({"running": True, "beat": time.time() - 999}))
            self.assertIsNone(self.R.running())


class ReportLanguageTests(TestCase):
    """The report in the panel's language: one PDF per language, built on its own when it is missing."""
    def setUp(self):
        self.R = version_report.runner()
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        for k, v in {"REPORTS": self.dir, "CACHE": self.dir / "cache", "PROGRESS": self.dir / "progress.json",
                     "PDF": self.dir / "report.pdf"}.items():
            p = mock.patch.object(self.R, k, v)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(self.R, "tags", return_value=list(TAGS))
        p.start()
        self.addCleanup(p.stop)
        self.popen = mock.patch("deck.version_report.subprocess.Popen").start()
        self.addCleanup(mock.patch.stopall)
        get_user_model().objects.create_user("boss", "", PASSWORD, is_staff=True)
        self.c = APIClient()
        self.assertTrue(self.c.login(username="boss", password=PASSWORD))

    def cache(self, *tags):
        for t in tags:
            (self.dir / "cache" / t).mkdir(parents=True, exist_ok=True)
            (self.dir / "cache" / t / "meta.json").write_text(json.dumps({"tag": t, "group": t}))

    def test_a_language_without_its_pdf_builds_only_that_pdf(self):
        self.cache(*TAGS)
        self.R.PDF.write_bytes(b"%PDF en")
        self.assertTrue(self.c.get("/api/report/").json()["up_to_date"])
        s = self.c.get("/api/report/?lang=ru").json()
        self.assertEqual((s["lang"], s["up_to_date"], s["pdf"]), ("ru", False, None))
        r = self.c.post("/api/report/build/?lang=ru")
        self.assertEqual(r.status_code, 202, r.content)
        self.assertEqual(self.popen.call_args[0][0][-2:], ["--lang", "ru"])
        self.assertEqual(json.loads((self.dir / "progress.json").read_text())["total"], 1)

    def test_new_releases_rebuild_every_language_that_has_a_pdf(self):
        self.cache("v1.0.0")
        self.R.pdf_path("ar").write_bytes(b"%PDF ar")
        self.R.pdf_path("de").write_bytes(b"%PDF de")
        self.assertEqual(self.R.pdf_langs("ja", True), ["ja", "de", "ar"])
        self.assertEqual(self.R.pdf_langs("ja", False), ["ja"])
        self.assertEqual(self.c.post("/api/report/build/?lang=ja").status_code, 202)
        self.assertEqual(json.loads((self.dir / "progress.json").read_text())["total"], 4 * 2 + 3)

    def test_each_language_gets_its_own_pdf(self):
        self.R.PDF.write_bytes(b"%PDF en")
        self.R.pdf_path("pt-BR").write_bytes(b"%PDF pt")
        self.assertEqual(self.R.pdf_path("pt-BR").name, "report.pt-BR.pdf")
        r = self.c.get("/api/report/pdf/?lang=pt-BR&download=1")
        self.assertEqual(b"".join(r.streaming_content), b"%PDF pt")
        self.assertIn("report.pt-BR.pdf", r["Content-Disposition"])
        self.assertEqual(self.c.get("/api/report/?lang=pt-BR").json()["pdf"]["url"], "/api/report/pdf/?lang=pt-BR")
        self.assertEqual(self.c.get("/api/report/pdf/?lang=fr").status_code, 404)
        unknown = self.c.get("/api/report/pdf/?lang=xx%2F..%2Fx")          # not a language: English
        self.assertEqual(b"".join(unknown.streaming_content), b"%PDF en")


class ReportTranslationTests(SimpleTestCase):
    """tools/version_report/i18n/<lang>.json: every text of the report and every hand-written note."""
    def setUp(self):
        self.R = version_report.runner()
        self.dir = version_report.tool_dir()
        tree = ast.parse((self.dir / "pdf.py").read_text(encoding="utf-8"))
        self.ui = next(ast.literal_eval(n.value) for n in tree.body
                       if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "UI")
        self.notes = json.loads((self.dir / "notes.json").read_text(encoding="utf-8"))

    @staticmethod
    def marks(s):
        return sorted(re.findall(r"\{\w+\}", s)), sorted(re.findall(r"</?\w+>", s))

    def test_the_report_speaks_the_panels_languages(self):
        from deck.i18n import build
        self.assertEqual(self.R.LANGS, ["en"] + build.LANGS)

    def test_every_language_has_every_text_and_note(self):
        for lang in self.R.LANGS[1:]:
            with self.subTest(lang=lang):
                tr = json.loads((self.dir / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
                self.assertEqual(set(tr["ui"]), set(self.ui))
                for k, en in self.ui.items():
                    self.assertTrue(tr["ui"][k].strip(), k)
                    self.assertEqual(self.marks(tr["ui"][k]), self.marks(en), k)
                self.assertEqual(set(tr["notes"]), set(self.notes))
                for tag, n in self.notes.items():
                    t = tr["notes"][tag]
                    self.assertTrue(t["summary"].strip(), tag)
                    self.assertEqual((len(t["web"]), len(t["deck"])), (len(n["web"]), len(n["deck"])), tag)
                    self.assertNotIn("kind", t, tag)                 # the kind is not translated: it picks the colour

