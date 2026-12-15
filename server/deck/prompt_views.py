"""Prompts (deck/llm.py, deck/speech.py) and the position (deck/geo.py).

The deck (X-Api-Key, while someone is logged in to the manager):
  GET  /api/board/prompt/                  -> llm.deck_state(): the prompt now, its answer, what was heard
  POST /api/board/prompt/?t=<text>         send a prompt (&n=1: on a new conversation, after NEW)
  POST /api/board/prompt/listen/           listen on this PC's microphone
  POST /api/board/prompt/speak/            read the last answer aloud (?w=pc|deck|both)
  POST /api/board/prompt/stop/             stop the answer, the voice, the listening
  GET  /api/board/prompt/audio/            the last answer as 8 kHz 8-bit sound (for the deck's speaker)
  GET  /api/board/geo/map/                 the minimap, RGB565
The web panel (logged in): /api/prompts/... (knowledge/: the notes and files the model looks up) and /api/geo/...
Prompts are premium, like the Vault and Markets: admins only (on the deck too), and the panel on this PC only.
Like Trading, the panel opens with a code from the deck (/api/prompts/gate/..., vault_views): for this login,
while the deck is online, until it is unused for a while.
"""
from django.http import HttpResponse
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import geo, llm, lock, rag, speech, vault
from .models import Conversation, Device, Knowledge, MemoryChunk, Prompt, PromptSettings
from .vault_views import _who

PREMIUM = "Prompts is a premium feature: only admins can use it for now"


def _deck(request):
    """(device, user, None) for the deck's calls, else (None, None, the Response saying why not)."""
    key = request.headers.get("X-Api-Key")
    device = Device.objects.filter(api_key=key).first() if key else None
    if device is None:
        return None, None, Response({"e": "missing or wrong X-Api-Key"}, status=401)
    lock.note_deck_seen(device)
    user = lock.logged_in_user()
    if user is None:
        return None, None, Response({"e": "The deck is locked"}, status=423)
    if not vault.is_admin(user):
        return None, None, Response({"e": "Prompts are for admins (premium)"}, status=403)
    return device, user, None


def _err(msg, status=409):
    return Response({"e": llm.deck_text(str(msg), 90), "error": str(msg)}, status=status)


@api_view(["GET", "POST"])
def board_prompt(request):
    device, user, no = _deck(request)
    if no:
        return no
    if request.method == "POST":
        text = request.query_params.get("t") or request.data.get("t") or ""
        new = (request.query_params.get("n") or request.data.get("n")) == "1"
        try:
            llm.ask(text, user=user, device=device, source="deck", new=new)
        except llm.LLMError as e:
            return _err(e)
    return Response(llm.deck_state())


@api_view(["POST"])
def board_confirm(request, ok=True):
    """CONFIRM / CANCEL on the deck: the change the prompt waits for (deck/actions.py)."""
    _, _, no = _deck(request)
    if no:
        return no
    try:
        llm.confirm(ok)
    except llm.LLMError as e:
        return _err(e)
    return Response(llm.deck_state())


@api_view(["POST"])
def board_cancel(request):
    return board_confirm(request._request, ok=False)


@api_view(["POST"])
def board_listen(request):
    _, _, no = _deck(request)
    if no:
        return no
    try:
        speech.listen()
    except speech.SpeechError as e:
        return _err(e)
    return Response(llm.deck_state())


@api_view(["POST"])
def board_speak(request):
    _, _, no = _deck(request)
    if no:
        return no
    text = llm.live()["answer"]
    if not text.strip():
        return _err("No answer to read")
    where = request.query_params.get("w")
    speech.say(text, where=where if where in ("pc", "deck", "both") else None)
    return Response(llm.deck_state())


@api_view(["POST"])
def board_stop(request):
    _, _, no = _deck(request)
    if no:
        return no
    llm.stop()
    return Response(llm.deck_state())


def board_audio(request):
    key = request.headers.get("X-Api-Key")
    if not key or not Device.objects.filter(api_key=key).exists():
        return HttpResponse(status=401)
    if not vault.is_admin(lock.logged_in_user()):
        return HttpResponse(status=403)
    data = speech.deck_audio()
    if not data:
        return HttpResponse(status=404)
    r = HttpResponse(data, content_type="application/octet-stream")
    r["X-Rate"] = speech.DECK_RATE
    return r


def board_geo_map(request):
    key = request.headers.get("X-Api-Key")
    device = Device.objects.filter(api_key=key).first() if key else None
    if device is None:
        return HttpResponse(status=401)
    try:
        ver, data = geo.deck_map()
    except Exception as e:                       # no internet for the tiles
        return HttpResponse(f'{{"e":"map: {type(e).__name__}"}}', status=503, content_type="application/json")
    if not data:
        return HttpResponse(status=404)
    r = HttpResponse(data, content_type="application/octet-stream")
    r["X-Map"] = f"{ver} {geo.MAP_W} {geo.MAP_H}"
    return r


