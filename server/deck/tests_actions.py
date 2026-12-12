"""Prompts that act (deck/actions.py): reads run, changes wait for Confirm."""
import json
from unittest import mock

from django.contrib.auth.models import User
from django.test import Client, TestCase

from deck import actions, llm, rag
from deck.models import Device, Page, Prompt, PromptSettings
from deck.tests_prompts import SyncThread, ollama_reply, reset_live

_patches = [mock.patch("deck.lock.push"),
            mock.patch("deck.rag.embed", side_effect=rag.RagError("no embedding model in tests")),
            mock.patch("deck.vault_views.prompts_guard", return_value=None)]


def setUpModule():
    for p in _patches:
        p.start()


def tearDownModule():
    for p in _patches:
        p.stop()


def tool_reply(name, args, content=""):
    """A fake /api/chat answer that calls a tool."""
    r = mock.MagicMock()
    r.status_code = 200
    r.iter_lines.return_value = [
        json.dumps({"message": {"content": content, "tool_calls": [{"function": {"name": name, "arguments": args}}]},
                    "done": False}).encode(),
        json.dumps({"message": {"content": ""}, "done": True}).encode()]
    r.__enter__.return_value = r
    return r


@mock.patch("deck.llm.threading.Thread", SyncThread)
@mock.patch("deck.llm.ensure_running", return_value=True)
class ActionTests(TestCase):
    def setUp(self):
        reset_live()
        self.dev = Device.objects.create(name="NDeck", api_key="k" * 20)
        for i, n in enumerate(("Home", "Discord", "Games")):
            Page.objects.create(device=self.dev, name=n, order=i)
        self.user = User.objects.create_user("ana", password="pw-123456", is_staff=True)

    def test_the_model_gets_the_tools_and_a_plain_question_just_answers(self, _run):
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply(["Paris."])) as post:
            p = llm.ask("Qual a capital da França?")
        p.refresh_from_db()
        self.assertEqual((p.state, p.answer, p.action), ("done", "Paris.", None))
        body = post.call_args.kwargs["json"]
        self.assertIn("deck_brightness", [t["function"]["name"] for t in body["tools"]])
        self.assertEqual(body["options"]["num_ctx"], 6144)

    def test_turned_off_no_tools(self, _run):
        PromptSettings.objects.update_or_create(pk=1, defaults={"actions": False})
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply(["Oi"])) as post:
            llm.ask("Oi")
        self.assertNotIn("tools", post.call_args.kwargs["json"])

    def test_a_read_runs_and_the_model_answers_with_it(self, _run):
        replies = [tool_reply("deck_pages", {}), ollama_reply(["As páginas: Home, Discord e Games."])]
        with mock.patch("deck.llm.requests.post", side_effect=replies) as post:
            p = llm.ask("Quais as páginas do deck?")
        p.refresh_from_db()
        self.assertEqual((p.state, p.answer), ("done", "As páginas: Home, Discord e Games."))
        tool_msg = post.call_args_list[1].kwargs["json"]["messages"][-1]
        self.assertEqual(tool_msg["role"], "tool")
        self.assertIn("1. Home, 2. Discord, 3. Games", tool_msg["content"])

    def test_a_change_waits_for_confirm_and_runs_only_then(self, _run):
        with mock.patch("deck.llm.requests.post", return_value=tool_reply("deck_brightness", {"percent": 40})), \
                mock.patch("deck.board.BoardClient.brightness") as bright:
            p = llm.ask("Brilho do deck em 40%")
            p.refresh_from_db()
            self.assertEqual(p.state, "ask")
            self.assertEqual(p.action["what"], "Set the deck's brightness to 40%")
            self.assertIn("Confirm", p.answer)
            self.assertEqual(llm.deck_state()["st"], "ask")
            bright.assert_not_called()                                  # nothing happens on the model's word
            llm.confirm(True)
        bright.assert_called_once_with(40)
        p.refresh_from_db()
        self.assertEqual((p.state, p.action["result"]), ("done", "done"))
        self.assertIn("brightness is now 40%", p.answer)

    def test_cancel_and_a_new_prompt_drop_it(self, _run):
        with mock.patch("deck.llm.requests.post", return_value=tool_reply("lock_pc", {})), \
                mock.patch("deck.actions.lock_pc") as locked:
            p = llm.ask("Bloqueie o PC")
            llm.confirm(False)
            p.refresh_from_db()
            self.assertEqual((p.state, p.action["result"]), ("done", "cancelled"))
            q = llm.ask("Bloqueie o PC")
        with mock.patch("deck.llm.requests.post", return_value=ollama_reply(["Ok"])):
            llm.ask("Esquece")
        q.refresh_from_db()
        self.assertEqual(q.action["result"], "cancelled")
        locked.assert_not_called()
        with self.assertRaises(llm.LLMError):
            llm.confirm(True)                                           # nothing waits any more

    def test_a_wrong_change_goes_back_to_the_model(self, _run):
        replies = [tool_reply("open_website", {"url": "javascript:alert(1)"}), ollama_reply(["Não consigo abrir isso."])]
        with mock.patch("deck.llm.requests.post", side_effect=replies) as post:
            p = llm.ask("Abra javascript:alert(1)")
        p.refresh_from_db()
        self.assertEqual((p.state, p.action), ("done", None))
        self.assertIn("Not possible", post.call_args_list[1].kwargs["json"]["messages"][-1]["content"])

    def test_a_model_without_tools_still_answers(self, _run):
        no = mock.MagicMock(status_code=400, text='{"error":"qwen does not support tools"}')
        no.__enter__.return_value = no
        with mock.patch("deck.llm.requests.post", side_effect=[no, ollama_reply(["Oi"])]):
            p = llm.ask("Oi")
        p.refresh_from_db()
        self.assertEqual((p.state, p.answer), ("done", "Oi"))

    def test_confirm_from_the_deck_and_the_panel(self, _run):
        c = Client()
        c.force_login(self.user)
        with mock.patch("deck.llm.requests.post", return_value=tool_reply("deck_show", {"screen": "clock"})), \
                mock.patch("deck.board.BoardClient.show_idle") as idle, \
                mock.patch("deck.lock.logged_in_user", return_value=self.user):
            llm.ask("Mostre o relógio")
            r = c.post("/api/board/prompt/confirm/", HTTP_X_API_KEY=self.dev.api_key)
            self.assertEqual(r.status_code, 200, r.content)
            idle.assert_called_once()
            p = llm.ask("Mostre o relógio")
            r = c.post("/api/prompts/cancel/", {"uid": str(p.uid)}, content_type="application/json")
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(c.post("/api/board/prompt/cancel/", HTTP_X_API_KEY=self.dev.api_key).status_code, 409)
        self.assertEqual(idle.call_count, 1)


