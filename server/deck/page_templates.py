"""Ready-made pages: popular games, and work pages for Windows and Linux. Each template is one deck page (up to 12 keys) in the same
format a profile stores its pages in (Profile.layout), so it is added with Page.from_layout().

The keys are each game's default bindings. Games where the keys are your own choice (Tibia's
hotkeys, WoW's action bars) use the usual layout: change them in the key editor if yours differ."""

# colours by role, so the same kind of key looks the same in every game
ATTACK = "#c0392b"
HEAL = "#27ae60"
MANA = "#2e6bd1"
ULT = "#8e44ad"
MOVE = "#d68910"
ITEM = "#16a085"
WEAPON = "#566573"
INFO = "#34495e"
MENU = "#5d6d7e"
DANGER = "#7b241c"


def key(label, k, icon, color, sub="", hold=False, ctrl=False, shift=False, alt=False, gui=False):
    return {"label": label, "sublabel": sub, "key": k, "icon_name": icon, "color": color,
            "action": "hold" if hold else "keys", "ctrl": ctrl, "shift": shift, "alt": alt, "gui": gui}


def media(label, m, icon, color, sub=""):
    return {"label": label, "sublabel": sub, "media": m, "icon_name": icon, "color": color, "action": "media"}


TEMPLATES = [
    {
        "id": "tibia", "name": "Tibia", "icon": "auto_fix_high", "color": "#b9770e",
        "description": "Heals, potions, spells and runes on F1-F10 (set them in Tibia's hotkey options), stop and logout.",
        "buttons": [
            key("Light heal", "F1", "healing", HEAL, "F1 exura"),
            key("Strong heal", "F2", "medical_services", HEAL, "F2 exura gran"),
            key("Health pot", "F3", "local_drink", ATTACK, "F3"),
            key("Mana pot", "F4", "water_drop", MANA, "F4"),
            key("Haste", "F5", "directions_run", MOVE, "F5 utani hur"),
            key("Attack", "F6", "flash_on", ATTACK, "F6"),
            key("Area spell", "F7", "local_fire_department", ULT, "F7"),
            key("Rune", "F8", "auto_fix_high", ULT, "F8"),
            key("Magic shld", "F9", "shield", MANA, "F9 utamo vita"),
            key("Eat food", "F10", "restaurant", ITEM, "F10"),
            key("Stop", "ESC", "stop_circle", MENU, "Esc"),
            key("Logout", "l", "logout", DANGER, "Ctrl+L", ctrl=True),
        ],
    },
    {
        "id": "lol", "name": "League of Legends", "icon": "military_tech", "color": "#1f6f8b",
        "description": "Abilities, summoner spells, ward, recall, shop, camera and scoreboard.",
        "buttons": [
            key("Q", "q", "flash_on", ATTACK, "Ability 1"),
            key("W", "w", "shield", MANA, "Ability 2"),
            key("E", "e", "directions_run", MOVE, "Ability 3"),
            key("R", "r", "whatshot", ULT, "Ultimate"),
            key("D", "d", "electric_bolt", ITEM, "Summoner 1"),
            key("F", "f", "flare", ITEM, "Summoner 2"),
            key("Ward", "4", "visibility", HEAL, "Trinket 4"),
            key("Recall", "b", "home", MANA, "B"),
            key("Shop", "p", "shopping_cart", MOVE, "P"),
            key("Cam lock", "y", "center_focus_strong", INFO, "Y"),
            key("Score", "TAB", "leaderboard", MENU, "Hold Tab", hold=True),
            key("Center", "SPACE", "my_location", INFO, "Hold Space", hold=True),
        ],
    },
    {
        "id": "dota2", "name": "Dota 2", "icon": "shield", "color": "#a93226",
        "description": "Abilities, item slots, TP scroll, select hero and shop (default Legacy keys).",
        "buttons": [
            key("Q", "q", "flash_on", ATTACK, "Ability 1"),
            key("W", "w", "shield", MANA, "Ability 2"),
            key("E", "e", "directions_run", MOVE, "Ability 3"),
            key("D", "d", "auto_fix_high", ULT, "Ability 4"),
            key("F", "f", "flare", ULT, "Ability 5"),
            key("R", "r", "whatshot", ULT, "Ultimate"),
            key("Item 1", "z", "backpack", ITEM, "Z"),
            key("Item 2", "x", "backpack", ITEM, "X"),
            key("Item 3", "c", "backpack", ITEM, "C"),
            key("TP", "t", "home", MANA, "T scroll"),
            key("Hero", "F1", "person", INFO, "F1 select"),
            key("Shop", "F4", "shopping_cart", MOVE, "F4"),
        ],
    },
    {
        "id": "cs2", "name": "Counter-Strike 2", "icon": "gps_fixed", "color": "#d4a017",
        "description": "Weapon slots, buy menu, reload, drop, use, last weapon, scoreboard and chat.",
        "buttons": [
            key("Primary", "1", "gps_fixed", WEAPON, "1"),
            key("Pistol", "2", "my_location", WEAPON, "2"),
            key("Knife", "3", "content_cut", WEAPON, "3"),
            key("Grenades", "4", "local_fire_department", ATTACK, "4"),
            key("Bomb", "5", "crisis_alert", DANGER, "5"),
            key("Buy", "b", "shopping_cart", MOVE, "B"),
            key("Reload", "r", "autorenew", ITEM, "R"),
            key("Drop", "g", "file_download", MENU, "G"),
            key("Use", "e", "front_hand", ITEM, "E defuse"),
            key("Last gun", "q", "swap_horiz", WEAPON, "Q"),
            key("Score", "TAB", "leaderboard", INFO, "Hold Tab", hold=True),
            key("Chat", "y", "chat", INFO, "Y"),
        ],
    },
    {
        "id": "valorant", "name": "Valorant", "icon": "crisis_alert", "color": "#d1495b",
        "description": "Agent abilities, weapons, spike, buy, drop, map and scoreboard.",
        "buttons": [
            key("C", "c", "flash_on", MANA, "Ability 1"),
            key("Q", "q", "flare", MANA, "Ability 2"),
            key("E", "e", "auto_fix_high", ATTACK, "Signature"),
            key("X", "x", "whatshot", ULT, "Ultimate"),
            key("Primary", "1", "gps_fixed", WEAPON, "1"),
            key("Sidearm", "2", "my_location", WEAPON, "2"),
            key("Knife", "3", "content_cut", WEAPON, "3"),
            key("Spike", "4", "crisis_alert", DANGER, "4"),
            key("Buy", "b", "shopping_cart", MOVE, "B"),
            key("Drop", "g", "file_download", MENU, "G"),
            key("Map", "m", "map", INFO, "M"),
            key("Score", "TAB", "leaderboard", INFO, "Hold Tab", hold=True),
        ],
    },
    {
        "id": "fortnite", "name": "Fortnite", "icon": "construction", "color": "#7d3c98",
        "description": "Build pieces, edit, build mode, pickaxe, weapon slots, reload and map.",
        "buttons": [
            key("Wall", "F1", "crop_square", MOVE, "F1"),
            key("Floor", "F2", "grid_view", MOVE, "F2"),
            key("Stairs", "F3", "stairs", MOVE, "F3"),
            key("Roof", "F4", "roofing", MOVE, "F4"),
            key("Edit", "g", "edit", ULT, "G"),
            key("Build", "q", "construction", ITEM, "Q mode"),
            key("Pickaxe", "f", "handyman", WEAPON, "F"),
            key("Slot 1", "1", "looks_one", WEAPON, "1"),
            key("Slot 2", "2", "looks_two", WEAPON, "2"),
            key("Slot 3", "3", "looks_3", WEAPON, "3"),
            key("Reload", "r", "autorenew", ITEM, "R"),
            key("Map", "m", "map", INFO, "M"),
        ],
    },
    {
        "id": "minecraft", "name": "Minecraft", "icon": "terrain", "color": "#5b8c2a",
        "description": "Inventory, drop, swap hands, chat, commands, debug, camera, screenshot and more.",
        "buttons": [
            key("Inventory", "e", "inventory_2", ITEM, "E"),
            key("Drop", "q", "file_download", MENU, "Q"),
            key("Swap hand", "f", "swap_horiz", MOVE, "F offhand"),
            key("Chat", "t", "chat", INFO, "T"),
            key("Command", "/", "terminal", INFO, "/"),
            key("Debug", "F3", "bug_report", MENU, "F3 coords"),
            key("Camera", "F5", "videocam", MOVE, "F5 view"),
            key("Screenshot", "F2", "photo_camera", HEAL, "F2"),
            key("Fullscreen", "F11", "fullscreen", MENU, "F11"),
            key("Advances", "l", "military_tech", ULT, "L"),
            key("Players", "TAB", "group_work", INFO, "Hold Tab", hold=True),
            key("Pause", "ESC", "pause_circle", DANGER, "Esc"),
        ],
    },
    {
        "id": "gtav", "name": "GTA V", "icon": "directions_car", "color": "#2e8b57",
        "description": "Vehicle, weapon wheel, cover, phone, interaction menu, horn and camera.",
        "buttons": [
            key("Vehicle", "f", "directions_car", MOVE, "F enter/exit"),
            key("Weapons", "TAB", "radar", WEAPON, "Hold Tab", hold=True),
            key("Reload", "r", "autorenew", ITEM, "R"),
            key("Throw", "g", "local_fire_department", ATTACK, "G"),
            key("Cover", "q", "shield", MANA, "Q"),
            key("Phone", "UP", "phone_iphone", INFO, "Up arrow"),
            key("Menu", "m", "menu", MENU, "M interaction"),
            key("Lights", "h", "light_mode", MOVE, "H"),
            key("Horn", "e", "campaign", ULT, "Hold E", hold=True),
            key("Camera", "v", "videocam", INFO, "V"),
            key("Handbrake", "SPACE", "do_not_disturb_on", DANGER, "Hold Space", hold=True),
            key("Pause", "p", "pause_circle", MENU, "P"),
        ],
    },
    {
        "id": "apex", "name": "Apex Legends", "icon": "rocket_launch", "color": "#b03a2e",
        "description": "Tactical, ultimate, weapons, heals, grenade, melee, inventory and map.",
        "buttons": [
            key("Tactical", "q", "flash_on", MANA, "Q"),
            key("Ultimate", "z", "whatshot", ULT, "Z"),
            key("Weapon 1", "1", "looks_one", WEAPON, "1"),
            key("Weapon 2", "2", "looks_two", WEAPON, "2"),
            key("Holster", "3", "pan_tool", MENU, "3"),
            key("Heal", "4", "healing", HEAL, "4"),
            key("Reload", "r", "autorenew", ITEM, "R"),
            key("Interact", "e", "front_hand", ITEM, "E"),
            key("Grenade", "g", "local_fire_department", ATTACK, "G"),
            key("Melee", "v", "sports_martial_arts", ATTACK, "V"),
            key("Inventory", "TAB", "backpack", INFO, "Tab"),
            key("Map", "m", "map", INFO, "M"),
        ],
    },
    {
        "id": "pubg", "name": "PUBG: Battlegrounds", "icon": "my_location", "color": "#c9a227",
        "description": "Weapon slots, throwables, reload, interact, inventory, map, fire mode and stances.",
        "buttons": [
            key("Primary", "1", "looks_one", WEAPON, "1"),
            key("Secondary", "2", "looks_two", WEAPON, "2"),
            key("Pistol", "3", "looks_3", WEAPON, "3"),
            key("Throwable", "5", "local_fire_department", ATTACK, "5"),
            key("Reload", "r", "autorenew", ITEM, "R"),
            key("Interact", "f", "front_hand", ITEM, "F"),
            key("Inventory", "TAB", "backpack", INFO, "Tab"),
            key("Map", "m", "map", INFO, "M"),
            key("Holster", "x", "pan_tool", MENU, "X"),
            key("Fire mode", "b", "tune", ULT, "B"),
            key("Prone", "z", "airline_seat_flat", MOVE, "Z"),
            key("Crouch", "c", "accessibility", MOVE, "C"),
        ],
    },
    {
        "id": "wow", "name": "World of Warcraft", "icon": "castle", "color": "#1a5276",
        "description": "Action bar 1-6 and the main windows: map, bags, character, spellbook, talents, quests.",
        "buttons": [
            key("Action 1", "1", "looks_one", ATTACK, "1"),
            key("Action 2", "2", "looks_two", ATTACK, "2"),
            key("Action 3", "3", "looks_3", ATTACK, "3"),
            key("Action 4", "4", "looks_4", MANA, "4"),
            key("Action 5", "5", "looks_5", MANA, "5"),
            key("Action 6", "6", "looks_6", HEAL, "6"),
            key("Map", "m", "map", INFO, "M"),
            key("Bags", "b", "backpack", ITEM, "B"),
            key("Character", "c", "person", MOVE, "C"),
            key("Spellbook", "p", "menu_book", ULT, "P"),
            key("Talents", "n", "account_tree", ULT, "N"),
            key("Quests", "l", "flag", MENU, "L"),
        ],
    },
    {
        "id": "gaming-tools", "name": "Gaming tools", "icon": "sports_esports", "color": "#2c3e50",
        "description": "Xbox Game Bar capture, Discord mute, Steam overlay, volume and Task Manager: for any game.",
        "buttons": [
            key("Game Bar", "g", "sports_esports", HEAL, "Win+G", gui=True),
            key("Screenshot", "PRTSC", "photo_camera", MANA, "Win+Alt+PrtSc", gui=True, alt=True),
            key("Clip 30s", "g", "videocam", ULT, "Win+Alt+G", gui=True, alt=True),
            key("Record", "r", "fiber_manual_record", ATTACK, "Win+Alt+R", gui=True, alt=True),
            key("Mic", "m", "mic", MOVE, "Win+Alt+M", gui=True, alt=True),
            key("Discord", "m", "headset_mic", "#5865f2", "Ctrl+Shift+M", ctrl=True, shift=True),
            key("Deafen", "d", "headset_off", "#5865f2", "Ctrl+Shift+D", ctrl=True, shift=True),
            key("Steam", "TAB", "menu", INFO, "Shift+Tab", shift=True),
            media("Vol +", "VOLUME_UP", "volume_up", WEAPON),
            media("Vol -", "VOLUME_DOWN", "volume_down", WEAPON),
            media("Mute", "MUTE", "volume_off", WEAPON),
            key("Task Mgr", "ESC", "monitor_heart", DANGER, "Ctrl+Shift+Esc", ctrl=True, shift=True),
        ],
    },
]

