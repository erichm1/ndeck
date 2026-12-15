"""Prompts: a small local model (Ollama, on this PC) answers what is typed or spoken on the deck or in the
web panel's Prompts tab.

- Ollama listens on http://127.0.0.1:11434 (PromptSettings.ollama_url). Nothing leaves this PC.
- One prompt answers at a time. The answer streams in: `live()` is what the deck and the panel show now
  (the deck asks GET /api/board/prompt/ about every second while it waits).
- The deck's fonts have ASCII and the Latin accents only: `deck_text()` turns the rest into plain letters.
- Speech to text and text to speech: deck/speech.py.
- Memory: a prompt goes on the conversation of the one before (PromptSettings.conversation; a new one after
  memory_minutes of quiet, or NEW), and is sent with its last memory_turns turns. Before it answers, the
  model gets what deck/rag.py finds in the notes, older conversations and the deck's configuration.
"""
import json
import logging
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from pathlib import Path

import requests
from django.utils import timezone

from .models import Conversation, Prompt, PromptSettings

log = logging.getLogger(__name__)

DECK_CHARS = set(chr(c) for c in range(0x20, 0x7F)) | set("áàâãéêíóôõúüçñÁÀÂÃÉÊÍÓÔÕÚÜÇÑ¿¡°·\n")   # tools/make_vlw.py LATIN
SWAP = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "...",
        "•": "-", " ": " ", "−": "-", "×": "x", "→": "->", "€": "EUR", "º": "o",
        "ª": "a", "ß": "ss", "\t": " "}
DECK_ANSWER = 1600            # characters of the answer the deck gets (its RAM)
DECK_TEXT = 600               # of the prompt
MAX_TEXT = 2000
SAVE_EVERY_S = 2.0
_lock = threading.Lock()
_live = {"id": None, "uid": "", "state": "idle", "text": "", "answer": "", "model": "", "error": "", "source": "",
         "ver": 0, "started": 0.0, "conv": "", "turn": 0, "sources": []}
HISTORY_CHARS = 5000          # of the earlier turns sent with a prompt (the small model's context)
HISTORY_ANSWER = 800          # of each earlier answer
_cancel = threading.Event()
_pull = {"model": "", "status": "", "done": 0, "total": 0, "error": "", "on": False}


class LLMError(Exception):
    pass


def deck_text(s: str, limit: int | None = None) -> str:
    """Text the deck can draw: no Markdown marks, curly quotes made straight, other characters as plain
    letters (or dropped), at most `limit` characters."""
    s = unicodedata.normalize("NFC", s or "")
    s = re.sub(r"```[a-zA-Z0-9]*\n?", "", s)
    s = re.sub(r"(\*\*|__|`|^#{1,6}\s*)", "", s, flags=re.M)
    s = re.sub(r"^\s*[-*]\s+", "- ", s, flags=re.M)
    out = []
    for ch in s:
        ch = SWAP.get(ch, ch)
        if all(c in DECK_CHARS for c in ch):
            out.append(ch)
            continue
        plain = "".join(c for c in unicodedata.normalize("NFKD", ch) if c in DECK_CHARS and not unicodedata.combining(c))
        out.append(plain)
    s = re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()
    return s[:limit] if limit else s


# ---- Ollama ----
def _url(path, cfg=None):
    return (cfg or PromptSettings.get()).ollama_url.rstrip("/") + path


def ollama_exe():
    """Where Ollama is installed on this PC (or None)."""
    found = shutil.which("ollama")
    if found:
        return found
    import os
    p = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    return str(p) if p.exists() else None


def status(cfg=None):
    """{ok, version, models: [{name, size}], installed, error}"""
    cfg = cfg or PromptSettings.get()
    out = {"ok": False, "version": "", "models": [], "installed": bool(ollama_exe()), "error": "", "url": cfg.ollama_url}
    try:
        out["version"] = requests.get(_url("/api/version", cfg), timeout=2).json().get("version", "")
        tags = requests.get(_url("/api/tags", cfg), timeout=4).json().get("models") or []
        out["models"] = [{"name": m.get("name", ""), "size": m.get("size", 0)} for m in tags]
        out["ok"] = True
    except (requests.RequestException, ValueError):
        out["error"] = "Ollama is not running" if out["installed"] else "Ollama is not installed"
    return out