# ---- the web panel ----
def _user(request):
    user = _who(request)[0]
    return user if getattr(user, "is_authenticated", False) else None


def _admin(request):
    """(user, None) for an admin, else (None, the Response saying why not): Prompts is premium."""
    user = _user(request)
    if user is None:
        return None, Response({"error": "log in first"}, status=401)
    if not vault.is_admin(user):
        return None, Response({"error": PREMIUM}, status=403)
    from .vault_views import prompts_guard
    no = prompts_guard(request)
    if no is not None:
        return None, no
    return user, None


def _trading_open(request):
    """The prompt may look in the markets: Trading is open in this NUI.os (/api/prompts/ is PC-only, like
    Trading). Asking does not keep Trading open longer."""
    user, session = _who(request)
    try:
        return bool(vault.is_admin(user) and vault.deck_online() and vault.is_open(session, "trading"))
    except Exception:
        return False


@api_view(["GET", "POST"])
def prompts(request):
    """GET: the prompt now, the history, the settings, speech. POST {text}: send a prompt."""
    user, no = _admin(request)
    if no:
        return no
    if request.method == "POST":
        d = request.data
        try:
            llm.ask(d.get("text", ""), user=user, device=Device.objects.first(), source="web", new=bool(d.get("new")),
                    conversation=d.get("conversation") or None, market=_trading_open(request))
        except llm.LLMError as e:
            return Response({"error": str(e)}, status=409)
    out = llm.panel_state(user)
    if request.query_params.get("ollama") == "1" or request.method == "POST":
        out["ollama"] = llm.status()
        out["pull"] = llm.pull_state()
    return Response(out)


@api_view(["POST"])
def prompt_settings(request):
    _, no = _admin(request)
    if no:
        return no
    cfg = PromptSettings.get()
    d = request.data
    speak, langs = dict(PromptSettings.SPEAK), dict(PromptSettings.LANGS)
    if "ollama_url" in d:
        url = str(d["ollama_url"]).strip()
        if not url.startswith(("http://", "https://")):
            return Response({"error": "The Ollama address starts with http://"}, status=400)
        cfg.ollama_url = url[:120]
    if "model" in d:
        cfg.model = str(d["model"]).strip()[:80] or cfg.model
    if "system" in d:
        cfg.system = str(d["system"])[:1000]
    if d.get("speak") in speak:
        cfg.speak = d["speak"]
    if "auto_speak" in d:
        cfg.auto_speak = bool(d["auto_speak"])
    if "voice" in d:
        cfg.voice = str(d["voice"])[:80]
    if d.get("lang") in langs:
        cfg.lang = d["lang"]
    numbers = {"max_words": (20, 400, "Words"), "memory_turns": (0, 20, "Turns"),
               "memory_minutes": (0, 1440, "Minutes"), "rag_k": (1, 10, "Pieces")}
    for k, (lo, hi, name) in numbers.items():
        if k in d:
            try:
                setattr(cfg, k, max(lo, min(hi, int(d[k]))))
            except (TypeError, ValueError):
                return Response({"error": f"{name}: a number"}, status=400)
    for k in ("rag", "rag_chats", "rag_notes", "rag_config", "rag_market", "actions"):
        if k in d:
            setattr(cfg, k, bool(d[k]))
    embed_was = cfg.embed_model
    if "embed_model" in d:
        cfg.embed_model = str(d["embed_model"]).strip()[:80] or cfg.embed_model
    cfg.save()
    if cfg.embed_model != embed_was:
        rag.kick()                                   # every piece gets the new model's embedding
    return Response(llm.panel_state())


@api_view(["POST"])
def prompt_action(request, what):
    """listen, speak, stop, pull {model}, start (Ollama), new (conversation), forget {uid} (a conversation),
    clear (every conversation), reindex (the memory, again), confirm / cancel {uid} (a change a prompt asks for)."""
    user, no = _admin(request)
    if no:
        return no
    try:
        if what == "listen":
            speech.listen(request.data.get("lang"))
        elif what == "speak":
            text = request.data.get("text") or llm.live()["answer"]
            if not str(text).strip():
                return Response({"error": "No answer to read"}, status=409)
            where = request.data.get("where")
            speech.say(str(text), where=where if where in ("pc", "deck", "both") else None)
        elif what == "stop":
            llm.stop()
        elif what == "pull":
            llm.pull(request.data.get("model", ""))
        elif what == "start":
            if not llm.ensure_running():
                return Response({"error": "Ollama could not be started: is it installed?"}, status=409)
        elif what == "new":
            llm.new_conversation()
        elif what == "forget":
            conv = Conversation.objects.filter(uid=request.data.get("uid") or None).first()
            if conv is None:
                return Response({"error": "That conversation is gone"}, status=404)
            if llm.busy() and llm.live()["conv"] == str(conv.uid):
                return Response({"error": "Wait: it is answering"}, status=409)
            conv.delete()
        elif what == "clear":
            running = llm.live()["conv"] if llm.busy() else None
            Conversation.objects.exclude(uid=running).delete() if running else Conversation.objects.all().delete()
            Prompt.objects.filter(conversation__isnull=True).exclude(state="run").delete()
        elif what in ("confirm", "cancel"):           # the change a prompt waits for (deck/actions.py)
            llm.confirm(what == "confirm", request.data.get("uid") or None)
        elif what == "reindex":
            MemoryChunk.objects.update(model="", vector=b"")
            rag.kick()
        else:
            return Response({"error": "unknown"}, status=404)
    except (llm.LLMError, speech.SpeechError) as e:
        return Response({"error": str(e)}, status=409)
    out = llm.panel_state(user)
    out["ollama"] = llm.status()
    out["pull"] = llm.pull_state()
    return Response(out)


