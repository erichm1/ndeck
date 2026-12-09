"""Vault "Launch": open a login's address in the default browser on this PC, then type its username,
Tab, its password (and Enter) into the page, like a password manager's autofill (vault_views.launch).

The manager types with Windows' SendInput in Unicode, so the keyboard layout (US, ABNT2...) doesn't
matter. It types only into a browser window, and never into the NDeck web panel itself (the panel is a
browser tab too, and it has the focus when Launch is clicked):

  1. the address opens (http:// or https:// only) in the default browser;
  2. the manager waits until the window in front is a browser (Chrome, Edge, Firefox, Brave, Opera,
     Vivaldi) whose title is no longer the panel's, and that title has stayed the same for a moment
     (the page has loaded), at least `delay` seconds after the launch;
  3. it types. If that doesn't happen within `delay` + 15 s, it types nothing and says why.

The page's cursor must start in the username box: most login pages put it there. The password lives
only in the typing thread and is dropped when it ends; a job's state (in the cache, by a random id)
says what happened, never what was typed.
"""
import ctypes
import logging
import re
import secrets
import sys
import threading
import time
import webbrowser
from urllib.parse import urlsplit

from django.core.cache import cache

log = logging.getLogger(__name__)

BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "iexplore.exe"}
PANEL_TITLE = "NDeck Manager"              # the web panel's <title>: never type into it
JOB_KEY = "ndeck-autologin-{}"
JOB_TTL = 300
MIN_DELAY, MAX_DELAY, DEFAULT_DELAY = 2, 15, 4
SETTLE = 1.2                               # the title must stay the same this long (the page has loaded)
EXTRA_WAIT = 15                            # how long after `delay` to wait for a browser in front


class LaunchError(Exception):
    pass


def supported():
    return sys.platform == "win32"


def clean_url(url):
    """https://... from what the entry has: http(s) only (never a file, a program or javascript:)."""
    url = (url or "").strip()
    if not url:
        raise LaunchError("this entry has no address: add its website first")
    if "://" not in url:
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:(?!\d)", url):     # javascript:, file:, C:\... (not host:port)
            raise LaunchError("only http:// and https:// addresses can be launched")
        url = "https://" + url
    parts = urlsplit(url)
    try:
        port_ok = parts.port is None or 0 < parts.port < 65536
    except ValueError:
        port_ok = False
    host = parts.hostname or ""                                 # a name, IPv4, or IPv6 without its [ ]
    if (parts.scheme.lower() not in ("http", "https") or not port_ok
            or not (re.fullmatch(r"[A-Za-z0-9.-]+", host) or re.fullmatch(r"[0-9A-Fa-f:.]+", host) and ":" in host)):
        raise LaunchError("only http:// and https:// addresses can be launched")
    return url


def state(job):
    return cache.get(JOB_KEY.format(job))


def _set(job, st, msg=""):
    cache.set(JOB_KEY.format(job), {"state": st, "message": msg}, JOB_TTL)


def start(url, username, password, submit=True, delay=DEFAULT_DELAY):
    """Open the address and type the login in the background. Returns the job id to ask about."""
    if not supported():
        raise LaunchError("Launch types the login with Windows' keyboard input: it works only on Windows")
    url = clean_url(url)
    if not username and not password:
        raise LaunchError("this entry has no username or password to type")
    delay = min(MAX_DELAY, max(MIN_DELAY, int(delay)))
    job = secrets.token_urlsafe(12)
    _set(job, "opening")
    threading.Thread(target=_run, args=(job, url, username, password, submit, delay), daemon=True).start()
    return job


def _run(job, url, username, password, submit, delay):
    try:
        webbrowser.open(url, new=2)
        _set(job, "waiting", "waiting for the page to open in the browser")
        started = time.monotonic()
        if not _wait_for_page(started, delay):
            _set(job, "failed", "no browser page came to the front: nothing was typed. Click the login page and try again")
            return
        _set(job, "typing")
        if username:
            _type_text(username)
            _press(VK_TAB)
        if password:
            _type_text(password)
            if submit:
                _press(VK_RETURN)
        _set(job, "done", "typed the login" + (" and pressed Enter" if submit and password else ""))
    except Exception as e:                  # never leave the job "typing" forever
        log.exception("vault launch")
        _set(job, "failed", f"could not type the login: {e}")
    finally:
        username = password = None          # noqa: F841 - drop the secret now, not when the thread object goes


def _wait_for_page(started, delay):
    last, since = None, time.monotonic()
    while time.monotonic() - started < delay + EXTRA_WAIT:
        exe, title = _foreground()
        ok = exe in BROWSERS and title and PANEL_TITLE.lower() not in title.lower()
        key = (exe, title) if ok else None
        if key != last:
            last, since = key, time.monotonic()
        elif ok and time.monotonic() - started >= delay and time.monotonic() - since >= SETTLE:
            return True
        time.sleep(0.2)
    return False


# ---------------- Windows: the window in front, and typing ----------------
VK_TAB, VK_RETURN = 0x09, 0x0D
KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0002, 0x0004
INPUT_KEYBOARD = 1
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

if supported():
    from ctypes import wintypes

    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class MOUSEINPUT(ctypes.Structure):          # only so the union has the size Windows expects
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                     ctypes.POINTER(wintypes.DWORD))


def _foreground():
    """(program file name, window title) of the window in front, lower-case name; ("", "") if unknown."""
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return "", ""
    buf = ctypes.create_unicode_buffer(512)
    _user32.GetWindowTextW(hwnd, buf, 512)
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = ""
    h = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if h:
        try:
            path = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if _kernel32.QueryFullProcessImageNameW(h, 0, path, ctypes.byref(size)):
                exe = path.value.rsplit("\\", 1)[-1].lower()
        finally:
            _kernel32.CloseHandle(h)
    return exe, buf.value


def _send(inputs):
    arr = (INPUT * len(inputs))(*inputs)
    if _user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)) != len(inputs):
        raise OSError(ctypes.get_last_error(), "Windows refused the key presses (is an admin window in front?)")


def _key(vk=0, scan=0, flags=0):
    return INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags)))


def _press(vk):
    _send([_key(vk=vk), _key(vk=vk, flags=KEYEVENTF_KEYUP)])
    time.sleep(0.05)


def _type_text(text):
    for ch in text:
        units = ch.encode("utf-16-le")
        for i in range(0, len(units), 2):          # characters outside the BMP are two units
            code = int.from_bytes(units[i:i + 2], "little")
            _send([_key(scan=code, flags=KEYEVENTF_UNICODE), _key(scan=code, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)])
        time.sleep(0.012)                          # some pages drop keys typed too fast
