"""HTTP client for the deck firmware API (see the comment block in src/main.cpp)."""
import hashlib
import json
import logging
import ipaddress
import socket
import threading
import time

import requests
from django.conf import settings
from django.utils import timezone

from . import photos
from .icons import button_icon_bytes
from .stocks import parse_symbols

log = logging.getLogger(__name__)


class BoardError(Exception):
    pass


# The deck's address, looked up once and kept. Windows answers a ".local" name (mDNS) from its
# cache only for a few seconds and then waits ~2.7 s for a fresh answer: every few seconds a
# request to the deck (the lock push that shows the phone tile, a key press) waited that long.
# Now a request uses the address found last; an old one is looked up again in the background,
# and one that can't be reached is forgotten (the deck may have a new address).
ADDR_FRESH_S = 60
_addrs = {}                      # host -> (ip, monotonic time looked up)
_last_ip = {}                    # host -> the last address that was right: used when the name isn't found
LAST_PORT = 8000                 # the port this manager is served on (a sync tells it): lock pushes carry it
_addr_lock = threading.Lock()


def my_address():
    """This PC's address on the network, or None without one. Asks nobody: no packet is sent."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))           # just picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def _lookup(host):
    try:
        ip = socket.gethostbyname(host)
    except OSError:
        return None
    with _addr_lock:
        _addrs[host] = (ip, time.monotonic())
        _last_ip[host] = ip
    return ip


def deck_address(hostport: str, last_ip: str = "") -> str:
    """'ndeck.local' -> '192.168.1.13' (a port is kept). An IP stays as it is. A name that isn't found
    (mDNS on Windows stops working now and then) gives the last known address, or last_ip, or stays."""
    host, sep, port = (hostport or "").partition(":")
    if not getattr(settings, "DECK_ADDRESS_CACHE", True):
        return hostport
    try:
        ipaddress.ip_address(host)
        return hostport
    except ValueError:
        pass
    with _addr_lock:
        known = _addrs.get(host)
    if known is None:
        ip = _lookup(host)
        if ip is None:
            with _addr_lock:
                if host not in _addrs and (_last_ip.get(host) or last_ip):
                    _addrs[host] = (_last_ip.get(host) or last_ip, time.monotonic())
                ip = _addrs.get(host, (None,))[0]           # the deck may have called in meanwhile (note_deck_ip)
    else:
        ip = known[0]
        if time.monotonic() - known[1] > ADDR_FRESH_S:
            with _addr_lock:
                _addrs[host] = (ip, time.monotonic())        # one refresh at a time
            threading.Thread(target=_lookup, args=(host,), daemon=True).start()
    return (ip or host) + sep + port


def note_deck_ip(hostport: str, ip: str):
    """The deck called with its lock check from this address: use it for its name. Its own call is the
    surest answer (mDNS on Windows can stop finding 'ndeck.local' while the deck is fine), and a new
    address from the router is picked up at the next check."""
    host = (hostport or "").partition(":")[0]
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return
    if not host or addr.is_loopback or addr.is_unspecified:
        return
    try:
        ipaddress.ip_address(host)
        return                                          # the device is set to an IP: keep it
    except ValueError:
        pass
    with _addr_lock:
        _addrs[host] = (str(addr), time.monotonic())
        _last_ip[host] = str(addr)


def forget_address(hostport: str, tried: str = ""):
    """Look the deck up again next time. tried: the address that didn't answer; another one, noted while
    that request was waiting, is kept (the deck called in from it: erasing it lost the deck)."""
    host = (hostport or "").partition(":")[0]
    with _addr_lock:
        known = _addrs.get(host)
        if known and (not tried or known[0] == tried):
            del _addrs[host]


class BoardClient:
    retries = 0                # connection retries per request: only during a sync (see sync())
    SYNC_RETRIES = 2
    RETRY_PAUSE = 1.5

    def __init__(self, device):
        self.device = device
        self.headers = {"X-Api-Key": device.api_key}
        self.timeout = settings.DECK_HTTP_TIMEOUT
        self.steps = None             # a list while a call is being logged (logged)

    @property
    def base(self):
        last = ((self.device.last_status or {}).get("wifi") or {}).get("ip") or ""     # after a restart of NUI.os
        return f"http://{deck_address(self.device.host, last)}"

    def _request(self, method, path, headers=None, timeout=None, **kw):
        step = {"method": method, "path": path, "status": None, "ms": 0, "bytes": _body_size(kw)}
        if self.steps is not None:
            self.steps.append(step)
        t0 = time.monotonic()
        try:
            attempt = 0
            while True:
                base = self.base
                try:
                    r = requests.request(method, base + path, headers={**self.headers, **(headers or {})},
                                         timeout=timeout or self.timeout, **kw)
                    break
                except requests.RequestException as e:
                    # A dropped connection on a lossy WiFi: during a sync, ask again (a streamed body
                    # can only be sent again if it never left: a connect timeout)
                    again = attempt < self.retries and (isinstance(e, requests.ConnectTimeout) or not _streamed(kw))
                    if isinstance(e, requests.ConnectionError):
                        forget_address(self.device.host, base[7:].partition(":")[0])   # look it up again next time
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
    def deck_page(self, page_index):
        """The manager's page index as the deck numbers it (with Optimize the deck holds only some pages)."""
        if not self.device.optimize:
            return page_index
        i = self.device.deck_index(page_index)
        if i is None:
            raise BoardError("that page is not on the deck: Optimize is on and the page is not in its list")
        return i

    def press(self, page_index, button_index):
        return self._request("POST", "/api/press", data={"page": self.deck_page(page_index), "index": button_index})

    def notify(self, text, color="i"):
        """A message over the deck's top bar for a few seconds (firmware 8.4+): color b (green, a buy),
        s (red, a sell) or i. While the clock or a full-screen view shows, the deck keeps it for later."""
        import unicodedata
        plain = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()[:48]   # the deck's fonts: ASCII
        return self._request("POST", "/api/notify", data={"text": plain, "c": color if color in ("b", "s", "i") else "i"})

    def show_page(self, page_index):
        return self._request("POST", "/api/page", data={"index": self.deck_page(page_index)})

    def play_macro(self, ops, repeat=1):
        """Play [[op, value], ...] on the PC right away (over the deck's Bluetooth)."""
        return self._request("POST", "/api/macro", data=json.dumps({"macro": ops, "rep": repeat}),
                             headers={"Content-Type": "application/json"})

    def show_player(self):
        return self._request("POST", "/api/player")

    def show_claude(self):
        """Open the Claude Code usage view on the deck (firmware 3.1+)."""
        return self._request("POST", "/api/claude")

    def show_monitor(self):
        """Open the Monitor view on the deck: this PC, the deck and the phone (firmware 8.7+)."""
        return self._request("POST", "/api/monitor")

    def show_markets(self, mode="trade", index=None):
        """Open the Markets view on the deck (firmware 6.1+): mode "watch" (the chart alone) or "trade",
        index 0..2: which of the clock screen's stocks (None: the last one shown)."""
        q = f"mode={mode}" + (f"&i={int(index)}" if index is not None else "")
        return self._request("POST", f"/api/markets?{q}")

    def sd_format(self):
        """Erase the deck's microSD card: FAT32 and an NDECK folder (firmware 6.1+). The deck does it in a
        few seconds; info()["sd"]["job"] goes queued -> formatting -> formatted / failed."""
        return self._request("POST", "/api/sd/format")

    def sd_scan(self):
        """Ask the deck to look for its microSD card now (firmware 6.1+)."""
        return self._request("POST", "/api/sd/scan")

    def show_idle(self):
        return self._request("POST", "/api/idle")

    def flash_test(self):
        """Play the firmware update screens on the deck (nothing is written; firmware 2.7+)."""
        return self._request("POST", "/api/flashtest")

    def brightness(self, value):
        return self._request("POST", "/api/brightness", data={"value": value})

    def rotate(self, value):
        """Turn the deck's screen: 0 (USB on the right) or 180 (upside down, USB on the left). Firmware 10.1+."""
        return self._request("POST", "/api/rotate", data={"value": value})

    def set_wifi(self, ssid, password):
        """Board saves the network and reboots (the request may time out). False: it wasn't reached at all
        (its name not found, no connection): it isn't on this PC's network."""
        try:
            requests.post(self.base + "/wifi", headers=self.headers, timeout=self.timeout,
                          data={"ssid": ssid, "password": password, "key": self.device.api_key})
        except (requests.ConnectTimeout, requests.ConnectionError) as e:
            if isinstance(e, requests.ConnectTimeout) or any(
                    w in str(e) for w in ("NameResolution", "NewConnectionError", "getaddrinfo", "Failed to establish")):
                forget_address(self.device.host)
                return False
        except requests.RequestException:
            pass                                 # it got there and restarted before answering
        return True

    def reset_network(self):
        """Forget the WiFi and every Bluetooth pairing; the deck restarts in setup mode (firmware 2.7+)."""
        return self._request("POST", "/api/network/reset")

    def ble_forget(self):
        """Forget the paired PCs (firmware 7.1+)."""
        return self._request("POST", "/api/ble/forget")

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

    def _photos_pending(self, config):
        """How many photos the deck still has to download (like the wallpapers, by itself)."""
        want = len((config.get("ph") or {}).get("l") or [])
        if not want:
            return 0
        try:
            have = self._request("GET", "/api/wallpaper", timeout=8).get("photos")
        except BoardError:
            return 0
        return 0 if have is None else max(0, want - have)          # None: a firmware without photos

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
        global LAST_PORT
        LAST_PORT = port or LAST_PORT
        pc_url = self.device.pc_url or self.auto_pc_url(port)
        config, icons = build_payload(self.device, pc_url)
        optimize = self.device.optimize
        if optimize:
            config = compact(config)
            config["h"] = config_hash(config)         # the deck reports it back: unchanged -> not sent again
        # Icons are named after their content: only the ones the board lacks are sent.
        deck_hash = None
        try:
            listing = self._request("GET", "/api/icons")
            have, deck_hash = set(listing.get("icons", [])), listing.get("cfg")
            incremental = True
        except BoardError as e:
            if "404" not in str(e) and "405" not in str(e):
                raise
            self._request("POST", "/api/icons/clear")              # older firmware: send everything
            have, incremental = set(), False
        new = {n: d for n, d in icons.items() if n not in have}
        sent_bytes = sum(len(b) for b in new.values())
        bundled = False
        if optimize and new:
            bundle = icon_bundle(new)
            try:              # one compressed upload instead of one request per icon (firmware 3.8+)
                self._request("POST", "/api/icons/bundle", timeout=max(self.timeout, 30),
                              files={"file": ("icons.nib", bundle, "application/octet-stream")})
                bundled, sent_bytes = True, len(bundle)
            except BoardError as e:
                if "404" not in str(e) and "405" not in str(e):
                    raise
        if not bundled:
            for name, data in new.items():
                self._request("POST", "/api/icons", files={"file": (name, data, "application/octet-stream")})
        result = {"pages": len(config["pages"]), "icons": len(icons), "icons_sent": len(new),
                  "icon_bytes": sent_bytes, "pc_url": pc_url}
        if optimize:
            result["optimize"] = {"pages": [p["name"] for p in config["pages"]], "icons_bundled": bundled,
                                  "icon_bytes_unpacked": sum(len(b) for b in new.values())}
        if optimize and not new and deck_hash and deck_hash == config["h"]:
            result["optimize"]["config_skipped"] = True              # the deck already has this config
            return self._synced(result, config, incremental, have, icons, pc_url)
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
        if optimize:
            result["optimize"]["config_bytes"] = len(stream)
        return self._synced(result, config, incremental, have, icons, pc_url)

    def _synced(self, result, config, incremental, have, icons, pc_url):
        if incremental and have - set(icons):                       # old icons no page uses any more
            self._request("POST", "/api/icons/prune", data={"keep": ",".join(sorted(icons))})
        self.device.last_sync = timezone.now()
        self.device.save(update_fields=["last_sync"])
        result["wallpapers_downloading"] = self._wallpapers_pending(config)
        result["photos_downloading"] = self._photos_pending(config)
        if self.device.optimize and not self.device.pages.filter(optimized__isnull=False).exists():
            result["warning"] = (f"Optimize is on but its list is empty: the deck got the first "
                                 f"{len(config['pages'])} pages. Choose the pages in the Keys tab.")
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