# ---------------- work pages: the same four pages for Windows and for Linux (GNOME / Ubuntu) ----------------
# Only letters, F-keys and named keys: symbol keys (` / \) sit elsewhere on non-US layouts (ABNT2...).
EDIT = "#2e6bd1"
GO = "#16a085"
RUN = "#27ae60"
STOP = "#c0392b"
GIT = "#d35400"
VIEW = "#5d6d7e"
CALL = "#8e44ad"
WIN = "#34495e"


def _coding(os_):
    win = os_ == "windows"
    return [
        key("Commands", "p", "terminal", VIEW, "Ctrl+Shift+P", ctrl=True, shift=True),
        key("Quick open", "p", "search", GO, "Ctrl+P", ctrl=True),
        key("Terminal", "j", "keyboard_command_key", VIEW, "Ctrl+J", ctrl=True),
        key("Save", "s", "save", EDIT, "Ctrl+S", ctrl=True),
        key("Find all", "f", "find_in_page", GO, "Ctrl+Shift+F", ctrl=True, shift=True),
        key("Go to def", "F12", "arrow_forward", GO, "F12"),
        key("Rename", "F2", "edit", EDIT, "F2"),
        key("Format", "f", "format_align_left", EDIT, "Shift+Alt+F", shift=True, alt=True) if win
        else key("Format", "i", "format_align_left", EDIT, "Ctrl+Shift+I", ctrl=True, shift=True),
        key("Run/Debug", "F5", "play_arrow", RUN, "F5"),
        key("Stop", "F5", "stop", STOP, "Shift+F5", shift=True),
        key("Git", "g", "commit", GIT, "Ctrl+Shift+G", ctrl=True, shift=True),
        key("Sidebar", "b", "view_sidebar", VIEW, "Ctrl+B", ctrl=True),
    ]


