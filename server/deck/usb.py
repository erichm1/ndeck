"""The deck over its USB cable: when its WiFi is lost it can't be reached over the network, but plugged into this
PC it still takes its WiFi over the serial port (firmware serialTick: "WIFI {json}" saves and restarts,
"WIFI FORGET" erases it, "WIFI?" says how it is). Used by the Network panel when the deck isn't reachable.

The password goes only over the cable, as tools/set_wifi.py sends it; nothing is kept or logged.
"""
import json
import re
import threading
import time

BOARDS = ("CH340", "1A86:7523", "CP210", "10C4:EA60")
_lock = threading.Lock()                       # one conversation with the port at a time


class UsbError(Exception):
    pass


def _serial():
    try:
        import serial
        from serial.tools import list_ports
    except ImportError as e:
        raise UsbError("pyserial is not installed (pip install -r requirements.txt)") from e
    return serial, list_ports


def find_port():
    """The deck's serial port ("COM4"), or None when no deck is plugged in."""
    try:
        _, list_ports = _serial()
        ports = list_ports.comports()
    except (UsbError, OSError):
        return None
    for p in ports:
        desc = f"{p.description} {p.hwid}".upper()
        if any(b in desc for b in BOARDS):
            return p.device
    return None


def _talk(line, want, timeout=8.0, resend=3.0):
    """Send line (again every resend s: the deck ignores serial while it is busy) until a reply starting with
    one of want comes. Returns that reply. UsbError when no deck is plugged in, the port is busy, or no reply."""
    serial, _ = _serial()
    port = find_port()
    if not port:
        raise UsbError("no deck is plugged into this PC")
    with _lock:
        s = serial.Serial()
        s.port, s.baudrate, s.timeout = port, 115200, 0.3
        s.dtr = s.rts = False                    # opening the port must not reset the board
        try:
            s.open()
        except (serial.SerialException, OSError) as e:
            raise UsbError(f"{port} is busy: another program has it open") from e
        try:
            time.sleep(0.3)
            s.reset_input_buffer()
            end, sent, buf = time.monotonic() + timeout, 0.0, ""
            while time.monotonic() < end:
                if time.monotonic() - sent >= resend:
                    s.write((line + "\n").encode())
                    sent = time.monotonic()
                buf += s.read(256).decode("utf-8", "replace")
                *done, buf = buf.split("\n")
                for msg in done:
                    if msg.strip().startswith(want):
                        return msg.strip()
        except (serial.SerialException, OSError) as e:      # unplugged, or it restarted and the port went away
            raise UsbError(f"the deck on {port} didn't answer") from e
        finally:
            s.close()
    raise UsbError(f"the deck on {port} didn't answer")


def set_wifi(ssid, password):
    """The deck saves this network as its WiFi and restarts to join it (its other saved networks stay)."""
    if _talk("WIFI " + json.dumps({"ssid": ssid, "password": password}),
             ("WIFI SAVED", "WIFI ERROR")).startswith("WIFI ERROR"):
        raise UsbError("the deck refused the network")


def forget_wifi():
    """The deck erases its WiFi and restarts with its setup network."""
    _talk("WIFI FORGET", ("WIFI FORGOTTEN",))


def status():
    """{"connected": bool, "ip": "..."} from the deck on the cable."""
    msg = _talk("WIFI?", ("WIFI STATUS",), timeout=4)
    m = re.search(r"connected=(\d) ip=(\S+)", msg)
    return {"connected": bool(m and m.group(1) == "1"), "ip": m.group(2) if m else ""}
