"""Connect the deck here: put the deck on the WiFi this PC is on, with one click (Device tab > Deck WiFi).

A deck that lost its WiFi can't be reached over the network, but it opens its own setup network (AP_SSID in
.env). So, in this order:
  1. the deck already answers on this network: it only gets the network saved;
  2. it is plugged in by USB: the network goes over the cable (deck/usb.py);
  3. its setup network is in range: this PC joins it for a few seconds, gives the deck the network, and goes back.
Then it waits until the deck answers on this network.

It runs in a thread, because this PC's own WiFi changes meanwhile; the panel (on this PC) asks state(). The WiFi
password is read from Windows, or typed in the panel, and only passed on: it is never kept, logged or shown.
"""
import logging
import os
import threading
import time

import requests

from . import lock, usb, wlan
from .board import BoardClient, BoardError, forget_address

log = logging.getLogger(__name__)
SETUP_URL = "http://192.168.4.1"               # the deck, on its own setup network
BACK_S = 90                                    # for the deck to restart and join
# Up to firmware 10.6.0 the setup network drops out while the deck tries its old WiFi: seen in 2 of 9 scans
# right beside it. So look for about a minute, and join again when it is lost halfway.
LOOKS, JOINS = 13, 4
_lock = threading.Lock()
_state = {"state": "idle", "step": "", "via": "", "ssid": "", "here": False, "error": ""}


class JoinError(Exception):
    pass


class Lost(JoinError):
    """The deck's setup network was lost before it got the WiFi: worth another try."""


def state():
    with _lock:
        return dict(_state)


def _set(**kw):
    with _lock:
        _state.update(kw)


def start(device, ssid="", password=None):
    """Start it for this PC's network, or for the one given with its password. False when one runs already."""
    with _lock:
        if _state["state"] == "running":
            return False
        _state.update(state="running", step="look", via="", ssid=ssid, here=False, error="")
    threading.Thread(target=_run, args=(device, ssid, password), daemon=True).start()
    return True


def _run(device, ssid, password):
    from django.db import connection
    try:
        connect(device, ssid, password)
        _set(state="done", step="")
    except (JoinError, wlan.WlanError, usb.UsbError) as e:
        _set(state="failed", error=str(e))
    except Exception as e:                     # its type only: a message could carry the request
        log.error("connect the deck here: %s", type(e).__name__)
        _set(state="failed", error="Something went wrong while connecting the deck. Try again")
    finally:
        connection.close()


def connect(device, ssid="", password=None):
    here = wlan.current()
    ssid = ssid or here
    if not ssid:
        raise JoinError("This PC isn't on a WiFi network: connect it first, or type the network below")
    if password is None:
        password = wlan.with_keys([ssid])[0][1]
    _set(ssid=ssid)
    client = BoardClient(device)

    if ssid == here:                           # already here: nothing to join, it only learns the network
        try:
            deck = client._request("GET", "/api/networks", timeout=5)
            _set(via="wifi", here=True)
            _save_list(lambda data: client._request("POST", "/api/networks", data=data), deck, ssid, password)
            return
        except BoardError:
            pass

    setup, key = os.environ.get("AP_SSID") or "NDeck", os.environ.get("AP_PASSWORD") or ""
    cable = usb.find_port()
    seen = wlan.look("" if cable else setup, tries=1 if cable else LOOKS)
    if seen.get(ssid) and "2.4" not in seen[ssid]:
        raise JoinError(f"The deck works on 2.4 GHz only, and {ssid} is on 5 GHz only here. "
                        "Use a 2.4 GHz network or a phone hotspot.")
    if cable:
        _set(via="usb", step="send")
        usb.set_wifi(ssid, password)
    elif setup in seen and key:
        _set(via="setup", step="join")
        _over_setup_network(setup, key, ssid, password, here)
    else:
        raise JoinError(f"The deck isn't in range: its setup network {setup} wasn't found. Check that it is on, wait "
                        "30 seconds and try again, or plug it into this PC with its USB cable")
    if ssid != wlan.current():                 # a network this PC isn't on: the deck can't be asked from here
        return
    _set(step="wait")
    _wait_back(client, ssid)


def _over_setup_network(setup, key, ssid, password, here):
    profile, back = wlan.current_profile() if here else "", True
    try:
        for left in reversed(range(JOINS)):
            try:
                _set(step="join")
                wlan.join_setup(setup, key)
                _set(step="send")
                _tell(ssid, password)
                break
            except (wlan.WlanError, Lost):
                if not left:
                    raise
                time.sleep(2)
    finally:                                   # whatever happened: this PC goes back to its own WiFi
        _set(step="back")
        if here:
            back = wlan.leave_setup(profile, here)
        else:
            wlan.forget_setup()
    if not back:
        raise JoinError("The deck has the network, but this PC isn't back on its WiFi yet: choose it in Windows")


def _tell(ssid, password):
    """On the setup network: the deck's list of networks, then the one to join now (it restarts)."""
    s = requests.Session()
    s.trust_env = False                        # no proxy for the deck
    end, deck = time.monotonic() + 15, None
    while deck is None:                        # Windows needs a few seconds to get an address there
        try:
            r = s.get(f"{SETUP_URL}/api/networks", timeout=4)
            deck = r.json() if r.ok else {}
        except (requests.RequestException, ValueError):
            if time.monotonic() > end:
                raise Lost("The deck didn't answer on its setup network. Try again closer to the deck") from None
            time.sleep(1)

    def post(data):
        s.post(f"{SETUP_URL}/api/networks", data=data, timeout=6).raise_for_status()
    try:
        _save_list(post, deck, ssid, password)
    except requests.RequestException:
        pass                                   # only the list: the network itself follows
    try:
        r = s.post(f"{SETUP_URL}/wifi", data={"ssid": ssid, "password": password}, timeout=8)
    except requests.RequestException as e:
        if isinstance(e, requests.ConnectTimeout) or "NewConnectionError" in repr(e) or "Failed to establish" in str(e):
            raise Lost("The deck didn't answer on its setup network. Try again closer to the deck") from None
        return                                 # it got there and restarted before the answer was out
    if not r.ok:
        raise JoinError("The deck refused the network")


def _save_list(post, deck, ssid, password):
    """The network first in the deck's list, then the ones it has. The list is replaced as a whole and the deck
    never shows its passwords, so this is done only when Windows knows every one of them: none gets lost."""
    names = [n for n in dict.fromkeys([deck.get("current") or "", *(deck.get("saved") or [])]) if n and n != ssid]
    names = names[:wlan.DECK_MAX - 1]
    try:
        nets = [(ssid, password), *(wlan.with_keys(names) if names else [])]
    except wlan.WlanError:
        return
    data = {"n": len(nets)}
    for i, (s, k) in enumerate(nets):
        data[f"s{i}"], data[f"p{i}"] = s, k
    post(data)


def _wait_back(client, ssid):
    end = time.monotonic() + BACK_S
    while time.monotonic() < end:
        time.sleep(3)
        forget_address(client.device.host)     # its address here is a new one
        try:
            client._request("GET", "/api/networks", timeout=4)
        except BoardError as e:
            if "answered 4" not in str(e):     # 404: a firmware without the list, but it is here
                continue
        _set(here=True)
        lock.push()                            # tells it where this PC is now
        return
    raise JoinError(f"The deck got the network but doesn't answer on {ssid}. Move it closer to the router and try "
                    "again; a guest network often keeps devices apart")
