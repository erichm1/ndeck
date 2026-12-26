# NDeck guide: from a new board to a working deck

This guide takes you through the whole setup once, in order. Allow about 30 minutes.
[README.md](README.md) is the reference for every feature. If you want to change the code, read [CONTRIBUTING.md](CONTRIBUTING.md).

**What you get:** a 12-key touch deck with several pages. Your PC sees it as a Bluetooth keyboard, so its keys work on Windows, macOS, Linux, Android and iOS without any software. An optional web app on your PC, **NUI.os**, edits the keys and adds the clock & weather screen, stock prices, a music player, opening programs, and Claude Code usage.

---

## 1. What you need

| | |
|---|---|
| **Board** | ESP32-2432S028R, the "Cheap Yellow Display" (2.8" touch screen) |
| **Cable** | A USB data cable. Plug it straight into the PC: a hub or a front-panel port can drop power during an update. |
| **PC** | Windows 10/11 for every feature. Linux and macOS work for building, flashing and the manager, but not for the "now playing" music. |
| **Software** | [Python 3.12+](https://www.python.org/downloads/) and [Git](https://git-scm.com). If Windows shows no COM port for the board, install the **CH340** USB driver. |
| **Network** | 2.4 GHz WiFi. The deck can't join a 5 GHz network. |

## 2. Get the project

```
git clone <repository URL> ndeck
cd ndeck
python -m venv env
env\Scripts\python -m pip install -r requirements.txt
```

On Linux or macOS, use `env/bin/python` instead of `env\Scripts\python`. This installs the manager, the USB tools and PlatformIO, the tool that builds and flashes the firmware.

> If you move or rename the folder later, delete `env` and run the last two lines again.

To use a specific release instead of the latest code, run `git checkout v3.3.0` (see the repository's **Releases** page).

## 3. Your private settings (.env)

```
copy .env.example .env        (macOS / Linux: cp .env.example .env)
```

Open `.env` and fill it in:

| Key | What to put |
|---|---|
| `DECK_API_KEY` | A long random key. The manager uses it to control the deck. Make one with `python -c "import secrets; print('nd-' + secrets.token_urlsafe(24))"` |
| `DJANGO_SECRET_KEY` | Another long random value: `python -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `AP_PASSWORD` | The password of the deck's own setup network, 8+ characters |
| `WIFI_SSID`, `WIFI_PASSWORD` | Optional: your home WiFi. You can also set it from your phone in step 5. |
| `DECK_HOSTNAME` | Optional: the deck's name on the network (`ndeck` gives http://ndeck.local) |

`.env` stays on your PC: git ignores it, and each build reads it. Never paste its values into an issue, a screenshot or the code. A test fails if one of them appears in the project.

## 4. Flash the deck

1. Plug the board into the PC.
2. From the project folder, run `env\Scripts\python -m platformio run -t upload`.
   (On Linux or macOS: `env/bin/python -m platformio run -t upload`. Running PlatformIO through Python works even where Windows blocks `pio.exe`: see step 11.)
3. If the upload stalls at *Connecting…*, hold the **BOOT** button on the board until it starts.

The first build takes a few minutes, because it downloads the ESP32 tools once. When it's done, the deck restarts, shows the NDeck logo, then its keys.

## 5. Connect it to WiFi

1. Without saved WiFi, the deck opens its own network, **NDeck** (the password is `AP_PASSWORD`).
2. Join it from your phone. A setup page opens; if it doesn't, browse to http://192.168.4.1.
3. Pick your home WiFi, enter its password and tap **Save & reboot**.
   Without a phone: once NUI.os runs, press **Connect the deck here** (**Device** tab > **Deck WiFi**).
4. The deck is now at **http://ndeck.local**. Its IP address is in ⚙ Settings → About NDeck.

## 6. Pair it as a keyboard

On the PC, open **Settings → Bluetooth → Add device** and choose **NDeck**. The dot in the deck's top bar turns green. The built-in pages work now; try the volume keys.

## 7. Start the manager

Double-click **`start_manager.bat`**. On Linux or macOS, run `cd server`, then `../env/bin/python manage.py migrate`, then `../env/bin/python manage.py runserver 0.0.0.0:8000`.

1. Your browser opens http://127.0.0.1:8000.
2. The first time, Windows asks whether Python may use the network. Allow **Private networks** so the deck can reach the manager.
3. A short guided tour starts. You can open it again from **Help** (or <kbd>?</kbd>).

To start the manager with Windows, press Win+R, type `shell:startup`, and put a shortcut to `start_manager.bat` in that folder.

## 8. Your first setup

1. **Profiles:** create a profile. Each profile has its own pages, theme and clock screen.
2. **Keys:**
   - Click a key, choose what it does (shortcut, macro, program, media, text…) and give it a colour and an icon.
   - Use **+** next to *Pages* to add a ready-made page: games, or work pages for Windows / Linux.
3. Press **Sync to deck**. An orange dot on that button means there are changes the deck doesn't have yet.
4. **Clock screen:** set your city for the weather, and choose the cards (stocks, music, Claude Code) and the Matrix screen saver.
5. **Theme:** choose one under the deck preview. **HD** is the sharpest.

## 9. Everyday use

| You want to… | Do this |
|---|---|
| Change pages | Tap **< prev** / **next >** in the deck's top bar |
| See the clock now | Tap the moon. A tap anywhere brings the keys back. |
| Get a new password | Tap the key, left of the moon. It shows for 30 seconds; a tap hides it. |
| Change brightness, theme or labels | ⚙ on the deck |
| Open a program from a key | The key's action **Open a program**. Keep the manager running. |
| Record a macro | The **Macros** tab, then the red record button |
| Check what the deck is doing | **Device** tab: live status, services, network |

## 10. Updating

New versions are published as **Releases** on the repository. Each one lists its new features, fixes and breaking changes.

1. **Get the release:** run `git pull` (or `git checkout vX.Y.Z`), then `env\Scripts\python -m pip install -r requirements.txt`.
2. **Restart the manager:** close it and start `start_manager.bat` again. It updates its database by itself.
3. **Flash the deck by USB:** run `env\Scripts\python -m platformio run -t upload`. The deck shows **Update complete - Now running vX.Y.Z**.

The **firmware badge** in the manager's top bar tells you whether the deck needs flashing:
- **green:** the deck runs the newest firmware;
- **amber:** for example `v3.3.0 → v3.4.0`, the deck runs an older version: flash it;
- **grey:** the deck is offline.

Click the badge for the **version tracker**. It shows every release with what changed and when your deck first ran it.

There are no updates over WiFi: the firmware is always flashed by USB.

Versions are `MAJOR.MINOR.PATCH`:
- **PATCH** (3.3.0 → 3.3.1): fixes only;
- **MINOR** (3.3 → 3.4): new features, and your settings keep working;
- **MAJOR** (3 → 4): something changed in a way you need to know about. Read the release's **Breaking changes** before updating.

## 11. When something goes wrong

| Problem | Fix |
|---|---|
| Sync says *Read timed out* and the deck restarted | A power dip. Use a USB port on the PC itself, or a better cable or charger. |
| White, garbled or inverted colours | See *Troubleshooting* in [README.md](README.md#troubleshooting) (ST7789 variant, `INVERT 0`) |
| Taps land in the wrong place | Calibrate the touch screen: [README.md](README.md#troubleshooting) |
| *PC not reachable* on a program key | Start `start_manager.bat` and allow it through the firewall, then sync again |
| The deck won't reconnect by Bluetooth | Remove **NDeck** from the PC's Bluetooth list, reset the board, pair again |
| The build stops with a `.env` message | A required key is missing in `.env`: see step 3 |
| Flashing fails at once with *Application Control policy blocked this file* (`pio.exe`), or *Permission denied* | Windows 11 **Smart App Control** blocks the `pio.exe` launcher that pip creates. Run PlatformIO through Python instead: `env\Scripts\python -m platformio run -t upload`. Nothing else needs changing. |
| Upload fails with *could not open port* / *Access is denied* | Another program holds the port: close `pio device monitor`, the Arduino serial monitor or the USB companion, then try again |

Still stuck? Open an issue with:
- the firmware and manager version (the badge);
- your board variant;
- what you did and what happened;
- logs from the manager's **Logs** tab, or from `pio device monitor`.

Leave out your `.env` values.
