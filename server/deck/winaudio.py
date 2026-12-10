"""Players Windows' media controls don't know about (VLC 3 among them), read another way.

VLC doesn't register with the System Media Transport Controls, so nowplaying.py never saw it.
Here: the title of VLC's window ("<media> - VLC media player") says what is open, and VLC's
audio session on the default output (Core Audio, through ctypes COM) says whether it plays.
Windows only; anywhere else (or when anything fails) there is simply no VLC.
"""
import ctypes
import os
import re
import sys
import time
import uuid

HEARD_SECONDS = 5.0          # sound in the last 5 s = playing (the meter reads 0 between notes)
MEDIA_EXT = re.compile(r"\.(mp3|mp4|mkv|avi|mov|wmv|flac|wav|ogg|opus|m4a|aac|webm|m4v|mpg|mpeg|ts|wma)$", re.I)
_heard = {}                  # exe name -> monotonic time sound was last heard

CLSID_ENUMERATOR = "BCDE0395-E52F-467C-8E3D-C4579291692E"
IID_ENUMERATOR = "A95664D2-9614-4F35-A746-DE8DB63617E6"
IID_SESSION_MANAGER2 = "77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"
IID_SESSION_CONTROL2 = "bfb7ff88-7239-4fc9-8fa2-07c950be9c6d"
IID_METER = "C02216F6-8C67-4B5B-9D00-D008E73E0064"
CLSCTX_ALL = 23


class _GUID(ctypes.Structure):
    _fields_ = [("d", ctypes.c_ubyte * 16)]


def _guid(s):
    g = _GUID()
    ctypes.memmove(g.d, uuid.UUID(s).bytes_le, 16)
    return g


def _call(obj, index, *args, argtypes=()):
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argtypes)(vtbl[index])(obj, *args)


def _release(obj):
    if obj:
        vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])(obj)


def exe_of(pid: int) -> str:
    """'vlc.exe' for a process id ('' when it can't be read)."""
    from ctypes import wintypes as W
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)              # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(1024), W.DWORD(1024)
        return os.path.basename(buf.value) if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""
    finally:
        k32.CloseHandle(h)


def window_titles() -> list[tuple[str, str]]:
    """(exe, title) of every visible top-level window with a title."""
    from ctypes import wintypes as W
    user32, found = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                pid = W.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                found.append((pid.value, buf.value))
        return True

    user32.EnumWindows(each, 0)
    names = {}
    return [(names.setdefault(pid, exe_of(pid).lower()), title) for pid, title in found]


def audio_sessions() -> list[tuple[str, bool, float]]:
    """(exe, active, peak 0..1) of each audio session on the default output device."""
    from ctypes import wintypes as W
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx(None, 0)                         # this thread may not have COM yet
    objs, out = [], []
    try:
        en = ctypes.c_void_p()
        if ole32.CoCreateInstance(ctypes.byref(_guid(CLSID_ENUMERATOR)), None, CLSCTX_ALL,
                                  ctypes.byref(_guid(IID_ENUMERATOR)), ctypes.byref(en)):
            return []
        objs.append(en)
        dev = ctypes.c_void_p()                           # GetDefaultAudioEndpoint(eRender, eMultimedia)
        _call(en, 4, 0, 1, ctypes.byref(dev), argtypes=(ctypes.c_int, ctypes.c_int, ctypes.c_void_p))
        objs.append(dev)
        mgr = ctypes.c_void_p()                           # IMMDevice::Activate
        _call(dev, 3, ctypes.byref(_guid(IID_SESSION_MANAGER2)), CLSCTX_ALL, None, ctypes.byref(mgr),
              argtypes=(ctypes.c_void_p, W.DWORD, ctypes.c_void_p, ctypes.c_void_p))
        objs.append(mgr)
        se = ctypes.c_void_p()                            # GetSessionEnumerator
        _call(mgr, 5, ctypes.byref(se), argtypes=(ctypes.c_void_p,))
        objs.append(se)
        n = ctypes.c_int()
        _call(se, 3, ctypes.byref(n), argtypes=(ctypes.c_void_p,))
        for i in range(n.value):
            ctl, c2, meter = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
            _call(se, 4, i, ctypes.byref(ctl), argtypes=(ctypes.c_int, ctypes.c_void_p))
            try:
                _call(ctl, 0, ctypes.byref(_guid(IID_SESSION_CONTROL2)), ctypes.byref(c2),
                      argtypes=(ctypes.c_void_p, ctypes.c_void_p))
                _call(ctl, 0, ctypes.byref(_guid(IID_METER)), ctypes.byref(meter),
                      argtypes=(ctypes.c_void_p, ctypes.c_void_p))
                state, pid, peak = ctypes.c_int(), W.DWORD(), ctypes.c_float()
                _call(ctl, 3, ctypes.byref(state), argtypes=(ctypes.c_void_p,))
                if c2:
                    _call(c2, 14, ctypes.byref(pid), argtypes=(ctypes.c_void_p,))
                if meter:
                    _call(meter, 3, ctypes.byref(peak), argtypes=(ctypes.c_void_p,))
                if pid.value:
                    out.append((exe_of(pid.value).lower(), state.value == 1, float(peak.value)))
            finally:
                for o in (meter, c2, ctl):
                    _release(o)
    finally:
        for o in reversed(objs):
            _release(o)
    return out


