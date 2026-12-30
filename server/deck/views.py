import threading
from pathlib import Path

from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import render
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from . import claude_usage, keymap, lock, markets, vault, nowplaying, page_templates, photos, programs, services, stocks, wallpapers
from .middleware import LOCAL
from .board import BoardClient, BoardError, build_payload
from .icons import button_preview_png, codepoints, material_preview_png
from .importer import import_defaults
from .macros import MODIFIER_KEYS, board_ops
from .log_query import filter_logs
from .models import Button, Device, Macro, OptimizedPage, Page, Photo, Profile, SyncLog, Wallpaper
from .serializers import (PhotoSerializer, WallpaperSerializer, BrightnessSerializer, RotateSerializer, ButtonSerializer, DeviceSerializer,
                          MacroSerializer, OptimizedPageSerializer, PageSerializer, PlayMacroSerializer, PressSerializer, ProfileSerializer,
                          SyncLogSerializer, WifiSerializer)


def index(request):
    """Single-page web UI for managing the deck."""
    just_unlocked = request.session.pop("ndeck_unlocked", False)      # play the unlock animation once
    on_pc = request.META.get("REMOTE_ADDR") in LOCAL                  # a phone: no Vault, no account settings
    from . import system_info
    return render(request, "deck/index.html", {"just_unlocked": just_unlocked, "on_pc": on_pc, "asset_v": _asset_version(),
                                               "system": system_info.current()})


def _asset_version():
    """The newest change time of the panel's scripts: the page adds it to each script it loads (?v=), so the
    browser fetches a changed file at once instead of an old copy from its cache."""
    folder = Path(__file__).resolve().parent / "static" / "deck"
    return str(int(max((p.stat().st_mtime for p in folder.glob("*.js")), default=0)))


def _board_call(fn, *args, request=None, action=None, info=None):
    """Call the deck. With action, the call is kept in the Logs tab with the app that asked (clients.py)."""
    from . import clients
    try:
        if action:
            return Response(fn.__self__.logged(action, fn, *args, source="web",
                                               client=clients.client_of(request), info=info))
        return Response(fn(*args))
    except BoardError as e:
        return Response({"error": str(e)}, status=status.HTTP_502_BAD_GATEWAY)


UNREACHABLE = ("The deck can't be reached over WiFi: it isn't on this PC's network. Press Connect the deck here "
               "(Device > Deck WiFi), or plug it into this PC with its USB cable and try again.")
NO_24 = "The deck works on 2.4 GHz only, and {} is on 5 GHz only here. Use a 2.4 GHz network or a phone hotspot."


def _nets_data(nets):
    """[(ssid, password)] -> the deck's POST /api/networks form."""
    data = {"n": len(nets)}
    for i, (ssid, key) in enumerate(nets):
        data[f"s{i}"], data[f"p{i}"] = ssid, key
    return data


NETS_WAIT_S, NETS_EVERY_S = 120, 5


def _send_nets_when_back(pk, ssids):
    """After a network sent over USB: once the deck is back on the WiFi, send it the whole list (read from Windows
    again now, not kept meanwhile) and tell it the PC's address, so it unlocks at once."""
    import logging
    import time
    from django.db import connection
    from . import wlan
    log = logging.getLogger(__name__)
    try:
        client = BoardClient(Device.objects.get(pk=pk))
        end = time.monotonic() + NETS_WAIT_S
        while time.monotonic() < end:
            time.sleep(NETS_EVERY_S)
            try:
                client._request("POST", "/api/networks", data=_nets_data(wlan.with_keys(ssids)), timeout=4)
            except BoardError:
                continue
            except wlan.WlanError as e:
                log.info("networks after USB: %s", e)
                return
            lock.push()
            return
        log.info("networks after USB: the deck didn't come back on the WiFi within %d s", NETS_WAIT_S)
    except Exception:
        log.exception("networks after USB")
    finally:
        connection.close()


