[![CI](https://github.com/erichm1/ndeck/actions/workflows/ci.yml/badge.svg)](https://github.com/erichm1/ndeck/actions/workflows/ci.yml)
[![Release](https://github.com/erichm1/ndeck/actions/workflows/release.yml/badge.svg)](https://github.com/erichm1/ndeck/actions/workflows/release.yml)
[![Version](https://img.shields.io/static/v1?label=version&message=v10.11.0&color=blue)](https://github.com/erichm1/ndeck/releases/latest) <!-- x-release-please-version -->
[![Firmware](https://img.shields.io/static/v1?label=firmware&message=v10.11.0&color=2E7D32)](https://github.com/erichm1/ndeck/blob/main/CHANGELOG.md) <!-- x-release-please-version -->
[![NUI.os](https://img.shields.io/static/v1?label=NUI.os&message=v10.11.0&color=1565C0)](https://github.com/erichm1/ndeck/blob/main/CHANGELOG.md) <!-- x-release-please-version -->
[![Android app](https://img.shields.io/static/v1?label=Android%20app&message=v10.11.0&color=3DDC84&logo=android&logoColor=white)](https://github.com/erichm1/ndeck/releases/latest) <!-- x-release-please-version -->
![ESP32](https://img.shields.io/badge/board-ESP32--2432S028R-E7352C?logo=espressif&logoColor=white)
![PlatformIO](https://img.shields.io/badge/PlatformIO-6.2-F5822A?logo=platformio&logoColor=white)
![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![Django](https://img.shields.io/badge/django-6.1-092E20?logo=django&logoColor=white)
[![Conventional Commits](https://img.shields.io/badge/Conventional%20Commits-1.0.0-FE5196?logo=conventionalcommits&logoColor=white)](https://www.conventionalcommits.org)

<p align="center"><img src="server/deck/static/deck/ndeck.svg" alt="NDeck" width="96"></p>

# NDeck
- a elegant deck.

**A Stream Deck you build yourself: 12 touch keys per page on the ESP32 "Cheap Yellow Display" board.**

NDeck turns the ESP32-2432S028R into a multi-page touch macro pad. It shows up on your computer as a **Bluetooth
keyboard** called `NDeck`, so its keys work on Windows, macOS, Linux, Android and iOS without any software on the PC.
**NUI.os**, a small web app on your PC, edits pages and keys, records macros, opens programs, and feeds the
deck's clock screen with weather, stocks, music and your Claude Code usage.

<p align="center">
  <img src="https://github.com/erichm1/ndeck/releases/latest/download/nuios-keys.png" alt="The Keys tab of NUI.os, with the deck preview" width="80%">
</p>
<p align="center">
  <img src="https://github.com/erichm1/ndeck/releases/latest/download/nuios-deck.png" alt="The deck preview in NUI.os" height="260">
  <img src="https://github.com/erichm1/ndeck/releases/latest/download/nuios-music.png" alt="The Music tab of NUI.os" height="260">
  <img src="https://github.com/erichm1/ndeck/releases/latest/download/nuios-phone.png" alt="The phone remote of NUI.os" height="260">
</p>
<p align="center"><sub>NUI.os in the latest release, on demo data. The release workflow takes these pictures for
every new version (<a href="#releases-and-versions">Releases and versions</a>).</sub></p>

| Part | Version | Where it shows |
| --- | --- | --- |
| **Firmware** (`src/`) | **10.11.0** <!-- x-release-please-version --> | `FW_VERSION` in `src/main.cpp`, the deck's start and ⚙ screens, `http://ndeck.local/api/info` |
| **NUI.os** (`server/`) | **10.11.0** <!-- x-release-please-version --> | `version.txt`, the firmware badge and version tracker in the web page |
| **Android app** (`android-remote/`) | **10.11.0** <!-- x-release-please-version --> | `NUIos-Remote-<version>.apk` on the [latest release](https://github.com/erichm1/ndeck/releases/latest), Android's app info |

All three are released together under one version. See [Releases and versions](#releases-and-versions).

> **New here?** [GUIDE.md](GUIDE.md) takes you from a new board to a working deck in 11 steps.
> This README is the reference for every feature.

---

## Contents

- [Features](#features)
- [Hardware](#hardware)
- [Tech stack](#tech-stack)
- [Getting started](#getting-started)
- [Configuration (.env)](#configuration-env)
- [WiFi](#wifi)
- [NUI.os](#nuios)
- [Phone remote (web app)](#phone-remote-web-app)
- [Android app (NUI.os Remote)](#android-app-nuios-remote)
- [Customise in code](#customise-in-code)
- Feature reference:
  [help & firmware badge](#help-center-guided-tour-and-firmware-badge) ·
  [languages](#languages-web-panel) ·
  [what the deck runs](#what-the-deck-runs-device-tab) ·
  [game & work pages](#game-pages-and-copying-pages-between-profiles) ·
  [Store (add-ons)](#store-add-ons) ·
  [Monitor](#monitor-this-pc-and-the-deck) ·
  [Weather](#weather-up-to-5-cities) ·
  [macros](#macros-record-and-play) ·
  [themes](#button-themes) ·
  [logo](#the-ndeck-logo-png-ico) ·
  [icons only](#icons-only-hide-the-text) ·
  [optimize](#optimize-faster-syncs) ·
  [vault](#vault-passwords-admins-only) ·
  [vault launch](#vault-launch-open-a-site-and-log-in) ·
  [profile & settings](#profile--settings) ·
  [wallpaper presets](#wallpaper-presets) ·
  [password generator](#password-generator) ·
  [version & UI report](#version--ui-report) ·
  [open programs](#open-programs-on-your-pc-vs-code-discord-steam) ·
  [clock & weather](#clock--weather-screen) ·
  [audio player](#audio-player-spotify-deezer-apple-music-any-player) ·
  [markets](#markets-charts-live-prices-and-signals) ·
  [prompts](#prompts-a-local-ai-on-the-deck) ·
  [settings on the deck](#settings-on-the-deck) ·
  [USB companion](#optional-pc-companion-over-usb-older-alternative-to-program-buttons)
- [REST API](#rest-api)
- [Project structure](#project-structure)
- [Testing](#testing)
- [Releases and versions](#releases-and-versions)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing)

---

## Features

| Area | What it does |
| --- | --- |
| **Keys & pages** | 12 keys per page, up to 10 pages. Shortcuts, hold keys, F13–F24, media keys, typed text, macros, programs on the PC, the clock screen, the audio player, the Claude view and the Monitor. |
| **Home** | NUI.os opens on a welcome page with every section, as cards or as a list with details. Click one to open it. |
| **Works everywhere** | A Bluetooth keyboard: no driver and no PC software needed for shortcuts, media keys, text and macros. |
| **Profiles** | Each profile has its own pages, keys, theme, clock screen and music settings. Switch from the manager's top bar. |
| **Page templates** | Ready pages for 21 games (Tibia, LoL, Dota 2, CS2, Valorant, Fortnite, Minecraft, GTA V, Apex, PUBG, WoW, Overwatch 2, Rocket League, Diablo IV, Path of Exile, Genshin Impact, TF2, Escape from Tarkov, Rust, Stardew Valley, Valheim), gaming tools, 10 streaming & media pages (YouTube, Twitch, OBS, Discord, Spotify, Netflix, VLC, Teams, Meet, Audacity) and work pages for Windows and Linux: Coding, Meetings, Desktop, Office & web. |
| **Macros** | Record in the browser, edit the steps, play once, N times, as a toggle, while held or step by step. |
| **6 themes** | Classic, Neon, Glossy, Light, E-ink and HD. All are anti-aliased: smooth key corners, icons, text (Noto Sans) and top bar, drawn without flicker. |
| **Open programs** | Any Start-menu app, Store app, Steam game, file, folder or URL, with its own icon on the key. |
| **Clock & weather** | Time, date, weather and a 4-day forecast from Open-Meteo, with no API key. This PC's **latitude and longitude** (Windows Location) and a **minimap** around it. Rotating cards for up to 3 stocks, the song playing and Claude Code usage, plus **your photos** full screen and a Matrix screen saver (30 s, 1 or 3 min). |
| **Audio player** | Cover, song, artist and progress from any Windows player (Spotify, Deezer, Apple Music, VLC, browsers…), with media controls on the deck and in the web page. A badge in the player shows the source; a purple neon note in the deck's top bar while music plays. |
| **Markets** (premium) | A chart window like a trading platform's in the web panel, opened with a code from the deck like the Vault: Market Watch with live prices, 18 chart types (candles, Heikin-Ashi, Renko, Kagi, point & figure…) on M1 to MN or your own timeframe, up to 16 charts in sync, a drawing toolbar (lines, channels, Fibonacci, measure, shapes, text, eraser), spreads such as NVDA / AMD, moving averages, Bollinger bands, volume, RSI, MACD, cross arrows, a buy / sell rating from eight indicators, candle and chart patterns explained with the market and the news of their day, a **news feed** tagging each headline with how its stocks moved after it, a trading simulator with a paper account, a **wallet** shared with the deck and a **bot** that trades it from the forecasts, and **forecasts**: a model per stock tested walk-forward, scenarios and target odds, trained on this PC. |
| **Claude Code view** | Tokens today, this week and this month, 5-hour, daily and weekly gauges, your plan and the model in use, read locally from Claude Code's logs. |
| **Version tracker** | A firmware badge that turns amber when the deck needs flashing, and every release's notes, read from [CHANGELOG.md](CHANGELOG.md). |
| **Version & UI report** | One PDF comparing every release: each one's firmware compiled (flash and RAM), its web panel run and photographed, and what changed. Built from the version tracker, in the panel's language; it only ever adds the new releases. |
| **Optimize** | Faster syncs: up to 4 chosen pages, a compact config, every new icon compressed in one upload, and no upload when the deck already has the config. E-ink only, with a pink neon **P** on the deck's bar. |
| **Prompts** *(premium, admins)* | A **Prompt** key opens a keyboard on the deck to ask a small AI model running on this PC (Ollama): type, or tap the mic and speak (this PC's microphone, recognised offline), then SEND. The answer appears on the deck and is read aloud on the PC speakers, on a speaker wired to the deck, or both. The **Prompts** tab shows the prompt from the deck as it is answered, its history and the settings. Asked from NUI.os with Trading open, it also knows your paper account, the bot and the forecasts. Nothing leaves the PC. |
| **Vault** *(premium, admins)* | A password vault in the web panel: logins, passwords, cards, WiFi, servers and notes, encrypted on your PC. It opens only with a code shown on the deck. **Launch** opens a login's site and types its username and password for you. |
| **Profile & settings** | Your account (email, profile photo, avatar colour, password), panel preferences (language, start tab, time format), security (Vault idle time, Vault Launch, other sessions, recent logins) and which notifications pop up. |
| **Wallpaper presets** | Ready pictures for the deck: dandelion, roses, sky, mountains, snow, bubbles, aurora, ocean, starry night, forest, sunset, gradients and solid colours. |
| **Phone** | A phone remote (keys, now playing, brightness), and the whole web panel adapted to the phone. |
| **Sync logs** | Every sync is logged, step by step, with a query search (`error:true since:24h`). |
| **Help center & tour** | Tutorials with pictures, search, and a guided tour of the app. |
| **Secrets stay private** | WiFi, setup password and keys live only in `.env`. A test fails if one of them ever appears in the code. |

---

## Hardware

| Part | Notes |
| --- | --- |
| **ESP32-2432S028R** ("Cheap Yellow Display", CYD) | 2.8" 320×240 ILI9341 touch screen, ESP32, RGB LED. The 2-USB-port variant with an ST7789 also works (see [Troubleshooting](#troubleshooting)). |
| USB cable | Data-capable. If no COM port appears, install the **CH340 driver**. |
| Power | A USB port straight on the PC, or a 5 V 1 A+ charger. Hubs and front-panel ports can brown out during a sync. |
| A PC on the same network | Only for the manager features (sync, programs, stocks, music, Claude). Keys work over Bluetooth alone. |

WiFi must be **2.4 GHz**. The deck keeps its pages, settings and icons in its own flash (LittleFS), so it works on its
own after a sync.

---

## Tech stack

| Layer | Technology |
| --- | --- |
| Firmware | C++ / Arduino on ESP32 (espressif32 6.9), PlatformIO, TFT_eSPI, XPT2046 touch, ESP32-BLE-Keyboard on NimBLE, ArduinoJson 7, LittleFS |
| NUI.os backend | Python 3.12+, Django 6.1, Django REST Framework, Pillow, requests, SQLite |
| NUI.os frontend | One page: Django template, Bootstrap 5.3 (dark), vanilla JavaScript |
| PC integrations | Windows media session (WinRT) for now playing, Start menu / Store / Steam scan for programs, Claude Code logs |
| Data from the internet | Open-Meteo (weather, by the deck), Yahoo Finance (stocks, by the manager), NTP (time) |
| CI / release | GitHub Actions, Conventional Commits, automatic releases on `main` (`tools/release.py`) |

---

## Getting started

### Prerequisites

- **Python 3.12 or newer** (Django 6 needs it)
- **PlatformIO**: the VS Code extension, or the `platformio` package from `requirements.txt`
- **Git**
- **Node 22+ and Chrome**, only to take the help pictures again

### 1. Install

```bash
git clone https://github.com/erichm1/ndeck.git
cd ndeck

python -m venv env
env\Scripts\python -m pip install -r requirements.txt     # Linux / macOS: env/bin/python -m pip ...

copy .env.example .env                                     # Linux / macOS: cp .env.example .env
```

Fill in `.env`: see [Configuration](#configuration-env). `requirements.txt` holds everything: the manager, the USB
tools and PlatformIO. The Windows-only packages are skipped on Linux and macOS.

### 2. Flash the deck

1. Plug the board in over USB.
2. From the project folder, run `env\Scripts\python -m platformio run -t upload` (or `pio run -t upload` from the
   PlatformIO extension). If the upload stalls, hold **BOOT** while it connects.

   If it won't flash, use **`env\Scripts\python tools\flash.py`** (force flash). It builds, waits for a busy COM
   port, tries the normal upload, then slower speeds, then walks you through boot mode (hold **BOOT**, tap **RST**,
   let go), and shows the build the deck runs after. Add `--erase` to wipe the whole chip first, for when the deck
   boot-loops or the old firmware still runs after a flash. That also clears the synced pages, icons, wallpapers
   and pairings, so sync and pair again after.
3. Pair it: Windows Settings → Bluetooth → Add device → **NDeck**.
4. Connect it to your WiFi: see [WiFi](#wifi).

While you update the firmware, the deck shows the NDeck logo with **Updating firmware - Do not unplug the deck** just before the write starts. The screen goes dark while the chip is written, and that is normal. On the first start of the new firmware it shows **Update complete - Now running vX.Y**, then the usual start screen. To see both screens without flashing, use **Device → Maintenance → Test update screens** in the manager (or send `FLASHTEST` over serial).

The dot in the top bar is **green** when the deck is connected and red when it isn't. The RGB LED on the back is blue when connected and flashes green on each press.
To change pages, tap **< prev** or **next >** in the top bar. After 5 minutes without a touch the deck shows a **clock & weather** screen; tap anywhere to get the buttons back (see below).

### 3. Start the manager

Double-click **`start_manager.bat`**, or run:

```bash
cd server
python manage.py migrate
python manage.py import_buttons      # optional: load the built-in pages from src/buttons.h
python manage.py runserver 0.0.0.0:8000   # 0.0.0.0: the deck must reach it (Claude, stocks, music, programs)
```

Open <http://127.0.0.1:8000>, choose a profile, edit your keys and press **Sync to deck**. More in
[NUI.os](#nuios).

---

### Updating the firmware over WiFi

After the first USB flash, the deck updates over WiFi. The manager runs next to this project, so it builds the
firmware itself with your `.env`. Your WiFi details and API key never leave the PC. The deck then downloads it in
chunks (a dropped chunk is asked for again) into its second firmware slot. It checks the MD5 and restarts into it.
If anything fails, the deck keeps running its current firmware.

- **Automatic** (on by default): when this project has a newer `FW_VERSION` than the deck, for example after you
  `git pull` a release, the manager updates the deck by itself. It finds out from the deck's lock check, every
  15 s. A failed automatic update of a version is tried again after 30 minutes. Switch it off in the version
  tracker or in the admin (Device → Firmware).
- **Button**: click the firmware badge → **Update now** (or **Reinstall**). The badge shows the progress, and so
  does the deck's screen (*Updating firmware … do not unplug*).
- A deck on firmware 3.3 or older has one firmware slot only: flash it once by USB (`tools\flash.py`). That
  keeps your pages, icons and wallpapers, because the storage doesn't move.
- The firmware must fit one slot (1.5 MB, `partitions_ota.csv`). The build stops if it doesn't.

## Configuration (.env)

Nothing private is written in the code. The WiFi details, the setup network's password, the deck's API key and Django's secret key all live in **`.env`** at the project root. That file is never committed: `.gitignore` excludes it, along with the database, uploaded pictures and build output.

| Key | Used by | What it is |
|---|---|---|
| `WIFI_SSID`, `WIFI_PASSWORD` | firmware | Optional home WiFi, used only if none was saved through the setup page |
| `AP_SSID`, `AP_PASSWORD` | firmware | The deck's own setup network (password: 8+ characters) |
| `DECK_HOSTNAME` | firmware, manager | Name on the network: `http://<name>.local` |
| `DECK_API_KEY` | firmware, manager | The key the manager sends to control the deck. Make it long and random |
| `DJANGO_SECRET_KEY` | manager | Django's secret key. Long and random |
| `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS` | manager | Debug mode, and the host names the manager answers to |
| `DECK_VAULT_KEY` | manager | The key that encrypts the [Vault](#vault-passwords-admins-only). Leave it blank: the manager makes one on first use and writes it here. Back up `.env`: without this key the vault can't be read |
| `DECK_GEO_STREETS` | manager | `1` (default): the Position log looks up street names at OpenStreetMap Nominatim; `0`: coordinates only |
| `DECK_VAULT_MINUTES` | manager | How long the Vault stays open without use (default 15). Each user can change it in [Profile & settings](#profile--settings) |
| `DECK_PHONE_REMOTE`, `DECK_PHONE_PANEL` | manager | `0` turns off the [phone remote](#phone-remote-web-app), or only the web panel on the phone (both on by default) |

To make a random value, run: `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

- **Firmware:** `tools/pio_dotenv.py` reads `.env` when you build (`pio run`) and passes the values to `src/wifi_config.h`. The build stops with a clear message if `.env` or a required key is missing. After changing a firmware value, flash again.
- **NUI.os:** `server/deckmanager/dotenv.py` loads `.env` at start-up; restart the manager after a change. A new device gets `DECK_API_KEY` and `DECK_HOSTNAME`. An existing device keeps the key and host set in its **Device** tab: keep them the same as the deck's.
- **Changing the API key:** set the new `DECK_API_KEY` in `.env`, flash the deck, then put the same key in the manager's **Device** tab.
- A test (`test_no_secret_in_the_code`) fails if a value from your `.env` ever appears in the code or the docs.

---

## WiFi

1. When it first starts, the deck creates its own WiFi network: `AP_SSID` from `.env` (**`NDeck`** by default), with the password `AP_PASSWORD` from `.env`. The deck also shows that password on its status screen (⚙) while the setup network is on.
2. Join that network from your phone or PC. A setup page opens; if it doesn't, browse to http://192.168.4.1.
3. Pick your home WiFi (it must be 2.4 GHz), enter its password and tap **Save & reboot**.
4. The deck joins your network. It's then reachable at **http://ndeck.local**; its IP is also shown in ⚙ Settings.
5. If it can't reach your WiFi for 20 seconds, the `NDeck` setup network comes back, and the deck looks for its saved networks every 30 seconds.

**Without a phone:** press **Connect the deck here** in NUI.os ([Moving to another WiFi](#moving-to-another-wifi)).

---

## NUI.os

This is a web app for editing pages and buttons, uploading your own icons, and seeing live CPU, memory and storage stats.

**Setup:** see [Getting started](#getting-started). `start_manager.bat` uses `env\` when it exists.

**After moving or renaming the project folder**, delete `env\` and run the [install step](#1-install) again. A virtual environment keeps its old path in its scripts (`pip.exe`, `activate`). The project code, `.env` and `server/db.sqlite3` don't depend on the folder name.

- Open http://127.0.0.1:8000. **Start by choosing a profile.** Each profile has its own pages, keys, theme, clock screen and music settings. The active profile is shown in the top bar, next to the device, and its menu switches between profiles or creates a new one. Keys and Clock screen stay locked until a profile is chosen.
  - Your edits are saved into the active profile when you sync, when you switch profiles, or when you choose **Save now** in that menu.
  - Switching to another profile loads its keys and settings and sends them to the deck.
- **Home**, the welcome page, is where NUI.os opens. It shows every section you can use, as **Grid** (a card each) or **List** (a row each, with what it does in detail and its Alt shortcut). Switch at any time: NUI.os remembers your choice in this browser. Click a section to open it. **Alt+0** comes back to Home. Prompts, Markets and the Vault are listed when you can open them. To open on another tab, choose it in **Profile & settings › Start in**.
- The page (Bootstrap 5.3, dark theme) has these tabs:
  - **Profiles** (first): one card per profile. Click a name or description to edit it. **Use this profile** switches to it; you can also duplicate or delete a profile. A new profile can start from the deck's current keys, start empty, or copy another profile.
  - **Keys:** pages on the left, the deck in the middle, the key editor on the right. Click a key, pick what it does (shortcut, hold, macro, program, media, text, clock screen), then set its look. Drag a key anywhere: onto a free slot to move it, onto another key to swap them (a full page too), or onto a page in the list (its first free slot). Rest on a page in the list, or beside the deck on the left or right, and the preview turns to that page while you drag. The theme, icons-only switch, brightness and **Rotate screen 180°** are under the deck.
  - **Macros:** record and play key sequences (see below).
  - **Profiles:** save the whole setup and switch between setups.
  - **Clock screen:** city, delay and stocks.
  - **Device:** live status, connection settings, the deck's WiFi and maintenance.
- When you have changes that are not on the deck yet, an orange dot appears on **Sync to deck**. Press it to send them.
- Icons can be a Material icon name, or any picture you upload (for example a game sprite). Pillow converts it to 28×28 for the deck.
- **Icon helper:** under the icon field, the editor suggests icons that fit the key. It goes by the shortcut (Ctrl+C gives copy, Win+Shift+S gives screenshot), the media key, the label and sub-label ("Mute" gives a crossed-out mic) and the program or website (Discord gives the Discord logo, even when its target is `Update.exe`). The categories (Media & sound, Stream & record, Apps & web, Edit & text, System, Games & fun, Arrows & keys) let you browse ready-made sets. Click an icon to use it.
- The REST API lives at `/api/` (see [REST API](#rest-api)). The Django admin is at `/admin/`.
- Synced buttons are stored on the deck's flash and replace the built-in ones. Use **Board: use built-in** to go back.
- **The deck locks while nobody is logged in.** Logging in (on the PC or the phone) unlocks it. **Log out and lock the deck** in the account menu signs out every browser and the phone of your account, so the deck locks even if you left another tab open. If another account is still logged in, the deck stays unlocked for it, and the login page says so.
- **Connecting is quick.** When NUI.os starts, when this PC wakes up or gets another address, NUI.os tells the deck at once. A locked deck also asks more than once a second, before its weather and stocks, and shows the keys straight away after a start or a lost connection (the short unlock animation plays only when somebody logs in). When the WiFi drops, the deck joins again within a second or so, and after 8 s it looks for another saved network. `GET /api/info` on the deck says how it went: `deck.boot` (ms from power-on to WiFi, NUI.os and keys), `wifi.drops`, `wifi.drop_reason`, `wifi.back_ms` and `deck.nui_lost`.
- The web page and its API need a login. Other devices on the network reach the endpoints the deck calls (`/api/launch/<id>/`, `/api/board/…`, with the deck's API key), and with a login the [phone remote and the web panel on the phone](#phone-remote-web-app). The Vault, Profile & settings, the admin and the register / forgot-password pages answer only on this PC.
- **Fonts and dialogs:** the panel uses Roboto, served by the manager itself (`static/deck/fonts`, SIL Open Font License), so it looks the same without the internet. Questions such as "Delete this page?" open in the panel's own dialog, translated like the rest of the page, never the browser's.

**Easiest start:** double-click **`start_manager.bat`**. It opens http://127.0.0.1:8000 and listens on the network so the deck can open programs. The first time, Windows asks whether Python may use the network: allow **Private networks**. To start it with Windows, press Win+R, type `shell:startup`, and put a shortcut to `start_manager.bat` in that folder.

### Sync logs
Every call to the deck is logged: each **Sync to deck**, and each key press, page change, brightness change, macro and screen (player, clock, Claude) sent from the web panel or the phone remote. Open the **Logs** tab: each row shows the **action** (with the key, page or value) and the **client** that made the call, **Web panel** (the PC) or **Phone**. Click a row to see every request made to the deck, with its status and how long it took.

The search bar uses the same query syntax as ante's log search. Terms are separated by spaces and must all match; put quotes around a value that has spaces. A word with no field searches the error, warning, address, device name and request paths.

| Query | Finds |
|---|---|
| `error:true` / `error:false` | failed / successful syncs |
| `status:400`, `status:>=400`, `status:none` | the last HTTP status the deck answered; `none` means it never answered |
| `device:cyd`, `host:192.168`, `source:web` | the device, the deck's address, and who started the sync (`web`, `admin` or `api`) |
| `client:phone`, `client:desktop`, `client:none` | the app that called the deck: the phone remote, the web panel on the PC, or nothing (the admin, a script) |
| `action:press` | `sync`, `press`, `page`, `brightness`, `rotate`, `macro`, `player`, `claude`, `idle`, `flash-test`, `reset-network`, `reset-config` |
| `step:/api/icons/prune` | syncs that made this request to the deck |
| `duration:>10000`, `pages:4`, `icons:>40`, `sent:>0` | numbers, compared with `> >= < <= !=` |
| `since:1h` (also `30m`, `2d`, `45s`) | only recent syncs |
| `json.pc_url:192.168`, `json.steps.1.ms:>3000` | any field of the stored result |
| `id:12` | one log |

For example, `error:true since:24h` lists the syncs that failed today. The admin's **Sync logs** search box takes the same queries. The newest 1000 logs are kept.

---

## Phone remote (web app)

Use the deck from your phone on the same WiFi. You get its keys and pages, now playing and brightness.

1. Find this PC's address: run `ipconfig` and look for the *IPv4 Address*, for example `192.168.1.4`.
2. On the phone, open **`http://192.168.1.4:8000/m/`** and log in with your NDeck account. That unlocks the
   deck, like logging in on the PC.
3. Install it: Chrome menu **⋮** → **Add to Home screen**.

What it does:
- **Keys**: tap a key to press it on the deck, with a short vibration and a green or red flash. Swipe left or right
  for the next or previous page. The sync button in the top bar makes the deck follow the page you pick.
- **One screen**: Material Design 3 (light or dark, as the phone is set). The keys grow to fill the space, so there
  is nothing to scroll; in landscape, now playing and brightness sit beside the keys.
- **Now playing**: song, cover, previous / play-pause / next.
- **Brightness** of the deck, and the lock and online status at the top.
- **On the deck**: a tile right of the NDeck logo in the top bar shows which app is in use: a **desktop** (blue) for the web
  panel on the PC, a **phone** (green) for the phone, a **plug** (amber) for both. An app counts while it's open: the phone up to 30 s after you
  leave it, the web panel up to 75 s after you close its tab. It shows at once when an app opens, and goes away
  at the deck's next lock check (every 15 s).
- **In the web panel**: the Device tab's **Status** shows **Phone remote: connected** (green) with the phone's
  address and when it last asked, or **not open** (red), and the address to open on the phone.

**The whole web panel on the phone.** The grid button in the remote's top bar (or `http://192.168.1.4:8000/`)
opens the full panel, laid out for a phone: profiles, keys and the key editor, macros, music, the clock screen,
Claude, wallpapers, the device and the logs.
- The sections sit in a bar at the bottom, under your thumb (swipe it sideways for more); **Sync to deck** floats
  above it. The player stays across the top. Windows such as *Add a page* fill the screen.
- **On the PC only:** the Vault, Profile & settings, the admin, and register / forgot password. The phone's page
  doesn't show them, and the manager refuses them from the network even with a login.
- Every change the page sends carries its CSRF token, so another website open on the phone can't send one.
- *Phone remote* in the account menu goes back to the remote. `DECK_PHONE_PANEL=0` in `.env` keeps only the remote.

Notes:
- The phone talks to the manager, never to the deck, so the deck's API key stays on the PC. From the WiFi, with a
  login, the remote and the web panel answer. The Vault, Profile & settings, the admin and register / forgot
  password stay on the PC. Every change needs the page's CSRF token, and 8 wrong passwords from one address wait
  10 minutes.
- It's plain HTTP on your home WiFi: the password crosses the WiFi unencrypted when you log in (then only the
  session cookie does). Without HTTPS, Chrome adds a home-screen shortcut that opens in a browser tab. For a
  full-screen app while developing, open `chrome://flags/#unsafely-treat-insecure-origin-as-secure` on the
  phone, add `http://192.168.1.4:8000`, restart Chrome, then add it to the home screen again.
- The keys are the ones in the manager: sync after changing them, so the deck has the same.
- `DECK_PHONE_REMOTE=0` in `.env` turns it off. It is never open while the login is off (`DECK_REQUIRE_LOGIN=0`).
- Windows Firewall must let the phone reach port 8000. Allow Python on *private* networks when Windows asks.

## Android app (NUI.os Remote)

A native Android app for the deck, separate from the phone remote above: its own code in `android-remote/`
(React Native with Expo, TypeScript), nothing shared with the `/m/` page. It talks to NUI.os on your PC, never
to the deck.

- **Get it:** every GitHub release from 8.2.0 on carries `NUIos-Remote-<version>.apk` (the **Android app**
  workflow builds it). Open it on the phone and allow installing from your browser or file manager when
  Android asks. A newer APK installs over the old one.
- **Sign in:** NUI.os's address on your network with its port (`192.168.1.10:8000`, the same address as the
  phone remote) and your NUI.os username or email and password. The phone keeps a token, in Android's secure
  storage, never the password.
- **The deck's own screen:** the app shows the same 320 x 240 layout as the device, as large as fits, and
  like the device only in landscape (either way up, never upright): the top bar with its tiles, the 4 x 3 keys in the deck's theme and wallpaper, **Settings** (brightness,
  theme, button labels, Optimize, turn the screen), **Network**, **About NDeck**, **Storage**, the **clock**
  (weather, forecast, stocks, Claude Code, photos, Matrix), the **audio player**, **Claude Code**, the **Monitor** and the
  lock screen. Tap where you would on the deck; swipe turns the page too, and Android's back button goes back.
  A pressed key vibrates, and a green or red ring says if the deck did it.
- **Follow on the deck** (the button beside the screen): pages and views opened here open on the deck too. Off, only
  the phone changes. Settings always change the deck; theme, labels and Optimize sync it, which also sends any
  other key edits not synced yet.
- **Only on the deck:** WiFi setup, Bluetooth pairing and *Reset network* are shown greyed (they could cut the deck
  off), and Markets, Prompt and the Vault's code stay on the deck and the PC. The WiFi's name is not shown.
- **Versions:** the app and NUI.os go together: after updating the app, update NUI.os on the PC as well.
- **Which remote:** the Device tab's *Phone remote* line says which one is in use, with a badge and a tag:
  **V1 · Browser** for the browser remote (`/m/`), **V2 · Android app** for this app (both when both were used
  in the last 10 minutes; a faded one is no longer open). The deck's top bar shows **P** for either.
- **Safe:** the token opens only the remote's API (`/api/remote/`, `/api/nowplaying/`, `/api/app/`), never the
  web panel, the Vault, Profile & settings or Trading. NUI.os keeps only its SHA-256. It doesn't unlock the deck
  (a token lasts until you sign out, and a deck unlocked for months would be no lock): unlock it on NUI.os or
  with the deck's code. **Sign out** in the app ends its token; **Log out** on NUI.os, or *Sign out other
  sessions* in Profile & settings, ends the tokens of that login on every phone. Each sign-in is in the Security
  list as *NUI.os remote app on <phone>*.
- **Build it yourself:** `cd android-remote`, `npm ci`, then `npm run native` (writes `android/`) and build
  with Android Studio or `cd android && ./gradlew assembleRelease`. Needs Node 22+, JDK 17 and the Android SDK.
  `npm run icons` copies the NUI.os logo into `assets/` (run `tools/export_logo.py` first): the icons are not
  kept in git.
- **Signing:** set the repository secrets `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`,
  `ANDROID_KEY_ALIAS` and `ANDROID_KEY_PASSWORD`, and the release APK is signed with your key. Without them
  it keeps React Native's public debug key, which installs and updates but which anyone has.

## Customise in code

The manager is the easy way. To change the **built-in** pages (used until the first sync, and after
**Board: use built-in**):

Edit [src/buttons.h](src/buttons.h) and set each button's label, sub-label, colour and action:

| Action | Example |
|---|---|
| Shortcut | `KEYS(M_CTRL \| M_SHIFT, 'm')` |
| F13–F24 (great for OBS/AutoHotkey) | `KEYS(0, KEY_F13)` |
| Media key | `MEDIA(KEY_MEDIA_VOLUME_UP)` |
| Type text | `TEXT("hello")` |
| PC-only action (companion) | `PC()` |

To add a page, append another `{ "Name", { ...12 buttons... } }` block. Use `EMPTY` for blank slots.

**OBS:** go to Settings → Hotkeys, click a field, then tap a button on the deck. F13–F18 on page 3 work as scene, record, stream and mic keys.

---

## Help center, guided tour and firmware badge

- **Help** (top bar, or press <kbd>?</kbd>) opens the help center. It has short tutorials with pictures of the app: getting started, keys, game pages, macros, music, the clock screen, themes, the device and logs, plus troubleshooting. You can search it. **Show me in the app** in a tutorial runs the part of the tour about that topic.
- **Guided tour:** the first time you open the manager in a browser, a tour starts by itself. It highlights each part of the app in turn: deck, firmware, profile, pages, add page, deck preview, key editor, Sync, then the other tabs. Use <kbd>←</kbd> <kbd>→</kbd> to move and <kbd>Esc</kbd> to skip. Start it again from the help center, or open `http://127.0.0.1:8000/#tour`.
- **Version badge** (top bar, for example `v2.4`): the firmware version the deck runs, read from `/api/info`. It is green when it matches `FW_VERSION` in `src/main.cpp`. It is amber, showing for example `v2.3 → v2.4`, when the deck needs updating (click it → **Update now**), and shows `updating 42%` while an update runs. It is grey when the deck is offline. The deck shows the same green `v2.4` badge at the top right of its status screen (⚙), and in the title of its own web page (http://ndeck.local).
- **Version tracker** (click the version badge): the version on the deck next to the newest in this project, and every release with what it added. Each version is tagged *on your deck*, *ran before* (with the first and last time the manager saw it) or *not flashed yet*. The manager notes the version each time the deck answers, so the history starts from the first time it saw the deck. It is only in the web page, not on the deck.
  - Each release shows its **Features**, **Bug Fixes**, **Performance** and **Breaking changes**, with the part each change touches (`firmware`, `manager`, `ui`…) and links to its commit and pull request. It also has a badge for the kind of release: *major*, *minor* or *patch*. The buttons on top filter by part.
  - The tracker reads [CHANGELOG.md](CHANGELOG.md), which each release writes. Versions are `MAJOR.MINOR.PATCH` ([semantic versioning](https://semver.org)); a deck with older firmware that reports `3.3` counts as `3.3.0`. See [CONTRIBUTING.md](CONTRIBUTING.md#releases-and-versions).
- **README pictures:** they always show the latest release. After each release, `.github/workflows/screens.yml` runs that release's web panel on demo data (a throwaway database and placeholder `.env`), photographs it with `tools/release_screens.py` and attaches `nuios-keys.png`, `nuios-deck.png`, `nuios-music.png` and `nuios-phone.png` to the GitHub release. The README links `releases/latest/download/…`, so no picture is kept in git. To take them again for a release, run **Release screenshots** in GitHub Actions; to look at them first on your PC: `env\Scripts\python tools\release_screens.py shots v8.0.1`. This PC's position never shows in them: the browser that takes them blocks `/api/geo/`.
- **Help pictures:** the pictures are in `server/deck/static/deck/help/`. To take them again after a UI change, start the manager and run `node tools/help_screenshots.js` (needs Node 22+ and Chrome). The script only opens tabs, and it hides the API key and the WiFi name.

---

## Languages (web panel)

The web panel comes in English, Portuguese, Spanish, French, German, Italian, Japanese, Chinese, Russian and Arabic. Pick one with the flag in the top bar, left of **Help**. The choice is kept per browser. The deck's own screens stay in English.

In Arabic the whole panel, the login pages and the remote are laid out right to left (Bootstrap's RTL stylesheet, loaded by `i18n.js`).

Every tab, dialog, help page, the tour, the login pages and the remote are translated, and dates and times follow the chosen language. What you type stays as you wrote it: key labels (also those of the page templates), page and profile names, stock names and music titles.

- **How it works:** the panel is written in English. `server/deck/static/deck/i18n.js` translates the page in the browser, including what the JavaScript draws later, from a phrase file for the chosen language (`static/deck/i18n/<code>.js`). It works the same way as in the partners project.
- **Adding text:** add a row to `server/deck/i18n/sources/*.txt` with English first, then the seven translations:
  ```text
  Pages || Páginas || Páginas || Pages || Seiten || Pagine || ページ || 页面
  ```
  and the same English to the file of the same name in `server/deck/i18n/sources_ru_ar/`, with Russian and Arabic:
  ```text
  Pages || Страницы || الصفحات
  ```
  Values go in as tokens: `Page {1} of {2}: {3}` matches `Page 3 of 7: Media`. Keep a sentence in one text node, or it is translated in pieces.
- Then run `python deck/i18n/build.py` and `python manage.py test deck.tests_i18n` from `server/`. The build lists any phrase that is missing a Russian or Arabic row; the tests fail if a generated file is out of date or a phrase is no longer on the page. Set `NODE` to run the engine tests if `node` isn't on your PATH.

---

## What the deck runs (Device tab)

At the top of **Device**, next to *Status*, a badge names the system NUI.os runs on; point at it for the edition and the
processor. The deck shows the same badge in **Settings > About NDeck** (it comes with the deck's check-in, no sync needed), and
so does the Android app.

At the bottom of **Device**, **What the deck runs** lists every service of the firmware. For each one it shows:
- its name and the firmware function that runs it (for example `weatherTask`, or `runAction → ble.press`);
- its link: WiFi, Bluetooth, USB or the board only;
- what it talks to (this manager, the internet or the paired PC) and when it runs;
- how many times it ran since the deck last restarted, when it last ran, and how that went.

Two cards on top sum it up:
- **WiFi** is used to receive syncs from this manager, for the setup page, ndeck.local, the clock time, weather, stock prices, now playing and album covers, opening programs on the PC, and the player buttons when Bluetooth is down.
- **Bluetooth** is the keyboard link to the paired PC: shortcuts and hold keys, media keys, typed text and macros.

The deck reports the numbers at `GET /api/services` (firmware 2.5+). The names and explanations are in `server/deck/services.py`; the manager adds them with `GET /api/devices/<id>/services/`. The list refreshes every 15 s while the tab is open.

### SD card (TF slot)

The deck finds a microSD card in its TF slot by itself (it looks every 30 s, and says so when one comes or goes). While a card is in, an orange SD tile shows in the deck's top bar; tapping it, or the Storage card of the **About** screen, opens **Storage**: an *Internal* tab (firmware, update space, icons, wallpapers, pages) and an *SD card* tab (used, free, card type, file system), with coloured bars like a phone's storage screen. The **Device** tab of the panel shows the card too, with **Check** and **Format**: formatting erases the card and makes it FAT32 (FAT16 on small cards) with an `NDECK` folder. The deck's `/api/info` reports the card under `sd`.

---

## Game pages, and copying pages between profiles

In **Keys**, the **+** next to *Pages* opens **Add a page**. A page can come from:
- **Game templates**: ready pages with each game's default keys for Tibia, League of Legends, Dota 2, Counter-Strike 2, Valorant, Fortnite, Minecraft, GTA V, Apex Legends, PUBG, World of Warcraft, Overwatch 2, Rocket League, Diablo IV, Path of Exile, Genshin Impact, Team Fortress 2, Escape from Tarkov, Rust, Stardew Valley and Valheim. There is also **Gaming tools**, which works in any game: Xbox Game Bar capture, Discord mute and deafen, the Steam overlay, volume and Task Manager. Colours show what a key does: red for attacks, green for heals, blue for mana or defence, and purple for ultimates. Tibia's F1–F10 keys follow the usual hotkey layout. Change a key in the editor if your own bindings differ. Keys like the scoreboard (Tab) are **hold** keys: they stay down while you touch them.
- **Streaming & media**: YouTube, Twitch, OBS Studio, Discord, Spotify, Netflix, VLC, Microsoft Teams, Google Meet and Audacity. They use each app's own shortcuts. OBS uses F13–F24, which no keyboard has, so they never clash: bind each one in OBS → *Settings* → *Hotkeys* by pressing the deck's key.
- **Work templates**: four pages, for **Windows** or **Linux** (GNOME / Ubuntu). Choose the system at the top; the manager remembers it.
  - **Coding**: VS Code command palette, quick open, terminal, find in files, go to definition, rename, format, run / stop, Git and the sidebar.
  - **Meetings**: Zoom mute, camera, share, raise hand, chat, people, record, full screen and gallery, plus volume and leave. The keys are the same on both systems.
  - **Desktop**: show desktop, task view or overview, snap windows, the file manager, screenshots, the clipboard (Windows), the terminal (Linux), virtual desktops or workspaces, lock, and Task Manager or close window.
  - **Office & web**: copy, paste, cut, undo, redo (Ctrl+Y on Windows, Ctrl+Shift+Z on Linux), select all, find, save, and browser tabs: new, close and reopen. The last key is the emoji panel on Windows and print on Linux.

  The work pages use only letters, F-keys and named keys, so they work on any keyboard layout (symbol keys such as ` / \ sit elsewhere on ABNT2 and others).
- **From a profile**: choose a profile, then one of its pages. For the profile in use, you get its current, unsaved pages.
- **Paste**: a page you copied, or the JSON of a page someone shared with you.
- **Blank**: an empty page.

To copy a page, select it and press **Copy** under the page tools. Switch to another profile, then press **Paste**, or use the *Paste* tab of Add a page. The copy is kept in this browser and also put on the system clipboard, so you can share it as text. Pasting keeps the keys, colours, icons and pictures. A picture file shared by several pages is deleted only when no page or profile uses it any more.

The deck holds at most **10 pages**, because every page sits in one block of its RAM next to Bluetooth and WiFi. API: `GET /api/page-templates/`, `GET /api/profiles/<id>/pages/`, `GET /api/pages/<id>/export/`, `POST /api/devices/<id>/add-page/` with `{"source": "template"|"profile"|"clipboard"|"blank", ...}`.

## Store (add-ons)

The **Store** tab lists add-ons for the deck: ready-made pages of keys, with the macros they play, for apps like Microsoft Teams, Google Meet, Discord, Photoshop, Excel and the browser.

- **Install** adds an add-on's pages to the deck you are editing (and its macros to Macros). Then press **Sync to deck**.
- **Update** shows when the Store has a newer version: its pages are replaced where they were.
- **Remove** takes its pages off the deck, and its macros too, unless a key of yours uses one.
- Search, or filter by category or by what you installed. Each card previews the add-on's pages.

The catalog is `store/catalog.json` in this repository. NUI.os reads it from GitHub, so new add-ons show without updating NUI.os, and it falls back to the copy on your PC when GitHub can't be reached. Add-ons are **data only**: pages, keys and macros. An add-on can't hold keys that open programs, files or websites, and NUI.os checks every add-on again before it lists or installs it. To write one, see [store/README.md](store/README.md).

<!-- store-catalog: written by tools/store_build.py -->
**Catalog version 1.0.0** · 7 add-ons

| Add-on | Version | Category |
| --- | --- | --- |
| Browser power keys | 1.0.0 | browser |
| Discord | 1.0.0 | chat |
| Excel | 1.0.0 | office |
| Google Meet | 1.0.0 | meetings |
| Microsoft Teams | 1.0.0 | meetings |
| Photoshop | 1.0.0 | creative |
| Text editing | 1.0.0 | writing |
<!-- /store-catalog -->

API: `GET /api/store/?device=<id>` (`&refresh=1` asks GitHub again), `POST /api/store/install/` and `POST /api/store/remove/` with `{device, id}`.

## Monitor (this PC and the deck)

The **Monitor** tab (System) shows this PC and the deck linked to it, live. Choose **All**, **This PC** or **NDeck** to see one of them. The deck shows the same gauges, indicators and charts:

- **Gauges:** this PC's CPU, memory, disk and battery; the deck's memory, WiFi quality, chip temperature and flash storage in use. Each has its state (Normal, High, Very high…).
- **Indicators:** this PC's name and system, uptime, battery (Plugged in, OK, Low, Very low) and processes; the deck online or not, its WiFi signal, Bluetooth, chip temperature, uptime and firmware.
- **Charts** over 5 min, 30 min or 1 h: CPU and memory, network download and upload, the deck's memory and WiFi signal. Point at a chart to read the values at that moment, or open **Table** under it.
- **Show on the deck** opens the deck's Monitor view. A key can open it too: choose **Monitor** as its action.

On the deck, the buttons under the header choose the source (**PC**, **DECK**) and the time (**5m**, **30m**, **1h**). Each source has its four gauges, its indicators and the tab's two charts for it, one at a time: **tap the
chart** for the other one (the two dots beside its title say which).

- **PC:** CPU, memory, disk and battery; its name and system, uptime, battery and processes; the charts *CPU and
  memory* (%) and *Network* (download and upload, KB/s).
- **DECK:** memory, WiFi quality, chip temperature and flash; online, WiFi dBm, Bluetooth, chip, uptime and firmware;
  the charts *Memory in use* (%) and *WiFi signal* (dBm).

Like the tab's, each chart has its legend, its scale (the network's grows with the traffic), the times under it,
and its last values written at the lines' ends; a line breaks where nothing came for more than 45 seconds. The
Android app shows the same charts.

It refreshes every 3 seconds. Each part is drawn off screen and shown in one go, so the screen doesn't blink. Tap the header to go back.

Where the numbers come from:

- **This PC:** NUI.os reads them every 3 seconds with [psutil](https://pypi.org/project/psutil/).
- **The deck:** it adds its memory, WiFi signal, uptime, chip temperature, flash in use and Bluetooth state to the lock check it already makes, and to each refresh while its Monitor view is open.

Nothing is saved: the history is kept in memory for an hour, and starts again when NUI.os restarts.

---

## Weather (up to 5 cities)

The **Weather** tab (System) shows the weather of **up to 5 cities**. The first is the deck's city (set in [Clock screen](#clock--weather-screen)); **Add a city** searches any other place and keeps it in this browser. The × on a card removes it.

- **Each city's card:** the weather now, its icon and its name, today's high and low, and the time there. Click a card to see its details.
- **Now:** the temperature and what it feels like, humidity and dew point, wind with its direction and gusts, the UV index (Low to Extreme, with an icon and a word), pressure, visibility, cloud cover, rain now and today, sunrise, sunset, the hours of daylight, and the air quality (European index, PM2.5 and PM10).
- **The next 24 hours:** an icon and temperature every 3 hours, then two charts, the temperature and the chance of rain, each with its own axis. Hover an hour on either one to see what it feels like, the rain, wind, UV and humidity.
- **10 days:** each day's icon, chance of rain, and low and high on a bar on one scale for all ten days. Click a day to see its hours and its details (feels like, rain, wind, UV, sunrise and sunset); **Back to now** returns.
- **°C, km/h or °F, mph:** the deck's setting by default; the buttons change it for this tab. **Show on the deck** opens the deck's clock and weather screen.

The forecast and the air come from [Open-Meteo](https://open-meteo.com/) (free, no API key), through NUI.os, which keeps each city's answer for 10 minutes. Only the city's coordinates are sent. All times are the city's own.

---

## Macros (record and play)

1. Open the **Macros** tab and press the red **record** button. Type your sequence; key downs, key ups and the time between them are all captured. Press the red button again to stop.
2. Edit the steps: change a delay, reorder or remove steps, or add a key press, delay, text or media key by hand. **Merge into presses** turns each key down + key up pair into a single press.
3. Under **Playback**, choose what a touch of its key does, then **Save**:
   - **Play once**: the whole macro, once. Touch the key again while it plays to stop it.
   - **Repeat a number of times**: the whole macro, the number of **Times** set (up to 50).
   - **Toggle**: one touch starts it, and it loops until you touch the key again.
   - **While the key is held**: it loops while your finger is on the key and stops when you lift it.
   - **Sequence**: each touch plays only the next step, then the macro waits for the next touch. Delays are skipped.
   - **Delays**: play them as recorded, put a fixed pause between steps, or remove them to run as fast as possible.
4. **Play on the PC** tests it right away: the deck types it over Bluetooth into the window in front. A 3 or 5 second countdown gives you time to switch to that window.
5. To put the macro on a key, go to **Keys**, click a key, choose **Macro** and pick it. Press **Sync to deck**.

While a macro runs, its key shows as **on**: a light background tinted with the key's own colour, with a red ring around it (black on the e-ink theme). A solid red neon tile with a white **M** pulses in the top bar, right of the NDeck logo and the app tile (desktop / phone / plug): its red and its glow breathe every 1.2 s (black with a white M on the E-ink theme). When the macro stops, the key gets its normal look back and the **M** disappears. A macro too short to see keeps its key lit for 0.4 s.

Notes:
- The browser can't capture keys that Windows keeps for itself (for example Win+L or Ctrl+Alt+Del).
- A macro can have up to 400 key events.
- Macros are also listed in the admin.

---

## Button themes

Choose a theme under the deck preview in **Keys** and press **Sync to deck**. On the board, open ⚙ Settings and tap **Theme: …** in the top bar to try the next one.

| Theme | Look |
|---|---|
| **Classic** | Solid colour key with a 3D shadow |
| **Neon** | Black key with a glowing outline and a soft halo; the icon and text are in the button colour |
| **Glossy** | Light-to-dark gradient with a shine line on top |
| **Light** | White card with a coloured bottom strip and a coloured icon, on a light grey page |
| **E-ink** | Black and white only, like a paper screen. Each key is white with a black border, icon and text. A touched key turns black. The top bar is white, and your own pictures are shown in grey. Button colours are not used. |
| **HD** | The sharpest look the screen can give. Keys have anti-aliased rounded corners and a vivid gradient (the colour is made 25% richer and kept readable), with a sheen on top and a soft glow in the key's colour underneath. Labels use smooth Noto Sans, and a touched key sinks 2px. The page is dark slate, and the top bar has a fine line under it. |

Every theme is drawn smoothly. Key corners, shadows, rings and shine lines, the top bar's tiles, glyphs, arrows and page dots, and the NDeck logo are all anti-aliased: each edge pixel is blended by how much of it the shape covers. Labels use smooth Noto Sans in every theme. Nothing is cleared before it is drawn. Each key is put together off screen (in an 11 KB canvas) and sent in one go, and the bar sends each pixel once. So the screen never blinks during a sync, a key press or a change in the bar.

The deck's fonts (keys, bar and every screen) are made by `tools/make_vlw.py` from Noto Sans (SIL Open Font License, free to embed) into `src/fonts_hd.h`, about 83 KB of flash: the old bitmap fonts are replaced by them on every screen, and the clock's time uses 64 px digits. Run it again to change the sizes or weights.

All colours are worked out in the screen's own RGB565 format, so the preview matches the board. Each theme keeps text readable: dark text on light colours, white text on dark ones. Dark colours are brightened where they would vanish on black (Neon), and light colours are deepened where they would vanish on white (Light).

---

## The NDeck logo (PNG, .ico)

`tools/export_logo.py` draws the logo from its shapes (the same as `ndeck.svg` and the deck's own logo) into
`server/deck/static/deck/logo/`: `ndeck-16.png` … `ndeck-1024.png` with transparent corners, a maskable 512 px version
for Android, and `ndeck.ico` (16 to 256 px) for a Windows shortcut. Use them for a deck key (upload the PNG as the
key's picture), a desktop shortcut to the panel, or anywhere else. The files are not in the repository
(`.gitignore`): the manager draws the same logo on request, at `/logo/ndeck-<size>.png` (16 … 1024),
`/logo/ndeck-maskable-512.png` and `/favicon.ico`, for the web panel's tab icon, the iPhone home-screen icon and its
app manifest (Chrome / Edge **Install** or **Create shortcut**).

---

## Icons only (hide the text)

- **All buttons:** tick **Icons only** at the top of the manager, then press **Sync to board**. You can also switch it **on the board**: open ⚙ Settings and flip the **Button labels** switch. The last change wins, whether you made it on the board or by syncing.
- **One button:** in the button editor, tick **hide the text on this button (icon only)**.
- With the text hidden, the icon is drawn twice as big. A button without an icon keeps its text.

---

## Optimize (faster syncs)

Optimize makes syncs smaller and faster. It has a panel under **Pages** in the **Keys** tab, and a switch on the deck (**Settings → Optimize**).

1. **Choose the pages first.** Add up to **4** pages to the Optimize list. Use ↑ ↓ to set their order on the deck and ✕ to remove one. Optimize can't be turned on while the list is empty. The list can't lose its last page while Optimize is on.
2. **Turn Optimize on**, then press **Sync to deck**. On the deck, the switch saves the setting in the manager, and the manager syncs the deck at once.

**With Optimize on:**
- **Pages:** the deck gets only the chosen pages, in the list's order. The other pages stay in the manager, faded in the page list. Key presses and page changes from the web panel or the phone go to the right page on the deck. The phone shows only the deck's pages.
- **Theme:** E-ink only, the cheapest to draw. The theme buttons are locked, and the deck's Theme row says so.
- **Compact config:** every key field the deck already defaults is left out, and so are the empty keys at the end of a page.
- **Icons:** all new icons go in **one** upload (`POST /api/icons/bundle` on the deck), packed with PackBits. Most of an icon is see-through, so it packs to about half its size or less. The deck unpacks icons as they arrive, so the files on its flash are the same as before. Firmware older than 3.8 gets the icons one by one, as before.
- **Unchanged config:** the deck reports the hash of the config it holds. If nothing changed and no icon is new, the config is not sent again.
- **The bar:** a pink neon **P** tile, left of the moon, shows that Optimize is on. It's an exclusive badge: its colours are fixed and stay the same on every theme.
- **Logs:** the Logs tab shows what Optimize did: `json.optimize.icons_bundled`, `json.optimize.config_skipped`, `json.optimize.config_bytes`.

The list is a small REST API: `GET /api/optimize-pages/?device=<id>`, `POST {"page": <id>}`, `PATCH {"order": n}` or `{"page": <id>}`, `DELETE`.

---

## Vault (passwords, admins only)

The **Vault** tab keeps logins, passwords, payment cards, WiFi networks, servers and secure notes. It's a premium feature, limited to **admins** for now (users with *staff status*; the first account made is one). Other users don't see the tab.

**Opening it:**
1. **The deck must be plugged in.** The tab shows only while the deck is online, and the Vault closes as soon as the deck goes offline.
2. **You are logged in** to the web panel, which also unlocks the deck.
3. **2FA with the deck, either way.** A random 6-digit code, valid for 5 minutes and 5 tries, opens the Vault for the login that asked:
   - **Code on the deck:** the deck shows the code in the lock screen's style (green shield, "NDeck Vault", the code card with a countdown). Type it in the Vault tab; it opens at the 6th digit. This code goes only to the deck, with its lock check: the web panel never receives it.
   - **Code on this PC:** the Vault tab shows the code, and the deck opens a **numeric keypad** by itself. Type the 6 digits on the deck; it sends them to the manager at the 6th digit (or **OK**). The tab notices within 2 seconds and opens. **New code** in the tab opens the keypad again.
   - The arrow in the deck screen's app bar hides it (a tap anywhere hides the code screen). The code still works until it expires.

The same code opens **Markets** (Trading) and **Prompts** too: the three premium tools open and lock together. The Vault then stays open for this login until it sits unused for `DECK_VAULT_MINUTES` (15 by default), until you click **Lock** in any of the three or log out, or until the deck goes offline.

**Entries** have a kind (login, payment card, WiFi, server, secure note, other), a title, username, password, address, folder, notes, any number of extra fields (each can be hidden like a password) and a favourite star.
- Search them, filter them by kind, and copy a username or password in one click.
- The password generator makes 20 random characters with letters, digits and symbols. A meter shows how strong a password is.
- The list never carries passwords or hidden fields: they are fetched only when you open or copy an entry.
- Each admin sees only their own entries.

**On the deck:** an open Vault shows nothing on the deck's top bar or clock screen; the deck shows only the code and keypad screens above.

**Security:**
- Everything you type into an entry is encrypted with Fernet (AES-128 + HMAC-SHA256) using `DECK_VAULT_KEY` from `.env`. Only the kind, the star and the dates are stored as plain text. Without the key, the database is unreadable.
- The Vault answers only on this PC (never from the network), only to the web panel's own page (another website can't call it), and nothing it sends is cached.
- **Back up `.env`.** If the key is lost or changed, the entries can't be read.

The API: `GET /api/vault/` (state), `POST /api/vault/code/ {"via": "deck" | "pc"}`, `POST /api/vault/unlock/ {"code"}`, `POST /api/board/vault/?code=` (the deck's keypad, with its API key), `POST /api/vault/lock/`, `GET|POST /api/vault/entries/`, `GET|PUT|PATCH|DELETE /api/vault/entries/<id>/`.

### Vault Launch (open a site and log in)

Like a password manager's quick access: **Launch** (the rocket next to an entry's address, or on its row) opens the
site in your default browser on this PC, waits for the page, then types the **username**, **Tab**, the **password**
and **Enter** for you.

- Click nothing for a few seconds: the manager types into the window in front. It types only into a browser
  (Chrome, Edge, Firefox, Brave, Opera, Vivaldi…) and never into the NDeck panel itself. If no browser page comes to
  the front, it types nothing and says so.
- The page must open with the cursor in the username box, as most login pages do. If a site asks for the username
  and the password on two pages, Launch fills the first one only.
- Only `http://` and `https://` addresses can be launched. Windows only (it uses Windows' keyboard input, so the
  keyboard layout doesn't matter). It can't type into a window run as administrator.
- How long it waits for the page (2 to 15 s, 4 by default) and whether it presses **Enter** are in
  [Profile & settings](#profile--settings) → Security.

API: `POST /api/vault/entries/<id>/launch/ {"submit", "delay"}` → `{"job"}`, then `GET /api/vault/launch/<job>/`.

---

## Profile & settings

The account menu (your initial, top right) → **Profile & settings**. Your choices are kept on the manager, so they
follow you to every browser you log in from (on this PC).

- **Account:** username, email, a profile photo (JPG, PNG, WebP or GIF up to 8 MB, cropped to a 256 px square and
  kept in the database; it replaces your initial on the avatar everywhere), avatar colour, and change password (the other browsers and the phone must log in
  again; this one stays in).
- **Preferences:** the panel's language, the tab it opens on, 24-hour or 12-hour time, and the password generator's
  starting length.
- **Security:** how long the Vault stays open without use (or the manager's default), Vault Launch's wait and
  Enter, other signed-in sessions with **Sign out other sessions**, and the last 10 logins (when, where from, which
  browser; the manager keeps 20).
- **Notifications:** errors always show; choose whether "sync done", "the deck went offline / is back" and
  "firmware updated" pop up.

API (this PC, `X-NDeck-Panel: 1`): `GET|PATCH /api/me/`, `POST /api/me/password/ {"current", "new"}`,
`POST /api/me/sign-out-others/`, `POST|DELETE /api/me/photo/` (multipart `photo`) and `GET /api/me/photo.jpg` (your own photo).

---

## Wallpaper presets

In **Wallpapers**, the **Presets** tile opens ready pictures, drawn by the manager at the deck's size: dandelion,
roses, sky, mountains, snow, bubbles, aurora, ocean, starry night, forest and sunset, five gradients and nine solid
colours. Click one to add it to your wallpapers; then format it and choose where the deck shows it (keys, clock
screen), like a picture you upload.

API: `GET /api/wallpaper-presets/`, `GET /api/wallpaper-presets/<id>.png`, `POST /api/wallpaper-presets/<id>/add/`.

---

## Open programs on your PC (VS Code, Discord, Steam…)

1. Start the manager with `start_manager.bat`.
2. Click a slot. Set **Action** to **Open a program / file / website on the PC**.
3. Type in the search box (`code`, `discord`, `steam`…) and click the program. The manager lists everything in your Start menu, Store apps, and your installed Steam games. Click **Rescan** after you install something new.
   - Tick **use the program's icon on the button** to use the program's own icon.
   - Instead of picking from the list, you can type any target: an `.exe`, a shortcut, a file, a folder, `https://…` or `steam://rungameid/<id>`. You can also add arguments.
4. Press **Save**, then **Sync to board**. Pressing the button on the deck now opens the program. **Open now** in the editor tries it right away on the PC.

To change what a key does, click the key, change the program or the action, and press **Save** and then **Sync to board**.

How it works: the deck sends the button's id over WiFi to the manager (`http://<this PC>:8000`, detected when you sync), and the manager opens the program. If the deck shows *"PC not reachable"*, check that the manager is running from `start_manager.bat` and that the firewall allows it. If your PC's IP address changes, sync again. You can also fix the address in **Device settings → Opening programs**.

---

## Clock & weather screen

Tap the **moon** in the top bar to show it right away, or put a key with the **Sleep** action anywhere on a page (`SLEEP()` in `buttons.h`). Otherwise, after **5 minutes** without a touch, the deck shows the time, the date, the current weather (temperature, feels-like, humidity, wind) and a 4-day forecast. Tap anywhere to go back to the buttons.
- Set it up in **Device settings → Idle screen**: type your **city** (for example `Bolzano` or `Paris, France`), choose the delay (`0` turns it off and brings back the old 1-minute dimming), and choose °C or °F. Then press **Sync to board**.
- The deck downloads the weather itself from [Open-Meteo](https://open-meteo.com) every 15 minutes, which needs no API key and no PC. It gets the time from the internet (NTP), with your city's time zone.
- To look at it right away, press **Show clock screen** under *Board status*.

### Stock prices
Choose up to **3 stocks** in **Device settings → Stocks on the clock screen**, using Yahoo Finance symbols such as `AAPL, MSFT, PETR4.SA` or `BTC-USD`. Then pick the chart span (1 day, 5 days, 1 month, 6 months or 1 year) and press **Sync to board**. You can also set them in the admin, on the Device or in a Profile.

The bottom row of the clock screen switches every 10 seconds between the 4-day forecast and one card per stock. Each card shows the symbol, the change in % (green when up, red when down), the price and a line chart. The dotted line in the chart marks the previous close (1 day) or the start of the span. If no city is set, the stocks stay on screen all the time.

The deck can't use HTTPS, so **NUI.os on your PC gets the prices** and passes them on. It refreshes them every 5 minutes. **Keep `start_manager.bat` running.** If the manager is not running, the card says *NUI.os not reachable*.

### Position and minimap
With **Show this PC's latitude and longitude and a minimap on the clock screen** on (the **Position** panel of the **Clock screen** tab, on at first), the clock screen shows this PC's coordinates under the date, in place of the city, and a 72 x 64 minimap in the weather card with a red dot where the PC is (and a blue ring for how sure Windows is).

- The position comes from **Windows Location**: Wi-Fi based, usually within tens of metres. The manager reads it every 2 minutes; it must be on in Windows Settings > Privacy > Location. **Read it now** reads it at once, and the panel shows it with a bigger map.
- The deck hears the position in its lock check (every 15 s, at once when it moves more than 25 m) and downloads a new minimap only when it moves.
- The map is made of **OpenStreetMap** tiles (map data © OpenStreetMap contributors), downloaded by the manager and kept for a week in `server/map_cache/`. OpenStreetMap sees which area is asked for, never who asks. The weather still uses the city you chose.
- **Position log:** each reading (every 2 minutes) is kept for 30 days with its coordinates, accuracy and the street nearby. See it in the **Logs** tab > **Position log**: only in NUI.os on this PC, for admins (not on the phone remote, not on the deck). Copy a position or open it on OpenStreetMap; the bin empties the log. The street comes from **OpenStreetMap Nominatim**, which receives the coordinates, asked only after a move of more than 25 m; `DECK_GEO_STREETS=0` in `.env` keeps coordinates only.

### Photos on the standby screen
In the **Clock screen** tab, **Photos on the standby screen** is a photo library: press **Add photos** (several at once) or drop them there, then **Sync to deck**. The deck shows them full screen when nobody uses it, with the time and the date in a corner; a tap brings the keys back.

- **Show photos**: **In turn with the clock** (one photo after the last card, before the Matrix, then the clock is back) or **Photos only**. Each photo stays for 10 s to 10 min.
- **Transition**: how one photo turns into the next. **None**, **Fade through black**, **Crossfade**, **Slide**, **Wipe**, **Split**, **Box**, **Blinds**, **Checkerboard**, **Dissolve** or **Random** (another one each time). **Preview** plays it with your own photos. The deck has no memory for a second picture (150 KB), so before a change it unpacks the next photo into a copy of a quarter of that size and plays the effect from it; the photo in full quality follows at once. It fades with the backlight and slides with the display's own scrolling.
- Under each photo: its place in the order, whether the deck shows it, how it fits (**Fill** or **Fit** with bars), which part is kept when it is cropped, and delete. These apply at once; the deck gets them with the next sync.
- **They fit in the deck's memory.** The originals stay on this PC. The deck gets a 320 x 240 JPEG of each, at most 20 KB (a raw picture takes 150 KB of its 896 KB of storage), and up to 12 of them. The ESP32 decodes them with the JPEG decoder in its ROM.
- Icons and wallpapers come first: the panel says how much room is left, and marks the photos that don't fit. When the deck needs the space for something else, it gives up photos and downloads them again when there is room. Turning photos off deletes them from the deck.
- The copies carry no EXIF data: where and when a photo was taken stays on the PC.

### Matrix screen saver
Choose how long the **Matrix** screen saver runs in the **Clock screen** tab (Claude Code usage panel): **30 s**, **1 min**, **3 min** or **Disabled**. Press **Save**, then **Sync to deck**. On the clock screen, after the last card (Claude Code, if it is on), green characters rain down over the whole screen for that long, then the clock and cards come back. (A deck with firmware older than 5.5 runs it for 20 s.) Each column has its own speed and trail, a white-green head that fades to dark green, and characters that flicker. A tap brings the deck back, as on the clock screen. Turn it off to keep the clock view all the time.

### Claude Code usage
Turn on **Claude Code usage** in the **Clock screen** tab, press **Save**, then **Sync to deck**. A card joins the bottom row of the clock screen, in turn with the forecast, stocks and music:

- **5H BLOCK:** tokens in the current 5-hour block, when it resets, and a bar showing how much of the block has gone. The time left and the main model are at the top right.
- **TODAY:** tokens since midnight and the number of replies.
- **OUTPUT:** output tokens today and the number of sessions.

Token counts include cache reads and writes, as the API reports them. A block starts at the hour of the first reply after a 5-hour pause. The tab shows the same numbers as a preview.

### Claude view (deck) and Claude tab (manager)
A full-screen Claude Code view on the deck. Open it with a key with the **Claude Code** action (Keys tab), or with **Show on the deck** in the manager's **Claude** tab. Tap **< NDeck** to go back; a tap anywhere else refreshes it. While it shows, it refreshes every 30 s and stays on screen (no clock screen, no auto player). A refresh is put together off screen, so nothing blinks, and if NUI.os misses a request the last numbers stay for 3 minutes.

- **Top bar:** the model of the last reply, as a coloured badge (Opus orange, Sonnet blue, Haiku green, Fable purple).
- **Today / This week / This month:** the tokens used, with ▲ / ▼ and the % change against the same point of the previous period (today until now vs yesterday until the same time, and so on). Above 1000 % the change shows as ×. If there is no earlier data, the tile says so.
- **Gauges:** the 5-hour block, the day and the 7-day window. The ring counts down to the real reset time, which is shown under the gauge with the time left. The tokens are in the middle. A gauge turns red when that window is above your busiest one.
- **Plan:** one tag at the bottom, for example `● Pro · paid until 28 Dec`. The dot is green when Claude Code is signed in. Claude Code only stores the day the subscription started, so "paid until" is the next monthly renewal counted from that day (a monthly plan is assumed). In the manager, hover the tag for the billing and extra-usage details.

The **Claude** tab in the manager shows the same numbers, plus tokens per day and every model used in the last 30 days, with its tokens and share (point at one for its output and replies). It has the clock-card switch and **Show on the deck**.

The gauges compare with **your own** busiest block, day and week. They are not your plan's real limits: only Anthropic has those, and the manager asks nothing from anyone.

**Privacy:** the manager reads Claude Code's logs on this PC (`~/.claude/projects`, or `CLAUDE_CONFIG_DIR`). It sends only the totals to the deck over your network, and nothing goes anywhere else. The deck fetches them every minute while the clock screen shows (`/api/board/claude/`, with the API key). If Claude Code isn't installed on the PC, the card says *Claude Code not found on the PC*.

---

## Audio player (Spotify, Deezer, Apple Music, any player)

The deck shows what plays on your PC: the cover, song, artist, album and progress. It works with any player that Windows shows in its volume pop-up: Spotify, Deezer, Apple Music, iTunes, TIDAL, VLC, or YouTube and SoundCloud in a browser. NUI.os reads this from Windows and passes it to the deck, so **keep `start_manager.bat` running**.

- **On the deck:** add a key with the **Audio player** action (`PLAYER()` in `buttons.h`). The player has buttons for previous, play/pause, next and volume. They send Bluetooth media keys, so they work with any player. Without Bluetooth, play/pause, next and previous go through the manager. Tap **< Deck** to go back.
- **By itself:** when music plays and nobody has touched the deck for **4 minutes**, the player takes the screen, also over the clock screen. When nothing plays (stopped, paused, or the PC is off) and nobody has touched the player for 20 seconds, the clock & weather screen comes back. This also happens when you opened the player with a key. Change the delay in **Music → Open the player by itself**; `0` turns it off.
- **Clock screen:** while music plays, the bottom row also shows the song, in turn with the forecast and stocks. Turn this off in the **Music** tab.
- **Web page:** the **Music** tab is a full player. It has the cover, a progress bar you can click to jump in the song, shuffle, repeat, previous/play/next and the PC's volume. Keyboard: space to play/pause, ← → to go 10 s back/forward. A mini player in the top bar keeps the controls on every tab.

- **Sync tile:** while a sync arrives (from the web panel, the phone or the API), a **yellow tile with a black sync icon** shows in the deck's top bar, right of the app tile (right of the **M** while a macro plays). It goes as soon as the new pages are in, or 8 s after the last sync request. The web panel's preview shows it while its own sync runs.
- **Music badge:** while any of these players is playing, a **purple neon note** shows in the deck's top bar, left of the other badges (the pink **P**), in the same style. Paused music doesn't count. The manager checks every 2 s and tells the deck at once, so the note comes and goes within about 2 s. With many pages, an SD card in and Optimize on there may be no room left in the bar: then the note is left out.

- **Source badge:** the player's header shows where the music comes from: a 20 × 20 tile in the source's colour with its mark, like the other tiles of the top bar, and its name. Spotify, YouTube, VLC, Deezer, Apple Music, TIDAL, SoundCloud, Amazon Music, Twitch, Netflix, a browser, the Windows Media Player, or a music note for any other player. A browser tab playing YouTube, Spotify, Deezer or SoundCloud gets that site's badge (from the browser's window title, for example "YouTube - Brave").
- **VLC:** VLC 3 doesn't tell Windows what it plays, so the manager reads its window title (the file or stream name) and its audio session (playing = it made a sound in the last 5 s). There is no cover or progress; the deck's play/pause, next and previous press the keyboard's media keys. When another player is playing, that one is shown.

The deck's fonts have no accents, so "Beyoncé" is shown as "Beyonce". Titles in non-Latin scripts (for example Japanese) show as "?".

---

## Markets (charts, live prices, signals and a trading simulator)

The web panel's **Markets** tab (under *Tools*) is a chart window in the style of MetaTrader 4/5, for any Yahoo Finance symbol: stocks (`NVDA`, `PETR4.SA`), indexes (`^GSPC`), currencies (`EURUSD=X`), commodities (`GC=F`) and crypto (`BTC-USD`). It fills the window: the top bar with the sections hides while Markets is open, and **Back** at the top left brings it back, on the tab you came from.

**Trading lock (premium, like the Vault).** Markets is for admins, on this PC only. It opens with a 6-digit code, either way: **Code on the deck** (the deck shows *Trading code for …*, type it in the panel) or **Code on this PC** (type it on the deck's keypad, which opens by itself and says *Trading open*). The deck must be online. **One code opens all three premium tools:** the Vault, Trading and Prompts open together, whichever tab asked for the code, and share one timer. They close together after the Vault's idle minutes without use, with **Lock**, at logout, or when the deck goes offline; until then the candles and Market Watch answer `423`.

- **Market Watch** (left): last price and change since yesterday's close, refreshed every 4 s; a price that moves flashes green or red. Search to add any Yahoo Finance symbol, or **All symbols** (the grid button) to browse about 650 checked ones: **Stocks** by market and sector (US, Brazil, Canada, UK, Germany, France, the Netherlands, Switzerland and the Nordics, Italy and Spain, Japan, China and Hong Kong, Taiwan, Korea and India, Australia and Latin America), **ETFs & indexes**, **Currencies & commodities** and **Crypto by network** (layer 1 coins, Ethereum ERC-20 tokens, Ethereum layer 2s, Solana SPL, BNB Chain BEP-20, Cosmos and Polkadot, Avalanche, TRON and TON, stablecoins, meme coins). Filter by symbol or name; click a symbol to chart it, + to add it. Market Watch holds 40 symbols; click one to chart it, hover a row to remove it. It starts with the deck's clock-screen stocks. The deck's stock picker uses the same list.
- **Chart** (middle): timeframes **M1, M5, M15, M30, H1, H4, D1, W1, MN**, more in the clock menu (M2, M3, M10, M45, H2, H3, H6, H12, D2, W2), or **your own**: M, H, D or W and a number (M3, H2, D2…), built from the smaller bars Yahoo gives (the shortest is a minute: Yahoo has no seconds). Under the chart, **1D 5D 1M 3M 6M YTD 1Y 5Y All** show that much history on a fitting timeframe. **18 chart types** in the type menu: bars, candles, hollow candles, volume candles (each as wide as its volume), Heikin-Ashi; line, line with markers, step line, area, HLC area, baseline, columns, high-low; and with no time axis, a box each time the price moves: **Renko**, **line break** (3 lines), **Kagi**, **point & figure** (3-box reversal) and **range** bars. Their box is a round number near the average range of 14 bars; the legend shows it. On the types with no time axis the indicators, the range tools, the replay and the drawings (but levels) are off. The last bars refresh every 2 s while the tab is open, so the forming candle moves with the price. Indicators to switch on and off: SMA 20, SMA 50, EMA 9 / 21, Bollinger bands (20, 2), volume, RSI (14) and MACD (12, 26, 9) in their own panes, and **cross signals**: Buy / Sell arrows where SMA 20 crosses SMA 50. Hover an indicator's button for a card that says what it is, how to read it, a tip and links to learn more (Investopedia, Wikipedia). **Click a candle** for its details: open, high, low and close, its change, range, body and wicks, its volume against the 20-bar average, RSI, SMA 20 / 50 and EMA 9 / 21 on that bar, what came next and that day's market and news. **Drag the line above the trade panel** to make the panel taller or shorter: the chart takes the rest (it keeps at least 180 px), the height is remembered, and a double-click on the line brings the panel back to its size. Times are the PC's local time.
- **Signal** (right): eight classic indicators vote on the last bar (SMA 20/50, EMA 9/21, SMA 200, RSI, MACD, Bollinger, Stochastic, Momentum); the balance gives **Strong buy, Buy, Neutral, Sell or Strong sell**, with each vote and why. It is a technical rating, **not financial advice**.
- **Data window** (right): date, opening, high, low, closing, volume and change of the bar under the cursor.
- **The chart changes in place.** A timeframe, chart type or indicator changes only what it must: the old chart stays (with a small *Loading…*) until the new bars arrive, then the series draws itself in from left to right. Live prices **move**: the forming candle glides to its new values, a new bar grows from its opening price, and a pulsing dot (green up, red down) marks the last price.

**Simulation tools** (the row under the indicators; results in the *Analysis* tab of the terminal under the chart):
- **Select a range**: drag across the chart. You get from / to, bars, opening and closing, change, high, low, high-to-low, volatility per bar, the biggest drop, up / down bars and average volume.
- **Compare two ranges**: drag range A, then range B. Their numbers side by side, both lines indexed to 100 at their start, and how alike their shapes are (correlation).
- **Find similar shapes**: drag across a stretch. The browser finds the three earlier stretches most like it, how alike each one is, and what the price did in the bars after each one. Click a row to see it on the chart. What happened before is not a forecast.
- **Patterns**: marks candle patterns and chart patterns on the chart and lists them, bullish, bearish or indecision, with their type.
  - Candle patterns (round marks), one to three bars: doji, dragonfly and gravestone doji, hammer, inverted hammer, hanging man, shooting star, bullish / bearish marubozu, bullish / bearish engulfing, bullish / bearish harami, piercing line, dark cloud cover, tweezer bottom / top, morning / evening star, three inside up / down, three white soldiers, three black crows.
  - Chart patterns (square marks), many bars, found from swing highs and lows: double bottom / top, head and shoulders and its inverse, breakout / breakdown (a close beyond the last 20 bars on 1.5 times their volume) and gap up / down (1% or more). Each is marked on the bar that confirms it, once the price breaks out, and uses only the bars up to that one, so a replay shows it when a trader could have seen it.
  Hover a marked bar for a tooltip: the pattern explained, what it can mean, what the price did in the next bars, the S&P 500 and the market mood (VIX) of that day, and the headlines of those days with their tone (GDELT, from 2017). Click the bar to keep it open with links to learn more.
- **Replay history**: click a bar; the chart goes back to it and plays the following bars one by one, at 9 speeds (0.1x to 10x), with pause, previous bar, next bar and End, and **Sell** / **Buy** to practise at the replay's price. The indicators and the signal follow the replay. Trades made during a replay use its prices and close when it ends.
- **Trade** (paper money): set a volume and, if you like, a stop loss and a take profit, then **Buy** or **Sell** at the price shown. **1% risk** sets the volume that loses 1% of the equity if the stop loss is hit. Open trades show their entry, S/L and T/P as lines on the chart, arrows where they were opened and closed, and their profit live; × exits one, **Close all** exits every one. A stop loss or take profit closes the trade by itself. **History** lists the closed trades. Nothing is really traded.

**News** (the section under the chart window): the headlines of the symbols in Market Watch (up to 12; Yahoo Finance and Google News), newest first, refreshed every 2 minutes. Each headline shows its age, its source and its tone (Positive, Negative, Neutral), and a tag for each stock it is about with how that stock moved after it, green ▲ or red ▼. Choose the measure: **That session** (to the close of the session it came out in), **Since then** (to now) or **Vs S&P 500** (the move since then minus the S&P 500's, so what the whole market did is taken out). Hover a tag for all three; click it to chart the stock. Filter by stock and by tone; **Only headlines that name the stock** (on at first) hides the general market news a stock's feed also carries. The moves are what came after the news, not proof the news caused them.

**Price alerts.** **Alerts**, in the chart's bar, sets a **buy alert** (the price falls to a level) or a **sell alert** (it rises to one), with a note if you like. It suggests levels from the chart: the Bollinger bands, the lowest and highest of the last 20 bars, 5% and 10% below or above the price now; these are levels many traders watch, not advice. A waiting alert is a gold dashed line on the chart. When the price reaches it, a window opens with a sound: *Good time to buy?* or *Good time to sell?*, the price, your level and how far the price has come since you set it, with **Open the chart** and **Set it again**. Each alert fires once (in one tab) and gets an ID (a UUID). Alerts are checked with Market Watch's prices while Markets is open on this PC; while Trading is locked they wait (checking in the background would keep Trading open).

**Insights** (automatic chart analysis). Four chips in the tools row draw what the browser finds on the chart shown; the **Insights** tab of the terminal lists the same with what each means. Clues, not signals, and not financial advice.
- **Key levels:** prices the market turned at two times or more (swing highs and lows within about half a bar's average range of each other). Up to 5, one per average range, ranked by touches and how recent they are; support below the price, resistance above.
- **Chart shapes:** triangles (ascending, descending, symmetrical), rising and falling wedges, channels up and down, rectangles, bull and bear flags and broadening shapes, fitted through the last swing highs and lows **while they form**. The shaded box is the target zone of a breakout (the shape's height, from the line it breaks). The tab says how often a breakout of that shape reached its target earlier on the same chart.
- **Fibonacci:** the 23.6 / 38.2 / 50 / 61.8 / 78.6 % retracements of the last move (a pullback inside a bigger move is measured on the bigger one), and an **ABCD** projection: when BC pulled back 38.2–88.6 % of AB, the D zone is where CD would be 1 to 1.272 times as long as AB.
- **Expected range:** a cone after the last bar: one standard deviation of the recent closes' moves, growing with the square root of the bars ahead (inside it about two times in three).

**Drawings** (the toolbar left of the chart). Each group button shows the tool used last; its small corner arrow opens the others.
- **Lines:** trend line, ray, extended line, horizontal line, horizontal ray, vertical line and **parallel channel** (draw its first line, then click where the other goes). **Fibonacci retracement** (0, 23.6, 38.2, 50, 61.8, 78.6 and 100 %, with their prices) and **measure** (the change, in price and %, and the bars between two points). **Rectangle**, **brush**, **text** (type it on the chart, Enter keeps it; double-click to change it) and **arrows** up and down.
- Drag along the chart, or click the points one by one. Esc stops a tool.
- **Cursor** selects a drawing (click it) and moves it (drag it, or drag its points). The selected drawing gets a bar next to it: colour, thin / medium / thick, dashed, lock, delete. New drawings take the last colour and width chosen.
- **Eraser:** click a drawing to delete it. **Magnet:** points snap to the bar's open, high, low or close nearby (hold Alt: they don't). **Lock all**, **Hide all**, and **Delete all** for this chart. **Ctrl+Z** undoes a deletion, a move or a style change.
- Drawings are kept in this browser, per symbol and timeframe.

**Layouts: up to 16 charts in the tab.** The layout menu (the grid button in the chart's bar) shows 1, 2 (side by side or one above the other), 3 (in a row or one big and two small), 4, 6, 8, 9, 12 or 16 charts. The first is the main chart, with every tool; each of the others has its own symbol, timeframe and chart type, its price and change, and refreshes every 20 s. **Choose each chart's stock:** click its symbol for a menu (search any symbol, type one or a spread and press Enter, or pick from Market Watch), or click a chart to make it the **active** one (outlined) and click a symbol in Market Watch: it opens there. The expand button on one brings it to the main chart (and the main one goes there). **The indicators and the analysis tools apply to every chart:** what you turn on above the main chart (SMA 20 and 50, EMA 9/21, Bollinger, Volume, RSI, MACD, Cross signals, Patterns, Key levels, Chart shapes, Fibonacci and Expected range) shows on all of them too (not on bricks or columns, which have no time). Drawings and strategies stay on the main chart.

**Keep in sync** (the layout menu):
- **Crosshair:** the same moment on every chart.
- **Time:** scrolling or zooming one chart moves the others. Charts on the same timeframe show the same dates; one on another timeframe keeps its own zoom and ends at the same moment, so an M1 chart next to an H1 chart still shows minutes.
- **Timeframe** (on at first): the main chart's timeframe buttons and its **1D…All** spans apply to every chart; a chart's own menu still changes only that chart.
- **Symbol:** every chart shows the main chart's symbol, for one market on several timeframes. Choosing a stock on one chart turns it off.

The layout is kept in this browser.

**Spreads.** Type a formula of symbols in Market Watch's search to chart it: `NVDA / AMD`, `BTC-USD - ETH-USD` (spaces around a minus, since symbols have dashes), `(GC=F + SI=F) / 2`, with `+ - * /`, numbers and brackets, up to 6 symbols. The bars of each symbol are matched by time and the formula gives each bar's open and close (its high and low are the highest and lowest of the four results). A spread can't be traded: trade the symbols in it. `GET /api/stocks/seasonals/?symbol=` gives a symbol's **seasonals**: the change since January 1st for each of the last 10 years, and their average.

**What Yahoo's prices can't give.** Volume footprint, TPO and other charts made of each trade need the trades themselves (time and sales, bid and ask); Yahoo gives only bars, so they are not here.

**Strategies** (the terminal's **Strategies** tab). Draw a strategy on the chart and the manager trades it on the paper account:
- **Entry:** a level or a trendline, with **Buy** or **Sell** and **Breakout** (the price crosses the line in the trade's direction) or **Pullback** (it comes back to the line against it). **Stop loss** and **Take profit** are optional, each a level, a trendline or a typed price. Lines can be dragged on the chart afterwards.
- **Backtest:** runs it on the chart's bars: each trade's in and out (arrows and dots on the chart), trades, won %, profit, profit factor, worst drawdown and average R. It fills at the line, or at the bar's opening when the bar gapped past it, and takes the stop loss first when a bar reaches both. In the price's currency, for the volume set.
- **Save and run:** the manager checks every saved strategy every 20 s, also with the panel closed (the bot's thread). An entry is a cross between two checks, so a strategy never trades on the price it was drawn at. The trade opens with the stop loss and take profit at the lines' prices of that moment; a trendline's stop or take moves with its line. **Again after each trade** waits for the next entry instead of stopping. Up to 50 strategies per login; turn each on or off, edit it (only its stop, take and name while it is in a trade) or delete it (its open trade stays).
- **When it trades:** a window with a sound in the panel (once, in the first tab that sees it), and a message on the deck's top bar for 6 s: green for a buy entry or a sell exit, red for a sell entry or a buy exit (`POST /api/notify` on the deck, firmware 8.4+; it waits while a full-screen view shows). Trades made by a strategy are marked `strategy` on the account.

**Paper account.** Each admin has one account on the manager, in USD, shared by the panel and the deck: balance, equity, margin, free margin and margin level. It starts at 10,000; **Deposit** adds test money (10K, 1M, 25M or any amount) and **Reset** starts again.

**Wallet.** **Wallet**, in the chart's bar, shows the account as a wallet: the total value, cash, invested, the result since the money put in, realised and open profit, and a bar of where the money is (cash, stocks and funds, crypto, currencies, commodities, indexes). Each kind of asset lists what you hold and what you traded before: position (long or short), average price, price now, **put in** (what all its trades cost), **got back** (what closing them returned), **value now** (its open trades), open profit, realised profit and total profit (got back + value now − put in), with a total row. Click an asset for every buy and sell (date, volume, price, value, profit, from the panel or the deck, stop loss / take profit), or open its chart. The money put in is listed at the end.

Every number adds up, to the cent, and the wallet writes it out: *money put in + realised + open profit = total value = cash + invested*; the assets' values make the invested amount and their total profits make the result. If a price is missing for a moment, it says so instead. Every transaction has its own ID (a UUID): each trade's opening and closing, and each deposit. The first 8 characters show in the history; hover for the whole ID, click to copy it.

**Portfolio.** **Portfolio**, in the chart's bar, builds paper portfolios for investing, apart from the trading account and with their own cash (up to 10 per login, 20 assets each):
- **Build:** a name, the assets with their target weights (they must make 100%; or start from an example mix such as 60/40 or three funds), the amount to invest, a monthly amount and its day, and the benchmark (S&P 500 by default). **Create and invest** buys each asset for its weight at the price now; fractional quantities are fine. Assets in other currencies are converted to USD at the rate of the moment.
- **Every month:** on its day the manager adds the monthly amount and invests it by the weights, also with the panel closed (the bot's thread). It also writes each portfolio's value down once a day.
- **Rebalance:** prices drift the weights apart. The window lists the trades back to the targets (sells first, nothing under 1 USD), and **Rebalance now** makes them. Changing the weights trades nothing until you rebalance.
- **Compare:** value, money put in, profit and cash, the value over time beside the same money in the benchmark (each deposit buys the benchmark at that day's close), and the growth with new money taken out (time-weighted), yearly average, volatility and worst drop of both.
- **Backtest the mix:** the weights replayed on weekly closes for 1, 3, 5 or 10 years, with the monthly money and a yearly, quarterly or no rebalance, beside the benchmark: the worth at the end, money put in, growth, yearly average, volatility, worst drop, and best and worst year. Each asset is in its own currency, with no fees or taxes.
- **Deposit** (invested at once or kept as cash), **Invest the cash**, and every deposit, buy and sell with its own ID.

**Bot.** **Bot**, in the chart's bar, turns on a bot that buys and sells on the paper account by itself until you turn it off. It runs in the manager: its first round at once, then one every minute (or every 5 or 15 minutes, **Check every**). It keeps trading while the panel is closed, and starts again with the manager while it is on.
- **Pace**, how picky it is:
  - *Careful* (the default): the rules below, on the daily chart.
  - *Active*: the same rules on the hourly chart. Its stops are closer and its trend turns more often: more and shorter trades, and an hour's wait (not 6) before trading a symbol again.
  - *Always in the market*: it buys whenever the forecast's chance of a rise is over 50% and sells short (if allowed) when it is under, with no trend filter, and closes when the forecast crosses 50%. The most trades, on the weakest signals. More trades do not make it more accurate: they only show sooner how the forecasts do.
- **How it decides** (Careful), for each symbol you let it trade (up to 30, from Market Watch, which now holds 40):
  - it reads the symbol's [forecast](#forecasts-on-this-pc-only) for the horizon you choose (1 week, 1 month or 3 months), and the daily chart;
  - it buys when the chance of a rise is at least the chance you set (58% at first), the trend is up (the price and SMA 20 above SMA 50) and the RSI is under 75;
  - it sells short, if you allow it, when the chance of a fall is that high and the trend is down;
  - you can ask for forecasts with some skill only (as measured in their walk-forward test). A forecast with no skill gives the stock's historical rate of rises.
- **Each trade** gets a stop loss 2 ATR (14 days) away and a take profit 3 ATR away. Its size loses your risk per trade (1% of the equity at first) if the stop is hit, and holds at most 20% of the equity.
- **It closes a trade** when the forecast turns under 50% or the trend turns against it, when the horizon has passed, or at its stop loss or take profit.
- **Limits:** up to 30 open positions at once (all 30 at first; the strongest signals first; a position needs a symbol, so tick as many), no new trade while a market is closed, and a wait before trading a symbol again (6 hours when careful, 1 hour when active, 15 minutes always in the market). Symbols you trade yourself are left alone, and it never touches your own trades.
- **Loss limit:** it turns itself off and closes its trades when its own trades have lost 10% of the equity it started with. Your trades and your deposits don't count.
- **The window** shows what it thinks of each symbol now and why, its open trades, **its trade history** (each closed trade: opened, closed, side, volume, entry, exit, profit and why it closed), its result, its settings (changeable while it runs) and its log. **Bot result** counts all its trades, every time it ran; **Account since it was turned on** is split into what the bot made, what your trades made and what you deposited, so the parts add up. Its trades are marked *Bot* in the trades list and the wallet.
- **What it learned** (*Use what it learned*, off at first). The bot replays its own rule on the days each forecast was tested and never trained on: every buy or sell it would have made, with the same stops and exits. A logistic regression learns which of them won, from the forecast's lean, the trend, the RSI, the moving averages, the volatility and the momentum. It is judged like the forecasts: it learns from the first 60% of those days, and the last 40%, never seen, decide.
  - With the switch on, a buy or sell waits when its learned chance to win is under the threshold it chose.
  - It is used only while it did better than the rule on those unseen days, by more than chance would explain, on at least 30 trades. Otherwise the bot ignores it, even with the switch on.
  - Daily charts only: *Careful* and *Always in the market*.
  - Its window shows the rule against the rule with the filter (trades, won, average and total in R, the risk of a trade, and the profit factor), what weighs most, and each symbol's calibration.
  - On the stocks tried so far, it did **not** beat the rule in most settings: then it says so and stays out of the way.
- **In the Trade tab** under the chart: a strip says whether the bot is trading, its next round and its result, with **Open the bot** for its window and its history. Its trades are drawn on the chart as *Bot Buy* / *Bot Sell* arrows.
- **Turn it off at any moment:** **Turn off** keeps its trades open with their stops; **Turn off and close its trades** exits them at the price now. While it is on, **Bot trading · Stop** shows in the top bar, even with Trading locked or the deck offline.

It is paper money like the rest of Markets, and the forecasts are right only a little more often than a coin.

**Notifications.** The **bell** in the top bar (admins, on this PC) lists the last 50 buys, sells and closed trades of the paper account, newest first, with who made them: **Bot**, **You** (in Markets or on the deck) or a **Strategy**. A red count shows the new ones; **All / Bot / Me** filters them; click one to open its chart. A new trade also pops up in the corner: choose which in **Profile & settings › Notifications** (*Trades by the bot*, *Your trades*). **Also on the desktop** shows them as Windows notifications while NUI.os is in the background. The bell works with Trading locked, since the bot trades while it is.

**Watch or Trade.** *Watch* shows the live candles alone: no indicators, tools or trading. *Trade* shows everything.

**On the deck.** **Watch on deck** / **Trade on deck** in the Markets header, or a **Markets** key, open the Markets view on the deck: one of the clock screen's three stocks as candles, any timeframe from M1 to MN (tap the timeframe chip), and in Trade mode the position with Buy / Sell. The deck trades the account of the admin logged in on it.

### Forecasts (on this PC only)

**Forecast**, in the chart's bar, trains a model on the stock shown and opens a window with what it found. It all runs in the manager on this PC (numpy only, no GPU); nothing runs on the deck.

- **Data**, all free and without a key: decades of daily prices (Yahoo Finance), the S&P 500 and the VIX, the company's quarterly reports (SEC EDGAR, US-listed companies; each report counts from the day it was filed), how much the world's news talks about the company and about ten themes (war, sanctions, interest rates, inflation, recession, tariffs, laws, elections, banking crises, pandemics; GDELT, since 2017), and today's headlines with a word-list mood (Yahoo Finance and Google News RSS).
- **Model**: gradient-boosted trees, one per stock and horizon (1 week, 1 month, 3 months), tested **walk-forward** (trained on the past, tested on years it never saw). Each card shows the chance of a higher price, how often the model was right in testing, how often *history alone* was right, the AUC, a skill label, what it looked at most, and its **live record**: every forecast is written down and checked when its time has passed. Without skill, the chance shown is history's own rate.
- **Calibration**: each forecast's chances are checked against what happened on its test days, and a logistic curve (Platt scaling) is fitted to them. It is used only when it beat both the raw chance and history's own rate on the last 40% of those days (Brier score). It can also **reverse** a forecast that was right steadily less often than a coin. The card then says *calibrated*.
- **Scenarios**: 2,000 paths built from the stock's real days (its last 3 years of moves, the S&P 500's long-run trend: a past boom is not a forecast), from 1 week to 3 years, as a fan chart. Scenarios such as *Market crash*, *Fear spike* or *War and conflict in the news* replay the month after each time it happened before. A **target** (1.5x, 2x, 5x, 10x or any multiple) gives the chance of reaching it and of ending above it, next to how often the stock really did it in its history.
- **Always fresh**: the first build takes a minute or two. While you follow a stock (opened in the last 30 days), the manager downloads what is new and trains again every 6 hours; GDELT is read slowly on a thread of its own, and a stock trains again when its news first arrives. The data stays in `server/forecast_data/` (not committed).

Prices move mostly at random: most of the time the model honestly shows **no skill**. Forecasts are statistics on past data, not financial advice.

Prices come from Yahoo Finance through the manager (no API key). Some exchanges are delayed (15 min on many). The chart is drawn with TradingView's [Lightweight Charts](https://github.com/tradingview/lightweight-charts) (Apache 2.0), loaded from a CDN the first time the tab opens. The tab remembers the list, symbol, timeframe and indicators in the browser.

---

## Prompts (a local AI on the deck)
**Premium, like the Vault and Markets:** admins only, and the **Prompts** tab only on this PC. Like Trading, the tab opens with a **code from the deck** (shown on the deck and typed in the tab, or shown in the tab and typed on the deck's keypad): for this login, while the deck is online, and it locks again after a while without use. The same code opens the Vault and Markets, and **Lock** closes all three. The deck's own Prompt key needs only an admin logged in. A small language model answers on this PC through **[Ollama](https://ollama.com)** (free; the manager starts it when it is installed but not running). Nothing you type or say leaves the PC.

- **Set up:** install Ollama, open the **Prompts** tab and download a model (**qwen2.5:1.5b** at first, about 1 GB; llama3.2:1b and gemma3:1b are small too). Add a key with the action **Prompt** in the **Keys** tab and sync.
- **On the deck:** the key opens a keyboard: letters, **?123** for numbers and symbols, **áé** for accents (Shift for capitals), space, backspace, the **mic** and **SEND**. The answer appears with up / down to scroll, then **EDIT** (the same prompt), **NEW** (a new conversation), **SPEAK** and **STOP**. Tap **<** to go back; the prompt keeps waiting there. The header shows the turn (**Prompt #3**) and the model on an orange badge.
- **Conversations:** each prompt goes on the conversation before it and is sent with its last turns (6 at first), so the model remembers what was said. A new one starts with **NEW** on the deck, **New conversation** in the tab, or after an hour without prompts. The tab shows the conversation now, and the older ones to **Continue** or **Forget**.
- **Actions:** ask it to *do* something and it can, from a fixed list (never a free-form command). **Reading** runs at once: the deck's status, its pages, what plays on this PC, the date, WiFi and street of this PC. **Changes** wait for you: the answer says what it would do (*Set the deck's brightness to 40%?*) with **Confirm** and **Cancel**, in the tab and on the deck (SPEAK and STOP read CONFIRM and CANCEL); nothing runs before you confirm, and a new prompt drops it. The changes: **Sync** the deck, its **brightness**, a **screen** on the deck (a page by number or name, the clock, the player, Claude Code), **media and volume keys**, **open an app** (by name) or a **web site** (http/https only), **lock the PC**, and the **position** on the clock screen. Turn it off in Settings > Actions. A small model can pick the wrong action: that is why changes ask first. qwen2.5 models call tools well; a model without tools just answers.
- **Memory (RAG):** before it answers, the model looks up what helps in four places: the **notes and files** of the tab (write a note, or send a text, Markdown, PDF or Word file up to 10 MB), **older conversations**, **the deck's configuration** (pages, keys and what they do, the clock's settings: ask *which key opens Discord?*), and **the markets**: your paper account, its open and last closed trades, the bot (its settings, its result and what it thinks of each symbol now) and each forecast (ask *how is my bot doing?* or *what is the forecast for NVDA?*). The markets are read at the moment you ask, since prices move, and never stored. Like the rest of Markets, they are used only for a prompt sent from NUI.os on this PC while **Trading is open**, never for one sent from the deck. Asking does not keep Trading open longer. Switch them off with *The markets (with Trading open)*. Each answer shows what it used. The pieces are searched by meaning with a small embedding model in Ollama (**nomic-embed-text**, 274 MB; download it in the tab's Memory settings) together with the words they share with the prompt; until it is downloaded, by the words alone. Everything stays in the manager's database on this PC.
- **Speech to text:** the deck has no microphone, so its mic key (and **Speak** in the tab) listens on **this PC's microphone**. Vosk recognises it offline; the model of a language (about 50 MB) downloads from alphacephei.com the first time, into `server/speech_models/`. It stops after a short silence (20 s at most). The words go into the text, green while you speak.
- **Text to speech:** a Windows voice reads the answer. **Read answers on**: PC speakers, the deck speaker, or both, and **Read every answer when it ends**. The deck plays it at 8 kHz on a small speaker wired to its **SPEAK** connector (GPIO26).
- **Settings:** the model, the answer length (120 words at first, short enough for the deck), extra instructions, the Ollama address, the language (speech to text and voice) and the voice. **Memory:** the turns sent with a prompt, the minutes of quiet before a new conversation, what is looked up, how many pieces at most, and the embedding model.
- The deck shows Latin letters with the Portuguese and Spanish accents; anything else in an answer (other accents, emoji, other scripts) is written as plain letters or left out. One prompt answers at a time; the tab lists the last 30 conversations.

---

## Settings on the deck

Tap the ⚙ gear in the deck's top bar. Settings is a list, like Android's:
- **Rotate the screen:** the circular arrow left of the logo, in the Settings header, turns the screen 180° (and the touch with it), to stand the deck with its USB port on the left. Tap it again to turn it back. The deck keeps it after a restart. In NUI.os: **Rotate screen 180°** under the deck in Keys; over serial: `ROTATE 180` or `ROTATE 0`. Every screen keeps its layout: only upside down, not portrait.
- **Network & internet** and **Bluetooth** show their status. Tap either one for the Network screen: setup WiFi, **Choose WiFi**, re-pair, or reset the network.
  - **Choose WiFi** lists the networks in range (the strongest first, *saved* or *password*). Tap one: a saved or open network joins at once; otherwise the deck's keyboard opens for its password (**JOIN**). The network is saved on the deck.

### Moving to another WiFi
**Device** tab > **Deck WiFi** > **Connect the deck here**: puts the deck on the WiFi this PC is on now, with one click and no cable (Windows, admins, on this PC only). It takes the first way that works:
1. the deck already answers on this network: it only saves it in its list;
2. it is plugged in by USB: the network goes over the cable;
3. its `NDeck` setup network is in range: the PC joins it for some seconds, gives the deck the network, and goes back to its own WiFi. The PC has no internet meanwhile. The temporary WiFi profile is removed.
   With firmware 10.6.0 or older this can take a minute or two, because the setup network drops in and out.

The password is read from Windows and goes only to the deck. For a network this PC isn't on, type it in the form below the button: when the deck can't be reached, it goes the same way.

Other ways:
- **Before, from the web panel:** **Device** tab > **Deck WiFi** > **Quick network change** > **Show this PC's networks**: tick up to 5 of the WiFi networks Windows has saved (the one the PC is on is ticked) and **Send to the deck**. The passwords are read from Windows when they are sent and kept only on the deck. When its WiFi is lost for 20 s, the deck scans and joins the strongest of them in range by itself. Admins, on this PC only.
- **After, with the USB cable:** if the deck already lost the WiFi, plug it into this PC and press **Send to the deck** (or **Reset network**). The manager sends the network over the cable instead: the PC's own one, or a ticked one seen on 2.4 GHz. The deck restarts and joins it, and the rest of the list follows once it is back. Without the cable, the panel says so instead of a bare "cannot reach ndeck.local".
- **2.4 GHz only:** the deck can't join a network that is on 5 GHz only where you are. The panel says so when Windows sees a ticked network only on 5 GHz; use a 2.4 GHz network or a phone hotspot.
- **Or on the deck:** Settings > Network > **Choose WiFi**. Without a connection to NUI.os the deck is locked: its lock screen then has a **Choose WiFi** button. It opens only the list of networks (and the keyboard for a password); keys, pages and settings stay locked, and after 2 minutes without a touch the lock screen comes back. A network the deck couldn't join asks for its password again. NUI.os looks for a deck that has gone quiet every 15 seconds, so it finds it on the new network and unlocks it.
- Then the manager finds the deck by its name again, and each lock push tells the deck the PC's new address, so it doesn't need a Sync. **Re-pair Bluetooth** (same panel, or Re-pair on the deck) makes the deck forget its paired PCs, to add it to a new PC.
- **Brightness**: tap or drag the slider.
- **Theme**: tap to switch to the next button theme. The dots show which one is on.
- **Button labels**: the switch turns the text on the keys on or off.
- **Optimize**: the switch turns [Optimize](#optimize-faster-syncs) on or off. The manager saves it and syncs the deck at once. It answers "choose the pages first" when the Optimize list is empty. Settings stay open with Optimize on or off.
- **About NDeck**: firmware version, the system NUI.os runs on (*Windows 11*, *macOS 15.2*, *Ubuntu 24.04*...), CPU, memory, storage and the deck's address.

Tap **←** at the top to go back.

---

## Password generator

**On the deck:** tap the **key** in its top bar, left of the moon. The deck makes a random password by itself and
shows it for **30 seconds** on its Password screen; a tap hides it sooner. It works with the PC off. The password
has 14 characters, chosen by the same rules as below with the chip's hardware random source, and it stays on the
deck's screen: it is not sent to the PC or saved.

**On the PC:** the **key** button in the web panel's top bar (left of the language flag) makes a random password. It shows in
the dialog and on the deck's screen for **30 seconds**, then fades away on both. It has nothing to do with the
[Vault](#vault-passwords-admins-only) (its own "strong password" button is separate).

- **Length** 8 to 14 characters (14 by default), always with lowercase and uppercase letters, numbers and
  symbols (`! @ # $ % & * ? - _ = +`). Characters easy to misread on the deck (`0 O o 1 l I`) are left out.
- **Copy** with the button next to it (a fallback copies even on plain `http://` from another address). Copy it
  before the 30 s run out: the panel then forgets it, and so does the deck.
- On the deck it has its own screen with a countdown (the same one for both); a tap hides it at once. Locking the deck, a firmware update
  or another screen also wipes it.
- The manager makes it with Python's `secrets` (`server/deck/passgen.py`) and keeps it nowhere: not in the
  database, the cache, the Logs tab or the log. If the deck is offline or its firmware is older, the panel still
  shows the password and says why the deck didn't.
- It goes to the deck over your WiFi in plain HTTP, like the Vault codes, with the deck's API key.

## Version & UI report

A PDF that compares every release of NDeck: what it changed in the web panel and on the deck, its firmware's compiled size (flash and static RAM), the size of its code and tests, and screenshots of its web panel (the Keys tab with the deck preview, every other tab, the sign-in page and the phone views). Admins open it from the **version tracker** (click the version badge) on the PC: **Build report**, with a progress bar and the step it is on.

- **Starts by itself after a firmware update.** When the manager finishes updating the deck, it fetches the tags from GitHub and adds the new release, in the language of the last build. With nothing new, or a build already going, nothing happens.
- **Never your position.** The photographed manager still reads this PC's Windows Location, so the browser that takes the pictures blocks `/api/geo/`: no position or map is in a picture. (Pictures taken before this was added may show it: delete those releases' folders in `reports/cache/` to take them again.)
- **Only new releases are added.** Each release (git tag) is processed once and kept in `reports/cache/`; a build handles only the releases that are not there yet, then rebuilds the one PDF, `reports/NDeck-versions-UI-report.pdf`. With nothing new the button says **Up to date**. Two builds never run at once.
- **In the panel's language.** The PDF is made in the language the panel shows (`reports/NDeck-versions-UI-report.<lang>.pdf`; English keeps the plain name), right to left in Arabic. A language that has no PDF yet only needs the PDF step (a few seconds); when new releases are added, every language that already has a PDF is rebuilt too. The report's own text is in `tools/version_report/i18n/<lang>.json` (`ui`, by id, and the release notes under `notes`); the changelog and commit messages are quoted from git in English, and say so.
- **What a new release costs:** its firmware is compiled (about 3 minutes) and, if its manager code changed, its web panel is run on a throwaway database and photographed (about 2 minutes). Releases with the same manager code share screenshots.
- **Safe:** each release is extracted with `git archive` into `reports/work/` (your working copy and branches are never touched) and built with a placeholder `.env`: no real WiFi password, API key or secret goes into these builds or the old managers. `reports/` is never committed.
- **Needs** Chrome or Edge (for the screenshots and the PDF) and Playwright (`pip install -r requirements.txt`). From a terminal: `env\Scripts\python tools\version_report\run.py` (add `--lang ru`, for example, for another language).
- **Notes per release** are written by hand in `tools/version_report/notes.json`, and translated in each `i18n/<lang>.json` (`deck.tests_report` checks that every language has every note); a release that is not there gets notes from its changelog and commit messages, in English.

## Optional PC companion over USB (older alternative to program buttons)

Every press is also sent over USB serial. With the board plugged in, run:
```
pip install pyserial
python companion/deck_companion.py
```
Then map buttons in `companion/actions.json` (`"page:index"` → `url` / `open` / `shell`). The companion reloads the file on every press.

---

## REST API

The manager's API lives at `/api/` (Django REST Framework). The Django admin is at `/admin/`.

| Endpoint | What |
| --- | --- |
| `/api/devices/` | Decks, plus actions such as `sync`, `status`, `press`, `brightness`, `rotate` (`{"value": 0\|180}`), `wifi`, `services` and `add-page` |
| `/api/pages/` · `/api/buttons/` | Pages and keys. `GET /api/pages/<id>/export/` gives a page as JSON; `POST /api/buttons/<id>/move/` `{page, position}` moves a key (swapping with the one there) |
| `/api/profiles/` · `/api/profiles/<id>/pages/` | Profiles and their pages |
| `/api/macros/` | Recorded macros |
| `/api/password/` | `POST {"length": 8..14}`: a [random password](#password-generator) for the page and the deck (this PC, needs `X-NDeck-Panel: 1`) |
| `/api/vault/…` | The [Vault](#vault-passwords-admins-only): state, the deck code, entries, [Launch](#vault-launch-open-a-site-and-log-in) (admins, this PC, open Vault) |
| `/api/report/…` | The [version & UI report](#version--ui-report): `GET` what is in it and the progress, `POST build/` add the new releases, `GET pdf/` the PDF; each takes `?lang=` (admins, this PC) |
| `/api/me/…` | [Profile & settings](#profile--settings): account, preferences, password, other sessions (this PC) |
| `/api/wallpaper-presets/…` | [Wallpaper presets](#wallpaper-presets): list, previews, add one to your wallpapers |
| `/api/optimize-pages/` | The [Optimize](#optimize-faster-syncs) list: up to 4 pages, in deck order |
| `/api/page-templates/` | Game and work templates |
| `/api/store/` · `/api/store/install/` · `/api/store/remove/` | The Store: add-ons, install (or update) and remove them on a deck |
| `/api/monitor/?device=<id>&window=300` | The [Monitor](#monitor-this-pc-and-the-deck): this PC and the deck now, and their series over the window (60 to 3600 s) |
| `/api/devices/<id>/show-monitor/` | Open the deck's Monitor view |
| `/api/weather/?device=<id>` or `?lat=&lon=&label=` (`&units=c\|f`) | The [Weather](#weather-up-to-5-cities) of the deck's city or of a place: now, every hour and 10 days, and the air |
| `/api/weather/search/?q=<name>` | Places for a name, to add a city to the Weather tab |
| `/api/sync-logs/` | Sync history, with the [query syntax](#sync-logs) |
| `/api/programs/` | Programs, Store apps and Steam games found on this PC |
| `/api/icons/` | Material icon search and PNGs; `/api/icons/suggest/` the key editor's icon helper |
| `/api/stocks/` · `/api/nowplaying/` · `/api/claude/usage/` | Data shown on the clock screen and in the web page |
| `/api/stocks/candles/?symbol=NVDA&tf=H1` (`&live=1`) · `/api/stocks/watch/?symbols=NVDA,BTC-USD` · `/api/stocks/seasonals/?symbol=NVDA` | Markets tab: candles per timeframe, your own (`tf=H3`) or of a spread (`symbol=NVDA / AMD`), or the last few, seconds old; Market Watch prices; the seasonals of a symbol (admins, this PC, open Trading, `X-NDeck-Panel: 1`) |
| `/api/trading/` · `code/` · `unlock/` · `lock/` | The Trading lock of the Markets tab: state, a code on the deck or for its keypad, open, close (like `/api/vault/`) |
| `/api/trading/account/` · `order/` · `close/` · `deposit/` · `reset/` | The paper account of the login (open Trading) |
| `/api/trading/wallet/` | The paper account as a wallet: cash, each asset by kind with its buys and sells, the money put in (open Trading) |
| `/api/trading/alerts/` · `alerts/delete/` · `alerts/fire/` | Price alerts: the waiting and fired ones, a new one `{symbol, side: buy\|sell, price, note}`, delete one, mark one as reached (open Trading) |
| `/api/trading/bot/` · `bot/stop/` | The bot: its settings, what it thinks of each symbol, its trades and log; POST the settings, `{"on": true}` turns it on (open Trading). `bot/stop/` turns it off, `{close: true}` also exits its trades: an admin on this PC, even with Trading locked |
| `/api/trading/notices/?since=<s>` | The buys, sells and closed trades of the account since that time (all of the last 50 without it), newest first, with who made them (`bot`, `you`, `strategy`): the bell. An admin on this PC, even with Trading locked |
| `/api/trading/strategies/` · `strategies/edit/` · `strategies/seen/` | Strategies drawn on the chart: GET them and their last events, POST a new one `{symbol, tf, side, trigger: breakout\|pullback, entry, stop, take, qty, repeat, name}` (a line is `{"kind": "level", "price"}` or `{"kind": "line", "a": {t, p}, "b": {t, p}}`); `edit/` `{uid, …fields}`, `{uid, on}` or `{uid, delete: true}`; `seen/` `{ids}` marks events shown (open Trading) |
| `/api/trading/portfolios/` · `portfolios/detail/` · `portfolios/action/` · `portfolios/backtest/` | Paper portfolios for investing: GET them at the prices now, POST a new one `{name, targets: [{symbol, weight}], amount, monthly, monthly_day, benchmark}`; `detail/?uid=` its holdings, rebalancing plan, value over time against the benchmark and transactions; `action/` `{uid, action: deposit\|invest\|rebalance\|settings\|delete}`; `backtest/` `{targets, years, amount, monthly, rebalance: yearly\|quarterly\|never, benchmark}` (open Trading) |
| `/api/forecast/?s=NVDA` · `retrain/` · `simulate/?s=&scenario=&horizon=&target=` · `news/?s=` · `context/?s=&d=` · `feed/?symbols=NVDA,AMD` | [Forecasts](#forecasts-on-this-pc-only): the stock's forecast (built in the background the first time), train again, scenarios and targets, headlines, the market and the news of one day (a pattern's tooltip), the News section's feed with each stock's move after every headline (open Trading) |
| `/api/devices/<id>/connect-here/` | POST puts the deck on this PC's WiFi (or on `{ssid, password}`), GET says how it goes (admins, on this PC) |
| `/api/devices/<id>/networks/` · `ble-forget/` | This PC's saved WiFi networks, sent to the deck (`{ssids}`, admins on this PC); forget the deck's Bluetooth pairings |
| `/api/devices/<id>/show-markets/` · `sd-format/` · `sd-scan/` | Open the deck's Markets view (`mode` watch or trade, `i` 0–2); format or check its SD card (admins) |
| `/api/board/…` · `/api/launch/<id>/` | Endpoints the deck calls. They need the deck's API key |
| `/api/board/prompt/` (`listen/`, `speak/`, `stop/`, `confirm/`, `cancel/`, `audio/`) · `/api/board/geo/map/` | The deck's Prompt view (an admin logged in) and its minimap |
| `/api/prompts/` (`settings/`, `listen/`, `speak/`, `stop/`, `pull/`, `start/`, `new/`, `forget/`, `clear/`, `reindex/`) | Prompts tab (admins, this PC, opened with a deck code) |
| `/api/prompts/knowledge/` (`<uid>/`) | The notes and files the model looks up |
| `/api/prompts/gate/` (`code/`, `unlock/`, `lock/`) | Prompts' code lock, like `/api/trading/` |
| `/api/geo/` · `/api/geo/map.png` | This PC's position and its map (Clock screen tab) |
| `/api/geo/log/` | The Position log: `GET ?days=1\|7\|30`, `DELETE` empties it (admins, on this PC only) |
| `/api/remote/…` · `/m/` | The phone remote: state, key pictures, press, page, brightness (login) |
| `/api/board/monitor/?w=300\|1800\|3600` | The deck's Monitor view: this PC, the deck and the phone now, and 60 points of each over the window (the deck's API key) |
| `/api/remote/deck/` · `clock/` · `claude/` · `monitor/` · `player/` · `map.png` · `wallpaper/<slot>.png` | What the Android app's screens show (login or app token, deck unlocked) |
| `/api/remote/show/` · `rotate/` · `settings/` | Open a view on the deck, turn its screen, change its theme, labels or Optimize (then sync) |
| `/api/app/` · `/api/app/login/` · `/api/app/logout/` | The [Android app](#android-app-nuios-remote): sign in for a token (`Authorization: Token …`), check it, end it |

The web panel and its API need a login. From other devices on the network, the endpoints the deck calls (with its
API key) and, with a login, the [phone remote and the web panel](#phone-remote-web-app) answer; the Vault, `/api/me/`
and the admin answer only on this PC. The deck has its own small API at `http://ndeck.local/api/`
(`info`, `services`…). Every change sent to it (`POST`) needs the `X-Api-Key` header.

---

## Project structure

```text
ndeck/
├── README.md · GUIDE.md · CONTRIBUTING.md · CHANGELOG.md
├── .env.example            every private setting, empty (copy to .env)
├── requirements.txt        manager, tools and PlatformIO
├── platformio.ini          firmware build for the CYD
├── start_manager.bat       starts the manager on Windows
├── version.txt · release-please-config.json · .release-please-manifest.json
├── .github/                CI, release, PR-title check, PR template
├── src/                    firmware
│   ├── main.cpp            screens, touch, Bluetooth keyboard, WiFi, the deck's API (FW_VERSION)
│   ├── buttons.h           built-in pages and the KEYS / MEDIA / TEXT… macros
│   ├── wifi_config.h       values from .env, passed in at build time
│   └── icons.h · fonts_hd.h  generated icons and HD fonts
├── server/                 NUI.os (Django project, manage.py)
│   ├── deckmanager/        settings, urls, .env loader
│   └── deck/               models, API, sync to the board, templates, programs, stocks, weather,
│                           now playing, Claude usage, the Monitor, macros, changelog, page templates, tests
├── android-remote/         NUI.os Remote, the Android app (React Native + Expo, TypeScript)
├── store/                  the Store's add-ons (addons/<id>.json) and the catalog NUI.os reads
├── companion/              optional USB-serial companion
└── tools/                  build hooks (.env, flash screen), icon and font generators,
                            help screenshots, JavaScript check, WiFi over serial,
                            store_build.py (checks the add-ons, writes the Store's catalog),
                            export_logo.py (the logo as PNGs and a Windows .ico),
                            version_report/ (the version & UI report: run.py, shoot.py, pdf.py)
```

---

## Testing

```bash
cd server
python manage.py test deck                     # the 87 manager tests
python manage.py makemigrations --check        # no migration missing
cd .. && python tools/check_js.py              # the page's JavaScript parses (needs Node)
pio run -e cyd                                 # the firmware builds
```

CI runs the same checks on every pull request: the tests on Windows and macOS (Python 3.15) and Linux (Python 3.12), the
JavaScript check and the firmware build, with throw-away keys instead of your `.env`.

---

## Releases and versions

- One version for the whole project, `MAJOR.MINOR.PATCH` ([semantic versioning](https://semver.org)), in
  `version.txt`, `FW_VERSION` and the firmware and manager versions at the top of this README.
- Work is committed straight to `main`. Commit messages follow **[Conventional Commits](https://www.conventionalcommits.org/)**:
  `feat(firmware): …`, `fix(manager): …`, `docs: …`.
- **Releases are automatic, on `main` only.** After CI passes, the Release workflow (`tools/release.py`) picks the
  next version (`fix` gives a patch, `feat` a minor, `!` or `BREAKING CHANGE` a major release), updates
  [CHANGELOG.md](CHANGELOG.md) and the version files, commits `chore: release X.Y.Z` on `main`, tags `vX.Y.Z` and
  publishes the GitHub release. No release branch or pull request; nobody tags by hand.
- No firmware file is attached to a release: each build carries its builder's own WiFi and API key, so everybody
  builds and flashes their own. To update, see [GUIDE.md](GUIDE.md).
- **Pictures are attached instead:** after each release, the Release screenshots workflow photographs its web
  panel on demo data and attaches `nuios-*.png` to it. The pictures at the top of this README come from the
  latest release, so they always show the newest version.
- **Version & UI report after an update:** when the manager finishes updating the deck's firmware, it starts the
  [Version & UI report](#version--ui-report) by itself (it fetches the new release's tag first). If the report
  is already up to date or a run is going, nothing happens.

The details are in [CONTRIBUTING.md](CONTRIBUTING.md#releases-and-versions).

---

## Troubleshooting

- **Sync fails with "Read timed out"** and the deck restarts: the deck lost power for a moment during the sync, its busiest moment (WiFi plus rewriting the icon pack in flash). The manager then says *the deck restarted during the request (reason: power-on / brownout)*. Plug the deck straight into a USB port on the PC (not a hub or front-panel port), or use a shorter, thicker cable or a 5 V 1 A+ charger, then sync again. The deck also reports the last restart reason as `cpu.reset_reason` in http://ndeck.local/api/info.
- **White or garbled screen:** some CYD variants (two USB ports) use an ST7789. In `platformio.ini`, replace `ILI9341_2_DRIVER` with `ST7789_DRIVER`.
- **Colours look inverted** (a black screen shows white, green shows purple, orange shows blue): the panels on CYD boards differ. The firmware turns the panel's colour inversion on by default (`DECK_TFT_INVERT=1` in `platformio.ini`). If your board then shows inverted colours, send `INVERT 0` over the serial monitor; `INVERT 1` turns it back on. The setting is kept on the board, and `/api/info` shows it as `tft_invert`.
- **Taps land in the wrong place:** watch the serial monitor (`pio device monitor`). Each tap prints `touch x= y=`. Adjust `TS_MINX/MAXX/MINY/MAXY` in `src/main.cpp`. If an axis is inverted, swap that axis's MIN and MAX values.
- **Flashing fails at once with *Application Control policy blocked this file* (`pio.exe`) or *Permission denied*:** Windows 11 **Smart App Control** blocks the unsigned `pio.exe` launcher in `env\Scripts`. Run PlatformIO through Python instead: `env\Scripts\python -m platformio run -t upload`.
- **Upload fails with *could not open port* / *Access is denied*:** another program holds the COM port (a serial monitor, the USB companion). Close it and flash again.
- **Flashing keeps failing (timeouts, *Failed to connect*, wrong firmware after a flash):** run `env\Scripts\python tools\flash.py`, or `tools\flash.py --erase` as a last resort.
- **Bluetooth connects and drops every second after a firmware update:** the keyboard moved to the NimBLE Bluetooth stack, so the PC's old pairing no longer works. Remove `NDeck` in Windows Bluetooth settings and pair again.
- **Won't reconnect after unpairing:** remove `NDeck` from your PC's Bluetooth list, reset the board, then pair again.

More symptoms and fixes are in [GUIDE.md](GUIDE.md).

---

## Contributing

See **[CONTRIBUTING.md](CONTRIBUTING.md)** for the project layout, the commit rules and how a release happens. In short:

1. Branch from `main`.
2. Keep secrets in `.env` only, and add new ones to `.env.example` (empty).
3. Add tests, and document what users see in this README.
4. Open a PR with a Conventional Commit title, and wait for CI to be green.
