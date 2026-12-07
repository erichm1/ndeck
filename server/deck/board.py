"""HTTP client for the deck firmware API (see the comment block in src/main.cpp)."""
import hashlib
import json
import logging
import socket
import time

import requests
from django.conf import settings
from django.utils import timezone

from .icons import button_icon_bytes
from .stocks import parse_symbols

log = logging.getLogger(__name__)


class BoardError(Exception):
    pass


class BoardClient:
    retries = 0                # connection retries per request: only during a sync (see sync())
    SYNC_RETRIES = 2
    RETRY_PAUSE = 1.5

    def __init__(self, device):
        self.device = device
        self.base = f"http://{device.host}"
        self.headers = {"X-Api-Key": device.api_key}
        self.timeout = settings.DECK_HTTP_TIMEOUT
        self.steps = None             # a list while a call is being logged (logged)

    def _request(self, method, path, headers=None, timeout=None, **kw):
        step = {"method": method, "path": path, "status": None, "ms": 0, "bytes": _body_size(kw)}
        if self.steps is not None:
            self.steps.append(step)
        t0 = time.monotonic()
        try:
            attempt = 0
            while True:
                try:
                    r = requests.request(method, self.base + path, headers={**self.headers, **(headers or {})},
                                         timeout=timeout or self.timeout, **kw)
                    break
                except requests.RequestException as e:
                    # A dropped connection on a lossy WiFi: during a sync, ask again (a streamed body
                    # can only be sent again if it never left: a connect timeout)
                    again = attempt < self.retries and (isinstance(e, requests.ConnectTimeout) or not _streamed(kw))
                    if not again:
                        raise BoardError(f"cannot reach {self.device.host}: {e}{self._restart_hint(e)}") from e
                    attempt += 1
                    step["retries"] = attempt
                    time.sleep(self.RETRY_PAUSE)
            step["status"] = r.status_code
            if r.status_code >= 400:
                try:
                    msg = r.json().get("error", r.text)
                except ValueError:
                    msg = r.text
                raise BoardError(f"board answered {r.status_code}: {msg}")
            return r.json() if r.content else {}
        except BoardError as e:
            step["error"] = str(e)
            raise
        finally:
            step["ms"] = round((time.monotonic() - t0) * 1000)

    def _restart_hint(self, err):
        """A request that timed out or was cut: if the deck answers now with a short uptime, it restarted
        during the request (usually a USB power dip): say so instead of a bare timeout."""
        if not isinstance(err, (requests.Timeout, requests.ConnectionError)):
            return ""
        try:
            info = requests.get(self.base + "/api/info", headers=self.headers, timeout=4).json()
        except (requests.RequestException, ValueError):
            return ""
        up = (info.get("cpu") or {}).get("uptime_s", info.get("uptime_s"))
        why = (info.get("cpu") or {}).get("reset_reason") or "unknown"
        if up is None or up > 120:
            return ""
        hint = (" (a power dip: try another USB port or cable, not a hub)" if why in ("power-on", "brownout")
                else " (it crashed)" if why in ("crash", "watchdog") else "")
        return f". The deck restarted during the request ({up} s ago, reason: {why}){hint}. Try again."

    # ---- status ----
    def info(self):
        data = self._request("GET", "/api/info")
        self.device.last_status = data
        self.device.last_seen = timezone.now()
        self.device.save(update_fields=["last_status", "last_seen"])
        from .models import FirmwareSighting
        FirmwareSighting.note(self.device, (data or {}).get("firmware"))
        return data

    def services(self):
        """Run counts, last run and result of each firmware service (firmware 2.5+)."""
        return self._request("GET", "/api/services")

    # ---- remote control ----
    def press(self, page_index, button_index):
        return self._request("POST", "/api/press", data={"page": page_index, "index": button_index})

    def show_page(self, page_index):
        return self._request("POST", "/api/page", data={"index": page_index})

    def play_macro(self, ops, repeat=1):
        """Play [[op, value], ...] on the PC right away (over the deck's Bluetooth)."""
        return self._request("POST", "/api/macro", data=json.dumps({"macro": ops, "rep": repeat}),
                             headers={"Content-Type": "application/json"})

    def show_player(self):
        return self._request("POST", "/api/player")

    def show_claude(self):
        """Open the Claude Code usage view on the deck (firmware 3.1+)."""
        return self._request("POST", "/api/claude")

    def show_idle(self):
        return self._request("POST", "/api/idle")

    def flash_test(self):
        """Play the firmware update screens on the deck (nothing is written; firmware 2.7+)."""
        return self._request("POST", "/api/flashtest")

    def brightness(self, value):
        return self._request("POST", "/api/brightness", data={"value": value})

    def set_wifi(self, ssid, password):
        """Board saves the network and reboots (the request may time out)."""
        try:
            requests.post(self.base + "/wifi", headers=self.headers, timeout=self.timeout,
                          data={"ssid": ssid, "password": password, "key": self.device.api_key})
        except requests.RequestException:
            pass

    def reset_network(self):
        """Forget the WiFi and every Bluetooth pairing; the deck restarts in setup mode (firmware 2.7+)."""
        return self._request("POST", "/api/network/reset")

    def reset_to_builtin(self):
        return self._request("DELETE", "/api/config")

    # ---- sync ----
    def sync(self, port=8000, source="api", client=""):
        """Push all pages, buttons and icons of the device to the board, and keep a SyncLog of it.
        port: the port this manager is served on (to tell the deck where to send program launches).
        source: who asked for it (web, admin or api); client: the app (desktop, phone or "")."""
        self.retries = self.SYNC_RETRIES
        return self.logged("sync", self._sync, port, source=source, client=client)

    def logged(self, action, fn, *args, source="api", client="", info=None):
        """Run fn(*args), one of this client's calls, and keep a SyncLog of it: every request it made,
        how long it took, why it failed and which app asked (client: desktop, phone or "").
        info: what was asked (page, key...), saved with the result in the log's details."""
        from .models import SyncLog
        log = SyncLog(device=self.device, host=self.device.host, source=source, action=action, client=client)
        self.steps = []
        t0 = time.monotonic()
        result = None
        try:
            result = fn(*args)
        except Exception as e:
            log.error = str(e) or e.__class__.__name__
            log.details = dict(info or {})
            raise
        else:
            log.ok = True
            res = result if isinstance(result, dict) else {}
            log.warning = res.get("warning", "")
            if action == "sync":
                log.pages, log.icons, log.icons_sent = res["pages"], res["icons"], res["icons_sent"]
            log.details = {**(info or {}), **res}
            return result
        finally:
            log.duration_ms = round((time.monotonic() - t0) * 1000)
            log.steps, self.steps = self.steps, None
            log.status_code = log.steps[-1]["status"] if log.steps else None   # None: the deck never answered
            log.bytes_sent = sum(s["bytes"] for s in log.steps)
            log.save()
            SyncLog.prune()
            if log.ok and isinstance(result, dict):
                result["log_id"] = log.pk          # the same dict the caller gets back

    def _wallpapers_pending(self, config):
        """The wallpapers the deck still has to download (it fetches them by itself after the
        sync, from /api/board/wallpaper/<slot>/). Firmware without wallpapers: none."""
        want = config.get("wp") or {}
        if not any(want.values()):
            return []
        try:
            have = self._request("GET", "/api/wallpaper", timeout=8)
        except BoardError:
            return []
        return [slot for slot in ("keys", "clock") if want.get(slot) and have.get(slot) != want[slot]]

    def _sync(self, port):
        pc_url = self.device.pc_url or self.auto_pc_url(port)
        config, icons = build_payload(self.device, pc_url)
        # Icons are named after their content: only the ones the board lacks are sent.
        try:
            have = set(self._request("GET", "/api/icons").get("icons", []))
            incremental = True
        except BoardError as e:
            if "404" not in str(e) and "405" not in str(e):
                raise
            self._request("POST", "/api/icons/clear")              # older firmware: send everything
            have, incremental = set(), False
        new = {n: d for n, d in icons.items() if n not in have}
        for name, data in new.items():
            self._request("POST", "/api/icons", files={"file": (name, data, "application/octet-stream")})
        body = json.dumps(config, separators=(",", ":")).encode()
        # The board rebuilds its icon pack before answering (a few seconds): longer timeout.
        upload = dict(timeout=max(self.timeout, 40))
        stream = config_stream(config)
        try:   # streamed to the board's flash and read back one page at a time (little RAM needed)
            try:
                self._request("POST", "/api/config/upload", **upload,
                              files={"file": ("config.json", stream, "application/json")})
            except BoardError as e:
                cut = "board answered 503" in str(e)          # the upload was cut off half way (lossy WiFi)
                if not cut and ("board answered" in str(e) or "timed out" in str(e)):
                    raise
                time.sleep(3)    # connection dropped: the board was short of RAM for a moment
                self._request("POST", "/api/config/upload", **upload,
                              files={"file": ("config.json", stream, "application/json")})
        except BoardError as e:
            if "404" in str(e):              # firmware older than 2.1
                self._request("POST", "/api/config", data=body, **upload,
                              headers={"Content-Type": "application/json"})
            elif "no pages" in str(e):       # firmware 2.1 reads only the single-object format
                self._request("POST", "/api/config/upload", **upload,
                              files={"file": ("config.json", body, "application/json")})
            else:
                raise
        if incremental and have - set(icons):                       # old icons no page uses any more
            self._request("POST", "/api/icons/prune", data={"keep": ",".join(sorted(icons))})
        self.device.last_sync = timezone.now()
        self.device.save(update_fields=["last_sync"])
        result = {"pages": len(config["pages"]), "icons": len(icons), "icons_sent": len(new),
                  "icon_bytes": sum(len(b) for b in new.values()), "pc_url": pc_url,
                  "wallpapers_downloading": self._wallpapers_pending(config)}
        if self.device.pages.filter(buttons__action="app").exists() and not reachable(pc_url):
            result["warning"] = (f"The deck can't reach this manager at {pc_url}, so program buttons won't work. "
                                 "Start it with start_manager.bat (it listens on the network) and allow "
                                 "Python through the Windows firewall.")
        return result

    def auto_pc_url(self, port):
        """http://<this PC's LAN address>:<port>, as seen from the board."""
        host = self.device.host
        try:
            target = socket.gethostbyname(host)
        except OSError:
            target = "8.8.8.8"
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((target, 80))          # no packet is sent; just picks the outgoing interface
            ip = s.getsockname()[0]
        except OSError:
            ip = socket.gethostbyname(socket.gethostname())
        finally:
            s.close()
        return f"http://{ip}:{port}"