class DeviceViewSet(viewsets.ModelViewSet):
    """Boards. Extra actions talk to the board over WiFi."""
    queryset = Device.objects.all()
    serializer_class = DeviceSerializer

    @action(detail=True, methods=["get"])
    def status(self, request, pk=None):
        """Live CPU / memory / storage / WiFi / Bluetooth info from the board."""
        return _board_call(BoardClient(self.get_object()).info)

    @action(detail=True, methods=["get", "post"])
    def firmware(self, request, pk=None):
        """Firmware update over WiFi. GET: the project's version, the deck's, whether it can update and
        the last update; POST: build this project's firmware and send it to the deck (in the background)."""
        from . import firmware
        device = self.get_object()
        if request.method == "POST":
            firmware.start(device)
        st = device.last_status or {}
        return Response({"latest": firmware.latest(), "deck": st.get("firmware"),
                         "ota_slot": st.get("ota_slot", 0), "auto": device.firmware_auto_update,
                         "job": firmware.job(device)})

    @action(detail=True, methods=["post"])
    def sync(self, request, pk=None):
        """Send all pages, buttons and icons to the board (every sync is logged: /api/sync-logs/).
        The active profile is updated with what is sent."""
        device = self.get_object()
        if device.active_profile is not None:
            device.active_profile.capture(device)
        source = request.query_params.get("source", "api")
        source = source if source in dict(SyncLog.SOURCES) else "api"
        from . import clients
        try:
            return Response(BoardClient(self.get_object()).sync(int(request.get_port() or 8000), source,
                                                                clients.client_of(request)))
        except BoardError as e:
            return Response({"error": str(e)}, status=status.HTTP_502_BAD_GATEWAY)

    @action(detail=True, methods=["get"], url_path="board-config")
    def board_config(self, request, pk=None):
        """Preview the JSON that a sync would send."""
        try:
            device = self.get_object()
            config, icons = build_payload(device, device.pc_url or "(found on sync)")
        except (BoardError, ValueError) as e:
            return Response({"error": str(e)}, status=400)
        return Response({"config": config, "icons": {k: len(v) for k, v in icons.items()}})

    @action(detail=True, methods=["post"], url_path="save-profile")
    def save_profile(self, request, pk=None):
        """Save the device's current keys and settings into its active profile."""
        device = self.get_object()
        if device.active_profile is None:
            return Response({"error": "choose a profile first"}, status=400)
        device.active_profile.capture(device)
        return Response(ProfileSerializer(device.active_profile).data)

    @action(detail=True, methods=["get"])
    def services(self, request, pk=None):
        """What the deck runs: every firmware service with its link (WiFi / Bluetooth / USB / board),
        why it exists and, from the deck, how often and how recently it ran."""
        device = self.get_object()
        live, error = None, ""
        try:
            live = BoardClient(device).services()
        except BoardError as e:
            error = "firmware older than 2.5: no live numbers" if "404" in str(e) else str(e)
        return Response({"live": live is not None, "error": error,
                         "wifi": (live or {}).get("wifi"), "ble": (live or {}).get("ble"),
                         "uptime_ms": (live or {}).get("uptime_ms"), "services": services.merge(live)})

    @action(detail=True, methods=["post"], url_path="add-page")
    def add_page(self, request, pk=None):
        """Add a page at the end: {"source": "blank" | "template" | "profile" | "clipboard",
        "template": "<id>", "profile": <id>, "page": <index in that profile>,
        "data": {copied page}, "name": "optional new name"}. Then Sync to deck."""
        device = self.get_object()
        source = request.data.get("source", "blank")
        name = str(request.data.get("name") or "").strip() or None
        if source == "template":
            data = page_templates.get(str(request.data.get("template", "")))
            if data is None:
                return Response({"error": "unknown template"}, status=400)
        elif source == "profile":
            profile = Profile.objects.filter(pk=request.data.get("profile")).first()
            try:
                index = int(request.data.get("page", -1))
            except (TypeError, ValueError):
                index = -1
            data = profile and profile.page_layout(index, device)
            if not data:
                return Response({"error": "that page is not in the profile"}, status=400)
        elif source == "clipboard":
            data = request.data.get("data")
            if isinstance(data, dict) and 1 in (data.get("ndeck_page"), data.get("cyd_page"))                     and isinstance(data.get("page"), dict):        # cyd_page: copied before the rename
                data = data["page"]
            if not isinstance(data, dict) or not isinstance(data.get("buttons"), list):
                return Response({"error": "the clipboard does not hold a copied page"}, status=400)
        elif source == "blank":
            data = {"name": f"Page {device.pages.count() + 1}", "buttons": []}
        else:
            return Response({"error": "unknown source"}, status=400)
        if device.pages.count() >= Page.MAX_PER_DEVICE:
            return Response({"error": f"the deck holds at most {Page.MAX_PER_DEVICE} pages: delete one first"},
                            status=400)
        page = Page.from_layout(device, data, name=name)
        return Response(PageSerializer(Page.objects.prefetch_related("buttons").get(pk=page.pk)).data, status=201)

    @action(detail=True, methods=["post"], url_path="show-monitor")
    def show_monitor(self, request, pk=None):
        """Open the Monitor view on the deck now."""
        return _board_call(BoardClient(self.get_object()).show_monitor, request=request, action="monitor")

    @action(detail=True, methods=["post"], url_path="show-claude")
    def show_claude(self, request, pk=None):
        """Open the Claude Code usage view on the deck now."""
        return _board_call(BoardClient(self.get_object()).show_claude, request=request, action="claude")

    @action(detail=True, methods=["post"], url_path="show-markets")
    def show_markets(self, request, pk=None):
        """Open the Markets view on the deck: mode watch (the chart alone) or trade, i = which stock (admins)."""
        from .vault_views import _who                # DRF has no authentication: the user is in the session
        if not vault.is_admin(_who(request)[0]):
            return Response({"error": "Trading is for admins"}, status=403)
        mode = request.data.get("mode", "trade")
        if mode not in ("watch", "trade"):
            return Response({"error": "mode must be watch or trade"}, status=400)
        i = request.data.get("i")
        try:
            i = None if i in (None, "") else max(0, min(2, int(i)))
        except (TypeError, ValueError):
            return Response({"error": "i must be 0, 1 or 2"}, status=400)
        return _board_call(BoardClient(self.get_object()).show_markets, mode, i, request=request, action="markets")

    @action(detail=True, methods=["post"], url_path="sd-format")
    def sd_format(self, request, pk=None):
        """Erase the deck's microSD card and make it FAT32 with an NDECK folder (admins; every file is lost)."""
        from .vault_views import _who                # DRF has no authentication: the user is in the session
        if not vault.is_admin(_who(request)[0]):
            return Response({"error": "Only an admin can format the SD card"}, status=403)
        return _board_call(BoardClient(self.get_object()).sd_format, request=request, action="sd-format")

    @action(detail=True, methods=["post"], url_path="sd-scan")
    def sd_scan(self, request, pk=None):
        """Ask the deck to look for its microSD card now."""
        return _board_call(BoardClient(self.get_object()).sd_scan, request=request, action="sd-scan")

    @action(detail=True, methods=["post"], url_path="show-player")
    def show_player(self, request, pk=None):
        """Open the audio player on the deck now."""
        return _board_call(BoardClient(self.get_object()).show_player, request=request, action="player")

    @action(detail=True, methods=["post"])
    def press(self, request, pk=None):
        s = PressSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        p, i = s.validated_data["page"], s.validated_data["index"]
        return _board_call(BoardClient(self.get_object()).press, p, i,
                           request=request, action="press", info={"page": p, "index": i})

    @action(detail=True, methods=["post"], url_path="show-page")
    def show_page(self, request, pk=None):
        s = PressSerializer(data={"page": request.data.get("page"), "index": 0})
        s.is_valid(raise_exception=True)
        p = s.validated_data["page"]
        return _board_call(BoardClient(self.get_object()).show_page, p,
                           request=request, action="page", info={"page": p})

    @action(detail=True, methods=["post"], url_path="play-macro")
    def play_macro(self, request, pk=None):
        """{"steps": [...], "repeat": 1} - play these macro steps on the PC now (no sync needed)."""
        s = PlayMacroSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return _board_call(BoardClient(self.get_object()).play_macro,
                           board_ops(s.validated_data["steps"], s.validated_data["delay_mode"],
                                     s.validated_data["fixed_delay_ms"]), s.validated_data["repeat"],
                           request=request, action="macro",
                           info={"steps": len(s.validated_data["steps"]), "repeat": s.validated_data["repeat"]})

    @action(detail=True, methods=["post"], url_path="show-idle")
    def show_idle(self, request, pk=None):
        """Show the clock & weather screen on the board now."""
        return _board_call(BoardClient(self.get_object()).show_idle, request=request, action="idle")

    @action(detail=True, methods=["get"])
    def versions(self, request, pk=None):
        """Version tracker: the firmware on the deck, the one this project builds, every version seen
        on this deck (first / last time) and what each version added."""
        from .changelog import normalize, releases
        from .models import FirmwareSighting
        device = self.get_object()
        current = normalize((device.last_status or {}).get("firmware"))
        seen = {}                                   # "3.3" and "3.3.0" are the same version
        for s in FirmwareSighting.objects.filter(device=device):
            v, old = normalize(s.version), seen.get(normalize(s.version))
            seen[v] = (min(old[0], s.first_seen), max(old[1], s.last_seen)) if old else (s.first_seen, s.last_seen)
        latest = firmware_latest()
        log = releases()
        versions = []
        for c in log:
            s = seen.get(c["version"])
            versions.append({**c, "on_deck": c["version"] == current,
                             "first_seen": s[0] if s else None, "last_seen": s[1] if s else None})
        known = {c["version"] for c in log}
        others = [{"version": v, "first_seen": s[0], "last_seen": s[1], "on_deck": v == current}
                  for v, s in seen.items() if v not in known]
        return Response({"current": current, "latest": latest,
                         "up_to_date": bool(current and latest and current == latest),
                         "last_seen": device.last_seen, "versions": versions, "other_seen": others})

    @action(detail=True, methods=["post"], url_path="reset-network")
    def reset_network(self, request, pk=None):
        """Deck forgets its WiFi and Bluetooth pairings and restarts with its setup network. Not reachable over
        WiFi (it lost it) but plugged in by USB: it forgets its WiFi over the cable (the pairings stay)."""
        from . import clients, usb
        client = BoardClient(self.get_object())
        try:
            return Response(client.logged("reset-network", client.reset_network, source="web",
                                          client=clients.client_of(request)))
        except BoardError:
            if not usb.find_port():
                return Response({"error": UNREACHABLE}, status=502)
        try:
            usb.forget_wifi()
        except usb.UsbError as e:
            return Response({"error": f"Over USB: {e}"}, status=502)
        return Response({"usb": True, "result": "Reset over USB: the deck forgot its WiFi and restarts with its "
                                                "setup network. Its Bluetooth pairings stay."})

    @action(detail=True, methods=["post"], url_path="flash-test")
    def flash_test(self, request, pk=None):
        """Play the screens the deck shows during a firmware update (nothing is written)."""
        return _board_call(BoardClient(self.get_object()).flash_test, request=request, action="flash-test")

    @action(detail=True, methods=["post"])
    def brightness(self, request, pk=None):
        s = BrightnessSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        v = s.validated_data["value"]
        return _board_call(BoardClient(self.get_object()).brightness, v,
                           request=request, action="brightness", info={"value": v})

    @action(detail=True, methods=["post"])
    def rotate(self, request, pk=None):
        """Turn the deck's screen: {"value": 0} (USB on the right) or 180 (upside down). The deck keeps it."""
        s = RotateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        v = s.validated_data["value"]
        r = _board_call(BoardClient(self.get_object()).rotate, v,
                        request=request, action="rotate", info={"value": v})
        if r.status_code == 502 and "answered 404" in str(r.data.get("error", "")):   # a firmware before rotation
            return Response({"error": "The deck's firmware can't rotate its screen yet: update it "
                                      "(Device > Version tracker), then try again."}, status=409)
        return r

    @action(detail=True, methods=["post"])
    def wifi(self, request, pk=None):
        """Change the WiFi network the board connects to (it reboots)."""
        s = WifiSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        ssid, password = s.validated_data["ssid"], s.validated_data["password"]
        if BoardClient(self.get_object()).set_wifi(ssid, password):
            return Response({"result": "sent; the board reboots and joins the new network"})
        from . import usb                         # not reachable over WiFi: over the USB cable
        if not usb.find_port():
            return Response({"error": UNREACHABLE}, status=502)
        try:
            usb.set_wifi(ssid, password)
        except usb.UsbError as e:
            return Response({"error": f"Over USB: {e}"}, status=502)
        return Response({"usb": True, "result": f"Sent over USB: the deck restarts and joins {ssid}"})

    @action(detail=True, methods=["get", "post"], url_path="connect-here")
    def connect_here(self, request, pk=None):
        """Put the deck on this PC's WiFi (deck/deck_join.py): over the network, the USB cable or the deck's setup
        network. POST starts it ({ssid, password}: another network than this PC's), GET says how it goes.
        Admins, on this PC only: it carries a WiFi password and may change this PC's WiFi for some seconds."""
        from django.contrib.auth import get_user
        from . import deck_join
        if request.META.get("REMOTE_ADDR") not in LOCAL:
            return Response({"error": "WiFi networks can be sent from this PC only"}, status=403)
        if not getattr(get_user(request._request), "is_staff", False):
            return Response({"error": "Only admins can send WiFi networks"}, status=403)
        device = self.get_object()
        if request.method == "GET":
            return Response(deck_join.state())
        ssid, password = "", None
        if request.data.get("ssid"):
            s = WifiSerializer(data=request.data)
            s.is_valid(raise_exception=True)
            ssid, password = s.validated_data["ssid"], s.validated_data["password"]
        if not deck_join.start(device, ssid, password):
            return Response({"error": "The deck is being connected already"}, status=409)
        return Response(deck_join.state(), status=202)

    @action(detail=True, methods=["get", "post"])
    def networks(self, request, pk=None):
        """This PC's saved WiFi networks and the ones on the deck. POST {ssids: [...]}: send those (with their
        passwords, read from Windows now) to the deck, which joins one in range by itself when its WiFi is lost.
        Admins, on this PC only: it carries WiFi passwords."""
        from django.contrib.auth import get_user
        from . import wlan
        if request.META.get("REMOTE_ADDR") not in LOCAL:
            return Response({"error": "WiFi networks can be sent from this PC only"}, status=403)
        if not getattr(get_user(request._request), "is_staff", False):
            return Response({"error": "Only admins can send WiFi networks"}, status=403)
        client = BoardClient(self.get_object())
        if request.method == "POST":
            ssids = [str(x) for x in (request.data.get("ssids") or [])][:wlan.DECK_MAX]
            try:
                nets = wlan.with_keys(ssids)
            except wlan.WlanError as e:
                return Response({"error": str(e)}, status=400)
            seen = wlan.bands()
            no24 = [s for s in ssids if seen.get(s) and "2.4" not in seen[s]]
            via_usb = None
            try:
                deck = client._request("POST", "/api/networks", data=_nets_data(nets))
            except BoardError:
                from . import usb
                if not usb.find_port():
                    return Response({"error": UNREACHABLE, "no24": no24}, status=502)
                here = wlan.current()
                ssid, key = min(nets, key=lambda n: (n[0] in no24, "2.4" not in seen.get(n[0], ()), n[0] != here))
                if ssid in no24:
                    return Response({"error": NO_24.format(", ".join(no24)), "no24": no24}, status=400)
                try:
                    usb.set_wifi(ssid, key)
                except usb.UsbError as ue:
                    return Response({"error": f"Over USB: {ue}"}, status=502)
                key = nets = None
                threading.Thread(target=_send_nets_when_back, args=(client.device.pk, ssids), daemon=True).start()
                deck, via_usb = {"error": "restarting"}, ssid
        else:
            try:
                deck = client._request("GET", "/api/networks")
            except BoardError as e:
                deck = {"error": str(e)}
        try:
            pc = wlan.saved()
        except wlan.WlanError as e:
            return Response({"error": str(e), "deck": deck}, status=503)
        out = {"current": wlan.current(), "saved": pc, "deck": deck, "max": wlan.DECK_MAX}
        if request.method == "POST":
            out.update(usb=via_usb, no24=no24)
        return Response(out)

    @action(detail=True, methods=["post"], url_path="ble-forget")
    def ble_forget(self, request, pk=None):
        """Forget the PCs paired with the deck (Bluetooth): a new PC can pair with it."""
        return _board_call(BoardClient(self.get_object()).ble_forget, request=request, action="ble-forget")

    @action(detail=True, methods=["post"], url_path="reset-board")
    def reset_board(self, request, pk=None):
        """Make the board forget pushed buttons and use the built-in ones again."""
        return _board_call(BoardClient(self.get_object()).reset_to_builtin, request=request, action="reset-config")

    @action(detail=True, methods=["post"], url_path="import-defaults")
    def import_defaults(self, request, pk=None):
        """Replace this device's pages with the ones in src/buttons.h."""
        device = import_defaults(self.get_object(), replace=True)
        return Response(DeviceSerializer(device).data)


