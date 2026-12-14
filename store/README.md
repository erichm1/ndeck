# NDeck Store: writing an add-on

An add-on is one JSON file in `store/addons/`, named after its id (`my-app.json`). It holds up to 4 pages of up to 12 keys, and the macros those keys play. NUI.os reads `store/catalog.json` from GitHub, so a merged add-on shows in everyone's **Store** tab.

## The file

```json
{
  "id": "my-app",
  "name": "My App",
  "version": "1.0.0",
  "author": "Your name",
  "category": "office",
  "icon": "star",
  "color": "#2e6bd1",
  "os": "windows",
  "description": "What the pages do, in one or two sentences (240 characters at most).",
  "macros": [
    {"name": "Select line", "delay_mode": "fixed", "fixed_delay_ms": 15,
     "steps": [{"op": "tap", "key": "HOME"}, {"op": "down", "key": "SHIFT"},
               {"op": "tap", "key": "END"}, {"op": "up", "key": "SHIFT"}]}
  ],
  "pages": [
    {"name": "My App", "buttons": [
      {"position": 0, "label": "Save", "sublabel": "Ctrl+S", "key": "s", "ctrl": true,
       "icon_name": "save", "color": "#27ae60"},
      {"position": 1, "label": "Vol +", "action": "media", "media": "VOLUME_UP",
       "icon_name": "volume_up", "color": "#34495e"},
      {"position": 2, "label": "Line", "action": "macro", "macro": "Select line",
       "icon_name": "select_all", "color": "#16a085"}
    ]}
  ]
}
```

| Field | Rules |
|---|---|
| `id` | 3 to 40 of `a-z`, `0-9` and `-`; the file's name |
| `version` | `1.0.0`. Raise it when you change the add-on: decks that have it then see **Update** |
| `category` | `meetings`, `chat`, `browser`, `creative`, `office`, `writing`, `coding`, `games`, `media` or `system` |
| `icon`, `icon_name` | a [Material icon](https://fonts.google.com/icons) name, like `volume_up` |
| `color` | `#rrggbb` |
| `os` | `windows`, `linux`, `mac`, or empty when the keys work everywhere |
| `position` | 0 to 11: left to right, top to bottom. Leave it out to fill the keys in order |
| `label` / `sublabel` | at most 12 / 14 characters |

**Actions:** `keys` (the default: `key` plus `ctrl`, `shift`, `alt`, `gui`), `hold`, `media` (a media key such as `PLAY_PAUSE` or `VOLUME_UP`), `text` (types `text`), `macro` (names one of the add-on's `macros`), `sleep`, `player`, `claude`, `markets`, `prompt`, `none`.

Keys that open programs, files or websites (`app`) aren't allowed in the Store, and neither are pictures (use `icon_name`).

**Macro steps:** `{"op": "tap" | "down" | "up", "key": "..."}`, `{"op": "text", "text": "..."}`, `{"op": "delay", "ms": 100}` and `{"op": "media", "media": "..."}`. Modifiers are `CTRL`, `SHIFT`, `ALT` and `WIN`. The `play_mode` (default `once`), `repeat`, `delay_mode` (default `none`) and `fixed_delay_ms` work as in the Macros tab.

Use the app's **default** shortcuts, and say in the description when a key only works once the user sets it in the app.

## Check it and build the catalog

From the project folder:

```bash
python tools/store_build.py            # checks every add-on and writes store/catalog.json
python tools/store_build.py --check    # only checks (the tests run this too)
```

Each time an add-on is added, changed or removed, the catalog's version goes up (1.0.0, then 1.1.0...) and the
Store section of the main README.md shows it with the list of add-ons.

Commit your `store/addons/<id>.json` together with the new `store/catalog.json` and `README.md`, and open a pull request.
