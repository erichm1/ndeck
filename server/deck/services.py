"""What the ESP32 runs: each service of the firmware (src/main.cpp), the link it uses and why.

The deck reports only numbers (GET /api/services: runs, when, last result, on/off); the names,
firmware functions and explanations live here, so the firmware stays small."""

WIFI, BLE, USB, LOCAL = "wifi", "ble", "usb", "local"

# id (as the firmware names it), name, link, firmware function(s), when it runs, what it is for, talks to
SERVICES = [
    # ---- WiFi ----
    dict(id="api", name="Deck API (HTTP server)", link=WIFI, fn="server.handleClient() · handleInfo, handleConfigUpload, handlePress…",
         when="When the manager calls it (sync, status every 15 s, remote press)", talks="This manager → deck, port 80",
         why="Receives the pages, keys and icons when you press Sync to deck, and answers the status shown in this tab."),
    dict(id="web", name="Setup web page", link=WIFI, fn="handleRoot, handleWifiSave",
         when="When you open http://ndeck.local in a browser", talks="Browser → deck",
         why="Lets you choose the deck's WiFi network, or see its address."),
    dict(id="mdns", name="Name on the network (mDNS)", link=WIFI, fn="MDNS.begin(\"ndeck\")",
         when="Once, after WiFi connects", talks="Local network",
         why="Makes the deck reachable as ndeck.local, so you don't need its IP address."),
    dict(id="ntp", name="Clock time (NTP)", link=WIFI, fn="configTime(pool.ntp.org)",
         when="Once after WiFi connects; the ESP32 keeps it up to date", talks="pool.ntp.org (internet)",
         why="The time on the clock screen."),
    dict(id="weather", name="Weather", link=WIFI, fn="weatherTask (FreeRTOS task)",
         when="Every 15 min (1 min after a failure), when a city is set", talks="api.open-meteo.com (internet)",
         why="Temperature, wind and forecast on the clock screen."),
    dict(id="stocks", name="Stock prices", link=WIFI, fn="stocksTask (FreeRTOS task)",
         when="Every 5 min (1 min after a failure), when stocks are chosen", talks="This manager: /api/board/stocks/",
         why="Prices and charts on the clock screen (the manager fetches them from the internet)."),
    dict(id="claude", name="Claude Code usage", link=WIFI, fn="claudeTask (FreeRTOS task)",
         when="Every 30 s while the Claude view shows; every minute on the clock screen, when turned on",
         talks="This manager: /api/board/claude/",
         why="Tokens used by Claude Code on this PC, for the Claude view and the clock screen (the manager reads its local logs)."),
    dict(id="lock", name="Deck lock", link=WIFI, fn="lockTask (FreeRTOS task)",
         when="Every 3 s while locked, every 5 s while unlocked; also when you log in or out",
         talks="This manager: /api/board/lock/ (and the manager POSTs /api/lock to the deck)",
         why="The deck works only while someone is logged in to this manager; with no answer for 20 s it locks."),
    dict(id="nowplaying", name="Now playing", link=WIFI, fn="trackTask (FreeRTOS task)",
         when="Only while the player or clock screen shows, or just before the player opens by itself: every 2 s (player), 5 s (music playing) or 10 s", talks="This manager: /api/board/nowplaying/",
         why="Song, artist and album from your PC's music player, for the audio player and the clock screen."),
    dict(id="cover", name="Album cover", link=WIFI, fn="trackTask → /art.raw on flash",
         when="When the song changes (while now playing is being checked)", talks="This manager: /api/board/nowplaying/art/",
         why="The cover picture of the audio player (prepared by the manager in the deck's colour format)."),
    dict(id="launch", name="Open programs", link=WIFI, fn="launchOnPc → launchTask",
         when="When you touch a Launch program key", talks="This manager: /api/launch/<key>/",
         why="Asks this PC to open a program, file or website (Bluetooth can't start programs)."),
    dict(id="pcmedia", name="Player buttons without Bluetooth", link=WIFI, fn="playerCommand → pcMediaTask",
         when="Player buttons, when Bluetooth is not connected", talks="This manager: /api/board/media/<cmd>/",
         why="Play / pause, next and previous through the manager when the keyboard link is down."),
    # ---- Bluetooth ----
    dict(id="ble_keys", name="Keyboard shortcuts & hold keys", link=BLE, fn="runAction → ble.press / releaseAll",
         when="When you touch a shortcut or hold key", talks="Paired PC (Bluetooth keyboard \"NDeck\")",
         why="Sends key combos like Ctrl+C, or holds a key down while you touch it (games)."),
    dict(id="ble_media", name="Media keys", link=BLE, fn="runAction / playerCommand → ble.write(media)",
         when="Media keys and the audio player's buttons", talks="Paired PC",
         why="Volume, mute, play / pause, next and previous: work with any player."),
    dict(id="ble_text", name="Type text", link=BLE, fn="runAction → ble.write(char)",
         when="When you touch a Type text key", talks="Paired PC",
         why="Types a phrase for you, one character at a time."),
    dict(id="macro", name="Macros", link=BLE, fn="macroStart / macroTick (in loop)",
         when="Macro keys, or Play on the PC in the Macros tab", talks="Paired PC",
         why="Plays recorded key sequences with their delays. Touch the key again to stop."),
    # ---- on the board ----
    dict(id="touch", name="Touch screen", link=LOCAL, fn="readTouch (XPT2046) in loop",
         when="Always, checked on every loop (about every 10 ms)", talks="On the board",
         why="Your touches on the keys, page arrows, gear and player."),
    dict(id="serial", name="USB serial commands", link=USB, fn="loop → Serial (WIFI, WIFI?, TFTTEST…)",
         when="When something sends a command over USB", talks="PC over the USB cable",
         why="Set up WiFi or debug over the cable; key presses are also reported there for the optional companion script."),
]

LINKS = {WIFI: "WiFi", BLE: "Bluetooth", USB: "USB", LOCAL: "On the board"}


def merge(live):
    """The catalogue with what the deck reported (None if the deck could not be asked)."""
    stats = {s.get("id"): s for s in (live or {}).get("services", [])}
    ble_up = ((live or {}).get("ble") or {}).get("connected")
    out = []
    for s in SERVICES:
        st = stats.get(s["id"])
        if st and s["id"] == "macro":        # the deck says "playing now"; show "ready" like the other BLE rows
            st = {**st, "on": bool(ble_up)}
        out.append({**s, "link_name": LINKS[s["link"]], "reported": st is not None,
                    "on": st.get("on") if st else None, "runs": st.get("n", 0) if st else None,
                    "ago_ms": st.get("ago_ms") if st else None, "code": st.get("code") if st else None})
    return out