class ProfileViewSet(viewsets.ModelViewSet):
    """Saved looks + settings (+ optionally all pages and buttons) to switch between."""
    queryset = Profile.objects.all()
    serializer_class = ProfileSerializer

    def create(self, request):
        """{"device": id, "name": "...", "description": "", "start": "current" | "empty" | <profile id>,
        "activate": true} - a new profile: from the device's current keys, empty (one blank page),
        or a copy of another profile. With activate, the device switches to it right away."""
        device = Device.objects.filter(pk=request.data.get("device")).first()
        name = str(request.data.get("name", "")).strip()[:60]
        if device is None or not name:
            return Response({"error": "choose a device and a name"}, status=400)
        if Profile.objects.filter(name=name).exists():
            return Response({"error": f"a profile called '{name}' already exists"}, status=400)
        start = str(request.data.get("start", "current"))
        if "with_layout" in request.data and not request.data.get("with_layout"):
            start = "settings"                                   # older form: settings only
        if start.isdigit():
            source = Profile.objects.filter(pk=int(start)).first()
            if source is None:
                return Response({"error": "the profile to copy is gone"}, status=400)
            if device.active_profile_id == source.pk:
                source.capture(device)                          # copy its latest edits
            profile = Profile.objects.get(pk=source.pk)
            profile.pk, profile.id, profile.name = None, None, name
            profile.save()
        else:
            profile = Profile.from_device(device, name, with_layout=start == "current")
            if start == "empty":
                profile.layout = [{"name": "Main", "buttons": []}]
        profile.description = str(request.data.get("description", ""))[:200]
        profile.save()
        if request.data.get("activate"):
            profile.activate_on(device)
        return Response(ProfileSerializer(profile).data, status=201)

    def destroy(self, request, pk=None):
        profile = self.get_object()
        if profile.active_on.exists() and Profile.objects.count() > 1 and not request.query_params.get("force"):
            return Response({"error": "this profile is in use: switch to another one first"}, status=400)
        profile.delete()
        return Response(status=204)

    @action(detail=True, methods=["post"])
    def apply(self, request, pk=None):
        """{"device": id, "with_layout": true} - copy the profile onto a device (then Sync to board)."""
        device = Device.objects.filter(pk=request.data.get("device")).first()
        if device is None:
            return Response({"error": "unknown device"}, status=400)
        self.get_object().apply_to(device, with_layout=bool(request.data.get("with_layout", True)))
        return Response({"result": "ok"})

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        """{"device": id} - switch the device to this profile: the current profile keeps its edits,
        this one's settings and keys are loaded. Then Sync to deck."""
        device = Device.objects.filter(pk=request.data.get("device")).first()
        if device is None:
            return Response({"error": "unknown device"}, status=400)
        self.get_object().activate_on(device)
        device.refresh_from_db()
        return Response(DeviceSerializer(device).data)