def ensure_running(cfg=None, wait_s=12):
    """Start Ollama when it is installed here but not running. True when it answers."""
    cfg = cfg or PromptSettings.get()
    if status(cfg)["ok"]:
        return True
    exe = ollama_exe()
    if not exe or "127.0.0.1" not in cfg.ollama_url and "localhost" not in cfg.ollama_url:
        return False
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
    except OSError:
        return False
    for _ in range(wait_s * 2):
        time.sleep(0.5)
        if status(cfg)["ok"]:
            return True
    return False


def pull(model):
    """Download a model in the background (Ollama's /api/pull); progress in pull_state()."""
    model = (model or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._:/-]{1,80}", model):
        raise LLMError("Not a model name")
    with _lock:
        if _pull["on"]:
            raise LLMError("A model is downloading already")
        _pull.update(model=model, status="starting", done=0, total=0, error="", on=True)

    def run():
        try:
            ensure_running()
            with requests.post(_url("/api/pull"), json={"model": model, "stream": True}, stream=True, timeout=(5, 600)) as r:
                for line in r.iter_lines():
                    if not line:
                        continue
                    ev = json.loads(line)
                    with _lock:
                        if ev.get("error"):
                            _pull["error"] = ev["error"][:200]
                        _pull["status"] = ev.get("status", _pull["status"])[:60]
                        if ev.get("total"):
                            _pull.update(total=ev["total"], done=ev.get("completed", 0))
        except (requests.RequestException, ValueError) as e:
            with _lock:
                _pull["error"] = str(e)[:200]
        finally:
            with _lock:
                _pull["on"] = False
        if not _pull["error"] and model == PromptSettings.get().embed_model:
            from . import rag
            rag.kick()                               # the memory can be searched by meaning now
    threading.Thread(target=run, daemon=True, name="ollama-pull").start()


def pull_state():
    with _lock:
        return dict(_pull)


# ---- prompts ----
def system_prompt(cfg):
    words = max(20, min(cfg.max_words, 400))
    base = (f"You answer prompts sent from a small 320x240 touch screen. Answer in the language of the prompt, "
            f"in plain text without Markdown, in at most {words} words. Never repeat yourself. "
            f"If you are not sure of a fact, say so briefly instead of guessing.")
    if cfg.actions:
        base += ("\nYou run on the user's PC, next to NUI.os (the app that sets up the NDeck touch deck). When the user "
                 "asks you to do something on the deck, in NUI.os or on Windows, or asks about them, call one of the "
                 "tools. Call a tool only for such a request, never for a general question. A change only happens "
                 "after the user confirms it: do not say it is done. Each new request needs its own tool call, "
                 "even when an earlier one in this conversation was the same.")
    return base + ("\n" + cfg.system.strip() if cfg.system.strip() else "")


def model_options(cfg, tools=False):
    """Ollama options: small models loop ("Ningbo, Ningbo, …") and wander without them. The tools take
    about 1500 tokens of the context."""
    words = max(20, min(cfg.max_words, 400))
    return {"temperature": 0.3, "repeat_penalty": 1.15, "repeat_last_n": 256, "num_ctx": 6144 if tools else 4096,
            "num_predict": int(words * 2.5) + 40}     # tokens: about 2 per word, some room to finish


_WORD = re.compile(r"\w+")


def looping(answer):
    """Where a loop starts when the answer ends repeating itself (the same 1 to 8 words, again and
    again), or None. A loop is cut there: what came before it stays."""
    words = [(m.group().lower(), m.start()) for m in _WORD.finditer(answer[-600:])]
    base = max(0, len(answer) - 600)
    for k in range(1, 9):
        times = 5 if k == 1 else 3                      # "muito muito" is fine, five times is not
        if len(words) < k * times:
            continue
        chunk = [w for w, _ in words[-k:]]
        n = 1
        while len(words) >= k * (n + 1) and [w for w, _ in words[-k * (n + 1):-k * n]] == chunk:
            n += 1
        if n >= times:
            return base + words[-k * (n - 1)][1]        # the second time: keep the first one
    return None


def _bump(**kw):
    with _lock:
        _live.update(kw)
        _live["ver"] += 1


def live():
    with _lock:
        return dict(_live)


def busy():
    return live()["state"] == "run"


def current_conversation(cfg=None):
    """The conversation prompts go on now, or None (a new one starts with the next prompt)."""
    cfg = cfg or PromptSettings.get()
    conv = cfg.conversation
    if conv and cfg.memory_minutes and (timezone.now() - conv.updated).total_seconds() > cfg.memory_minutes * 60:
        return None
    return conv


