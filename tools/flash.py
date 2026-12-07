"""Flash the deck, and keep trying until it works ("force flash").

    env\\Scripts\\python tools\\flash.py              build, then flash (with every fallback below)
    env\\Scripts\\python tools\\flash.py --no-build   flash what is already built
    env\\Scripts\\python tools\\flash.py --erase      wipe the whole chip first (see below)
    env\\Scripts\\python tools\\flash.py --port COM5  a given port (default: the first CH340 / CP210x)

What it does, in order, until one works:
  1. the normal upload (pio run -t upload): the deck shows "Updating firmware" first
  2. esptool at 460800, then 115200 baud (long or poor USB cables drop the fast speed)
  3. manual boot mode: you hold BOOT, tap RST (EN), let go of BOOT; it keeps trying for 60 s
If the COM port is busy (a serial monitor, another flash) it waits for it to be free.
After the flash it reads the deck's start-up log and shows the build that runs.

--erase wipes everything on the chip: the synced pages, icons, wallpapers and Bluetooth pairings
(WiFi and the API key come back from .env with the firmware). Sync again from the manager after.
Use it when the deck boot-loops or a normal flash "succeeds" but the old firmware still runs.
Runs through Python on purpose: Windows Smart App Control blocks pio.exe.
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / ".pio" / "build" / "cyd"
PIO_HOME = Path(os.environ.get("PLATFORMIO_CORE_DIR", Path.home() / ".platformio"))
ESPTOOL = PIO_HOME / "packages" / "tool-esptoolpy" / "esptool.py"
BOOT_APP0 = PIO_HOME / "packages" / "framework-arduinoespressif32" / "tools" / "partitions" / "boot_app0.bin"
CHIPS = ("CH340", "CH910", "CP210", "USB-SERIAL", "USB Serial", "UART")


def say(msg):
    print(f"\n== {msg}", flush=True)


def find_port():
    from serial.tools import list_ports
    ports = list(list_ports.comports())
    for p in ports:
        if any(c.lower() in f"{p.description} {p.manufacturer}".lower() for c in CHIPS):
            return p.device
    return ports[0].device if len(ports) == 1 else ""


def wait_port_free(port, seconds=30):
    """The port can be opened (no serial monitor or other program holds it)."""
    import serial
    t0, told = time.time(), False
    while time.time() - t0 < seconds:
        try:
            s = serial.Serial()
            s.port, s.dtr, s.rts = port, False, False
            s.open()
            s.close()
            return True
        except serial.SerialException as e:
            if "could not open" not in str(e).lower() and "denied" not in str(e).lower() and "acesso" not in str(e).lower():
                print(f"   {port}: {e}")
                return False
            if not told:
                print(f"   {port} is in use (a serial monitor? another flash?): close it, waiting...", flush=True)
                told = True
            time.sleep(1)
    return False


def run(cmd):
    print("   $ " + " ".join(str(c) for c in cmd), flush=True)
    return subprocess.call([str(c) for c in cmd], cwd=ROOT) == 0


def esptool(port, baud, before, *args):
    return run([sys.executable, ESPTOOL, "--chip", "esp32", "--port", port, "--baud", baud,
                "--before", before, "--after", "hard_reset", *args])


def write_args():
    return ["write_flash", "-z", "--flash_mode", "dio", "--flash_freq", "40m", "--flash_size", "4MB",
            "0x1000", BUILD / "bootloader.bin", "0x8000", BUILD / "partitions.bin",
            "0xe000", BOOT_APP0, "0x10000", BUILD / "firmware.bin"]


def show_boot(port, seconds=12):
    """Read the start-up log: which build runs now."""
    import serial
    try:
        s = serial.Serial()
        s.port, s.baudrate, s.timeout, s.dtr, s.rts = port, 115200, 0.3, False, False
        s.open()
        t0, out = time.time(), b""
        while time.time() - t0 < seconds and b"NDeck ready" not in out:
            out += s.read(4096)
        s.close()
        for line in out.decode("utf-8", "replace").splitlines():
            if line.startswith(("Build ", "Update complete", "NDeck ready", "Free heap")):
                print("   deck: " + line.strip())
        if b"Build " not in out:
            print("   (no start-up log seen: press RST on the deck if the screen stays dark)")
    except Exception as e:
        print(f"   couldn't read the deck's log ({e})")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--erase", action="store_true", help="wipe the whole chip first (pages, icons, pairings)")
    a = ap.parse_args()

    pio = [sys.executable, "-m", "platformio", "run", "-e", "cyd"]
    if not a.no_build:
        say("Building")
        if not run(pio):
            sys.exit("Build failed: fix the error above, then run this again.")
    for f in (BUILD / "bootloader.bin", BUILD / "partitions.bin", BUILD / "firmware.bin", BOOT_APP0, ESPTOOL):
        if not f.exists():
            sys.exit(f"Missing {f}: build first (run without --no-build).")

    port = a.port or find_port()
    if not port:
        sys.exit("No deck found on USB. Plug it in (a data cable, not charge-only), or give --port COMx.")
    say(f"Deck on {port}")
    if not wait_port_free(port):
        sys.exit(f"{port} stays busy: close the serial monitor / other program using it.")

    if a.erase:
        say("Erasing the whole chip")
        if not (esptool(port, "460800", "default_reset", "erase_flash")
                or esptool(port, "115200", "default_reset", "erase_flash")):
            print("   erase failed: going on with the manual boot mode below")

    ok = False
    if not a.erase:
        say("1. Normal upload")
        ok = run(pio + ["-t", "upload", "--upload-port", port])
    for baud in ("460800", "115200"):
        if ok:
            break
        say(f"2. esptool at {baud} baud")
        wait_port_free(port, 10)
        ok = esptool(port, baud, "default_reset", *write_args())
    if not ok:
        say("3. Manual boot mode: hold BOOT, tap RST (EN), then let go of BOOT")
        t0 = time.time()
        while not ok and time.time() - t0 < 60:
            wait_port_free(port, 10)
            ok = esptool(port, "115200", "no_reset", *write_args())
            if not ok:
                print("   not in boot mode yet: hold BOOT, tap RST, let go of BOOT...", flush=True)
                time.sleep(2)
    if not ok:
        sys.exit("\nFlash failed. Try another USB cable or port (straight on the PC, not a hub), then run again.")

    say("Flashed. The deck restarts:")
    show_boot(port)
    if a.erase:
        print("\n   The chip was wiped: sync from the manager, and pair Bluetooth again.")


if __name__ == "__main__":
    main()
