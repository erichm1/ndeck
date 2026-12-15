"""Memory for Prompts: what the local model looks up before it answers (retrieval-augmented generation).

Three kinds of pieces (MemoryChunk), each with an embedding from a small Ollama model
(PromptSettings.embed_model, nomic-embed-text at first) so they are found by meaning:
  note    the notes written in the Prompts tab and the text of files sent there (Knowledge)
  chat    every answered prompt (question and answer), so older conversations are remembered
  config  the deck's configuration: pages, keys and what they do, the clock and its settings
A fourth kind, market (the paper account, the bot, the forecasts: deck/market_memory.py), is built for a
prompt from NUI.os with Trading open and never stored: prices move.
Pieces are written at once without an embedding; a background job embeds them (kick()). Until the
embedding model is downloaded, or when Ollama is off, the search falls back to the words in common.
The conversation itself (the turns before a prompt) is sent by deck/llm.py, not looked up here.
"""
import html
import io
import logging
import re
import threading
import unicodedata
import zipfile

import numpy as np
import requests

from .models import Device, Knowledge, MemoryChunk, Prompt, PromptSettings

log = logging.getLogger(__name__)

CHUNK_CHARS = 900                 # a piece: a few paragraphs
CHUNK_OVERLAP = 150
CONTEXT_CHARS = 2400              # of pieces added to a prompt at most (the small model's context)
# A piece's score: its cosine similarity to the prompt + WORD_WEIGHT x the share of the prompt's words it has.
# nomic-embed-text alone is weak in Portuguese (unrelated pieces 0.55-0.66, the right one 0.55-0.74): the
# words in common (a name, "Discord", "placa") tell them apart. Measured on real prompts: right >= 0.71.
MIN_SCORE = 0.68
WORD_WEIGHT = 0.5
NO_VECTOR = 0.55                  # a piece still without its embedding: as an unrelated one, plus its words
MIN_WORDS = 0.3                   # without embeddings: the share of the prompt's words a piece must have
MAX_FILE = 10 * 1024 * 1024
MAX_TEXT = 400_000                # characters kept of a file
BATCH = 16
FILE_TYPES = (".txt", ".md", ".markdown", ".csv", ".json", ".log", ".ini", ".yaml", ".yml", ".xml", ".html",
              ".htm", ".py", ".js", ".pdf", ".docx")

_lock = threading.Lock()
_state = {"on": False, "error": "", "ver": 0}
_again = threading.Event()
_cache = {"key": None}


class RagError(Exception):
    pass


# ---------------- embeddings ----------------
def _prefix(model, kind):
    """nomic-embed-text wants to know a document from a question."""
    if "nomic" in model:
        return "search_query: " if kind == "query" else "search_document: "
    return ""


def embed(texts, kind="doc", cfg=None):
    """Normalised float32 vectors (n, d) for the texts. RagError when Ollama or the model is missing."""
    cfg = cfg or PromptSettings.get()
    model = cfg.embed_model
    try:
        r = requests.post(cfg.ollama_url.rstrip("/") + "/api/embed", timeout=(3, 120),
                          json={"model": model, "input": [_prefix(model, kind) + t for t in texts]})
    except requests.RequestException as e:
        raise RagError("Ollama is not running") from e
    if r.status_code == 404 or "not found" in r.text[:300].lower():
        raise RagError(f"The embedding model {model} is not downloaded")
    if r.status_code != 200:
        raise RagError(f"Ollama: {r.text[:120]}")
    try:
        v = np.asarray(r.json()["embeddings"], dtype=np.float32)
    except (ValueError, KeyError, TypeError) as e:
        raise RagError("Ollama gave no embeddings") from e
    if v.ndim != 2 or len(v) != len(texts):
        raise RagError("Ollama gave no embeddings")
    n = np.linalg.norm(v, axis=1, keepdims=True)
    return v / np.where(n == 0, 1, n)


