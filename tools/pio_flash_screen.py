# PlatformIO script: right before "pio run -t upload" writes the firmware, tell the running deck
# (serial command FLASH) so it shows the "Updating firmware" screen with the NDeck logo.
# Best effort: if the port can't be opened or the deck doesn't answer, the upload goes on as usual.
Import("env")  # noqa: F821  (SCons)

import time


def find_port(env):
    port = env.subst("$UPLOAD_PORT")
    if port:
        return port
    try:
        from serial.tools import list_ports
        for p in list_ports.comports():
            if any(chip in (p.description or "") for chip in ("CH340", "CP210", "USB-SERIAL", "USB Serial")):
                return p.device
    except Exception:
        pass
    return ""


def show_flash_screen(source, target, env):
    port = find_port(env)
    if not port:
        return
    try:
        import serial
        s = serial.Serial()
        s.port, s.baudrate, s.timeout = port, int(env.subst("$MONITOR_SPEED") or 115200), 0.2
        s.dtr = False          # opening the port must not reset the board or hold it in the bootloader
        s.rts = False
        s.open()
        s.reset_input_buffer()
        deadline, seen, sent = time.time() + 4, b"", 0
        while time.time() < deadline and b"FLASH ready" not in seen:
            if time.time() - sent > 1:   # re-send: the deck may be busy (a sync, a web request)
                s.write(b"\nFLASH\n")
                sent = time.time()
            seen += s.read(256)
        s.close()
        if b"FLASH ready" in seen:
            print("NDeck: 'Updating firmware' shown on the deck")
            time.sleep(3)      # leave it on screen before the reset into the bootloader
        else:
            print("NDeck: the deck didn't answer FLASH (old firmware?); uploading anyway")
    except Exception as e:
        print(f"NDeck: couldn't show the update screen ({e}); uploading anyway")


env.AddPreAction("upload", show_flash_screen)  # noqa: F821