class MacroViewSet(viewsets.ModelViewSet):
    """Recorded key sequences. Assign one to a button with the "macro" action."""
    queryset = Macro.objects.prefetch_related("buttons__page")
    serializer_class = MacroSerializer


class PageViewSet(viewsets.ModelViewSet):
    serializer_class = PageSerializer

    @action(detail=True, methods=["get"])
    def export(self, request, pk=None):
        """The page and its keys as JSON, to paste into another profile (or share)."""
        return Response({"ndeck_page": 1, "page": self.get_object().to_layout()})

    def get_queryset(self):
        qs = Page.objects.prefetch_related("buttons")
        device = self.request.query_params.get("device")
        return qs.filter(device_id=device) if device else qs


class OptimizedPageViewSet(viewsets.ModelViewSet):
    """The Optimize list: the pages (at most 4) that go to the deck while Optimize is on.
    GET ?device=<id> lists them in deck order; POST {"page": id} adds one at the end (or at "order");
    PATCH {"order": n} moves one, {"page": id} puts another page in its place; DELETE removes one."""
    serializer_class = OptimizedPageSerializer

    def get_queryset(self):
        qs = OptimizedPage.objects.select_related("page")
        device = self.request.query_params.get("device")
        return qs.filter(page__device_id=device) if device else qs

    def perform_create(self, serializer):
        to = serializer.validated_data.pop("order", None)
        item = serializer.save(order=OptimizedPage.MAX)
        _renumber(item, to)

    def perform_update(self, serializer):
        to = serializer.validated_data.pop("order", None)
        _renumber(serializer.save(), to)

    def destroy(self, request, *args, **kwargs):
        item = self.get_object()
        device = item.page.device
        if device.optimize and OptimizedPage.of(device).count() == 1:
            return Response({"error": "Optimize is on: keep at least one page in its list, or turn Optimize off first"},
                            status=400)
        item.delete()
        _renumber(OptimizedPage.of(device).first())
        return Response(status=204)


def _renumber(item, to=None):
    """Orders 0, 1, 2... in the list of item's deck, with item moved to position to."""
    if item is None:
        return
    rest = [o for o in OptimizedPage.of(item.page.device) if o.pk != item.pk]
    at = len(rest) if to is None and item.order >= len(rest) else min(to if to is not None else item.order, len(rest))
    rest.insert(at, item)
    for i, o in enumerate(rest):
        if o.order != i:
            OptimizedPage.objects.filter(pk=o.pk).update(order=i)


class ButtonViewSet(viewsets.ModelViewSet):
    serializer_class = ButtonSerializer
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_queryset(self):
        qs = Button.objects.all()
        page = self.request.query_params.get("page")
        return qs.filter(page_id=page) if page else qs

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        """PNG preview of the button as the deck will draw it (Pillow).
        ?opacity=20..100 previews an unsaved key opacity (the see-through keys slider)."""
        button = self.get_object()
        opacity = None
        if request.query_params.get("opacity"):
            try:
                opacity = max(20, min(100, int(request.query_params["opacity"])))
            except ValueError:
                opacity = None
            device = button.page.device
            if not device.wallpaper_keys_id or (device.optimize or device.theme == 4):     # as on the deck: solid
                opacity = 100
        return HttpResponse(button_preview_png(button, opacity=opacity), content_type="image/png")

    @action(detail=True, methods=["post"])
    def move(self, request, pk=None):
        """POST {page, position}: move this key to that slot, on its page or another page of the same deck. A key
        already there swaps places with it (so a full page works too). Without position: the page's first free
        slot. Done in one transaction, so two keys never share a slot. Answers {moved, swapped (or null)}."""
        from django.db import transaction
        button = self.get_object()
        target = Page.objects.filter(pk=request.data.get("page", button.page_id), device_id=button.page.device_id).first()
        if target is None:
            return Response({"error": "That page is not on this deck"}, status=400)
        pos = request.data.get("position")
        with transaction.atomic():
            taken = set(target.buttons.exclude(pk=button.pk).values_list("position", flat=True))
            if pos is None:
                pos = next((i for i in range(12) if i not in taken), None)
                if pos is None:
                    return Response({"error": f"{target.name} is full: drop the key on one of its keys to swap them"},
                                    status=409)
            try:
                pos = int(pos)
            except (TypeError, ValueError):
                pos = -1
            if not 0 <= pos <= 11:
                return Response({"error": "position must be 0..11"}, status=400)
            other = target.buttons.exclude(pk=button.pk).filter(position=pos).first()
            home_page, home_pos = button.page_id, button.position
            if other is not None:                        # out of the way first: (page, position) is unique
                Button.objects.filter(pk=other.pk).update(position=100)
            Button.objects.filter(pk=button.pk).update(page=target, position=pos)
            if other is not None:
                Button.objects.filter(pk=other.pk).update(page_id=home_page, position=home_pos)
                other.refresh_from_db()
            button.refresh_from_db()
        return Response({"moved": ButtonSerializer(button, context={"request": request}).data,
                         "swapped": ButtonSerializer(other, context={"request": request}).data if other else None})