# ---------------- pieces ----------------
def split(text, size=CHUNK_CHARS, overlap=CHUNK_OVERLAP):
    """Pieces of about `size` characters, cut between paragraphs (or sentences, or words)."""
    text = re.sub(r"\r\n?", "\n", text or "").strip()
    if not text:
        return []
    parts = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        while len(para) > size:                      # a long paragraph: at a sentence or a space
            cut = max(para.rfind(". ", 0, size), para.rfind("\n", 0, size))
            if cut < size // 2:
                cut = para.rfind(" ", 0, size)
            if cut < size // 2:
                cut = size
            parts.append(para[:cut + 1].strip())
            para = para[max(0, cut + 1 - overlap):].strip()
        if para:
            parts.append(para)
    out, cur = [], ""
    for p in parts:
        if cur and len(cur) + len(p) + 2 > size:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        out.append(cur)
    return out


def _bump():
    with _lock:
        _state["ver"] += 1


def file_text(name, data):
    """The text of a file sent to the Prompts tab. RagError when it can't be read."""
    low = (name or "").lower()
    if not low.endswith(FILE_TYPES):
        raise RagError("Send a text, Markdown, PDF or Word (.docx) file")
    if len(data) > MAX_FILE:
        raise RagError("The file is over 10 MB")
    if low.endswith(".pdf"):
        try:
            from pypdf import PdfReader
            text = "\n\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
        except Exception as e:
            raise RagError(f"The PDF could not be read ({type(e).__name__})") from e
    elif low.endswith(".docx"):
        try:
            xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8", "replace")
        except (zipfile.BadZipFile, KeyError) as e:
            raise RagError("The Word file could not be read") from e
        xml = re.sub(r"</w:p>", "\n\n", xml)
        text = re.sub(r"<[^>]+>", "", xml)
    else:
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if low.endswith((".html", ".htm", ".xml")):
            text = re.sub(r"(?s)<(script|style)[^>]*>.*?</\1>", " ", text)
            text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text) if low.endswith((".html", ".htm", ".xml", ".docx")) else text
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise RagError("No text found in the file (a scanned PDF has pictures, not text)")
    return text[:MAX_TEXT]


def index_knowledge(k):
    """Cut a note or file into pieces (embedded by the background job)."""
    MemoryChunk.objects.filter(knowledge=k).delete()
    MemoryChunk.objects.bulk_create([MemoryChunk(kind="note", knowledge=k, title=k.title[:160], text=t)
                                     for t in split(k.text)])
    Knowledge.objects.filter(pk=k.pk).update(state="ready", error="")
    _bump()


def index_turn(p):
    """An answered prompt, remembered for later conversations."""
    if p.state != "done" or not p.answer.strip():
        return
    MemoryChunk.objects.filter(prompt=p).delete()
    text = f"Q: {p.text.strip()[:600]}\nA: {p.answer.strip()[:1200]}"
    MemoryChunk.objects.create(kind="chat", prompt=p, conversation_id=p.conversation_id,
                               title=p.created.strftime("%Y-%m-%d %H:%M") if p.created else "", text=text)
    _bump()


# ---------------- the deck's configuration ----------------
def _keys(b):
    mods = [m for m, on in (("Ctrl", b.ctrl), ("Shift", b.shift), ("Alt", b.alt), ("Win", b.gui)) if on]
    return "+".join(mods + ([b.key] if b.key else []))


def _does(b):
    a = b.action
    if a == "keys":
        return f"presses {_keys(b) or 'nothing'}"
    if a == "text":
        return f"types \"{b.text[:80]}\""
    if a == "app":
        return f"opens {b.app_target[:120]} on the PC" + (f" ({b.app_args[:60]})" if b.app_args else "")
    if a == "media":
        return f"media key {b.media.replace('_', ' ')}"
    if a == "macro":
        return f"plays the macro {b.macro.name if b.macro else '(none)'}"
    label = dict(b.ACTIONS).get(a, a)
    return label[0].lower() + label[1:]


