"""Prompts' memory: the conversation sent with each prompt (deck/llm.py) and what the model looks up (deck/rag.py)."""
import io
import re
import zipfile
from datetime import timedelta
from unittest import mock

import numpy as np
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.utils import timezone

from deck import llm, rag
from deck.models import Button, Conversation, Device, Knowledge, MemoryChunk, Page, Prompt, PromptSettings
from deck.tests_prompts import SyncThread, ollama_reply, reset_live

_no_push = mock.patch("deck.lock.push")


def setUpModule():
    _no_push.start()


def tearDownModule():
    _no_push.stop()


def open_prompts(test):
    p = mock.patch("deck.vault_views.prompts_guard", return_value=None)
    p.start()
    test.addCleanup(p.stop)


def fake_embed(texts, kind="doc", cfg=None):
    """Words hashed into 256 numbers: texts with words in common point the same way."""
    out = np.zeros((len(texts), 256), dtype=np.float32)
    for i, t in enumerate(texts):
        for w in rag._words(re.sub(r"^search_(query|document): ", "", t)):
            out[i, sum(map(ord, w)) % 256] += 1
    n = np.linalg.norm(out, axis=1, keepdims=True)
    return out / np.where(n == 0, 1, n)


def no_embed(*a, **k):
    raise rag.RagError("The embedding model nomic-embed-text is not downloaded")


def chats(post):
    """The messages of each /api/chat call."""
    return [c.kwargs["json"]["messages"] for c in post.call_args_list if c.args[0].endswith("/api/chat")]


class MemoryCase(TestCase):
    def setUp(self):
        reset_live()
        rag._cache["key"] = None
        rag._state.update(on=False, error="")
        self.dev = Device.objects.create(api_key="k" * 20)
        self.user = User.objects.create_user("ana", password="pw-123456", is_staff=True)
        for p in (mock.patch("deck.llm.threading.Thread", SyncThread), mock.patch("deck.llm.ensure_running", return_value=True),
                  mock.patch("deck.rag.embed", side_effect=no_embed)):
            self.embed = p.start()
            self.addCleanup(p.stop)

    def ask(self, text, answer="Ok.", **kw):
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply([answer])) as post:
            p = llm.ask(text, user=self.user, device=self.dev, **kw)
        p.refresh_from_db()
        return p, chats(post)[-1]


class ConversationTests(MemoryCase):
    def test_the_next_prompt_is_sent_with_the_turns_before(self):
        p1, _ = self.ask("Meu nome é Erich.", "Prazer, Erich!")
        p2, msgs = self.ask("Qual é o meu nome?", "Erich.")
        self.assertEqual(p1.conversation, p2.conversation)
        self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant", "user"])
        self.assertEqual(msgs[1]["content"], "Meu nome é Erich.")
        self.assertEqual(msgs[2]["content"], "Prazer, Erich!")
        self.assertEqual(llm.deck_state()["n"], 2)

    def test_new_starts_a_fresh_conversation(self):
        p1, _ = self.ask("Oi")
        llm.new_conversation()
        self.assertEqual(llm.deck_state()["n"], 0)
        p2, msgs = self.ask("Tudo bem?")
        self.assertNotEqual(p1.conversation, p2.conversation)
        self.assertEqual(len(msgs), 2)
        p3, _ = self.ask("E agora?", new=True)
        self.assertNotEqual(p3.conversation, p2.conversation)

    def test_after_a_quiet_hour_a_new_conversation(self):
        p1, _ = self.ask("Oi")
        Conversation.objects.filter(pk=p1.conversation_id).update(updated=timezone.now() - timedelta(minutes=61))
        p2, msgs = self.ask("Oi de novo")
        self.assertNotEqual(p1.conversation, p2.conversation)
        self.assertEqual(len(msgs), 2)

    def test_only_the_last_turns_and_never_failed_ones(self):
        cfg = PromptSettings.get()
        cfg.memory_turns = 2
        cfg.save()
        for i in range(4):
            self.ask(f"pergunta {i}", f"resposta {i}")
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply([], status=404)):
            llm.ask("falhou")
        _, msgs = self.ask("última")
        users = [m["content"] for m in msgs if m["role"] == "user"]
        self.assertEqual(users, ["pergunta 2", "pergunta 3", "última"])

    def test_long_answers_are_shortened_in_the_history(self):
        self.ask("Conte uma história", "x" * 3000)
        _, msgs = self.ask("Resuma")
        self.assertLessEqual(len(msgs[2]["content"]), llm.HISTORY_ANSWER + 2)

    def test_a_done_action_stays_a_tool_call_in_the_history(self):
        # as text alone ("…: done.") a small model learns to answer "done" without calling anything
        p1, _ = self.ask("brilho 80")
        Prompt.objects.filter(pk=p1.pk).update(answer="Set the deck's brightness to 80%: done.", action={
            "name": "deck_brightness", "args": {"percent": 80}, "what": "Set the deck's brightness to 80%",
            "result": "done"})
        _, msgs = self.ask("brilho 30")
        self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant", "tool", "assistant", "user"])
        call = msgs[2]["tool_calls"][0]["function"]
        self.assertEqual((call["name"], call["arguments"]), ("deck_brightness", {"percent": 80}))
        self.assertEqual(msgs[3]["tool_name"], "deck_brightness")
        self.assertIn("own tool call", msgs[0]["content"])

    def test_the_deck_starts_a_new_conversation_after_new(self):
        self.client.force_login(self.user)
        deck = Client(HTTP_X_API_KEY="k" * 20)
        with mock.patch("deck.lock.logged_in_user", return_value=self.user), \
                mock.patch("deck.llm.requests.post", return_value=ollama_reply(["Oi"])):
            deck.post("/api/board/prompt/?t=Oi")
            deck.post("/api/board/prompt/?t=De%20novo")
            r = deck.post("/api/board/prompt/?t=Outra&n=1")
        self.assertEqual(r.json()["n"], 1)
        self.assertEqual(Conversation.objects.count(), 2)


