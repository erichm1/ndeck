"""Prompts: a small local model (Ollama, on this PC) answers what is typed or spoken on the deck or in the
web panel's Prompts tab.

- Ollama listens on http://127.0.0.1:11434 (PromptSettings.ollama_url). Nothing leaves this PC.
- One prompt answers at a time. The answer streams in: `live()` is what the deck and the panel show now
  (the deck asks GET /api/board/prompt/ about every second while it waits).
- The deck's fonts have ASCII and the Latin accents only: `deck_text()` turns the rest into plain letters.
- Speech to text and text to speech: deck/speech.py.
"""
import json
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from pathlib import Path

import requests
from django.utils import timezone

from .models import Prompt, PromptSettings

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
         "ver": 0, "started": 0.0}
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
    return base + ("\n" + cfg.system.strip() if cfg.system.strip() else "")


def model_options(cfg):
    """Ollama options: small models loop ("Ningbo, Ningbo, …") and wander without them."""
    words = max(20, min(cfg.max_words, 400))
    return {"temperature": 0.3, "repeat_penalty": 1.15, "repeat_last_n": 256,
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


def ask(text, user=None, device=None, source="deck"):
    """Start answering `text`. Returns the Prompt. LLMError when another prompt is answering."""
    text = (text or "").strip()[:MAX_TEXT]
    if not text:
        raise LLMError("The prompt is empty")
    if busy():
        raise LLMError("Another prompt is being answered")
    cfg = PromptSettings.get()
    p = Prompt.objects.create(user=user if getattr(user, "pk", None) else None, device=device, source=source,
                              text=text, model=cfg.model, state="run")
    _cancel.clear()
    _bump(id=p.pk, uid=str(p.uid), state="run", text=text, answer="", model=cfg.model, error="", source=source,
          started=time.time())
    threading.Thread(target=_answer, args=(p.pk,), daemon=True, name="prompt").start()
    return p


def _answer(pk):
    cfg = PromptSettings.get()
    p = Prompt.objects.get(pk=pk)
    answer, saved, err = "", time.time(), ""
    try:
        if not ensure_running(cfg):
            raise LLMError("Ollama is not running: install it or start it (Prompts tab)")
        msgs = [{"role": "system", "content": system_prompt(cfg)}, {"role": "user", "content": p.text}]
        with requests.post(_url("/api/chat", cfg), json={"model": cfg.model, "messages": msgs, "stream": True,
                                                        "options": model_options(cfg)},
                           stream=True, timeout=(5, 300)) as r:
            if r.status_code == 404:
                raise LLMError(f"The model {cfg.model} is not downloaded: download it in the Prompts tab")
            r.raise_for_status()
            for line in r.iter_lines():
                if _cancel.is_set():
                    break
                if not line:
                    continue
                ev = json.loads(line)
                if ev.get("error"):
                    raise LLMError(ev["error"][:200])
                answer += (ev.get("message") or {}).get("content", "")
                cut = looping(answer)
                if cut is not None:                 # the model went round in circles: stop it there
                    answer = answer[:cut].rstrip(" ,;:-") + " …"
                    _bump(answer=answer)
                    break
                _bump(answer=answer)
                if time.time() - saved > SAVE_EVERY_S:
                    Prompt.objects.filter(pk=pk).update(answer=answer)
                    saved = time.time()
                if ev.get("done"):
                    break
    except LLMError as e:
        err = str(e)
    except (requests.RequestException, ValueError) as e:
        err = f"Ollama: {str(e)[:150]}"
    state = "stop" if _cancel.is_set() else "error" if err else "done"
    Prompt.objects.filter(pk=pk).update(answer=answer, state=state, error=err[:200], finished=timezone.now())
    _bump(state=state, answer=answer, error=err)
    if state == "done" and cfg.auto_speak and cfg.speak != "off" and answer.strip():
        from . import speech
        speech.say(answer, cfg)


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
           "a": deck_text(s["answer"], DECK_ANSWER), "e": deck_text(s["error"], 90), "m": s["model"][:24]}
    out.update(speech.deck_state())
    return out


def panel_state(user=None):
    from . import speech
    cfg = PromptSettings.get()
    s = live()
    history = [{"uid": str(p.uid), "text": p.text, "answer": p.answer, "model": p.model, "state": p.state,
                "error": p.error, "source": p.source, "created": p.created.isoformat(),
                "seconds": round((p.finished - p.created).total_seconds(), 1) if p.finished else None}
               for p in Prompt.objects.all()[:50]]
    return {"live": s, "history": history, "speech": speech.panel_state(),
            "settings": {k: getattr(cfg, k) for k in ("ollama_url", "model", "system", "speak", "auto_speak", "voice",
                                                       "lang", "max_words")},
            "choices": {"speak": PromptSettings.SPEAK, "lang": PromptSettings.LANGS}}