class ActionListTests(TestCase):
    def setUp(self):
        self.dev = Device.objects.create(name="NDeck", api_key="k" * 20)
        for i, n in enumerate(("Home", "Discord")):
            Page.objects.create(device=self.dev, name=n, order=i)

    def test_every_action_is_read_or_change_and_described(self):
        for name, (kind, desc, params, run, what) in actions.ACTIONS.items():
            self.assertIn(kind, ("read", "change"), name)
            self.assertTrue(desc)
            self.assertEqual(what is None, kind == "read", name)

    def test_arguments_are_checked(self):
        self.assertEqual(actions.describe("deck_brightness", {"percent": 500}), "Set the deck's brightness to 100%")
        with self.assertRaises(actions.ActionError):
            actions.describe("open_website", {"url": "file:///C:/Windows"})
        self.assertEqual(actions.describe("open_website", {"url": "wikipedia.org"}), "Open https://wikipedia.org in the browser")
        with self.assertRaises(actions.ActionError):
            actions.run("media", {"command": "shutdown"})
        with self.assertRaises(actions.ActionError):
            actions.run("format_disk", {})

    def test_a_page_by_number_or_name(self):
        with mock.patch("deck.board.BoardClient.show_page") as show:
            self.assertIn("page 2 (Discord)", actions.run("deck_show", {"screen": "page", "page": "disc"}))
            actions.run("deck_show", {"screen": "page", "page": 1})
        self.assertEqual([c.args[0] for c in show.call_args_list], [1, 0])
        with self.assertRaises(actions.ActionError):
            actions.run("deck_show", {"screen": "page", "page": 9})
