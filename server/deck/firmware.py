"""Firmware updates over WiFi.

The manager runs next to the PlatformIO project, so it builds the firmware itself, with this PC's
.env (WiFi, API key): no firmware file with your secrets is ever downloaded or shared. Then:

  1. building     python -m platformio run -e cyd (incremental: quick when nothing changed)
  2. sending      POST <deck>/api/ota  v, size, md5    (the deck must have two app slots)
  3. downloading  the deck pulls GET /api/board/firmware/?v=&from=&len= in chunks (see the firmware's
                  otaTask), writes it into its other slot and checks the MD5
  4. restarting   the deck starts the new firmware; done when /api/info shows the new version

Started from the web panel (button) or by itself (Device.firmware_auto_update): when the deck's
lock check reports an older firmware than the project's FW_VERSION (see maybe_auto_update).
A failed automatic update is not tried again for the same version for AUTO_RETRY.
"""
import hashlib
import logging
import subprocess
import sys
import threading
import time

from django.conf import settings
from django.utils import timezone

log = logging.getLogger(__name__)

APP_SLOT = 0x180000                 # partitions_ota.csv: each app slot is 1.5 MB
AUTO_RETRY = 30 * 60                # s before a failed automatic update of the same version is tried again
BUILD_TIMEOUT = 15 * 60
STALL_TIMEOUT = 120                 # s without progress while the deck downloads: give up
RESTART_TIMEOUT = 120

_lock = threading.Lock()
_jobs = {}                          # device pk -> job dict
_image = {}                         # the last build: {"version", "data", "md5"}
_auto_failed = {}                   # (device pk, version) -> time.monotonic() of the failure


def latest():
    from .views import firmware_latest
    return firmware_latest()


def version_tuple(v):
    from .changelog import normalize, parse_version
    return parse_version(normalize(v)) if v else None


def is_newer(new, old):
    a, b = version_tuple(new), version_tuple(old)
    return bool(a and b and a > b)


def image(version):
    """The built firmware for this version, or None."""
    img = _image
    return img if img and version and img.get("version") == version else None


def job(device):
    with _lock:
        j = _jobs.get(device.pk)
        return {k: v for k, v in j.items() if k not in ("sent", "back")} if j else None


def running(device):
    j = job(device)
    return bool(j and j["stage"] not in ("done", "failed"))


def heard(device, fw, uptime):
    """The deck's lock check says which firmware it runs: known at once, also while NUI.os can't reach the
    deck itself, and an update that is waiting for the deck to come back is over."""
    st = device.last_status
    if fw and isinstance(st, dict) and st.get("firmware") != fw:
        from .models import FirmwareSighting
        device.last_status = {**st, "firmware": fw}
        device.last_seen = timezone.now()
        device.save(update_fields=["last_status", "last_seen"])
        FirmwareSighting.note(device, fw)
    with _lock:
        j = _jobs.get(device.pk)
        if (j and j["stage"] in ("downloading", "restarting") and fw == j["version"] and "sent" in j
                and uptime is not None and uptime < time.monotonic() - j["sent"]):       # started since: the new one
            j["back"] = True


def _is_back(pk):
    with _lock:
        return bool(_jobs[pk].get("back"))


def _set(pk, **kw):
    with _lock:
        _jobs[pk].update(kw)


def build():
    """Build the firmware from the project. Returns (version, bytes); raises RuntimeError."""
    version = latest()
    cmd = [sys.executable, "-m", "platformio", "run", "-e", "cyd"]
    try:
        p = subprocess.run(cmd, cwd=settings.DECK_ROOT, capture_output=True, text=True, timeout=BUILD_TIMEOUT,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"could not run PlatformIO ({e})") from e
    if p.returncode != 0:
        tail = [ln for ln in (p.stdout + p.stderr).splitlines() if "error" in ln.lower()][-3:]
        raise RuntimeError("the firmware did not build: " + (" | ".join(tail) or "see `python -m platformio run`"))
    data = (settings.DECK_ROOT / ".pio" / "build" / "cyd" / "firmware.bin").read_bytes()
    if len(data) > APP_SLOT:
        raise RuntimeError(f"the firmware ({len(data):,} bytes) is bigger than the update slot ({APP_SLOT:,})")
    _image.clear()
    _image.update(version=version, data=data, md5=hashlib.md5(data).hexdigest())
    return version, data


def start(device, auto=False):
    """Start an update in the background. Returns the job (or the one already running)."""
    with _lock:
        j = _jobs.get(device.pk)
        if j and j["stage"] not in ("done", "failed"):
            return dict(j)
        _jobs[device.pk] = {"stage": "building", "progress": 0, "error": "", "version": latest(),
                            "from_version": (device.last_status or {}).get("firmware"), "auto": auto,
                            "started": timezone.now().isoformat(), "finished": None}
    threading.Thread(target=_run, args=(device.pk,), daemon=True).start()
    return job(device)


