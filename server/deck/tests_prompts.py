"""Prompts (deck/llm.py, deck/speech.py, deck/prompt_views.py) and the position (deck/geo.py)."""
import io
import json
import wave
from unittest import mock

import numpy as np
from django.contrib.auth.models import User
from django.test import Client, TestCase
from PIL import Image

from deck import geo, keymap, llm, rag, speech
from deck.models import Button, Device, Prompt, PromptSettings

_no_push = mock.patch("deck.lock.push")          # a login tells the deck in a thread: not in these tests


_no_embed = mock.patch("deck.rag.embed", side_effect=rag.RagError("no embedding model in tests"))


_open = mock.patch("deck.vault_views.prompts_guard", return_value=None)   # the code lock: tests_memory.LockTests


def setUpModule():
    _no_push.start()
    _no_embed.start()
    _open.start()


def tearDownModule():
    _no_push.stop()
    _no_embed.stop()
    _open.stop()


class SyncThread:
    """Runs a background job at once (the test's database transaction is the job's too)."""
    def __init__(self, target=None, args=(), kwargs=None, **_):
        self.target, self.args, self.kwargs = target, args, kwargs or {}

    def start(self):
        self.target(*self.args, **self.kwargs)


def ollama_reply(chunks, status=200):
    """A fake streaming answer of /api/chat."""
    r = mock.MagicMock()
    r.status_code = status
    r.raise_for_status.return_value = None
    lines = [json.dumps({"message": {"content": c}, "done": False}).encode() for c in chunks]
    lines.append(json.dumps({"message": {"content": ""}, "done": True}).encode())
    r.iter_lines.return_value = lines
    r.__enter__.return_value = r
    return r


def reset_live():
    llm._live.update(id=None, uid="", state="idle", text="", answer="", model="", error="", source="", started=0.0)


class DeckTextTests(TestCase):
    def test_markdown_and_quotes_go_accents_stay(self):
        s = llm.deck_text("## Título\n**Olá**, “mundo” — ação… `x`")
        self.assertEqual(s, 'Título\nOlá, "mundo" - ação... x')

    def test_characters_the_deck_cannot_draw(self):
        self.assertEqual(llm.deck_text("Größe naïve 中文 ok 🙂"), "Grosse naive  ok")
        self.assertEqual(llm.deck_text("a" * 50, 10), "a" * 10)

    def test_every_deck_character_is_in_the_font(self):
        import re
        from pathlib import Path
        src = (Path(__file__).resolve().parents[2] / "tools" / "make_vlw.py").read_text(encoding="utf-8")
        latin = set(re.search(r'^LATIN = list\("([^"]+)"\)', src, re.M).group(1))
        self.assertEqual({c for c in llm.DECK_CHARS if ord(c) > 0x7E} - {"°", "·"}, latin)