def _meetings():                       # Zoom: the same keys on Windows and Linux
    return [
        key("Mute", "a", "mic_off", STOP, "Alt+A", alt=True),
        key("Camera", "v", "videocam", CALL, "Alt+V", alt=True),
        key("Share", "s", "screen_share", RUN, "Alt+S", alt=True),
        key("Hand", "y", "back_hand", GIT, "Alt+Y", alt=True),
        key("Chat", "h", "chat", EDIT, "Alt+H", alt=True),
        key("People", "u", "group", EDIT, "Alt+U", alt=True),
        key("Record", "r", "fiber_manual_record", STOP, "Alt+R", alt=True),
        key("Full screen", "f", "fullscreen", VIEW, "Alt+F", alt=True),
        key("Gallery", "F2", "grid_view", VIEW, "Alt+F2", alt=True),
        media("Vol +", "VOLUME_UP", "volume_up", WIN),
        media("Vol -", "VOLUME_DOWN", "volume_down", WIN),
        key("Leave", "q", "call_end", DANGER, "Alt+Q", alt=True),
    ]


def _desktop(os_):
    if os_ == "windows":
        return [
            key("Desktop", "d", "desktop_windows", WIN, "Win+D", gui=True),
            key("Task view", "TAB", "view_carousel", VIEW, "Win+Tab", gui=True),
            key("Snap left", "LEFT", "west", GO, "Win+Left", gui=True),
            key("Snap right", "RIGHT", "east", GO, "Win+Right", gui=True),
            key("Maximize", "UP", "open_in_full", GO, "Win+Up", gui=True),
            key("Explorer", "e", "folder", GIT, "Win+E", gui=True),
            key("Snip", "s", "screenshot_monitor", CALL, "Win+Shift+S", gui=True, shift=True),
            key("Clipboard", "v", "content_paste", EDIT, "Win+V", gui=True),
            key("Prev desk", "LEFT", "first_page", VIEW, "Ctrl+Win+Left", ctrl=True, gui=True),
            key("Next desk", "RIGHT", "last_page", VIEW, "Ctrl+Win+Right", ctrl=True, gui=True),
            key("Lock", "l", "lock", STOP, "Win+L", gui=True),
            key("Task Mgr", "ESC", "monitor_heart", DANGER, "Ctrl+Shift+Esc", ctrl=True, shift=True),
        ]
    return [
        key("Desktop", "d", "desktop_windows", WIN, "Super+D", gui=True),
        key("Overview", "s", "view_carousel", VIEW, "Super+S", gui=True),
        key("Snap left", "LEFT", "west", GO, "Super+Left", gui=True),
        key("Snap right", "RIGHT", "east", GO, "Super+Right", gui=True),
        key("Maximize", "UP", "open_in_full", GO, "Super+Up", gui=True),
        key("Files", "e", "folder", GIT, "Super+E", gui=True),
        key("Screenshot", "PRTSC", "screenshot_monitor", CALL, "Print"),
        key("Terminal", "t", "terminal", EDIT, "Ctrl+Alt+T", ctrl=True, alt=True),
        key("Prev space", "PAGEUP", "first_page", VIEW, "Super+PgUp", gui=True),
        key("Next space", "PAGEDOWN", "last_page", VIEW, "Super+PgDn", gui=True),
        key("Lock", "l", "lock", STOP, "Super+L", gui=True),
        key("Close", "F4", "close", DANGER, "Alt+F4", alt=True),
    ]


