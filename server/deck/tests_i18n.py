"""The web panel's languages: the phrase tables (deck/i18n/sources), the generated files and the
browser engine (static/deck/i18n.js, run under node)."""
import html
import json
import os
import pathlib
import re
import shutil
import subprocess

from django.test import SimpleTestCase

from .i18n import build

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "static" / "deck" / "i18n"
PAGE = HERE / "templates" / "deck" / "index.html"


class SourceTests(SimpleTestCase):
    def test_every_row_is_complete_and_keeps_its_tokens(self):
        self.assertEqual(build.problems(build.load_rows(), build.load_more()), [])

    def test_the_generated_language_files_match_the_sources(self):
        """Editing deck/i18n/sources/*.txt without running build.py leaves the browser on stale text."""
        for lang, table in build.tables(build.load_rows()).items():
            self.assertEqual((OUT / f"{lang}.js").read_text(encoding="utf-8"), build.render(lang, table),
                             f"{lang}.js is out of date: run python deck/i18n/build.py")

    def test_every_language_has_the_same_phrases(self):
        keys = {lang: set(t) for lang, t in build.tables(build.load_rows()).items()}
        for lang, k in keys.items():
            self.assertEqual(k, keys["pt-BR"], lang)
        self.assertGreater(len(keys["pt-BR"]), 100)

    def test_every_phrase_is_on_the_page(self):
        """A row whose English is on no page and in no server message is dead weight (or a typo).
        Text the JavaScript assembles ('Macro saved' + ' - press …') is found by its words."""
        from django.contrib.auth import password_validation
        files = list((HERE / "templates").rglob("*.html")) + [HERE / "static" / "deck" / "i18n.js", HERE / "static" / "deck" / "markets.js",
                                                         HERE / "static" / "deck" / "forecast.js", HERE / "static" / "deck" / "market_studio.js",
                                                         HERE / "static" / "deck" / "wallet.js", HERE / "static" / "deck" / "newsfeed.js",
                                                         HERE / "static" / "deck" / "bot.js", HERE / "static" / "deck" / "prompts.js",
                                                         HERE / "static" / "deck" / "portfolio.js", HERE / "static" / "deck" / "monitor.js",
                                                         HERE / "static" / "deck" / "market_charts.js", HERE / "static" / "deck" / "market_layout.js",
                                                         HERE / "static" / "deck" / "weather.js", HERE / "static" / "deck" / "photo_fx.js"]
        files += [f for f in HERE.glob("*.py") if not f.name.startswith("tests")]
        files += list((HERE / "forecast").glob("*.py"))                  # the forecasts' steps, scenarios, features
        files.append(pathlib.Path(password_validation.__file__))          # Django's password messages
        files.append(HERE.parent.parent / "tools" / "version_report" / "run.py")   # the report's steps, shown in the panel
        src = " ".join(f.read_text(encoding="utf-8") for f in files).replace("\\'", "'").replace("\\\\", "\\")
        page = re.sub(r"\s+", " ", html.unescape(src))
        words = set(re.findall(r"[a-z']+", page.lower()))   # any case: WWW_SEARCH -> "Www search", 'TODAY'
        missing = []
        for en in build.tables(build.load_rows())["pt-BR"]:
            for part in (p.strip() for p in re.split(r"\{\d+\}", en)):
                if part and part not in page and not set(re.findall(r"[a-z']+", part.lower())) <= words:
                    missing.append(en)
                    break
        self.assertEqual(missing, [])

    def test_no_english_left_in_ja_zh_ru_and_ar(self):
        tables = build.tables(build.load_rows())
        for lang in ("ja", "zh", "ru", "ar"):
            same = [en for en, tr in tables[lang].items() if en == tr and len(en) > 20]
            self.assertEqual(same, [], f"{lang}: long phrases left in English")


class EngineTests(SimpleTestCase):
    """The runtime translator run under node with a stub DOM."""

    def run_engine(self, lang, inputs):
        node = os.environ.get("NODE") or shutil.which("node")
        if not node:
            self.skipTest("node is not installed (or set NODE)")
        r = subprocess.run([node, str(HERE / "i18n" / "js_harness" / "engine_check.js"), lang,
                            str(OUT / f"{lang}.js"), json.dumps(inputs)],
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_exact_phrases_keep_their_whitespace_and_unknown_text_stays(self):
        got = self.run_engine("pt-BR", ["Sync to deck", "  Pages \n", "Zorblax 42"])
        self.assertEqual(got, ["Sincronizar com o deck", "  Páginas \n", "Zorblax 42"])

    def test_patterns_fill_in_values_and_can_reorder_them(self):
        self.assertEqual(self.run_engine("pt-BR", ["Page 3 of 7: Gaming"]), ["Página 3 de 7: Gaming"])
        self.assertEqual(self.run_engine("ja", ["Page 3 of 7: Gaming"]), ["3/7 ページ: Gaming"])
        self.assertEqual(self.run_engine("fr", ["On: syncs send only these 4 of 7 pages, compressed, in E-ink."]),
                         ["Activé : les synchronisations n'envoient que ces 4 pages sur 7, compressées, en E-ink."])

    def test_a_value_that_is_a_phrase_is_translated_too(self):
        self.assertEqual(self.run_engine("de", ["Keys  (Alt+2)"]), ["Tasten (Alt+2)"])

    def test_english_has_no_phrase_file(self):
        self.assertFalse((OUT / "en.js").exists())