@api_view(["GET"])
def meta(request):
    """Choices for building forms: actions, keys, media keys."""
    return Response({
        "actions": dict(Button.ACTIONS),
        "keys": sorted(keymap.SPECIAL_KEYS, key=lambda k: (len(k) > 3, k)),
        "media": list(keymap.MEDIA_KEYS),
        "modifier_keys": list(MODIFIER_KEYS),
        "firmware_latest": firmware_latest(),
    })


def firmware_latest():
    """FW_VERSION in src/main.cpp: the firmware this project builds, as MAJOR.MINOR.PATCH (None if not found)."""
    import re
    from django.conf import settings
    from .changelog import normalize
    try:
        m = re.search(r'#define\s+FW_VERSION\s+"([^"]+)"', (settings.DECK_ROOT / "src" / "main.cpp").read_text(errors="ignore"))
    except OSError:
        return None
    return normalize(m.group(1)) if m else None


@api_view(["GET"])
def icon_search(request):
    """Search Material icon names: /api/icons/?q=vol"""
    q = request.query_params.get("q", "").strip().lower()
    names = [n for n in codepoints() if q in n] if q else list(codepoints())
    return Response(sorted(names, key=lambda n: (not n.startswith(q), len(n), n))[:60])


def icon_png(request, name):
    """PNG of a Material icon: /api/icons/volume_up.png"""
    try:
        return HttpResponse(material_preview_png(name, 48, request.GET.get("color", "#ffffff")),
                            content_type="image/png")
    except ValueError:
        return HttpResponse(status=404)


# ---------------- Programs on this PC ----------------
@api_view(["GET"])
def program_list(request):
    """Installed programs: /api/programs/?q=disc  (&refresh=1 rescans the PC)"""
    items = programs.search_programs(request.query_params.get("q", ""),
                                     refresh=request.query_params.get("refresh") == "1")
    return Response([{"name": i["name"], "target": i["target"], "source": i["source"]} for i in items])


def program_icon(request):
    """Icon of a program as an image: /api/programs/icon/?target=..."""
    data = programs.program_icon(request.GET.get("target", ""))
    if not data:
        return HttpResponse(status=404)
    kind = "image/jpeg" if data[:2] == b"\xff\xd8" else "image/png"
    return HttpResponse(data, content_type=kind, headers={"Cache-Control": "max-age=3600"})


@api_view(["POST"])
def launch(request, button_id):
    """Open a button's program on this PC. Called by the deck (X-Api-Key) or by the web page."""
    button = Button.objects.select_related("page__device").filter(pk=button_id, action="app").first()
    if button is None:
        return Response({"error": "no program button with this id - sync the deck again"}, status=404)
    local = request.META.get("REMOTE_ADDR") in LOCAL
    if not local and request.headers.get("X-Api-Key") != button.page.device.api_key:
        return Response({"error": "missing or wrong X-Api-Key"}, status=401)
    try:
        programs.launch(button.app_target, button.app_args)
    except (OSError, ValueError) as e:
        return Response({"error": f"could not open {button.app_target}: {e}"}, status=500)
    return Response({"result": f"opened {button.label}"})


def _board_device(request):
    """The device calling with its X-Api-Key, or the first device for this PC's own browser."""
    local = request.META.get("REMOTE_ADDR") in LOCAL
    key = request.headers.get("X-Api-Key")
    if key:
        device = Device.objects.filter(api_key=key).first()
        if device is not None:
            lock.note_deck_seen(device)        # any call from the deck shows it is online (web panel badge)
        return device
    return Device.objects.first() if local else None


@api_view(["GET"])
def board_nowplaying(request):
    """What plays on this PC, for the deck's audio player (short keys, ASCII text)."""
    if _board_device(request) is None:
        return Response({"error": "missing or wrong X-Api-Key"}, status=401)
    return Response(nowplaying.board_summary())


def board_nowplaying_art(request):
    """The cover for the deck: 96x96 then 56x56 RGB565 (little-endian), dithered, rounded corners."""
    if _board_device(request) is None:
        return HttpResponse(status=401)
    try:
        raw = nowplaying.art_deck()
    except nowplaying.MediaError:
        raw = None
    if not raw:
        return HttpResponse(status=404)
    return HttpResponse(raw, content_type="application/octet-stream")


@api_view(["POST"])
def board_media(request, command):
    """Play/pause, next or previous on the PC's player (the deck uses this when Bluetooth is off)."""
    if _board_device(request) is None:
        return Response({"error": "missing or wrong X-Api-Key"}, status=401)
    try:
        ok = nowplaying.control(command)
    except nowplaying.MediaError as e:
        return Response({"error": str(e)}, status=400)
    return Response({"result": "ok" if ok else "no player"})


@api_view(["GET"])
def now_playing(request):
    """For the web page: what plays on this PC, with the cover at /api/nowplaying/art.png."""
    try:
        d = nowplaying.now_playing()
    except nowplaying.MediaError as e:
        return Response({"error": str(e)}, status=503)
    return Response(d or {})


@api_view(["POST"])
def now_playing_control(request):
    """{"command": "play_pause" | "next" | "previous" | "seek" | "shuffle" | "repeat" |
    "volume_up" | "volume_down" | "mute", "value": seconds (seek)} - from the web page."""
    try:
        ok = nowplaying.control(str(request.data.get("command", "")), request.data.get("value"))
    except (nowplaying.MediaError, ValueError, TypeError) as e:
        return Response({"error": str(e)}, status=400)
    return Response({"result": "ok" if ok else "the player refused"})


def now_playing_art(request):
    try:
        png = nowplaying.art_png()
    except nowplaying.MediaError:
        png = None
    if not png:
        return HttpResponse(status=404)
    return HttpResponse(png, content_type="image/png", headers={"Cache-Control": "no-store"})