@mock.patch("deck.llm.threading.Thread", SyncThread)
@mock.patch("deck.llm.ensure_running", return_value=True)
class AskTests(TestCase):
    def setUp(self):
        reset_live()
        self.dev = Device.objects.create(api_key="k" * 20)
        self.user = User.objects.create_user("ana", password="pw-123456", is_staff=True)

    def test_an_answer_streams_in_and_is_kept(self, _run):
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply(["Olá", ", tudo", " bem?"])) as post:
            p = llm.ask("Oi", user=self.user, device=self.dev)
        p.refresh_from_db()
        self.assertEqual((p.state, p.answer, p.source, p.model), ("done", "Olá, tudo bem?", "deck", "qwen2.5:1.5b"))
        self.assertIsNotNone(p.finished)
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["messages"][1], {"role": "user", "content": "Oi"})
        self.assertIn("at most 120 words", body["messages"][0]["content"])
        d = llm.deck_state()
        self.assertEqual((d["st"], d["a"], d["q"]), ("done", "Olá, tudo bem?", "Oi"))

    def test_options_against_loops_and_for_the_length(self, _run):
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply(["Oi"])) as post:
            llm.ask("Oi")
        opts = post.call_args.kwargs["json"]["options"]
        self.assertGreater(opts["repeat_penalty"], 1)
        self.assertEqual(opts["num_predict"], 120 * 5 // 2 + 40)

    def test_an_answer_that_loops_is_cut_where_the_loop_starts(self, _run):
        """A real answer of qwen2.5:1.5b: 'Nanjing, Ningbo, Ningbo, Ningbo, …' without end."""
        chunks = ["As províncias: Anhui, Hubei, Nanjing, Ningbo"] + [", Ningbo"] * 40
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply(chunks)):
            p = llm.ask("Quais as províncias da China?")
        p.refresh_from_db()
        self.assertEqual((p.state, p.answer), ("done", "As províncias: Anhui, Hubei, Nanjing, Ningbo …"))

    def test_loops_of_a_few_words_and_answers_that_dont_loop(self, _run):
        cut = llm.looping("Sim. " + "eu acho que " * 4)
        self.assertEqual(cut, len("Sim. eu acho que "))
        for ok in ("muito muito bom", "Paris é a capital da França.", "um, dois, três, um, dois, quatro",
                   "Ningbo, Ningbo, Ningbo, Ningbo"):
            self.assertIsNone(llm.looping(ok), ok)

    def test_a_model_not_downloaded(self, _run):
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply([], status=404)):
            p = llm.ask("Oi")
        p.refresh_from_db()
        self.assertEqual(p.state, "error")
        self.assertIn("not downloaded", p.error)

    def test_ollama_not_running(self, run):
        run.return_value = False
        p = llm.ask("Oi")
        p.refresh_from_db()
        self.assertEqual(p.state, "error")
        self.assertIn("Ollama is not running", p.error)

    def test_one_prompt_at_a_time_and_not_empty(self, _run):
        with self.assertRaises(llm.LLMError):
            llm.ask("   ")
        llm._live["state"] = "run"
        with self.assertRaises(llm.LLMError):
            llm.ask("Oi")

    def test_auto_speak(self, _run):
        cfg = PromptSettings.get()
        cfg.auto_speak, cfg.speak = True, "both"
        cfg.save()
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply(["Sim"])), \
             mock.patch("deck.speech.say") as say:
            llm.ask("Oi")
        self.assertEqual(say.call_args.args[0], "Sim")


@mock.patch("deck.llm.threading.Thread", SyncThread)
@mock.patch("deck.llm.ensure_running", return_value=True)
class DeckEndpointTests(TestCase):
    def setUp(self):
        reset_live()
        self.dev = Device.objects.create(api_key="k" * 20)
        self.user = User.objects.create_user("ana", password="pw-123456", is_staff=True)
        self.c = Client()
        p = mock.patch("deck.prompt_views.lock.logged_in_user", return_value=self.user)
        self.logged = p.start()
        self.addCleanup(p.stop)

    def deck(self, method, path, **kw):
        return getattr(self.c, method)(path, HTTP_X_API_KEY="k" * 20, **kw)

    def test_key_and_lock(self, _run):
        self.assertEqual(self.c.get("/api/board/prompt/").status_code, 401)
        self.logged.return_value = None
        self.assertEqual(self.deck("get", "/api/board/prompt/").status_code, 423)

    def test_send_from_the_deck(self, _run):
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply(["Paris"])):
            r = self.deck("post", "/api/board/prompt/?t=Capital%20da%20Fran%C3%A7a%3F")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["a"], "Paris")
        p = Prompt.objects.get()
        self.assertEqual((p.text, p.user, p.device, p.source), ("Capital da França?", self.user, self.dev, "deck"))
        self.assertEqual(self.deck("get", "/api/board/prompt/").json()["st"], "done")

    def test_a_busy_model_says_why(self, _run):
        llm._live["state"] = "run"
        r = self.deck("post", "/api/board/prompt/?t=Oi")
        self.assertEqual(r.status_code, 409)
        self.assertIn("Another prompt", r.json()["e"])

    def test_listen_speak_stop(self, _run):
        with mock.patch("deck.speech.listen") as listen:
            self.assertEqual(self.deck("post", "/api/board/prompt/listen/").status_code, 200)
        listen.assert_called_once()
        self.assertEqual(self.deck("post", "/api/board/prompt/speak/").status_code, 409)   # no answer yet
        llm._live["answer"] = "Olá"
        with mock.patch("deck.speech.say") as say:
            self.deck("post", "/api/board/prompt/speak/?w=deck")
        self.assertEqual(say.call_args.kwargs["where"], "deck")
        with mock.patch("deck.speech.stop") as stop:
            self.deck("post", "/api/board/prompt/stop/")
        stop.assert_called_once()

    def test_the_answer_as_sound(self, _run):
        self.assertEqual(self.deck("get", "/api/board/prompt/audio/").status_code, 404)
        with mock.patch("deck.speech._pcm", b"\x80" * 800):
            r = self.deck("get", "/api/board/prompt/audio/")
        self.assertEqual((r.status_code, len(r.content), r["X-Rate"]), (200, 800, "8000"))
        self.assertEqual(self.c.get("/api/board/prompt/audio/").status_code, 401)