def new_conversation():
    """NEW on the deck, or New conversation in the panel: the next prompt starts fresh."""
    cfg = PromptSettings.get()
    cfg.conversation = None
    cfg.save(update_fields=["conversation"])
    _bump(conv="", turn=0)


def ask(text, user=None, device=None, source="deck", new=False, conversation=None, market=False):
    """Start answering `text`, on the conversation now (or a new one: new=True, or another one: its uid).
    market: the memory may look in the user's markets (deck/market_memory.py): NUI.os with Trading open only.
    Returns the Prompt. LLMError when another prompt is answering."""
    text = (text or "").strip()[:MAX_TEXT]
    if not text:
        raise LLMError("The prompt is empty")
    if busy():
        raise LLMError("Another prompt is being answered")
    for w in Prompt.objects.filter(state="ask"):           # a new prompt: what waited for Confirm is dropped
        w.state, w.action = "done", {**(w.action or {}), "result": "cancelled"}
        w.answer = f"{(w.action or {}).get('what', 'The action')}: not done (a new prompt came)."
        w.save(update_fields=["state", "action", "answer"])
    cfg = PromptSettings.get()
    conv = None
    if conversation:
        conv = Conversation.objects.filter(uid=conversation).first()
        if conv is None:
            raise LLMError("That conversation is gone")
    elif not new:
        conv = current_conversation(cfg)
    if conv is None:
        conv = Conversation.objects.create(user=user if getattr(user, "pk", None) else None, title=text[:120])
    conv.updated = timezone.now()
    conv.save(update_fields=["updated"])
    if cfg.conversation_id != conv.pk:
        cfg.conversation = conv
        cfg.save(update_fields=["conversation"])
    p = Prompt.objects.create(user=user if getattr(user, "pk", None) else None, device=device, source=source,
                              text=text, model=cfg.model, state="run", conversation=conv)
    turn = conv.prompts.count()
    _cancel.clear()
    _bump(id=p.pk, uid=str(p.uid), state="run", text=text, answer="", model=cfg.model, error="", source=source,
          started=time.time(), conv=str(conv.uid), turn=turn, sources=[])
    threading.Thread(target=_answer, args=(p.pk, user if market and getattr(user, "pk", None) else None),
                     daemon=True, name="prompt").start()
    return p


class _NoTools(Exception):
    """The model can't use tools: ask again without them."""


def _stream(cfg, msgs, tools, pk, saved):
    """One answer from Ollama, streamed into live(). Returns (text, tool calls, saved)."""
    body = {"model": cfg.model, "messages": msgs, "stream": True, "options": model_options(cfg, bool(tools))}
    if tools:
        body["tools"] = tools
    answer, calls = "", []
    with requests.post(_url("/api/chat", cfg), json=body, stream=True, timeout=(5, 300)) as r:
        if r.status_code == 404:
            raise LLMError(f"The model {cfg.model} is not downloaded: download it in the Prompts tab")
        if r.status_code == 400 and tools and "tool" in r.text.lower():
            raise _NoTools()
        r.raise_for_status()
        for line in r.iter_lines():
            if _cancel.is_set():
                break
            if not line:
                continue
            ev = json.loads(line)
            if ev.get("error"):
                if tools and "tool" in ev["error"].lower():
                    raise _NoTools()
                raise LLMError(ev["error"][:200])
            msg = ev.get("message") or {}
            calls += msg.get("tool_calls") or []
            answer += msg.get("content", "")
            cut = looping(answer)
            if cut is not None:                     # the model went round in circles: stop it there
                answer = answer[:cut].rstrip(" ,;:-") + " …"
                _bump(answer=answer)
                break
            _bump(answer=answer)
            if time.time() - saved > SAVE_EVERY_S:
                Prompt.objects.filter(pk=pk).update(answer=answer)
                saved = time.time()
            if ev.get("done"):
                break
    return answer, calls, saved


TOOL_ROUNDS = 3                     # read actions the model may chain before it answers


def _tool_calls(calls, msgs, lang=""):
    """Run the read actions (their results go back to the model); return the first change asked for,
    as {name, args, what}, without running it (it waits for Confirm), or None."""
    from . import actions
    pending = None
    for c in calls:
        f = c.get("function") or {}
        name, args = f.get("name") or "", f.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args or "{}")
            except ValueError:
                args = {}
        kind = actions.kind(name)
        try:
            if kind == "read":
                out = actions.run(name, args)
            elif kind == "change" and pending is None:
                pending = {"name": name, "args": args, "what": actions.describe(name, args)}
                continue
            elif kind == "change":
                out = "Only one change at a time: ask again after this one."
            else:
                out = f"There is no action {name}."
        except actions.ActionError as e:
            out = f"Not possible: {e}"
        hint = f" (Answer the user in the language of their question, usually {lang}.)" if lang else ""
        msgs.append({"role": "tool", "content": out + hint, "tool_name": name})
    return pending


