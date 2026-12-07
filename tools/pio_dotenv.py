# PlatformIO pre-build script: the firmware's secrets and private settings come from the .env file
# at the project root (never from the code). Each one becomes a -D define for src/wifi_config.h.
# Copy .env.example to .env and fill it in; .env is not committed (see .gitignore).
Import("env")  # noqa: F821  (SCons)

import os

FIRMWARE_KEYS = ["WIFI_SSID", "WIFI_PASSWORD", "AP_SSID", "AP_PASSWORD", "DECK_HOSTNAME", "DECK_API_KEY"]
REQUIRED = ["AP_SSID", "AP_PASSWORD", "DECK_HOSTNAME", "DECK_API_KEY"]


def read_env(path):
    """KEY=value lines; '#' comments; optional single or double quotes around the value."""
    values = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[key.strip()] = value
    return values


root = env.subst("$PROJECT_DIR")  # noqa: F821
path = os.path.join(root, ".env")
if not os.path.isfile(path):
    print("\n*** No .env file: copy .env.example to .env and fill it in (WiFi, API key...). ***\n")
    env.Exit(1)  # noqa: F821

values = read_env(path)
missing = [k for k in REQUIRED if not values.get(k)]
if missing:
    print(f"\n*** .env is missing {', '.join(missing)} (see .env.example). ***\n")
    env.Exit(1)  # noqa: F821
if len(values["AP_PASSWORD"]) < 8:
    print("\n*** AP_PASSWORD in .env must have at least 8 characters (WiFi rule). ***\n")
    env.Exit(1)  # noqa: F821

env.Append(CPPDEFINES=[(k, env.StringifyMacro(values.get(k, ""))) for k in FIRMWARE_KEYS])  # noqa: F821
# DECK_LOCK=0 builds a deck that works without anyone logged in to the manager (default 1: locked)
lock_on = values.get("DECK_LOCK", "1").strip().lower() not in ("0", "false", "no", "off")
env.Append(CPPDEFINES=[("DECK_LOCK", "1" if lock_on else "0")])  # noqa: F821
print("Secrets and settings from .env:", ", ".join(k for k in FIRMWARE_KEYS if values.get(k)))
