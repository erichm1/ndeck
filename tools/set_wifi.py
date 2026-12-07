"""
Set the deck's WiFi over USB (no need to join the NDeck setup network).

    python tools/set_wifi.py                # asks for network + password
    python tools/set_wifi.py --forget       # erase saved WiFi (setup network comes back)
    python tools/set_wifi.py --port COM4

The password is typed locally and sent only to the board over the USB cable.
Note: the ESP32 only supports 2.4 GHz WiFi.
"""
import argparse
import getpass
import json
import sys
import time

import serial
from serial.tools import list_ports


def find_port():
    for p in list_ports.comports():
        desc = f"{p.description} {p.hwid}".upper()
        if "CH340" in desc or "1A86:7523" in desc or "CP210" in desc:
            return p.device
    return None


def open_board(port):
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 0.5
    s.dtr = False          # don't hold the board in reset / bootloader
    s.rts = False
    s.open()
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--ssid")
    ap.add_argument("--forget", action="store_true")
    args = ap.parse_args()

    port = args.port or find_port()
    if not port:
        sys.exit("Board not found. Plug it in via USB or pass --port COMx")

    if args.forget:
        line = "WIFI FORGET"
    else:
        ssid = args.ssid or input("WiFi network name (2.4 GHz): ").strip()
        password = getpass.getpass("WiFi password (hidden): ")
        line = "WIFI " + json.dumps({"ssid": ssid, "password": password})

    with open_board(port) as s:
        time.sleep(0.5)
        s.reset_input_buffer()
        print(f"Sending to {port}, waiting for the board...")
        deadline = time.time() + 60
        acked, last_send, tries = False, 0.0, 0
        while time.time() < deadline:
            # re-send until the board confirms (it ignores serial while booting/scanning)
            if not acked and time.time() - last_send > 3 and tries < 8:
                s.write((line + "\n").encode())
                last_send, tries = time.time(), tries + 1
            msg = s.readline().decode(errors="ignore").strip()
            if not msg:
                continue
            if msg.startswith(("WIFI SAVED", "WIFI FORGOTTEN")):
                acked = True
            if msg.startswith(("WIFI", "WiFi", "Connecting", "Setup WiFi")):
                print("  board:", msg)
            if msg.startswith("WiFi connected"):
                print("\nDone! Use the IP above (or ndeck.local) in the Deck Manager.")
                return
            if acked and msg.startswith("Setup WiFi"):
                if not args.forget:
                    print("\nThe board could not join that network (wrong password, or 5 GHz only?).")
                return
        print("No confirmation within 45 s - check the WiFi icon / Settings screen on the deck.")


if __name__ == "__main__":
    main()