def _answer(pk, market_user=None):
    cfg = PromptSettings.get()
    p = Prompt.objects.get(pk=pk)
    answer, saved, err, pending = "", time.time(), "", None
    try:
        if not ensure_running(cfg):
            raise LLMError("Ollama is not running: install it or start it (Prompts tab)")
        msgs = [{"role": "system", "content": system_prompt(cfg)}] + history(p, cfg)
        found = look_up(p, cfg, market_user)
        if found:
            Prompt.objects.filter(pk=pk).update(sources=[{k: h[k] for k in ("kind", "title", "score")} for h in found])
            _bump(sources=[{k: h[k] for k in ("kind", "title", "score")} for h in found])
        from . import rag
        ctx = rag.context(found)
        lang = dict(PromptSettings.LANGS).get(cfg.lang, "")
        msgs.append({"role": "user", "content": f"{ctx}\n\nAnswer in the language of this question (usually {lang}), "
                                                f"not in the language of the information above.\nQuestion: {p.text}"
                     if ctx else p.text})
        from . import actions
        tools = actions.tools() if cfg.actions else None
        for n in range(TOOL_ROUNDS + 1):
            try:
                answer, calls, saved = _stream(cfg, msgs, tools if n < TOOL_ROUNDS else None, pk, saved)
            except _NoTools:                        # this model has no tools: answer without them
                tools = None
                answer, calls, saved = _stream(cfg, msgs, None, pk, saved)
            if not calls or _cancel.is_set():
                break
            msgs.append({"role": "assistant", "content": answer, "tool_calls": calls})
            pending = _tool_calls(calls, msgs, lang)
            if pending:                             # a change: it waits for Confirm (llm.confirm)
                answer = f"{pending['what']}? Tap Confirm to do it, or Cancel."
                break
    except LLMError as e:
        err = str(e)
    except (requests.RequestException, ValueError) as e:
        err = f"Ollama: {str(e)[:150]}"
    state = "stop" if _cancel.is_set() else "error" if err else "ask" if pending else "done"
    Prompt.objects.filter(pk=pk).update(answer=answer, state=state, error=err[:200], finished=timezone.now(),
                                        action=pending if state == "ask" else None)
    _bump(state=state, answer=answer, error=err)
    if state == "done" and cfg.auto_speak and cfg.speak != "off" and answer.strip():
        from . import speech
        speech.say(answer, cfg)
    if state == "done" and cfg.rag:                 # remembered for later conversations
        try:
            from . import rag
            p.refresh_from_db()
            rag.index_turn(p)
            rag.kick()
        except Exception:
            log.exception("remembering the answer")


def confirm(ok=True, uid=None):
    """Confirm (ok) or Cancel the change a prompt waits for (the newest, or the prompt `uid`). It runs in
    the background: the prompt shows "run", then what happened. LLMError when nothing waits."""
    qs = Prompt.objects.filter(state="ask")
    p = (qs.filter(uid=uid) if uid else qs.order_by("-created", "-id")).first()
    if p is None:
        raise LLMError("Nothing is waiting for Confirm")
    a = p.action or {}
    what = a.get("what") or "The action"
    if not ok:
        p.state, p.answer, p.action = "done", f"{what}: cancelled.", {**a, "result": "cancelled"}
        p.save(update_fields=["state", "answer", "action"])
        if live()["id"] == p.pk:
            _bump(state="done", answer=p.answer)
        return p
    p.state, p.answer = "run", f"{what}…"
    p.save(update_fields=["state", "answer"])
    if live()["id"] == p.pk:
        _bump(state="run", answer=p.answer)

    def go():
        from . import actions
        try:
            out, result = actions.run(a.get("name"), a.get("args")), "done"
        except actions.ActionError as e:
            out, result = f"Not done: {e}", "failed"
        Prompt.objects.filter(pk=p.pk).update(state="done", answer=f"{what}: {out}", action={**a, "result": result})
        if live()["id"] == p.pk:
            _bump(state="done", answer=f"{what}: {out}")
    threading.Thread(target=go, daemon=True, name="prompt-action").start()
    return p


