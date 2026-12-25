"""This PC's WiFi: the network it is on, and the networks Windows has saved (with their passwords), so the deck
can learn them (the Network panel: POST /api/devices/<id>/networks/ -> the deck's POST /api/networks).

When the PC moves to another WiFi the deck, still on the old one, can't be told anything. With this PC's
networks saved on it, the deck joins whichever is in range by itself when its WiFi is lost (firmware 7.1+).

Windows only (netsh). The passwords are read when they are sent and never kept by the manager: Windows
exports the profiles into a temporary folder that is deleted at once.
"""
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

NS = {"w": "http://www.microsoft.com/networking/WLAN/profile/v1"}
DECK_MAX = 5                                   # networks the deck keeps (firmware NETS_MAX)
PERSONAL = ("open", "WPA2PSK", "WPAPSK", "WPA3SAE", "WPA2PSK/WPA3SAE")   # the deck can't do 802.1X (Enterprise)


class WlanError(Exception):
    pass


def text(data: bytes) -> str:
    """netsh writes in the console's code page ("oem", a codec Windows alone has; UTF-8 elsewhere)."""
    try:
        return data.decode("oem", errors="replace")
    except LookupError:
        return data.decode("utf-8", errors="replace")


def _netsh(*args, timeout=20):
    if sys.platform != "win32":
        raise WlanError("Reading the WiFi networks works on Windows only")
    try:
        r = subprocess.run(["netsh", "wlan", *args], capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise WlanError(f"netsh: {e}") from e
    return r


def current():
    """The WiFi this PC is on now ("" when none)."""
    try:
        out = text(_netsh("show", "interfaces").stdout)
    except WlanError:
        return ""
    m = re.search(r"^\s*SSID\s*:\s*(.+?)\s*$", out, re.M)     # not BSSID: it starts the line
    return m.group(1) if m else ""


def bands():
    """{ssid: {"2.4", "5", "6"}}: the bands each network in range is seen on, from Windows' last scan. A network
    without band lines (an older Windows) maps to an empty set: unknown."""
    try:
        out = text(_netsh("show", "networks", "mode=bssid").stdout)
    except WlanError:
        return {}
    seen, cur = {}, None
    for line in out.splitlines():
        m = re.match(r"^SSID \d+\s*:\s?(.*?)\s*$", line)       # not BSSID: that one is indented
        if m:
            cur = m.group(1)
            seen.setdefault(cur, set())
            continue
        g = re.search(r":\s*(2[.,]4|5|6)\s*GHz", line)
        if cur is not None and g:
            seen[cur].add(g.group(1).replace(",", "."))
    return seen


def no_24(ssids):
    """The ones of these seen in range on 5/6 GHz only: the deck (2.4 GHz only) can't join them here."""
    b = bands()
    return [s for s in ssids if b.get(s) and "2.4" not in b[s]]


def _profiles(with_keys):
    with tempfile.TemporaryDirectory(prefix="ndeck-wlan-") as tmp:
        args = ["export", "profile", f"folder={tmp}"] + (["key=clear"] if with_keys else [])
        _netsh(*args)
        out = []
        for f in sorted(Path(tmp).glob("*.xml")):
            try:
                root = ET.parse(f).getroot()
            except ET.ParseError:
                continue
            ssid = root.findtext("w:SSIDConfig/w:SSID/w:name", default="", namespaces=NS) or \
                root.findtext("w:name", default="", namespaces=NS)
            auth = root.findtext(".//w:authentication", default="open", namespaces=NS) or "open"
            key = root.findtext(".//w:sharedKey/w:keyMaterial", default="", namespaces=NS) if with_keys else ""
            if ssid:
                out.append({"ssid": ssid, "auth": auth, "ok": auth in PERSONAL and len(ssid) <= 32, "key": key})
        return out                               # the folder (with the passwords) is deleted here


def saved():
    """This PC's saved networks, without passwords: [{ssid, auth, ok}] (ok: the deck can join it)."""
    return [{k: p[k] for k in ("ssid", "auth", "ok")} for p in _profiles(False)]


def with_keys(ssids):
    """[(ssid, password)] of these saved networks, in that order. WlanError for one the deck can't join."""
    found = {p["ssid"]: p for p in _profiles(True)}
    out = []
    for s in ssids:
        p = found.get(s)
        if p is None:
            raise WlanError(f"{s} is not saved on this PC")
        if not p["ok"]:
            raise WlanError(f"The deck can't join {s} ({p['auth']}): it needs a password network")
        out.append((s, p["key"] if p["auth"] != "open" else ""))
    return out


# ---- this PC joins the deck's setup network for a few seconds (deck/deck_join.py) ----
SETUP_PROFILE = "NDeck setup (NUI.os)"         # our own profile name: one the user saved is never touched
_PROFILE_XML = """<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
  <name>{name}</name>
  <SSIDConfig><SSID><name>{ssid}</name></SSID></SSIDConfig>
  <connectionType>ESS</connectionType>
  <connectionMode>manual</connectionMode>
  <MSM><security>
    <authEncryption><authentication>WPA2PSK</authentication><encryption>AES</encryption><useOneX>false</useOneX></authEncryption>
    <sharedKey><keyType>passPhrase</keyType><protected>false</protected><keyMaterial>{key}</keyMaterial></sharedKey>
  </security></MSM>
</WLANProfile>"""


def _ask_scan():
    """Ask Windows to look for networks now (WlanScan): what netsh lists can be minutes old, and a network that
    has just appeared, like the deck's, isn't in it. Waits for the scan with the handle open: closed at once,
    Windows drops the scan and the list stays old. False when it can't be asked."""
    if sys.platform != "win32":
        return False
    import ctypes as c
    from ctypes import wintypes as w

    class Guid(c.Structure):
        _fields_ = [("a", w.DWORD), ("b", w.WORD), ("c", w.WORD), ("d", c.c_ubyte * 8)]

    class Info(c.Structure):
        _fields_ = [("guid", Guid), ("name", c.c_wchar * 256), ("state", w.DWORD)]

    class InfoList(c.Structure):
        _fields_ = [("n", w.DWORD), ("index", w.DWORD), ("items", Info * 1)]
    try:
        api = c.WinDLL("wlanapi")
        api.WlanOpenHandle.argtypes = [w.DWORD, c.c_void_p, c.POINTER(w.DWORD), c.POINTER(w.HANDLE)]
        api.WlanEnumInterfaces.argtypes = [w.HANDLE, c.c_void_p, c.POINTER(c.POINTER(InfoList))]
        api.WlanScan.argtypes = [w.HANDLE, c.POINTER(Guid), c.c_void_p, c.c_void_p, c.c_void_p]
        api.WlanFreeMemory.argtypes = [c.c_void_p]
        api.WlanFreeMemory.restype = None
        api.WlanCloseHandle.argtypes = [w.HANDLE, c.c_void_p]
        h, v, lst = w.HANDLE(), w.DWORD(), c.POINTER(InfoList)()
        if api.WlanOpenHandle(2, None, c.byref(v), c.byref(h)):
            return False
        try:
            if api.WlanEnumInterfaces(h, None, c.byref(lst)):
                return False
            try:
                if not lst.contents.n or api.WlanScan(h, c.byref(lst.contents.items[0].guid), None, None, None):
                    return False
                time.sleep(SCAN_S)
                return True
            finally:
                api.WlanFreeMemory(lst)
        finally:
            api.WlanCloseHandle(h, None)
    except (OSError, AttributeError):
        return False


SCAN_S = 4.0                                   # Windows needs up to 4 s for a scan


def look(want="", tries=3):
    """bands() after a fresh scan. With want, it looks again (up to tries) until that network is seen."""
    seen = {}
    for _ in range(tries):
        if not _ask_scan():
            time.sleep(SCAN_S)
        seen = bands()
        if not want or want in seen:
            break
    return seen


def current_profile():
    """The name of the profile this PC is connected with (usually the network's own name)."""
    out = text(_netsh("show", "interfaces").stdout)
    m = re.search(r"^\s*(?:Profil\w*|Perfil)\s*:\s*(.+?)\s*$", out, re.M)
    return m.group(1) if m else current()


def _wait_for(ssid, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if current() == ssid:
            return True
        time.sleep(0.5)
    return False


def join_setup(ssid, password, seconds=12):
    """Connect this PC to the deck's setup network, with a profile of our own that leave_setup() removes."""
    with tempfile.TemporaryDirectory(prefix="ndeck-wlan-") as tmp:
        f = Path(tmp) / "setup.xml"
        f.write_text(_PROFILE_XML.format(name=escape(SETUP_PROFILE), ssid=escape(ssid), key=escape(password)),
                     encoding="utf-8")
        if _netsh("add", "profile", f"filename={f}", "user=current").returncode:
            raise WlanError("Windows didn't let NUI.os join the deck's setup network")
    if _netsh("connect", f"name={SETUP_PROFILE}", f"ssid={ssid}").returncode or not _wait_for(ssid, seconds):
        raise WlanError("This PC couldn't join the deck's setup network. Try again closer to the deck, or use its USB cable")


def leave_setup(profile, ssid, seconds=30):
    """Back to the PC's own network, and our profile is removed. False: the PC isn't back on it yet."""
    try:
        for _ in range(2):
            _netsh("connect", f"name={profile}")
            if _wait_for(ssid, seconds / 2):
                return True
        return False
    finally:
        forget_setup()


def forget_setup():
    _netsh("delete", "profile", f"name={SETUP_PROFILE}")