@mock.patch("deck.llm.threading.Thread", SyncThread)
@mock.patch("deck.llm.ensure_running", return_value=True)
class PanelTests(TestCase):
    def setUp(self):
        reset_live()
        p = mock.patch("deck.speech.voices", return_value=[])     # no Windows voices in tests
        p.start()
        self.addCleanup(p.stop)
        self.user = User.objects.create_user("ana", password="pw-123456", is_staff=True)
        self.c = Client()

    def test_login_first(self, _run):
        self.assertIn(self.c.get("/api/prompts/").status_code, (302, 401))

    def test_send_history_and_settings(self, _run):
        self.c.force_login(self.user)
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply(["42"])), \
             mock.patch("deck.llm.status", return_value={"ok": True, "models": [], "version": "1", "installed": True, "error": "", "url": ""}):
            r = self.c.post("/api/prompts/", {"text": "Sentido da vida?"}, content_type="application/json")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual((d["live"]["answer"], d["live"]["source"]), ("42", "web"))
        self.assertEqual(d["thread"][0]["text"], "Sentido da vida?")
        self.assertEqual(d["conversations"][0]["prompts"][0]["answer"], "42")
        r = self.c.post("/api/prompts/settings/", {"model": "llama3.2:1b", "speak": "both", "lang": "en", "max_words": 9999,
                                                   "ollama_url": "http://127.0.0.1:11434"}, content_type="application/json")
        s = r.json()["settings"]
        self.assertEqual((s["model"], s["speak"], s["lang"], s["max_words"]), ("llama3.2:1b", "both", "en", 400))
        self.assertEqual(self.c.post("/api/prompts/settings/", {"ollama_url": "ftp://x"}, content_type="application/json").status_code, 400)
        with mock.patch("deck.llm.status", return_value={"ok": False}):
            self.c.post("/api/prompts/clear/", {}, content_type="application/json")
        self.assertFalse(Prompt.objects.exists())

    def test_a_bad_model_name_is_not_pulled(self, _run):
        self.c.force_login(self.user)
        with mock.patch("deck.llm.status", return_value={"ok": False}):
            r = self.c.post("/api/prompts/pull/", {"model": "x; rm -rf"}, content_type="application/json")
        self.assertEqual(r.status_code, 409)


class SpeechTests(TestCase):
    def wav(self, seconds=0.5, rate=22050):
        t = np.arange(int(seconds * rate)) / rate
        a = (np.sin(2 * np.pi * 440 * t) * 8000).astype("<i2")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(a.tobytes())
        return buf.getvalue()

    def test_the_deck_gets_8_khz_8_bit_as_loud_as_it_can(self):
        pcm = speech.deck_pcm(self.wav())
        self.assertAlmostEqual(len(pcm), 4000, delta=2)
        a = np.frombuffer(pcm, dtype=np.uint8)
        self.assertGreater(a.max(), 240)
        self.assertLess(a.min(), 16)

    def test_say_where(self):
        with mock.patch("deck.speech.threading.Thread", SyncThread), \
             mock.patch("deck.speech.synth", return_value=self.wav()), \
             mock.patch("deck.speech._play_pc") as pc:
            before = speech._s["aver"]
            speech.say("Olá **mundo**", where="deck")
            self.assertEqual(speech._s["aver"], before + 1)
            pc.assert_not_called()
            speech.say("Olá", where="pc")
            pc.assert_called_once()

    def test_a_model_archive_cannot_write_outside(self):
        import tempfile
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("../evil.txt", "x")
        r = mock.Mock(content=buf.getvalue())
        r.raise_for_status.return_value = None
        with tempfile.TemporaryDirectory() as d, self.settings(SPEECH_MODELS_DIR=d), \
             mock.patch("deck.speech.requests.get", return_value=r):
            with self.assertRaises(speech.SpeechError):
                speech.model_path("pt")