class RagTests(MemoryCase):
    def test_pieces_are_cut_between_paragraphs(self):
        text = "\n\n".join(f"Parágrafo {i}. " + "palavra " * 40 for i in range(10))
        parts = rag.split(text, size=900)
        self.assertGreater(len(parts), 3)
        self.assertTrue(all(len(p) <= 900 for p in parts))
        self.assertTrue(all(p.startswith("Parágrafo") for p in parts))
        one = rag.split("a " * 2000, size=500)
        self.assertTrue(all(len(p) <= 501 for p in one))

    def test_a_note_is_found_by_its_words_without_the_embedding_model(self):
        Knowledge.objects.create(title="Wi-Fi", text="A senha do Wi-Fi de casa é girassol42.")
        Knowledge.objects.create(title="Receita", text="Bolo de cenoura: três cenouras e dois ovos.")
        rag.kick()
        p, msgs = self.ask("Qual a senha do wifi de casa?")
        self.assertIn("girassol42", msgs[-1]["content"])
        self.assertNotIn("cenoura", msgs[-1]["content"])
        self.assertTrue(msgs[-1]["content"].endswith("Question: Qual a senha do wifi de casa?"))
        self.assertEqual(p.sources[0]["kind"], "note")
        self.assertIn("not downloaded", rag.status()["error"])

    def test_by_meaning_with_the_embedding_model(self):
        self.embed.side_effect = fake_embed
        Knowledge.objects.create(title="Carro", text="O carro é um Fiat Uno 2010, placa ABC1D23.")
        Knowledge.objects.create(title="Gato", text="O gato se chama Mingau e come ração.")
        rag.kick()
        st = rag.status()
        self.assertEqual(st["embedded"], st["total"])
        hits = rag.search("placa do carro", PromptSettings.get())
        self.assertEqual(hits[0]["title"], "Carro")
        self.assertNotIn("Gato", [h["title"] for h in hits])

    def test_older_conversations_are_remembered_not_the_one_going_on(self):
        self.ask("Minha cor favorita é verde.", "Anotado: verde.")
        llm.new_conversation()
        p, msgs = self.ask("Qual é a minha cor favorita?")
        self.assertIn("verde", msgs[-1]["content"])
        self.assertEqual(p.sources[0]["kind"], "chat")
        hits = rag.search("minha cor favorita", PromptSettings.get(), exclude_conversation=p.conversation_id)
        self.assertEqual({h["kind"] for h in hits}, {"chat"})
        self.assertEqual(len(hits), 1)                      # the first conversation only

    def test_the_decks_configuration(self):
        page = Page.objects.create(device=self.dev, name="Main")
        Button.objects.create(page=page, position=2, label="Discord", action="app", app_target="discord.exe")
        Button.objects.create(page=page, position=0, label="Mute", action="keys", ctrl=True, shift=True, key="M")
        _, msgs = self.ask("Qual tecla abre o Discord?")
        self.assertIn('key 3 "Discord": opens discord.exe on the PC', msgs[-1]["content"])
        Button.objects.filter(label="Discord").update(label="Chat")
        hits = [h for h in rag.search("Qual tecla abre o Chat?", PromptSettings.get()) if h["kind"] == "config"]
        self.assertIn('"Chat"', hits[0]["text"])            # written again when it changed
        self.assertIn("presses Ctrl+Shift+M", rag.config_parts(self.dev)[0][1])

    def test_switched_off(self):
        Knowledge.objects.create(title="Wi-Fi", text="A senha do Wi-Fi é girassol42.")
        rag.kick()
        cfg = PromptSettings.get()
        cfg.rag_notes = False
        cfg.save()
        _, msgs = self.ask("senha do wifi?")
        self.assertNotIn("girassol42", msgs[-1]["content"])
        cfg.rag, cfg.rag_notes = False, True
        cfg.save()
        p, msgs = self.ask("senha do wifi de novo?")
        self.assertEqual((msgs[-1]["content"], p.sources), ("senha do wifi de novo?", []))

    def test_a_broken_memory_never_stops_the_answer(self):
        with mock.patch("deck.rag.search", side_effect=RuntimeError("boom")):
            p, _ = self.ask("Oi", "Olá")
        self.assertEqual((p.state, p.answer), ("done", "Olá"))


