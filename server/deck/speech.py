"""Speech for Prompts (deck/llm.py), all on this PC and offline:

- Speech to text: this PC's microphone, recognised by Vosk with a small model per language (about 50 MB,
  downloaded once from alphacephei.com into server/speech_models/). The deck has no microphone: its mic
  key asks the manager to listen here.
- Text to speech: a Windows voice (Windows.Media.SpeechSynthesis). The answer plays on the PC speakers,
  or the deck downloads it (8 kHz, 8-bit) and plays it on the speaker wired to its SPEAK connector,
  or both (PromptSettings.speak).
"""
import asyncio
import io
import json
import threading
import time
import wave
import zipfile
from pathlib import Path

import numpy as np
import requests
from django.conf import settings

MODELS = {"pt": "vosk-model-small-pt-0.3", "en": "vosk-model-small-en-us-0.15", "es": "vosk-model-small-es-0.42",
          "fr": "vosk-model-small-fr-0.22", "de": "vosk-model-small-de-0.15", "it": "vosk-model-small-it-0.22"}
MODEL_URL = "https://alphacephei.com/vosk/models/{name}.zip"
RATE = 16000                  # the microphone
DECK_RATE = 8000              # the deck's speaker (a timer writes its DAC)
MAX_LISTEN_S = 20             # one prompt at most
SILENCE_END_S = 1.6           # quiet this long after speech: done
MAX_SPEAK = 1500              # characters read aloud
_lock = threading.Lock()
_s = {"listen": 0,            # 0 idle, 1 listening, 2 heard (final), 3 failed, 4 getting the model
      "heard": "", "msg": "", "lver": 0, "level": 0.0,
      "speaking": False, "aver": 0, "astop": 0}
_pcm = b""                     # the last answer for the deck: 8-bit unsigned, RATE Hz
_listen_cancel = threading.Event()
_model_cache = {}


class SpeechError(Exception):
    pass


def _set(**kw):
    with _lock:
        _s.update(kw)


def models_dir() -> Path:
    return Path(getattr(settings, "SPEECH_MODELS_DIR", Path(settings.BASE_DIR) / "speech_models"))


# ---- speech to text ----
def model_path(lang, download=True):
    """The Vosk model folder of a language, downloaded the first time (SpeechError when it can't be)."""
    name = MODELS.get(lang)
    if not name:
        raise SpeechError(f"No speech model for {lang}")
    folder = models_dir() / name
    if (folder / "conf").exists() or (folder / "am").exists():
        return folder
    if not download:
        raise SpeechError("The speech model is not downloaded")
    models_dir().mkdir(parents=True, exist_ok=True)
    _set(listen=4, msg="Downloading the speech model (about 50 MB, once)")
    try:
        r = requests.get(MODEL_URL.format(name=name), timeout=(10, 300))
        r.raise_for_status()
        data = r.content
    except requests.RequestException as e:
        raise SpeechError(f"Could not download the speech model: {str(e)[:80]}") from e
    root = models_dir().resolve()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for m in z.infolist():                       # nothing may land outside the models folder
            target = (root / m.filename).resolve()
            if not str(target).startswith(str(root)):
                raise SpeechError("The speech model archive is not valid")
        z.extractall(root)
    if not folder.exists():
        raise SpeechError("The speech model archive is not valid")
    return folder


def _vosk_model(lang):
    if lang not in _model_cache:
        import vosk
        vosk.SetLogLevel(-1)
        _model_cache[lang] = vosk.Model(str(model_path(lang)))
    return _model_cache[lang]


def listen(lang=None):
    """Start listening on this PC's microphone (in the background). The text comes in panel_state() /
    deck_state(): heard, and listen=2 when it is final."""
    from .models import PromptSettings
    lang = lang or PromptSettings.get().lang
    with _lock:
        if _s["listen"] in (1, 4):
            raise SpeechError("Listening already")
        _s.update(listen=1, heard="", msg="", level=0.0)
        _s["lver"] += 1
    _listen_cancel.clear()
    threading.Thread(target=_listen, args=(lang,), daemon=True, name="listen").start()


def _listen(lang):
    try:
        model = _vosk_model(lang)
        _set(listen=1, msg="")
        import sounddevice as sd
        import vosk
        rec = vosk.KaldiRecognizer(model, RATE)
        text, spoke, quiet_since, start = [], False, None, time.time()
        with sd.RawInputStream(samplerate=RATE, blocksize=4000, dtype="int16", channels=1) as mic:
            while not _listen_cancel.is_set() and time.time() - start < MAX_LISTEN_S:
                data, _ = mic.read(4000)
                data = bytes(data)
                level = float(np.abs(np.frombuffer(data, dtype=np.int16)).mean()) / 32768
                if rec.AcceptWaveform(data):
                    part = json.loads(rec.Result()).get("text", "")
                    if part:
                        text.append(part)
                        spoke = True
                    partial = ""
                else:
                    partial = json.loads(rec.PartialResult()).get("partial", "")
                    if partial:
                        spoke = True
                with _lock:
                    _s["heard"] = " ".join(text + ([partial] if partial else []))
                    _s["level"] = round(level, 3)
                    _s["lver"] += 1
                if spoke and level < 0.01:
                    quiet_since = quiet_since or time.time()
                    if time.time() - quiet_since > SILENCE_END_S:
                        break
                else:
                    quiet_since = None
        last = json.loads(rec.FinalResult()).get("text", "")
        if last:
            text.append(last)
        heard = " ".join(text).strip()
        heard = heard[:1].upper() + heard[1:]
        with _lock:
            _s.update(listen=2, heard=heard, msg="" if heard else "Nothing heard", level=0.0)
            _s["lver"] += 1
    except SpeechError as e:
        _fail(str(e))
    except Exception as e:                                   # no microphone, PortAudio...
        _fail(f"Microphone: {str(e)[:80]}")