def _fix_pc_url(client, info):
    """The deck downloads the firmware from the PC address it got in its last sync. When this PC's
    address changed since (another network, a new DHCP lease), it would get nothing and report
    "the download kept stalling": sync first, so it has this PC's address now."""
    from urllib.parse import urlsplit
    from .board import BoardError
    deck = (info or {}).get("deck")
    if not isinstance(deck, dict) or "pc_url" not in deck:
        return                                              # a firmware that doesn't say
    have = deck.get("pc_url") or ""
    try:
        port = urlsplit(have).port or 8000
    except ValueError:
        port = 8000
    want = client.device.pc_url or client.auto_pc_url(port)
    if have.rstrip("/") == want.rstrip("/"):
        return
    log.info("the deck has %r as this PC's address, now %s: syncing before the update", have, want)
    try:
        client.sync(port, source="api")
    except BoardError as e:
        raise RuntimeError(f"the deck has an old address of this PC ({have or 'none'}) and the sync "
                           f"to give it {want} failed: {e}") from e


def _run(pk):
    from .board import BoardClient, BoardError
    from .models import Device
    device = Device.objects.get(pk=pk)
    client = BoardClient(device)
    version = None
    try:
        version, data = build()
        _set(pk, version=version)
        info = client.info()
        if is_newer(info.get("firmware"), version):
            raise RuntimeError(f"the deck runs v{info.get('firmware')}, newer than this project (v{version})")
        if not info.get("ota_slot"):
            raise RuntimeError("the deck has no second firmware slot yet: flash it once over USB "
                               "(env\\Scripts\\python tools\\flash.py)")
        _fix_pc_url(client, info)
        _set(pk, stage="sending")
        t0 = time.monotonic()                              # a restart after this is the update's
        client._request("POST", "/api/ota", data={"v": version, "size": len(data), "md5": _image["md5"]}, timeout=10)
        _set(pk, stage="downloading", sent=t0)
        got, moved = 0, time.monotonic()
        while True:
            time.sleep(2)
            if _is_back(pk):                                # it called in with the new firmware
                break
            try:
                st = client._request("GET", "/api/ota", timeout=6)
            except BoardError:
                st = None                                   # a lossy WiFi: ask again
            if st:
                if st.get("code") == 0 and not st.get("busy"):
                    break                                   # it already restarted (fresh state): check below
                if st.get("got", 0) > got:
                    got, moved = st["got"], time.monotonic()
                _set(pk, progress=round(100 * got / max(1, len(data))))
                if not st.get("busy"):
                    if st.get("code") == 200:
                        break
                    raise RuntimeError(f"the deck stopped the download: {st.get('error') or st.get('code')}")
            if time.monotonic() - moved > STALL_TIMEOUT:
                raise RuntimeError("the download made no progress for 2 minutes (WiFi?)")
        _set(pk, stage="restarting", progress=100)
        restart_until = time.monotonic() + RESTART_TIMEOUT
        while time.monotonic() < restart_until:
            time.sleep(3)
            try:
                back = _is_back(pk)
                now = {} if back else client.info()
                up = (now.get("cpu") or {}).get("uptime_s", 1e9)
                if back or (now.get("firmware") == version and up < time.monotonic() - t0 + 30):   # restarted, new one
                    _set(pk, stage="done", finished=timezone.now().isoformat())
                    log.info("firmware update of %s to v%s done", device, version)
                    try:                                    # the Version & UI report gets the new release
                        from . import version_report
                        version_report.after_update(version)
                    except Exception:
                        log.exception("starting the Version & UI report")
                    return
            except BoardError:
                pass                                        # still restarting
        raise RuntimeError("the deck did not come back with the new version (it runs the old one if the new one failed)")
    except (RuntimeError, BoardError, OSError) as e:
        _set(pk, stage="failed", error=str(e), finished=timezone.now().isoformat())
        log.warning("firmware update of %s failed: %s", device, e)
        with _lock:
            if _jobs[pk].get("auto"):
                _auto_failed[(pk, version or _jobs[pk]["version"])] = time.monotonic()
    except Exception as e:                                  # never leave a job "running"
        log.exception("firmware update of %s", device)
        _set(pk, stage="failed", error=f"unexpected error: {e}", finished=timezone.now().isoformat())


def maybe_auto_update(device, deck_version, can_ota):
    """Called on each lock check of the deck (every few seconds): start an automatic update when the
    project has a newer firmware. Returns True if one was started."""
    if not device.firmware_auto_update or not can_ota or running(device):
        return False
    new = latest()
    if not is_newer(new, deck_version):
        return False
    failed = _auto_failed.get((device.pk, new))
    if failed is not None and time.monotonic() - failed < AUTO_RETRY:
        return False
    log.info("automatic firmware update of %s: v%s -> v%s", device, deck_version, new)
    start(device, auto=True)
    return True
