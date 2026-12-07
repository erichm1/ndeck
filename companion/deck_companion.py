"""
NDeck companion (optional).

Listens to the deck on USB serial and runs PC actions when buttons are pressed:
open programs, URLs, files or run shell commands. Works alongside the Bluetooth
keyboard mode, so any button can do both.

    pip install pyserial
    python deck_companion.py            # auto-detect port
    python deck_companion.py COM5       # or give the port

Actions are configured in actions.json next to this script, keyed by "page:index"
(page and index start at 0; index goes left->right, top->bottom, 0..11).
"""
import json
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import serial
from serial.tools import list_ports

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "actions.json"


def load_actions():
    with open(CONFIG, encoding="utf-8") as f:
        return json.load(f)


def find_port():
    for p in list_ports.comports():
        desc = f"{p.description} {p.hwid}".upper()
        if "CH340" in desc or "1A86:7523" in desc or "CP210" in desc:
            return p.device
    ports = [p.device for p in list_ports.comports()]
    return ports[0] if ports else None


def run(action: dict):
    kind = action.get("type")
    target = action.get("target", "")
    if kind == "url":
        webbrowser.open(target)
    elif kind == "open":          # program, file or folder
        if sys.platform == "win32":
            os.startfile(target)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen(["xdg-open", target])
    elif kind == "shell":
        subprocess.Popen(target, shell=True)
    else:
        print(f"  unknown action type: {kind}")


def main():
    port = sys.argv[1] if len(sys.argv) > 1 else find_port()
    if not port:
        sys.exit("No serial port found. Plug in the deck or pass the port, e.g. COM5")
    print(f"Listening on {port}  (Ctrl+C to quit)")

    while True:
        try:
            with serial.Serial(port, 115200, timeout=1) as ser:
                while True:
                    line = ser.readline().decode(errors="ignore").strip()
                    if not line.startswith("BTN "):
                        continue
                    _, page, idx, *label = line.split(" ")
                    key = f"{page}:{idx}"
                    actions = load_actions()      # reload each press: edit live
                    action = actions.get(key)
                    print(f"{key} {' '.join(label)} -> {action or 'no PC action'}")
                    if action:
                        try:
                            run(action)
                        except Exception as e:
                            print(f"  failed: {e}")
        except serial.SerialException as e:
            print(f"Serial error ({e}); retrying in 2s...")
            time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