def config_parts(device=None):
    """The deck's configuration as text, a piece per page and one for the settings."""
    device = device or Device.objects.first()
    if device is None:
        return []
    parts = []
    for i, page in enumerate(device.pages.prefetch_related("buttons", "buttons__macro").order_by("order", "id")):
        lines = [f"Deck page {i + 1} \"{page.name}\" (the NDeck's keys):"]
        for b in page.buttons.all():
            name = " ".join(x for x in (b.label, b.sublabel) if x) or "(no label)"
            lines.append(f"- key {b.position + 1} \"{name}\": {_does(b)}")
        if len(lines) == 1:
            lines.append("- no keys")
        parts.append(("Page " + page.name, "\n".join(lines)))
    s = [f"NDeck settings: name {device.name}"]
    if device.weather_city:
        s.append(f"weather city {device.weather_city}" + (" in °F" if device.fahrenheit else " in °C"))
    s.append(f"clock screen after {device.idle_minutes} minutes without a touch")
    if getattr(device, "stocks", ""):
        s.append(f"stocks on the clock: {device.stocks}")
    s.append("shows this PC's latitude, longitude and a minimap on the clock" if getattr(device, "show_position", False)
             else "position on the clock off")
    parts.append(("Deck settings", ", ".join(s) + "."))
    return parts


def ensure_config(device=None):
    """Write the configuration pieces again when it changed."""
    parts = config_parts(device)
    have = list(MemoryChunk.objects.filter(kind="config").values_list("title", "text"))
    if have == parts:
        return False
    MemoryChunk.objects.filter(kind="config").delete()
    MemoryChunk.objects.bulk_create([MemoryChunk(kind="config", title=t[:160], text=x) for t, x in parts])
    _bump()
    return True


# ---------------- the background job ----------------
def kick():
    """Embed the pieces that have no embedding yet, and cut new notes, in the background."""
    _again.set()
    with _lock:
        if _state["on"]:
            return
        _state["on"] = True
    threading.Thread(target=_work, daemon=True, name="rag").start()


def _work():
    try:
        while _again.is_set():
            _again.clear()
            for k in Knowledge.objects.filter(state="wait"):
                index_knowledge(k)
            _embed_missing()
    except Exception as e:                           # never leave "on" stuck
        log.exception("memory indexing")
        _state["error"] = f"{type(e).__name__}: {e}"[:160]
    finally:
        with _lock:
            _state["on"] = False


def _embed_missing():
    cfg = PromptSettings.get()
    while True:
        rows = list(MemoryChunk.objects.exclude(model=cfg.embed_model).order_by("id")[:BATCH])
        if not rows:
            _state["error"] = ""
            return
        try:
            vecs = embed([f"{c.title}\n{c.text}" if c.title else c.text for c in rows], "doc", cfg)
        except RagError as e:
            _state["error"] = str(e)
            return
        for c, v in zip(rows, vecs):
            MemoryChunk.objects.filter(pk=c.pk).update(vector=v.astype(np.float32).tobytes(), model=cfg.embed_model)
        _bump()


def status(cfg=None):
    cfg = cfg or PromptSettings.get()
    total = MemoryChunk.objects.count()
    done = MemoryChunk.objects.filter(model=cfg.embed_model).count()
    by = {k: MemoryChunk.objects.filter(kind=k).count() for k, _ in MemoryChunk.KINDS}
    return {"on": _state["on"], "error": _state["error"], "total": total, "embedded": done, "by_kind": by,
            "model": cfg.embed_model}


# ---------------- search ----------------
_STOP = set("""a o e é de da do das dos em no na nos nas um uma uns umas para por com sem que qual quais quem como
onde quando se ao aos à às ou mas mais meu minha the of to in on at is are was be and or for with what which who how
where when why it this that my your you do does el la los las y en es por qual""".split())


def _words(s):
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return [w for w in re.findall(r"\w+", s) if len(w) > 2 and w not in _STOP]


def _matrix(model):
    """Every piece's rows, which have an embedding of this model, the embeddings and the words, cached."""
    key = (_state["ver"], model, MemoryChunk.objects.count())
    if _cache["key"] == key:
        return _cache["data"]
    rows = list(MemoryChunk.objects.values_list("id", "kind", "conversation_id", "title", "text", "vector", "model"))
    vecs, ok = [], []
    for r in rows:
        if r[6] == model and r[5]:
            vecs.append(np.frombuffer(bytes(r[5]), dtype=np.float32))
            ok.append(True)
        else:
            ok.append(False)
    dim = max((len(v) for v in vecs), default=0)
    M = np.zeros((len(rows), dim), dtype=np.float32)
    j = 0
    for i, has in enumerate(ok):
        if has:
            if len(vecs[j]) == dim:
                M[i] = vecs[j]
            j += 1
    data = (rows, np.array(ok, dtype=bool), M, [set(_words(r[3] + " " + r[4])) for r in rows])
    _cache.update(key=key, data=data)
    return data