def _office(os_):
    win = os_ == "windows"
    return [
        key("Copy", "c", "content_copy", EDIT, "Ctrl+C", ctrl=True),
        key("Paste", "v", "content_paste", EDIT, "Ctrl+V", ctrl=True),
        key("Cut", "x", "content_cut", EDIT, "Ctrl+X", ctrl=True),
        key("Undo", "z", "undo", GIT, "Ctrl+Z", ctrl=True),
        key("Redo", "y", "redo", GIT, "Ctrl+Y", ctrl=True) if win
        else key("Redo", "z", "redo", GIT, "Ctrl+Shift+Z", ctrl=True, shift=True),
        key("Select all", "a", "select_all", VIEW, "Ctrl+A", ctrl=True),
        key("Find", "f", "search", GO, "Ctrl+F", ctrl=True),
        key("Save", "s", "save", RUN, "Ctrl+S", ctrl=True),
        key("New tab", "t", "add_box", GO, "Ctrl+T", ctrl=True),
        key("Close tab", "w", "close", STOP, "Ctrl+W", ctrl=True),
        key("Reopen tab", "t", "restore_page", GO, "Ctrl+Shift+T", ctrl=True, shift=True),
        key("Emoji", ".", "mood", CALL, "Win+.", gui=True) if win else key("Print", "p", "print", VIEW, "Ctrl+P", ctrl=True),
    ]


