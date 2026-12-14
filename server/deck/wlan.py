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
import xml.etree.ElementTree as ET
from pathlib import Path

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