class GeoTests(TestCase):
    def setUp(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        o = self.settings(MAP_CACHE_DIR=tmp.name)
        o.enable()
        self.addCleanup(o.disable)
        self.forget()
        geo._maps.clear()

    def forget(self):
        """As if the manager started again."""
        geo._s.update(lat=None, lon=None, acc=None, at=0.0, ver=0, error="")
        geo._loaded.clear()

    def test_a_new_map_only_when_it_moved(self):
        self.assertTrue(geo.set_position(-23.55, -46.63, 50))
        first = geo.state()["ver"]
        self.assertEqual(first, geo.version(-23.55, -46.63))
        self.assertFalse(geo.set_position(-23.5501, -46.6301, 50))     # about 15 m
        self.assertEqual(geo.state()["ver"], first)
        self.assertTrue(geo.set_position(-23.56, -46.63, 50))          # about 1 km
        self.assertNotIn(geo.state()["ver"], (0, first))

    def test_a_restart_keeps_the_position_and_the_maps_version(self):
        """The deck saw version 0 while the manager started again, and lost its map."""
        dev = Device.objects.create(api_key="k" * 20)
        geo.set_position(48.85837, 2.29448, 100)
        before = geo.board_fields(dev)
        self.forget()
        self.assertEqual(geo.board_fields(dev), before)
        self.assertFalse(geo.set_position(48.85839, 2.29449, 100))   # the same place: no new map

    def test_the_panel_shows_the_map(self):
        """The Position card's image: it failed (500) for everyone while the login check wanted a DRF request."""
        c = Client()
        self.assertEqual(c.get("/api/geo/map.png").status_code, 401)
        c.force_login(User.objects.create_user("ana", password="x"))
        self.assertEqual(c.get("/api/geo/map.png").status_code, 404)               # no position yet
        geo.set_position(48.8584, 2.2945, 80)
        with mock.patch("deck.geo._tile", return_value=Image.new("RGB", (256, 256), (240, 240, 240))):
            r = c.get("/api/geo/map.png?v=1")
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/png"))
        self.assertEqual(Image.open(io.BytesIO(r.content)).format, "PNG")

    def _nominatim(self, road="Avenue Anatole France"):
        r = mock.Mock()
        r.json.return_value = {"address": {"road": road, "house_number": "5", "suburb": "Gros-Caillou", "city": "Paris"}}
        return r

    def test_the_position_log_names_the_street_once_per_place(self):
        from deck.models import GeoLog
        geo._street.update(lat=None, lon=None, name="")
        with mock.patch("deck.geo.requests.get", return_value=self._nominatim()) as get:
            geo.log_point(48.85837, 2.29448, 99)
            geo.log_point(48.85840, 2.29449, 80)               # about 4 m: the same street, no new lookup
        self.assertEqual(get.call_count, 1)
        self.assertEqual(get.call_args.kwargs["headers"]["User-Agent"], geo.GEOCODE_UA)
        self.assertEqual(list(GeoLog.objects.values_list("street", flat=True)),
                         ["Avenue Anatole France, 5 · Gros-Caillou, Paris"] * 2)
        with mock.patch("deck.geo.requests.get", side_effect=OSError("offline")):
            geo.log_point(48.87, 2.31, 50)                       # far, and offline: logged without a street
        self.assertEqual(GeoLog.objects.first().street, "")
        with self.settings(DECK_GEO_STREETS=False), mock.patch("deck.geo.requests.get") as get:
            geo.log_point(48.90, 2.35, 50)
        get.assert_not_called()
        self.assertEqual(GeoLog.objects.count(), 4)

    def test_the_position_log_only_for_admins_on_this_pc(self):
        from deck.models import GeoLog
        GeoLog.objects.create(lat=48.85837, lon=2.29448, acc=99, street="Avenue Anatole France, 5")
        c = Client()
        self.assertEqual(c.get("/api/geo/log/").status_code, 401)
        c.force_login(User.objects.create_user("bia", password="x"))
        self.assertEqual(c.get("/api/geo/log/").status_code, 403)                  # not an admin
        c.force_login(User.objects.create_user("ana", password="x", is_staff=True))
        self.assertEqual(c.get("/api/geo/log/", REMOTE_ADDR="192.168.1.50").status_code, 403)   # the phone
        r = c.get("/api/geo/log/?days=7").json()
        self.assertEqual((r["days"], len(r["items"]), r["items"][0]["street"]), (7, 1, "Avenue Anatole France, 5"))
        self.assertEqual(c.delete("/api/geo/log/").status_code, 200)
        self.assertEqual(GeoLog.objects.count(), 0)

    def test_the_deck_hears_it_unless_turned_off(self):
        dev = Device.objects.create(api_key="k" * 20)
        self.assertEqual(geo.board_fields(dev), {"g": 0})
        geo.set_position(48.8584, 2.2945)
        self.assertEqual(geo.board_fields(dev), {"la": 48.8584, "lo": 2.2945, "g": geo.version(48.8584, 2.2945)})
        dev.show_position = False
        self.assertEqual(geo.board_fields(dev), {"g": 0})

    def test_the_minimap(self):
        geo.set_position(48.8584, 2.2945, 80)
        with mock.patch("deck.geo._tile", return_value=Image.new("RGB", (256, 256), (240, 240, 240))) as tile:
            ver, data = geo.deck_map()
            self.assertEqual((ver, len(data)), (geo.version(48.8584, 2.2945), geo.MAP_W * geo.MAP_H * 2))
            geo.deck_map()
        n = tile.call_count
        self.assertGreater(n, 0)
        self.assertLessEqual(n, 4)                                     # the second time: cached
        dev = Device.objects.create(api_key="k" * 20)
        with mock.patch("deck.geo._tile", return_value=Image.new("RGB", (256, 256))):
            r = Client().get("/api/board/geo/map/", HTTP_X_API_KEY="k" * 20)
        self.assertEqual((r.status_code, len(r.content)), (200, 9216))
        self.assertEqual(Client().get("/api/board/geo/map/").status_code, 401)

    def test_rgb565_little_endian(self):
        img = Image.new("RGB", (2, 1), (255, 0, 0))
        self.assertEqual(geo.rgb565(img), b"\x00\xf8\x00\xf8")

    def test_the_setting_goes_to_the_deck(self):
        from deck.board import build_payload
        from deck.models import Page
        dev = Device.objects.create(api_key="k" * 20, show_position=False)
        Page.objects.create(device=dev, name="Main")
        self.assertIs(build_payload(dev)[0]["idle"]["pos"], False)


class PromptKeyTests(TestCase):
    def test_the_prompt_key(self):
        self.assertEqual(keymap.ACTION_TYPES["prompt"], 12)                # ACT_PROMPT in src/buttons.h
        self.assertIn("prompt", dict(Button.ACTIONS))


class PremiumTests(TestCase):
    """Prompts is premium, like the Vault and Markets: admins only, on the deck and in the panel."""
    def setUp(self):
        Device.objects.create(api_key="k" * 20)
        self.bob = User.objects.create_user("bob", password="pw-123456")
        self.c = Client()

    def test_not_for_users_who_are_not_admins(self):
        self.c.force_login(self.bob)
        r = self.c.get("/api/prompts/")
        self.assertEqual(r.status_code, 403)
        self.assertIn("premium", r.json()["error"])
        self.assertEqual(self.c.post("/api/prompts/listen/", {}, content_type="application/json").status_code, 403)
        self.assertEqual(self.c.post("/api/prompts/settings/", {}, content_type="application/json").status_code, 403)
        self.assertNotContains(self.c.get("/"), 'id="tabPrompts"')
        with mock.patch("deck.prompt_views.lock.logged_in_user", return_value=self.bob):
            self.assertEqual(self.c.get("/api/board/prompt/", HTTP_X_API_KEY="k" * 20).status_code, 403)
            self.assertEqual(self.c.get("/api/board/prompt/audio/", HTTP_X_API_KEY="k" * 20).status_code, 403)

    def test_this_pc_only(self):
        from deck.middleware import lan_allowed
        self.assertFalse(lan_allowed("/api/prompts/", phone=True, panel=True))
        self.assertTrue(lan_allowed("/api/board/prompt/", phone=True, panel=True))   # the deck asks over the network