class FileTests(TestCase):
    def test_text_word_and_html(self):
        self.assertEqual(rag.file_text("a.txt", "Olá, mundo".encode("cp1252")), "Olá, mundo")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("word/document.xml", "<w:document><w:p><w:t>Primeiro</w:t></w:p><w:p><w:t>Segundo &amp; fim</w:t></w:p></w:document>")
        self.assertEqual(rag.file_text("a.docx", buf.getvalue()), "Primeiro\n\nSegundo & fim")
        self.assertEqual(rag.file_text("a.html", b"<p>Oi <b>voc&ecirc;</b></p><script>x()</script>"), "Oi você")

    def test_what_cannot_be_read(self):
        for name, data in (("a.exe", b"MZ"), ("a.pdf", b"not a pdf"), ("a.txt", b"   "), ("a.docx", b"no zip")):
            with self.assertRaises(rag.RagError, msg=name):
                rag.file_text(name, data)


class PanelTests(MemoryCase):
    def setUp(self):
        super().setUp()
        open_prompts(self)
        self.c = Client()
        self.c.force_login(self.user)
        p = mock.patch("deck.speech.voices", return_value=[])
        p.start()
        self.addCleanup(p.stop)

    def test_notes_and_files(self):
        r = self.c.post("/api/prompts/knowledge/", {"title": "Wi-Fi", "text": "Senha: girassol42"}, content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        uid = r.json()["uid"]
        f = SimpleUploadedFile("manual.md", "# Manual\n\nAperte o botão azul.".encode())
        r = self.c.post("/api/prompts/knowledge/", {"file": f})
        self.assertEqual((r.status_code, r.json()["kind"]), (201, "file"))
        r = self.c.post("/api/prompts/knowledge/", {"file": SimpleUploadedFile("x.exe", b"MZ")})
        self.assertEqual(r.status_code, 400)
        notes = self.c.get("/api/prompts/knowledge/").json()
        self.assertEqual({n["title"] for n in notes}, {"Wi-Fi", "manual.md"})
        self.assertTrue(all(n["state"] == "ready" and n["pieces"] == 1 for n in notes))
        r = self.c.post(f"/api/prompts/knowledge/{uid}/", {"text": "Senha: margarida7"}, content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertIn("margarida7", MemoryChunk.objects.get(knowledge__uid=uid).text)
        self.assertEqual(self.c.delete(f"/api/prompts/knowledge/{uid}/").status_code, 204)
        self.assertFalse(MemoryChunk.objects.filter(text__contains="margarida7").exists())

    def test_conversations_in_the_panel(self):
        self.c.post("/api/prompts/", {"text": "Oi"}, content_type="application/json")
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply(["Olá"])):
            self.c.post("/api/prompts/", {"text": "Oi"}, content_type="application/json")
            st = self.c.post("/api/prompts/", {"text": "Tudo bem?"}, content_type="application/json").json()
        self.assertEqual([p["text"] for p in st["thread"]][-2:], ["Oi", "Tudo bem?"])
        conv = st["conversation"]
        st = self.c.post("/api/prompts/new/").json()
        self.assertEqual((st["conversation"], st["thread"]), ("", []))
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply(["Sim"])):
            st = self.c.post("/api/prompts/", {"text": "E aí?", "conversation": conv}, content_type="application/json").json()
        self.assertEqual(st["conversation"], conv)                   # went on with an older one
        st = self.c.post("/api/prompts/forget/", {"uid": conv}, content_type="application/json").json()
        self.assertFalse(Conversation.objects.filter(uid=conv).exists())
        self.c.post("/api/prompts/clear/")
        self.assertEqual((Conversation.objects.count(), Prompt.objects.count()), (0, 0))

    def test_memory_settings_and_reindex(self):
        r = self.c.post("/api/prompts/settings/", {"memory_turns": 50, "rag_k": 3, "rag_chats": False, "memory_minutes": 15},
                        content_type="application/json")
        s = r.json()["settings"]
        self.assertEqual((s["memory_turns"], s["rag_k"], s["rag_chats"], s["memory_minutes"]), (20, 3, False, 15))
        self.embed.side_effect = fake_embed
        Knowledge.objects.create(title="A", text="alpha beta")
        rag.kick()
        self.assertEqual(MemoryChunk.objects.exclude(model="").count(), 1)
        with mock.patch("deck.rag.kick") as kick:
            self.c.post("/api/prompts/reindex/")
        kick.assert_called_once()
        self.assertEqual(MemoryChunk.objects.filter(model="").count(), 1)

    def test_premium_before_the_lock(self):
        bob = User.objects.create_user("bob", password="pw-123456")
        c = Client()
        c.force_login(bob)
        self.assertEqual(c.get("/api/prompts/knowledge/").status_code, 403)
        self.assertEqual(c.post("/api/prompts/knowledge/", {"text": "x"}).status_code, 403)
        self.assertEqual(Client().get("/api/prompts/knowledge/").status_code, 401)