@api_view(["GET"])
def board_stocks(request):
    """Stock charts for the deck's sleep screen. Called by the deck (X-Api-Key) or this PC."""
    local = request.META.get("REMOTE_ADDR") in LOCAL
    key = request.headers.get("X-Api-Key")
    device = Device.objects.filter(api_key=key).first() if key else (Device.objects.first() if local else None)
    if device is None:
        return Response({"error": "missing or wrong X-Api-Key"}, status=401)
    return Response(stocks.board_summary(stocks.parse_symbols(device.stocks), device.stock_range))


@api_view(["GET"])
def board_claude(request):
    """Claude Code usage on this PC for the deck's clock screen (deck: X-Api-Key, or this PC)."""
    local = request.META.get("REMOTE_ADDR") in LOCAL
    key = request.headers.get("X-Api-Key")
    device = Device.objects.filter(api_key=key).first() if key else (Device.objects.first() if local else None)
    if device is None:
        return Response({"error": "missing or wrong X-Api-Key"}, status=401)
    return Response(claude_usage.board_summary())


@api_view(["GET"])
def claude_usage_view(request):
    """For the web page: the same totals, readable."""
    return Response(claude_usage.summary())


@api_view(["GET"])
def stock_quote(request):
    """Look up one symbol (web page): /api/stocks/?symbol=AAPL&range=1d"""
    try:
        return Response(stocks.quote(request.query_params.get("symbol", "").strip().upper(),
                                     request.query_params.get("range", "1d")))
    except stocks.StockError as e:
        return Response({"error": str(e)}, status=404)


@api_view(["GET"])
def stock_candles(request):
    """Markets tab: /api/stocks/candles/?symbol=AAPL&tf=H1 (&live=1: only the last bars, seconds old)"""
    from .vault_views import trading_guard
    if (no := trading_guard(request)) is not None:
        return no
    q = request.query_params
    try:
        return Response(markets.candles(q.get("symbol", ""), q.get("tf", "H1"), q.get("live") == "1"))
    except stocks.StockError as e:
        return Response({"error": str(e)}, status=404)


@api_view(["GET"])
def stock_watch(request):
    """Market Watch: /api/stocks/watch/?symbols=AAPL,PETR4.SA -> [{symbol, price, change_pct, ...}]"""
    from .vault_views import trading_guard
    if (no := trading_guard(request)) is not None:
        return no
    return Response(markets.watch(request.query_params.get("symbols", "").split(",")))


@api_view(["GET"])
def stock_seasonals(request):
    """Markets: /api/stocks/seasonals/?symbol=AAPL -> each of the last years in % from its first day, and their average"""
    from .vault_views import trading_guard
    if (no := trading_guard(request)) is not None:
        return no
    try:
        return Response(markets.seasonals(request.query_params.get("symbol", "")))
    except stocks.StockError as e:
        return Response({"error": str(e)}, status=404)


@api_view(["GET"])
def stock_catalog(request):
    """The list of symbols to pick from: [{"kind", "group", "items": [{"symbol", "name"}]}]
    (kind: stock, fund, fx or crypto; crypto is grouped by network)."""
    return Response([{"kind": k, "group": g, "items": [{"symbol": s, "name": n} for s, n in items]}
                     for k, g, items in stocks.GROUPS])


@api_view(["GET"])
def stock_search(request):
    """Find any symbol: /api/stocks/search/?q=petrobras"""
    try:
        return Response(stocks.search(request.query_params.get("q", "")))
    except stocks.StockError as e:
        return Response({"error": str(e)}, status=502)


LOG_PAGE_SIZE_CHOICES = (10, 25, 50, 100)


@api_view(["GET"])
def page_template_list(request):
    """Ready-made game pages (deck/page_templates.py)."""
    return Response(page_templates.catalog())


@api_view(["GET"])
def profile_pages(request, pk):
    """The pages of a profile (the live ones for the active profile), to pick one to copy."""
    profile = Profile.objects.filter(pk=pk).first()
    if profile is None:
        return Response({"error": "unknown profile"}, status=404)
    device = Device.objects.filter(pk=request.query_params.get("device")).first()
    live = device is not None and device.active_profile_id == profile.pk
    layout = Profile.layout_of(device) if live else (profile.layout or [])
    return Response({"live": live, "pages": layout})


@api_view(["GET", "DELETE"])
def sync_logs(request):
    """GET ?q=<query>&device=<id>&page=1&page_size=25 - the sync history, newest first.
    The query uses the same Grafana/Loki-style syntax as ante's log search (deck/log_query.py),
    e.g. `error:true since:24h`, `status:>=400`, `duration:>10000 device:cyd`, `json.icons_sent:>0`.
    DELETE ?device=<id> clears the history."""
    qs = SyncLog.objects.select_related("device")
    if request.query_params.get("device"):
        qs = qs.filter(device_id=request.query_params["device"])
    if request.method == "DELETE":
        n, _ = qs.delete()
        return Response({"deleted": n})
    query = request.query_params.get("q", "").strip()
    results, error = filter_logs(qs, query)
    if error:
        return Response({"error": error, "query": query}, status=400)
    try:
        size = int(request.query_params.get("page_size", 25))
    except ValueError:
        size = 25
    size = size if size in LOG_PAGE_SIZE_CHOICES else 25
    page = Paginator(results, size).get_page(request.query_params.get("page"))
    return Response({
        "query": query, "count": page.paginator.count, "page": page.number,
        "pages": page.paginator.num_pages, "page_size": size,
        "results": SyncLogSerializer(page.object_list, many=True).data,
    })


# ---------------- Lock (login) ----------------
@api_view(["GET"])
def board_lock(request):
    """The deck asks every few seconds: locked or not, and a password-reset code to show (X-Api-Key)."""
    device = _board_device(request)
    if device is None:
        return Response({"error": "missing or wrong X-Api-Key"}, status=401)
    lock.note_deck_seen(device)
    from .board import note_deck_ip
    note_deck_ip(device.host, request.META.get("REMOTE_ADDR", ""))   # its address, if 'ndeck.local' can't be found
    from . import monitor
    monitor.note_deck(device.pk, request.GET)            # its memory, WiFi and temperature, for the Monitor
    if request.GET.get("fw"):                  # the deck's firmware: update it when this project has a newer one
        from . import firmware
        up = request.GET.get("up", "")
        firmware.heard(device, request.GET["fw"][:20], int(up) if up.isdigit() else None)
        firmware.maybe_auto_update(device, request.GET["fw"], request.GET.get("ota") == "1")
    return Response(lock.board_state())


@api_view(["POST"])
def board_optimize(request):
    """Settings > Optimize on the deck (X-Api-Key): ?on=1 or 0. Saved here, then the deck is synced at
    once (only the Optimize pages, E-ink). 409 when Optimize has no page chosen yet."""
    device = _board_device(request)
    if device is None:
        return Response({"error": "missing or wrong X-Api-Key"}, status=401)
    on = str(request.query_params.get("on", request.data.get("on", ""))).lower() in ("1", "true", "on")
    if on and not OptimizedPage.of(device).exists():
        return Response({"error": "choose the pages for Optimize first (Keys tab)"}, status=409)
    if device.optimize != on:
        device.optimize = on
        device.save(update_fields=["optimize"])
    _sync_later(device, request.get_port())
    return Response({"result": "ok", "optimize": on})