def vlc_title(window_title: str) -> str | None:
    """'Song.mp3 - VLC media player' -> 'Song'; None when VLC has nothing open (any language:
    the part after the last ' - ' names VLC)."""
    head, sep, tail = (window_title or "").rpartition(" - ")
    if not sep or "vlc" not in tail.lower() or not head.strip():
        return None
    return MEDIA_EXT.sub("", head.strip())


def heard(exe: str, sessions, now: float | None = None) -> bool:
    """True when exe's audio session made a sound in the last HEARD_SECONDS."""
    now = time.monotonic() if now is None else now
    if any(name == exe and active and peak > 0.001 for name, active, peak in sessions):
        _heard[exe] = now
    return now - _heard.get(exe, -1e9) < HEARD_SECONDS


def vlc_now() -> dict | None:
    """What VLC has open, in nowplaying's shape (no progress or cover: VLC doesn't tell), or None."""
    if sys.platform != "win32":
        return None
    try:
        title = next((t for exe, w in window_titles() if exe == "vlc.exe" and (t := vlc_title(w))), None)
        if not title:
            return None
        playing = heard("vlc.exe", audio_sessions())
    except (OSError, AttributeError, ValueError):
        return None
    return {"app": "VLC", "app_id": "vlc.exe", "title": title, "artist": "", "album": "",
            "playing": playing, "status": "playing" if playing else "paused", "position": 0.0, "duration": 0.0,
            "can_next": True, "can_previous": True, "can_seek": False, "can_shuffle": False, "can_repeat": False,
            "shuffle": None, "repeat": None, "sessions": 1, "fallback": True}


# The site a browser tab plays, from the browser window's title ("Song - YouTube - Brave")
SITES = [("youtube music", "YouTube Music", "youtube"), ("youtube", "YouTube", "youtube"),
         ("spotify", "Spotify", "spotify"), ("deezer", "Deezer", "deezer"), ("soundcloud", "SoundCloud", "soundcloud"),
         ("apple music", "Apple Music", "apple"), ("tidal", "TIDAL", "tidal"), ("amazon music", "Amazon Music", "amazon"),
         ("twitch", "Twitch", "twitch"), ("netflix", "Netflix", "netflix")]
BROWSERS = ("chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe", "vivaldi.exe")


def site_in(title: str):
    """('YouTube', 'youtube') for 'Lofi - YouTube - Brave'; None when no known site is named."""
    low = (title or "").lower()
    for key, name, src in SITES:
        if f" - {key}" in low or f" | {key}" in low or low.startswith(key):
            return name, src
    return None


def browser_site(media_title: str):
    """The known site of the browser window that shows media_title (the tab playing), or None."""
    if sys.platform != "win32" or not media_title:
        return None
    try:
        wins = window_titles()
    except (OSError, AttributeError, ValueError):
        return None
    for exe, title in wins:
        if exe in BROWSERS and media_title.lower() in title.lower():
            return site_in(title)
    return None
