"""The system NUI.os runs on (Windows 11, macOS 15.2, Ubuntu 24.04...): the badge in the Device tab, on the
deck's About screen (it comes with the lock check, see lock.board_state) and in the Android app."""
import platform
from functools import lru_cache

ICONS = {"windows": "bi-windows", "mac": "bi-apple", "linux": "bi-ubuntu", "other": "bi-pc-display"}


def _windows():
    release, build = platform.release(), platform.version().rsplit(".", 1)[-1]
    if release == "10" and build.isdigit() and int(build) >= 22000:      # an old Python calls Windows 11 "10"
        release = "11"
    try:
        edition = platform.win32_edition() or ""
    except (AttributeError, OSError):
        edition = ""
    return f"Windows {release}", [edition, f"build {build}"]


def _mac():
    version = platform.mac_ver()[0]
    return f"macOS {version}", ["Apple silicon" if platform.machine() == "arm64" else "Intel"]


def _linux():
    kernel = f"Linux {platform.release()}"
    try:
        info = platform.freedesktop_os_release()             # /etc/os-release
    except OSError:
        return kernel.split("-")[0], []
    return f"{info.get('NAME', 'Linux')} {info.get('VERSION_ID', '')}", [kernel]


@lru_cache(maxsize=1)
def current():
    """{"kind", "name": "Windows 11", "detail": "Professional, build 26300, AMD64", "icon"}. It can't change
    while NUI.os runs."""
    system = platform.system()
    kind, read = {"Windows": ("windows", _windows), "Darwin": ("mac", _mac), "Linux": ("linux", _linux)}.get(
        system, ("other", lambda: (f"{system} {platform.release()}", [])))
    name, detail = read()
    if kind == "linux" and not name.startswith("Ubuntu"):
        icon = ICONS["other"]
    else:
        icon = ICONS[kind]
    return {"kind": kind, "name": name.strip() or "Unknown", "icon": icon,
            "detail": ", ".join(x for x in [*detail, platform.machine()] if x)}


def for_deck():
    """The name for the deck's badge: short, and only letters its fonts have."""
    return current()["name"].encode("ascii", "ignore").decode()[:20].strip()