def _sync_later(device, port):
    """Sync in the background: the deck is still waiting for this answer."""
    import threading
    import time

    def run():
        time.sleep(0.5)
        try:
            BoardClient(Device.objects.get(pk=device.pk)).sync(port=int(port or 8000), source="api")
        except Exception:                       # kept in the Logs tab by sync() itself
            pass
    threading.Thread(target=run, daemon=True).start()


def board_firmware(request):
    """The deck downloads a firmware update here (X-Api-Key), in chunks: ?v=<version>&from=N&len=M.
    404 when nothing is built, 409 when the built one is another version (see firmware.py)."""
    from . import firmware
    device = _board_device(request)
    if device is None:
        return HttpResponse('{"error":"missing or wrong X-Api-Key"}', status=401, content_type="application/json")
    img = firmware.image(request.GET.get("v"))
    if img is None:
        status = 409 if firmware._image else 404
        return HttpResponse('{"error":"no firmware built for this version"}', status=status, content_type="application/json")
    data = img["data"]
    try:
        start = max(0, int(request.GET.get("from", 0)))
        length = int(request.GET.get("len", len(data)))
    except ValueError:
        return HttpResponse('{"error":"from and len must be numbers"}', status=400, content_type="application/json")
    r = HttpResponse(data[start:start + max(0, length)], content_type="application/octet-stream")
    r["X-Firmware-Size"] = len(data)
    return r


def board_wallpaper(request, slot):
    """The deck downloads a wallpaper here (X-Api-Key): 153,600 bytes RGB565. ?id= must still be
    the current picture (409 otherwise: the next sync tells the deck the new one)."""
    from . import wallpapers
    device = _board_device(request)
    if device is None:
        return HttpResponse('{"error":"missing or wrong X-Api-Key"}', status=401, content_type="application/json")
    if slot == "photo":                       # one of the standby screen's photos, by its id (photos.py)
        fid = request.GET.get("id", "")
        data = photos.by_id(fid)
    elif slot in ("keys", "clock"):
        fid, data = wallpapers.deck_file(getattr(device, f"wallpaper_{slot}"))
    else:
        return HttpResponse(status=404)
    if not data:
        return HttpResponse('{"error":"no wallpaper"}', status=404, content_type="application/json")
    if request.GET.get("id") and request.GET["id"] != fid:
        return HttpResponse('{"error":"this wallpaper changed: sync again"}', status=409, content_type="application/json")
    lock.note_deck_seen(device)
    # ?from=N&len=M: one chunk (the deck asks again from where a stalled chunk stopped)
    try:
        start = max(0, int(request.GET.get("from", 0)))
        length = int(request.GET.get("len", len(data)))
    except ValueError:
        return HttpResponse('{"error":"from and len must be numbers"}', status=400, content_type="application/json")
    r = HttpResponse(data[start:start + max(0, length)], content_type="application/octet-stream")
    r["X-Wallpaper-Id"] = fid
    r["X-Wallpaper-Size"] = len(data)
    return r


@api_view(["GET"])
def lock_state(request):
    """For the web panel's badge: who is logged in, and whether the deck is asking (online)."""
    s = lock.state()
    device = Device.objects.filter(pk=request.query_params.get("device")).first() or Device.objects.first()
    seen = lock.deck_seen_seconds(device) if device else None
    from . import clients
    return Response({"locked": s["locked"], "user": s["user"], "deck_seen_s": seen,
                     "deck_online": seen is not None and seen < 60, "code_active": bool(s["code"]),
                     "apps": "" if s["locked"] else clients.active(),    # the apps tile on the deck (desktop / phone / plug)
                     "vault": not s["locked"] and vault.active(),        # the green locker on the deck
                     "phone": {**clients.phone(),                        # the phone remote, for the Device tab
                               "url": clients.phone_url(device, int(request.get_port() or 8000))}})


@api_view(["POST"])
def password(request):
    """A random password (passgen.py), shown here and on the deck for passgen.TTL seconds.
    {"length": 8..14, "device": id} -> {"password", "ttl", "deck": "" or why the deck didn't show it}.
    Nothing keeps it: the page drops it after ttl, the deck too."""
    from . import passgen
    from .vault_views import PANEL_HEADER
    if request.headers.get(PANEL_HEADER) != "1":            # only the web panel's own page asks
        return Response({"error": "refused: open the NDeck web panel"}, status=403)
    try:
        length = int(request.data.get("length", passgen.DEFAULT_LEN))
        pw = passgen.generate(length)
    except (TypeError, ValueError):
        return Response({"error": f"length must be {passgen.MIN_LEN} to {passgen.MAX_LEN}"}, status=400)
    device = Device.objects.filter(pk=request.data.get("device")).first() or Device.objects.first()
    seen = lock.deck_seen_seconds(device) if device else None
    if device is None:
        deck = "no deck is set up"
    elif seen is None or seen >= 60:                          # off: answer now, don't wait for a timeout
        deck = "the deck is offline: it shows nothing until it is back"
    else:
        deck = passgen.send_to_deck(device, pw)
    r = Response({"password": pw, "length": len(pw), "ttl": passgen.TTL, "deck": deck})
    r["Cache-Control"] = "no-store"
    return r


# ---------------- Wallpapers ----------------
class WallpaperViewSet(viewsets.ModelViewSet):
    """Pictures for the deck: behind the keys and on the clock screen, with their formatting."""
    queryset = Wallpaper.objects.all()
    serializer_class = WallpaperSerializer
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def perform_destroy(self, wp):
        path = wp.image.name
        wp.delete()                                       # devices using it fall back to no wallpaper
        if path:
            wp.image.storage.delete(path)

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        """PNG of what the deck shows. Query parameters (fit, zoom, brightness...) preview unsaved changes."""
        try:
            png = wallpapers.preview_png(self.get_object(), request.query_params)
        except (OSError, ValueError) as e:
            return Response({"error": f"can't read the picture: {e}"}, status=400)
        resp = HttpResponse(png, content_type="image/png")
        resp["Cache-Control"] = "private, max-age=86400" if "v" in request.query_params else "no-store"
        return resp

    @action(detail=True, methods=["post"])
    def use(self, request, pk=None):
        """{"device": id, "slot": "keys" | "clock" | "both"}: show it on the deck (after the next sync)."""
        wp = self.get_object()
        return _set_wallpaper(request, wp)


