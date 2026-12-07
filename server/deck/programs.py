"""
Find programs installed on this Windows PC, give their icons and launch them.

Sources:
  * Start menu (Get-StartApps): every app you can open from Start, including Store
    apps. Launched with  explorer.exe shell:AppsFolder\\<AppID>.
  * Steam library: installed games. Launched with  steam://rungameid/<appid>.

A button's target can also be anything typed by hand: an .exe, a shortcut, a file,
a folder or a URL (opened like a double-click).
"""
import base64
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

CACHE_SECONDS = 300
APPS_FOLDER = "shell:AppsFolder\\"
_SKIP_NAME = re.compile(r"uninstall|readme|read me|release notes|documentation|\bhelp\b|website|"
                        r"redistributable|steamworks common|proton|steam linux runtime", re.I)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_lock = threading.Lock()
_cache = {"at": 0.0, "items": []}


def _powershell(script: str, env: dict | None = None, timeout: int = 60) -> str:
    """Run a PowerShell script (UTF-8 output) and return stdout."""
    script = "[Console]::OutputEncoding = [Text.Encoding]::UTF8\n$ErrorActionPreference = 'SilentlyContinue'\n" + script
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-EncodedCommand", encoded],
                       capture_output=True, timeout=timeout, env={**os.environ, **(env or {})},
                       creationflags=_NO_WINDOW)
    return r.stdout.decode("utf-8", errors="replace").strip()


# Start-menu apps + the icon file of each one's shortcut (when it has one)
_START_APPS_PS = r"""
$sh = New-Object -ComObject WScript.Shell
$icons = @{}
foreach ($d in @("$env:ProgramData\Microsoft\Windows\Start Menu\Programs",
                 "$env:APPDATA\Microsoft\Windows\Start Menu\Programs")) {
  Get-ChildItem -Path $d -Recurse -Include *.lnk | ForEach-Object {
    $s = $sh.CreateShortcut($_.FullName)
    $icon = [Environment]::ExpandEnvironmentVariables(($s.IconLocation -split ',')[0])
    if (-not $icon -or -not (Test-Path -LiteralPath $icon -PathType Leaf)) { $icon = $s.TargetPath }
    if (-not $icon -or -not (Test-Path -LiteralPath $icon -PathType Leaf)) { $icon = $_.FullName }
    $icons[$_.BaseName] = $icon
  }
}
@(Get-StartApps | ForEach-Object {
  [pscustomobject]@{ name = $_.Name; appid = $_.AppID; icon = $icons[$_.Name] }
}) | ConvertTo-Json -Compress
"""


def _start_apps() -> list[dict]:
    if sys.platform != "win32":
        return []
    out = _powershell(_START_APPS_PS)
    if not out:
        return []
    data = json.loads(out)
    if isinstance(data, dict):
        data = [data]
    items = []
    for a in data:
        name, appid = (a.get("name") or "").strip(), (a.get("appid") or "").strip()
        if not name or not appid or _SKIP_NAME.search(name) or appid.lower().startswith(("http:", "https:")):
            continue
        items.append({"name": name, "target": APPS_FOLDER + appid, "source": "app",
                      "icon_file": a.get("icon") or "", "appid": appid})
    return items


# ---------------- Steam ----------------
def _steam_root() -> Path | None:
    if sys.platform != "win32":
        return None
    import winreg
    for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
        try:
            with winreg.OpenKey(hive, key) as k:
                for value in ("SteamPath", "InstallPath"):
                    try:
                        p = Path(winreg.QueryValueEx(k, value)[0])
                        if p.exists():
                            return p
                    except OSError:
                        pass
        except OSError:
            pass
    return None


def _vdf_values(text: str, key: str) -> list[str]:
    return [v.replace("\\\\", "\\") for v in re.findall(rf'"{key}"\s+"([^"]*)"', text, re.I)]


def _steam_games() -> list[dict]:
    root = _steam_root()
    if not root:
        return []
    libraries = {root}
    vdf = root / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        libraries |= {Path(p) for p in _vdf_values(vdf.read_text(encoding="utf-8", errors="ignore"), "path")}
    games = {}
    for lib in libraries:
        for acf in (lib / "steamapps").glob("appmanifest_*.acf"):
            text = acf.read_text(encoding="utf-8", errors="ignore")
            ids, names = _vdf_values(text, "appid"), _vdf_values(text, "name")
            if not ids or not names or _SKIP_NAME.search(names[0]):
                continue
            appid = ids[0]
            games[appid] = {"name": names[0], "target": f"steam://rungameid/{appid}", "source": "steam",
                            "icon_file": _steam_icon(root, appid)}
    return list(games.values())