def _streamed(kw):
    """True if the request body is a stream (a generator): it can't be sent twice."""
    data = kw.get("data")
    return data is not None and not isinstance(data, (bytes, str, dict, list, tuple))


def _body_size(kw):
    """Bytes sent in a request (form data, a raw body or uploaded files)."""
    size = 0
    data = kw.get("data")
    if isinstance(data, (bytes, str)):
        size += len(data)
    elif isinstance(data, dict):
        size += sum(len(str(k)) + len(str(v)) for k, v in data.items())
    for f in (kw.get("files") or {}).values():
        if isinstance(f, tuple) and len(f) > 1 and isinstance(f[1], (bytes, str)):
            size += len(f[1])
    return size


def reachable(url, timeout=1.0):
    """Is the manager listening on the network address the board will use?"""
    hostport = url.removeprefix("http://").split("/")[0]
    host, _, port = hostport.partition(":")
    try:
        with socket.create_connection((host, int(port or 80)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def icon_name_for(data: bytes) -> str:
    """Icon file name from its content (same icon -> same name -> not sent again)."""
    return "i" + hashlib.sha1(data).hexdigest()[:12] + ".ic"


def config_stream(config):
    """Version 3 of the config file: the settings, then one JSON object per line for each page.
    The deck parses them one after the other, so it never holds the whole JSON in RAM."""
    settings = {k: v for k, v in config.items() if k != "pages"}
    settings.update(version=3, npages=len(config["pages"]))
    lines = [settings, *config["pages"]]
    return "\n".join(json.dumps(x, separators=(",", ":")) for x in lines).encode()


def build_payload(device, pc_url=""):
    """(config dict, {icon filename: bytes}) for a device."""
    pages = []
    icons = {}
    for page in device.pages.prefetch_related("buttons"):
        buttons = [{"type": 0}] * 12
        for b in page.buttons.all():
            entry = b.to_board()
            entry.pop("icon", None)
            data = button_icon_bytes(b)
            if data:
                name = icon_name_for(data)
                entry["icon"] = name
                icons[name] = data
            buttons[b.position] = entry
        pages.append({"name": page.name, "buttons": buttons})
    if not pages:
        raise BoardError("this device has no pages yet")
    idle = {"minutes": device.idle_minutes, "fahrenheit": device.fahrenheit,
            "stocks": bool(device.stocks.strip()),
            "music": device.music_on_idle,
            "claude": device.claude_on_idle,
            "matrix": device.matrix_on_idle,
            "player": device.player_after_minutes,
            "sk": f"{','.join(parse_symbols(device.stocks))}|{device.stock_range}"[:60],   # changed -> refetch
            "tz": int(-time.altzone if time.localtime().tm_isdst > 0 else -time.timezone)}
    if device.latitude is not None and device.longitude is not None:
        idle.update(lat=device.latitude, lon=device.longitude,
                    city=device.weather_city.split(",")[0][:20])
    return {"version": 2, "pages": pages, "pc": pc_url, "idle": idle,
            "icons_only": device.icons_only, "theme": device.theme, "key_opacity": device.key_opacity,
            "wp": wallpaper_ids(device),
            "lock": _lock_state()}, icons


def _lock_state():
    """The lock state rides along with every sync: a deck that just started knows it at once."""
    from . import lock
    return lock.board_state()


def wallpaper_ids(device):
    """The pictures the deck should have, named after their content ("" = none). The deck
    downloads one when its own differs."""
    from . import wallpapers
    return {slot: wallpapers.deck_file(getattr(device, f"wallpaper_{slot}"))[0]
            for slot in ("keys", "clock")}