_OS = {"windows": "Windows", "linux": "Linux"}
_WORK = [
    ("coding", "Coding", "code", "#2e6bd1",
     "VS Code: command palette, quick open, terminal, find, go to definition, rename, format, run, Git."),
    ("meetings", "Meetings", "videocam", "#8e44ad",
     "Zoom: mute, camera, share, raise hand, chat, people, record, gallery, volume and leave."),
    ("desktop", "Desktop", "desktop_windows", "#34495e", None),
    ("office", "Office & web", "description", "#16a085",
     "Copy, paste, cut, undo, redo, find, save, and browser tabs (new, close, reopen)."),
]
_DESKTOP_DESC = {
    "windows": "Show desktop, task view, snap windows, Explorer, snip, clipboard history, virtual desktops, lock.",
    "linux": "GNOME / Ubuntu: desktop, overview, snap windows, Files, screenshot, terminal, workspaces, lock.",
}
for _os in ("windows", "linux"):
    for _id, _name, _icon, _color, _desc in _WORK:
        TEMPLATES.append({
            "id": f"work-{_id}-{_os}", "kind": "work", "os": _os, "name": _name, "icon": _icon, "color": _color,
            "page_name": f"{_name} {'Win' if _os == 'windows' else 'Linux'}",
            "description": _desc or _DESKTOP_DESC[_os],
            "buttons": {"coding": lambda: _coding(_os), "meetings": _meetings,
                        "desktop": lambda: _desktop(_os), "office": lambda: _office(_os)}[_id](),
        })

_BUTTON_DEFAULTS = {"hide_label": False, "sublabel": "", "ctrl": False, "shift": False, "alt": False,
                    "gui": False, "key": "", "media": "", "text": "", "app_target": "", "app_args": "",
                    "macro_id": None, "icon_image": ""}


def _page(t):
    return {"name": t.get("page_name", t["name"])[:24], "buttons": [{**_BUTTON_DEFAULTS, **b, "position": i}
                                                for i, b in enumerate(t["buttons"])]}


def get(template_id):
    """The template as a page (Profile.layout format), or None."""
    t = next((t for t in TEMPLATES if t["id"] == template_id), None)
    return _page(t) if t else None


def catalog():
    """What the web page lists: id, name, icon, colour, description and the keys."""
    return [{"id": t["id"], "name": t["name"], "icon": t["icon"], "color": t["color"],
             "kind": t.get("kind", "game"), "os": t.get("os", ""),
             "description": t["description"], "page": _page(t)} for t in TEMPLATES]
