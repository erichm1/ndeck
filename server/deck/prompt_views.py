"""Prompts (deck/llm.py, deck/speech.py) and the position (deck/geo.py).

The deck (X-Api-Key, while someone is logged in to the manager):
  GET  /api/board/prompt/                  -> llm.deck_state(): the prompt now, its answer, what was heard
  POST /api/board/prompt/?t=<text>         send a prompt
  POST /api/board/prompt/listen/           listen on this PC's microphone
  POST /api/board/prompt/speak/            read the last answer aloud (?w=pc|deck|both)
  POST /api/board/prompt/stop/             stop the answer, the voice, the listening
  GET  /api/board/prompt/audio/            the last answer as 8 kHz 8-bit sound (for the deck's speaker)
  GET  /api/board/geo/map/                 the minimap, RGB565
The web panel (logged in): /api/prompts/... and /api/geo/...
Prompts are premium, like the Vault and Markets: admins only (on the deck too), and the panel on this PC only.
"""
from django.http import HttpResponse
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import geo, llm, lock, speech, vault
from .models import Device, PromptSettings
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
        try:
            llm.ask(text, user=user, device=device, source="deck")
        except llm.LLMError as e:
            return _err(e)
    return Response(llm.deck_state())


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
    return user, None


@api_view(["GET", "POST"])
def prompts(request):
    """GET: the prompt now, the history, the settings, speech. POST {text}: send a prompt."""
    user, no = _admin(request)
    if no:
        return no
    if request.method == "POST":
        try:
            llm.ask(request.data.get("text", ""), user=user, device=Device.objects.first(), source="web")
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
    if "max_words" in d:
        try:
            cfg.max_words = max(20, min(400, int(d["max_words"])))
        except (TypeError, ValueError):
            return Response({"error": "Words: a number"}, status=400)
    cfg.save()
    return Response(llm.panel_state())


@api_view(["POST"])
def prompt_action(request, what):
    """listen, speak, stop, pull {model}, clear (the history), start (Ollama)."""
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
        elif what == "clear":
            from .models import Prompt
            Prompt.objects.exclude(state="run").delete()
        else:
            return Response({"error": "unknown"}, status=404)
    except (llm.LLMError, speech.SpeechError) as e:
        return Response({"error": str(e)}, status=409)
    out = llm.panel_state(user)
    out["ollama"] = llm.status()
    out["pull"] = llm.pull_state()
    return Response(out)


@api_view(["GET", "POST"])
def geo_state(request):
    """GET: the position now. POST: read it again now."""
    if _user(request) is None:
        return Response({"error": "log in first"}, status=401)
    if request.method == "POST":
        geo.refresh()
    s = geo.state()
    return Response({**s, "age": None if not s["at"] else round(__import__("time").time() - s["at"])})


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