# ---------------- Photos for the standby screen ----------------
class PhotoViewSet(viewsets.ModelViewSet):
    """The photo library of the standby screen (photos.py)."""
    queryset = Photo.objects.all()
    serializer_class = PhotoSerializer
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def perform_create(self, serializer):
        last = Photo.objects.order_by("-order").first()
        room = Photo.objects.filter(on_deck=True).count() < photos.MAX_PHOTOS
        serializer.save(order=last.order + 1 if last else 0, on_deck=room)

    def perform_destroy(self, photo):
        path = photo.image.name
        photo.delete()
        if path:
            photo.image.storage.delete(path)

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        """The very JPEG the deck gets."""
        try:
            data = photos.deck_file(self.get_object())[1]
        except (OSError, ValueError) as e:
            return Response({"error": f"can't read the picture: {e}"}, status=400)
        return HttpResponse(data, content_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @action(detail=False, methods=["post"])
    def order(self, request):
        """{"ids": [3, 1, 2]}: the order they are shown in."""
        ids = request.data.get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            return Response({"error": "ids must be a list of photo ids"}, status=400)
        for n, i in enumerate(ids):
            Photo.objects.filter(pk=i).update(order=n)     # not save(): the picture itself didn't change
        return self.list(request)

    @action(detail=False, methods=["get"])
    def deck(self, request):
        """How much of the deck's storage the chosen photos take, and how many of them fit."""
        device = Device.objects.filter(pk=request.query_params.get("device")).first() or Device.objects.first()
        return Response(photos.summary(device))


@api_view(["GET"])
def wallpaper_presets(request):
    """The ready-made wallpapers (wallpaper_presets.py): id, name, group and a preview."""
    from . import wallpaper_presets
    return Response(wallpaper_presets.catalog())


def wallpaper_preset_png(request, preset_id):
    from . import wallpaper_presets
    if not wallpaper_presets.exists(preset_id):
        return HttpResponse(status=404)
    return HttpResponse(wallpaper_presets.png(preset_id), content_type="image/png",
                        headers={"Cache-Control": "private, max-age=86400"})


@api_view(["POST"])
def wallpaper_preset_add(request, preset_id):
    """Save a preset as an ordinary wallpaper: from then on it is formatted and used like an upload."""
    from django.core.files.base import ContentFile
    from . import wallpaper_presets
    if not wallpaper_presets.exists(preset_id):
        return Response({"error": "unknown preset"}, status=404)
    wp = Wallpaper(name=wallpaper_presets.name(preset_id))
    wp.image.save(f"preset-{preset_id}.png", ContentFile(wallpaper_presets.png(preset_id)), save=True)
    return Response(WallpaperSerializer(wp).data, status=201)


@api_view(["POST"])
def wallpaper_clear(request):
    """{"device": id, "slot": "keys" | "clock" | "both"}: no wallpaper there."""
    return _set_wallpaper(request, None)


def _set_wallpaper(request, wp):
    device = Device.objects.filter(pk=request.data.get("device")).first() or Device.objects.first()
    slot = request.data.get("slot", "keys")
    if device is None or slot not in ("keys", "clock", "both"):
        return Response({"error": "choose a device and keys, clock or both"}, status=400)
    fields = ["wallpaper_keys", "wallpaper_clock"] if slot == "both" else [f"wallpaper_{slot}"]
    for f in fields:
        setattr(device, f, wp)
    device.save(update_fields=fields)
    return Response(DeviceSerializer(device).data)


# ---------------- Store (add-ons, deck/store.py) ----------------
def _store_device(request):
    return Device.objects.filter(pk=request.data.get("device") or request.query_params.get("device")).first()


@api_view(["GET"])
def store_list(request):
    """GET ?device=<id>&refresh=1 - the Store's add-ons (GitHub, or the copy on this PC) and which
    are installed on that deck."""
    from . import store
    return Response(store.listing(_store_device(request), refresh=request.query_params.get("refresh") == "1"))


@api_view(["POST"])
def store_install(request):
    """POST {device, id} - install an add-on on the deck (or update it to the Store's version)."""
    from . import store
    device = _store_device(request)
    if device is None:
        return Response({"error": "unknown deck"}, status=400)
    try:
        inst = store.install(device, str(request.data.get("id", "")))
    except store.StoreError as e:
        return Response({"error": str(e)}, status=400)
    return Response({"id": inst.addon_id, "name": inst.name, "version": inst.version,
                     "pages": inst.pages, "macros": inst.macros})


@api_view(["POST"])
def store_remove(request):
    """POST {device, id} - take an add-on's pages and macros off the deck."""
    from . import store
    device = _store_device(request)
    if device is None:
        return Response({"error": "unknown deck"}, status=400)
    try:
        n = store.remove(device, str(request.data.get("id", "")))
    except store.StoreError as e:
        return Response({"error": str(e)}, status=400)
    return Response({"removed": n})


# ---------------- Monitor (deck/monitor.py) ----------------
@api_view(["GET"])
def monitor_state(request):
    """GET ?device=<id>&window=<seconds> - this PC, the deck and the phones: now and over the window."""
    from . import monitor
    try:
        window = int(request.query_params.get("window", 300))
    except ValueError:
        window = 300
    window = min(max(window, 60), 3600)
    device = Device.objects.filter(pk=request.query_params.get("device")).first()
    return Response(monitor.snapshot(window, device.pk if device else None))


@api_view(["GET"])
def board_monitor(request):
    """The deck's Monitor view: this PC now and over ?w=300|1800|3600 seconds, and the phone (deck: X-Api-Key)."""
    from . import monitor
    device = _board_device(request)
    if device is None:
        return Response({"error": "missing or wrong X-Api-Key"}, status=401)
    monitor.note_deck(device.pk, request.GET)            # while the view is open the deck sends its numbers every 3 s
    try:
        window = int(request.query_params.get("w", 300))
    except ValueError:
        window = 300
    return Response(monitor.board(window, device.pk))


@api_view(["GET"])
def weather_forecast(request):
    """The Weather tab: /api/weather/?device=<id> (the deck's city) or ?lat=&lon= (somewhere else) -> deck/weather.py"""
    from . import weather
    q = request.query_params
    device = Device.objects.filter(pk=q.get("device")).first() if q.get("device") else Device.objects.first()
    fahrenheit = q.get("units") == "f" if q.get("units") in ("c", "f") else bool(device and device.fahrenheit)
    try:
        if q.get("lat") and q.get("lon"):
            lat, lon, label = float(q["lat"]), float(q["lon"]), q.get("label", "")[:120]
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError
        elif device and device.latitude is not None and device.longitude is not None:
            lat, lon, label = device.latitude, device.longitude, device.weather_city
        else:
            return Response({"error": "No city yet: set one in Clock screen, or search for a place."}, status=404)
    except ValueError:
        return Response({"error": "Not a place."}, status=400)
    try:
        data = weather.forecast(lat, lon, fahrenheit)
    except weather.WeatherError as e:
        return Response({"error": str(e)}, status=502)
    return Response({**data, "label": label, "home": not q.get("lat")})


@api_view(["GET"])
def weather_search(request):
    """/api/weather/search/?q=Bolzano -> [{label, latitude, longitude}]"""
    from . import weather
    try:
        return Response(weather.search(request.query_params.get("q", "")))
    except weather.GeocodeError as e:
        return Response({"error": str(e)}, status=502)