def _steam_icon(root: Path, appid: str) -> str:
    cache = root / "appcache" / "librarycache"
    old = cache / f"{appid}_icon.jpg"
    if old.exists():
        return str(old)
    folder = cache / appid
    if folder.is_dir():          # new layout: the small icon is <sha1>.jpg
        for f in folder.glob("*.jpg"):
            if re.fullmatch(r"[0-9a-f]{40}", f.stem):
                return str(f)
    return ""


# ---------------- public API ----------------
def list_programs(refresh: bool = False) -> list[dict]:
    """All programs, sorted by name. Cached for a few minutes (scanning takes ~1-3 s)."""
    with _lock:
        if refresh or not _cache["items"] or time.time() - _cache["at"] > CACHE_SECONDS:
            items = _start_apps() + _steam_games()
            seen, unique = set(), []
            for it in sorted(items, key=lambda i: (i["name"].lower(), i["source"] != "steam")):
                k = it["name"].lower()
                if k not in seen:
                    seen.add(k)
                    unique.append(it)
            _cache.update(at=time.time(), items=unique)
        return _cache["items"]


def search_programs(q: str = "", refresh: bool = False, limit: int = 60) -> list[dict]:
    q = q.strip().lower()
    items = list_programs(refresh)
    if q:
        items = [i for i in items if q in i["name"].lower()]
        items.sort(key=lambda i: (not i["name"].lower().startswith(q), i["name"].lower()))
    return items[:limit]


def find_program(target: str) -> dict | None:
    return next((i for i in list_programs() if i["target"].lower() == target.lower()), None)


_ICON_PS = r"""
Add-Type -AssemblyName System.Drawing
$p = $env:DECK_ICON_PATH
$i = [System.Drawing.Icon]::ExtractAssociatedIcon($p)
if ($i) { $ms = New-Object IO.MemoryStream; $i.ToBitmap().Save($ms, [Drawing.Imaging.ImageFormat]::Png)
          [Convert]::ToBase64String($ms.ToArray()) }
"""

# Store apps: find the package's logo through its manifest
_STORE_ICON_PS = r"""
$aumid = $env:DECK_APPID
$family, $appId = $aumid -split '!', 2
$pkg = Get-AppxPackage | Where-Object { $_.PackageFamilyName -eq $family } | Select-Object -First 1
if ($pkg) {
  [xml]$m = Get-Content -LiteralPath (Join-Path $pkg.InstallLocation 'AppxManifest.xml')
  $app = $m.Package.Applications.Application | Where-Object { $_.Id -eq $appId } | Select-Object -First 1
  $ve = $app.VisualElements
  $logo = if ($ve.Square44x44Logo) { $ve.Square44x44Logo } else { $ve.Square150x150Logo }
  if ($logo) {
    $full = Join-Path $pkg.InstallLocation $logo
    $dir = Split-Path $full; $base = [IO.Path]::GetFileNameWithoutExtension($full)
    $files = Get-ChildItem -LiteralPath $dir -Filter "$base*.png" | Where-Object { $_.Name -notmatch 'contrast|_light' }
    $best = $files | Where-Object { $_.Name -match 'targetsize-(48|64|96)\.png$' } | Select-Object -First 1
    if (-not $best) { $best = $files | Sort-Object Length -Descending | Select-Object -First 1 }
    if ($best) { [Convert]::ToBase64String([IO.File]::ReadAllBytes($best.FullName)) }
  }
}
"""


def program_icon(target: str) -> bytes | None:
    """Icon of a program (PNG/JPG bytes), or None."""
    prog = find_program(target)
    icon_file = prog["icon_file"] if prog else ""
    if not icon_file and not prog and not target.lower().startswith(APPS_FOLDER.lower()):
        icon_file = target if os.path.isfile(target) else ""          # typed-in path
    if icon_file.lower().endswith((".png", ".jpg", ".jpeg", ".bmp")) and os.path.isfile(icon_file):
        return Path(icon_file).read_bytes()
    out = ""
    if icon_file and os.path.exists(icon_file):
        out = _powershell(_ICON_PS, {"DECK_ICON_PATH": icon_file}, timeout=20)
    elif prog and "!" in prog.get("appid", ""):
        out = _powershell(_STORE_ICON_PS, {"DECK_APPID": prog["appid"]}, timeout=30)
    try:
        return base64.b64decode(out) if out else None
    except ValueError:
        return None


def launch(target: str, args: str = "") -> None:
    """Open a program, shortcut, file, folder, URL or Start-menu app."""
    target = os.path.expandvars(target.strip().strip('"'))
    if not target:
        raise ValueError("no target")
    if sys.platform != "win32":
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([opener, target])
        return
    if target.lower().startswith("shell:"):
        subprocess.Popen(["explorer.exe", target])
    elif args.strip():
        cwd = os.path.dirname(target) if os.path.isfile(target) else None
        subprocess.Popen([target, *shlex.split(args, posix=False)], cwd=cwd)
    else:
        os.startfile(target)