def search(query, cfg=None, exclude_conversation=None, k=None, extra=None):
    """The pieces that help answer `query`: [{kind, title, text, score}], best first.
    extra: [(kind, title, text)] built for this prompt only (deck/market_memory.py), scored like the stored ones."""
    cfg = cfg or PromptSettings.get()
    kinds = {kd for kd, on in (("note", cfg.rag_notes), ("chat", cfg.rag_chats), ("config", cfg.rag_config)) if on}
    extra = list(extra or [])
    if not cfg.rag or not (kinds or extra) or not query.strip():
        return []
    if "config" in kinds:
        try:
            ensure_config()
        except Exception:
            log.exception("deck configuration for the memory")
    rows, ok, M, words = _matrix(cfg.embed_model)
    if not rows and not extra:
        return []
    k = k or max(1, min(cfg.rag_k, 10))
    allowed = np.array([r[1] in kinds and (exclude_conversation is None or r[2] != exclude_conversation)
                        for r in rows], dtype=bool)
    qw = set(_words(query))

    def share_of(ws):
        return np.array([len(qw & w) / len(qw) if qw else 0.0 for w in ws], dtype=np.float32)

    share = share_of(words)
    xshare = share_of([set(_words(t + " " + x)) for _, t, x in extra])
    scores, xscores, by_meaning = None, None, False
    if (ok.any() and M.shape[1]) or extra:
        try:
            q = np.array(embed([query], "query", cfg)[0], dtype=np.float32)
            if ok.any() and M.shape[1] and len(q) == M.shape[1]:
                scores, by_meaning = M @ q + WORD_WEIGHT * share, True
                scores[~ok] = NO_VECTOR + WORD_WEIGHT * share[~ok]
            if extra:
                V = np.array(embed([t + "\n" + x for _, t, x in extra], "doc", cfg), dtype=np.float32)
                if V.ndim == 2 and V.shape[1] == len(q):
                    xscores, by_meaning = V @ q + WORD_WEIGHT * xshare, True
        except RagError as e:
            _state["error"] = str(e)
    if scores is None:
        scores = (NO_VECTOR + WORD_WEIGHT * share if by_meaning
                  else np.where(share >= MIN_WORDS, share, 0)).astype(np.float32)
    if xscores is None:                              # no embeddings: the words in common
        xscores = (NO_VECTOR + WORD_WEIGHT * xshare if by_meaning
                   else np.where(xshare >= MIN_WORDS, xshare, 0)).astype(np.float32)
    if (~ok).any() and by_meaning:
        kick()                                       # some pieces still wait for their embedding
    floor = MIN_SCORE if by_meaning else MIN_WORDS
    cands = [(float(scores[i]), rows[i][1], rows[i][3], rows[i][4]) for i in range(len(rows)) if allowed[i]]
    cands += [(float(xscores[i]), *extra[i]) for i in range(len(extra))]
    cands = sorted((c for c in cands if c[0] >= floor), key=lambda c: -c[0])[:k]
    out, used = [], 0
    for score, kind, title, text in cands:
        if used + len(text) > CONTEXT_CHARS:
            text = text[:max(0, CONTEXT_CHARS - used)]
            if len(text) < 120:
                break
        used += len(text)
        out.append({"kind": kind, "title": title, "text": text, "score": round(score, 3)})
    return out


KIND_NAMES = {"note": "Note", "chat": "Earlier conversation", "config": "Deck configuration",
              "market": "Markets (the user's paper trading)"}


def context(hits):
    """The pieces as text for the prompt."""
    if not hits:
        return ""
    lines = ["Information that may help (use it only if it is relevant to the question):"]
    for i, h in enumerate(hits, 1):
        lines.append(f"[{i}] {KIND_NAMES.get(h['kind'], h['kind'])}{': ' + h['title'] if h['title'] else ''}\n{h['text']}")
    return "\n\n".join(lines)


def forget():
    """Something was deleted (its pieces go with it): search again from the database."""
    _bump()