# What the deck uses when a button leaves a field out (readPage in src/main.cpp)
BUTTON_DEFAULTS = {"label": "", "sub": "", "text": "", "icon": "", "color": 0x52AA, "type": 0, "mods": 0,
                   "key": 0, "id": 0, "hide": False, "rep": 1, "mode": 0}


def compact(config):
    """Optimize: the same config with every button field the deck would default to left out, and
    the empty keys at the end of a page dropped (the deck clears every key before it reads a page)."""
    pages = []
    for p in config["pages"]:
        buttons = [{k: v for k, v in b.items() if not (k in BUTTON_DEFAULTS and v == BUTTON_DEFAULTS[k]
                                                      and type(v) is type(BUTTON_DEFAULTS[k]))}
                   for b in p["buttons"]]
        while buttons and not buttons[-1]:
            buttons.pop()
        pages.append({"name": p["name"], "buttons": buttons})
    return {**config, "pages": pages}


def config_hash(config):
    """What the deck has to match to skip an upload: the config without the lock state (that one
    changes all the time and reaches the deck by itself, lock.push)."""
    same = {k: v for k, v in config.items() if k not in ("lock", "h")}
    return hashlib.sha1(json.dumps(same, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


def packbits(data: bytes) -> bytes:
    """PackBits: a header byte n, then n+1 bytes as they are (n < 128) or one byte repeated 257-n
    times (n > 128). Icons are mostly see-through pixels, so they shrink a lot."""
    out, i, n = bytearray(), 0, len(data)
    while i < n:
        run = 1
        while i + run < n and run < 128 and data[i + run] == data[i]:
            run += 1
        if run >= 3:
            out += bytes((257 - run, data[i]))
            i += run
            continue
        start = i
        while i < n and i - start < 128 and not (i + 2 < n and data[i] == data[i + 1] == data[i + 2]):
            i += 1
        out.append(i - start - 1)
        out += data[start:i]
    return bytes(out)


def icon_bundle(icons):
    """Optimize: every new icon in one upload (POST /api/icons/bundle): "NIB1", then per icon its
    name length (1 byte), name, size (4 bytes, little-endian) and the PackBits data."""
    out = bytearray(b"NIB1")
    for name, data in icons.items():
        n = name.encode()
        out += bytes([len(n)]) + n + len(data).to_bytes(4, "little") + packbits(data)
    return bytes(out)


def build_payload(device, pc_url=""):
    """(config dict, {icon filename: bytes}) for a device."""
    pages = []
    icons = {}
    for page in device.deck_pages():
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
            "pos": device.show_position,                      # the position and the map (geo.py)
            "matrix": device.matrix_seconds > 0,             # firmware before 5.5 reads only this (20 s)
            "mx": device.matrix_seconds,                     # how long the Matrix runs, in seconds
            "player": device.player_after_minutes,
            "sk": f"{','.join(parse_symbols(device.stocks))}|{device.stock_range}"[:60],   # changed -> refetch
            "tz": int(-time.altzone if time.localtime().tm_isdst > 0 else -time.timezone)}
    if device.latitude is not None and device.longitude is not None:
        idle.update(lat=device.latitude, lon=device.longitude,
                    city=device.weather_city.split(",")[0][:20])
    config = {"version": 2, "pages": pages, "pc": pc_url, "idle": idle,
              "icons_only": device.icons_only, "theme": deck_theme(device), "key_opacity": device.key_opacity,
              "wp": wallpaper_ids(device),
              "ph": photos.board_fields(device),       # the standby screen's photos
              "lock": _lock_state()}
    if device.optimize:
        config["opt"] = True             # the deck shows it in Settings > Optimize, and allows E-ink only
    return config, icons


THEME_EINK = 4


def deck_theme(device):
    """Optimize allows one theme only: E-ink (black and white, the cheapest to draw)."""
    return THEME_EINK if device.optimize else device.theme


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