class LockTests(MemoryCase):
    """The Prompts tab opens like Trading: a code from the deck, for this login, while the deck is online."""
    def setUp(self):
        super().setUp()
        self.c = Client()
        self.c.force_login(self.user)
        p = mock.patch("deck.speech.voices", return_value=[])
        p.start()
        self.addCleanup(p.stop)

    def test_locked_until_the_code_and_closed_when_the_deck_is_away(self):
        with mock.patch("deck.vault.deck_online", return_value=False):
            r = self.c.get("/api/prompts/")
        self.assertEqual(r.status_code, 423)
        self.assertIn("Plug in your NDeck", r.json()["error"])
        with mock.patch("deck.vault.deck_online", return_value=True):
            r = self.c.get("/api/prompts/")
            self.assertEqual(r.status_code, 423)
            self.assertIn("Prompts is locked", r.json()["error"])
            gate = self.c.get("/api/prompts/gate/", HTTP_X_NDECK_PANEL="1").json()
            self.assertEqual((gate["admin"], gate["deck_online"], gate["open"]), (True, True, False))
            r = self.c.post("/api/prompts/gate/code/", {"via": "deck"}, content_type="application/json", HTTP_X_NDECK_PANEL="1")
            self.assertEqual(r.status_code, 200, r.content)
            from deck.models import VaultCode
            code = VaultCode.objects.get(purpose="prompts", used=False).code
            r = self.c.post("/api/prompts/gate/unlock/", {"code": code}, content_type="application/json", HTTP_X_NDECK_PANEL="1")
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(self.c.get("/api/prompts/").status_code, 200)
            # the same code opened Trading and the Vault too
            self.assertEqual(self.c.get("/api/trading/", HTTP_X_NDECK_PANEL="1").json()["open"], True)
            self.assertTrue(self.c.get("/api/vault/", HTTP_X_NDECK_PANEL="1").json()["open"])
            self.c.post("/api/prompts/gate/lock/", HTTP_X_NDECK_PANEL="1")
            self.assertEqual(self.c.get("/api/prompts/").status_code, 423)
            self.assertEqual(self.c.get("/api/trading/", HTTP_X_NDECK_PANEL="1").json()["open"], False)   # Lock closes all three

    def test_the_deck_is_told_which_lock_the_code_is_for(self):
        from deck import lock
        with mock.patch("deck.vault.deck_online", return_value=True), \
                mock.patch("deck.lock.state", return_value={"locked": False, "user": "ana", "code": "", "code_user": "", "code_ttl": 0}):
            self.c.post("/api/prompts/gate/code/", {"via": "deck"}, content_type="application/json", HTTP_X_NDECK_PANEL="1")
            self.assertEqual(lock.board_state()["vp"], 2)

    def test_the_decks_prompt_key_needs_no_code(self):
        deck = Client(HTTP_X_API_KEY="k" * 20)
        with mock.patch("deck.lock.logged_in_user", return_value=self.user), \
                mock.patch("deck.llm.requests.post", return_value=ollama_reply(["Oi"])):
            self.assertEqual(deck.post("/api/board/prompt/?t=Oi").status_code, 200)