def _fail(msg):
    with _lock:
        _s.update(listen=3, msg=msg, level=0.0)
        _s["lver"] += 1


# ---- text to speech ----
_voices = []


def voices():
    """[{name, lang}] the Windows voices on this PC (read once)."""
    if _voices:
        return _voices
    try:
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer
        _voices.extend({"name": v.display_name, "lang": v.language} for v in SpeechSynthesizer.all_voices)
        return _voices
    except Exception:
        return []


def synth(text, lang="pt", voice=""):
    """WAV bytes of `text` read by a Windows voice (the one named, else one for the language)."""
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    from winrt.windows.storage.streams import DataReader

    async def run():
        s = SpeechSynthesizer()
        pick = [v for v in SpeechSynthesizer.all_voices if v.display_name == voice] or \
               [v for v in SpeechSynthesizer.all_voices if v.language.lower().startswith(lang)]
        if pick:
            s.voice = pick[0]
        stream = await s.synthesize_text_to_stream_async(text)
        reader = DataReader(stream.get_input_stream_at(0))
        await reader.load_async(stream.size)
        buf = bytearray(stream.size)
        reader.read_bytes(buf)
        return bytes(buf)
    return asyncio.run(run())


def deck_pcm(wav_bytes, rate=DECK_RATE):
    """WAV -> 8-bit unsigned mono at `rate` Hz, as loud as it can be without clipping (the deck's DAC)."""
    with wave.open(io.BytesIO(wav_bytes)) as w:
        ch, width, src_rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if width != 2:
        raise SpeechError("Unexpected voice format")
    a = np.frombuffer(raw, dtype="<i2").astype(np.float32)
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if src_rate != rate and len(a):
        t = np.arange(0, len(a) * rate / src_rate) * src_rate / rate
        a = np.interp(t, np.arange(len(a)), a)
    peak = float(np.abs(a).max()) if len(a) else 0.0
    if peak > 0:
        a = a / peak * 0.95
    return (np.clip(a * 127 + 128, 0, 255)).astype(np.uint8).tobytes()


def _play_pc(wav):
    import winsound
    _set(speaking=True)
    try:
        winsound.PlaySound(wav, winsound.SND_MEMORY | winsound.SND_NODEFAULT)
    except RuntimeError:
        pass
    finally:
        _set(speaking=False)


def say(text, cfg=None, where=None):
    """Read `text` aloud where the settings say (pc, deck, both). In the background."""
    global _pcm
    from .llm import deck_text
    from .models import PromptSettings
    cfg = cfg or PromptSettings.get()
    where = where or cfg.speak
    if where == "off":
        where = "pc"                                   # asked by hand: the PC
    text = deck_text(text, MAX_SPEAK).replace("\n", " ")
    if not text:
        return

    def run():
        global _pcm
        try:
            wav = synth(text, cfg.lang, cfg.voice)
        except Exception as e:
            _set(msg=f"Voice: {str(e)[:80]}")
            return
        if where in ("deck", "both"):
            pcm = deck_pcm(wav)
            with _lock:
                _pcm = pcm
                _s["aver"] += 1
        if where in ("pc", "both"):
            _play_pc(wav)
    threading.Thread(target=run, daemon=True, name="say").start()


def deck_audio():
    with _lock:
        return _pcm


def stop():
    """Stop listening and speaking (here and on the deck)."""
    _listen_cancel.set()
    try:
        import winsound
        winsound.PlaySound(None, 0)
    except (ImportError, RuntimeError):
        pass
    with _lock:
        _s["astop"] += 1
        _s["speaking"] = False


def deck_state():
    """For the deck: hs (listen state), h (heard), hv (its version), hm (a message), au (a new answer to
    play: its version), ax (stop playing: its version), sp (the PC is speaking)."""
    from .llm import deck_text
    with _lock:
        return {"hs": _s["listen"], "h": deck_text(_s["heard"], 400), "hv": _s["lver"], "hm": deck_text(_s["msg"], 60),
                "au": _s["aver"], "ax": _s["astop"], "sp": int(_s["speaking"])}


def panel_state():
    with _lock:
        out = dict(_s)
    out["voices"] = voices()
    return out