def history(p, cfg):
    """The turns before `p` on its conversation, as chat messages (the newest that fit)."""
    if not p.conversation_id or not cfg.memory_turns:
        return []
    turns = list(Prompt.objects.filter(conversation_id=p.conversation_id, state="done", created__lte=p.created)
                 .exclude(pk=p.pk).exclude(answer="").order_by("-created", "-id")[:cfg.memory_turns])
    out, used = [], 0
    for t in turns:                                  # newest first, so the oldest are left out
        a = t.answer.strip()
        a = a if len(a) <= HISTORY_ANSWER else a[:HISTORY_ANSWER] + " …"
        used += len(t.text) + len(a)
        if out and used > HISTORY_CHARS:
            break
        act = t.action if isinstance(t.action, dict) and t.action.get("name") else None
        if act:     # an action turn stays a tool call: as text alone ("…: done.") the model learns to say
            #         "done" without calling anything, and the deck does nothing
            out[:0] = [{"role": "user", "content": t.text},
                       {"role": "assistant", "content": "",
                        "tool_calls": [{"function": {"name": act["name"], "arguments": act.get("args") or {}}}]},
                       {"role": "tool", "content": a, "tool_name": act["name"]},
                       {"role": "assistant", "content": a}]
        else:
            out[:0] = [{"role": "user", "content": t.text}, {"role": "assistant", "content": a}]
    return out


def look_up(p, cfg, market_user=None):
    """What deck/rag.py finds for the prompt ([] when the memory is off or nothing helps). market_user: the
    markets of this user are looked in too (deck/market_memory.py)."""
    if not cfg.rag:
        return []
    try:
        from . import rag
        extra = []
        if market_user is not None and cfg.rag_market:
            from . import market_memory
            extra = [("market", t, x) for t, x in market_memory.parts(market_user)]
        return rag.search(p.text, cfg, exclude_conversation=p.conversation_id, extra=extra)
    except Exception:                                # the memory never stops an answer
        log.exception("looking up the memory")
        return []


def stop():
    """Stop the answer and anything being spoken or heard."""
    _cancel.set()
    from . import speech
    speech.stop()


def deck_state():
    """Short keys for the deck: id, st (idle/run/done/error/stop), q, a, e, ver, and speech (deck/speech.py)."""
    from . import speech
    s = live()
    out = {"id": s["id"] or 0, "st": s["state"], "q": deck_text(s["text"], DECK_TEXT),
           "a": deck_text(s["answer"], DECK_ANSWER), "e": deck_text(s["error"], 90), "m": s["model"][:24],
           "n": s["turn"] if s["conv"] else 0}
    out.update(speech.deck_state())
    return out


SETTINGS = ("ollama_url", "model", "system", "speak", "auto_speak", "voice", "lang", "max_words", "memory_turns",
            "memory_minutes", "rag", "rag_chats", "rag_notes", "rag_config", "rag_market", "rag_k", "embed_model", "actions")


def _prompt_json(p):
    return {"uid": str(p.uid), "text": p.text, "answer": p.answer, "model": p.model, "state": p.state,
            "error": p.error, "source": p.source, "created": p.created.isoformat(), "sources": p.sources or [],
            "action": p.action,
            "seconds": round((p.finished - p.created).total_seconds(), 1) if p.finished else None}


def panel_state(user=None):
    from . import rag, speech
    from .models import Knowledge
    cfg = PromptSettings.get()
    s = live()
    cur = current_conversation(cfg)
    convs = []
    for c in Conversation.objects.prefetch_related("prompts")[:30]:
        ps = sorted(c.prompts.all(), key=lambda p: (p.created, p.id))
        if ps:
            convs.append({"uid": str(c.uid), "title": c.title, "updated": c.updated.isoformat(), "current": c == cur,
                          "prompts": [_prompt_json(p) for p in ps]})
    thread = next((c["prompts"] for c in convs if c["current"]), [])
    notes = [{"uid": str(k.uid), "kind": k.kind, "title": k.title, "filename": k.filename, "size": k.size,
              "chars": len(k.text), "state": k.state, "error": k.error, "updated": k.updated.isoformat(),
              "text": k.text[:20000] if k.kind == "note" else "", "pieces": k.chunks.count()}
             for k in Knowledge.objects.all()[:200]]
    return {"live": s, "thread": thread, "conversations": convs, "conversation": str(cur.uid) if cur else "",
            "knowledge": notes, "memory": rag.status(cfg), "speech": speech.panel_state(),
            "settings": {k: getattr(cfg, k) for k in SETTINGS},
            "choices": {"speak": PromptSettings.SPEAK, "lang": PromptSettings.LANGS}}