def _note_json(k):
    return {"uid": str(k.uid), "kind": k.kind, "title": k.title, "state": k.state, "error": k.error}


@api_view(["GET", "POST"])
def knowledge(request):
    """GET: the notes and files. POST {title, text}: a note; or a file (multipart "file"): its text."""
    _, no = _admin(request)
    if no:
        return no
    if request.method == "POST":
        f = request.FILES.get("file")
        if f is not None:
            try:
                text = rag.file_text(f.name, f.read(rag.MAX_FILE + 1))
            except rag.RagError as e:
                return Response({"error": str(e)}, status=400)
            k = Knowledge.objects.create(kind="file", title=(request.data.get("title") or f.name)[:160],
                                         filename=f.name[:200], size=f.size or 0, text=text)
        else:
            title, text = str(request.data.get("title", "")).strip(), str(request.data.get("text", "")).strip()
            if not text:
                return Response({"error": "Write the note first"}, status=400)
            k = Knowledge.objects.create(kind="note", title=(title or text.split("\n")[0])[:160], text=text[:rag.MAX_TEXT])
        rag.kick()
        return Response(_note_json(k), status=201)
    return Response(llm.panel_state()["knowledge"])


@api_view(["POST", "DELETE"])
def knowledge_item(request, uid):
    """POST {title, text}: change a note (a file: its title). DELETE: forget it."""
    _, no = _admin(request)
    if no:
        return no
    k = Knowledge.objects.filter(uid=uid).first()
    if k is None:
        return Response({"error": "That note is gone"}, status=404)
    if request.method == "DELETE":
        k.delete()
        rag.forget()
        return Response(status=204)
    if "title" in request.data:
        k.title = str(request.data["title"]).strip()[:160] or k.title
    if k.kind == "note" and "text" in request.data:
        text = str(request.data["text"]).strip()
        if not text:
            return Response({"error": "Write the note first"}, status=400)
        k.text = text[:rag.MAX_TEXT]
    k.state = "wait"
    k.save()
    rag.kick()
    return Response(_note_json(k))


@api_view(["GET", "POST"])
def geo_state(request):
    """GET: the position now. POST: read it again now."""
    if _user(request) is None:
        return Response({"error": "log in first"}, status=401)
    if request.method == "POST":
        geo.refresh()
    s = geo.state()
    return Response({**s, "age": None if not s["at"] else round(__import__("time").time() - s["at"])})


LOCAL = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}


@api_view(["GET", "DELETE"])
def geo_log(request):
    """The Position log: admins, in NUI.os on this PC only (not the phone remote, not the deck).
    GET ?days=1|7|30 -> {"items": [...newest first], "days", "streets"}; DELETE: empty it."""
    from .models import GeoLog
    user = _user(request)
    if user is None:
        return Response({"error": "log in first"}, status=401)
    if not user.is_staff or request.META.get("REMOTE_ADDR") not in LOCAL:
        return Response({"error": "The Position log opens only in NUI.os on this PC, for admins"}, status=403)
    if request.method == "DELETE":
        n, _ = GeoLog.objects.all().delete()
        return Response({"result": f"{n} positions deleted"})
    try:
        days = min(max(int(request.GET.get("days") or 1), 1), geo.LOG_DAYS)
    except ValueError:
        days = 1
    from datetime import timedelta

    from django.utils import timezone
    rows = GeoLog.objects.filter(at__gte=timezone.now() - timedelta(days=days))[:1000]
    from django.conf import settings
    return Response({"days": days, "streets": bool(getattr(settings, "DECK_GEO_STREETS", True)),
                     "items": [{"at": r.at.isoformat(), "lat": r.lat, "lon": r.lon, "acc": r.acc, "street": r.street}
                               for r in rows]})


def geo_map_png(request):
    if _user(request) is None:
        return HttpResponse(status=401)
    try:
        data = geo.png()
    except Exception:
        return HttpResponse(status=503)
    if not data:
        return HttpResponse(status=404)
    r = HttpResponse(data, content_type="image/png")
    r["Cache-Control"] = "no-store"
    return r
