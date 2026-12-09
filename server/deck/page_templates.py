"""Ready-made pages: popular games, streaming & media (players, streaming, calls), and work pages for Windows and Linux. Each template is one deck page (up to 12 keys) in the same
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

# ---------------- more games (default keys; only keys the deck can send: no Shift or Ctrl alone) ----------------
TEMPLATES += [
    {
        "id": "overwatch2", "name": "Overwatch 2", "icon": "bolt", "color": "#f99e1a",
        "description": "Ultimate, ability 2, melee, reload, weapons, comms wheel, hero select and scoreboard.",
        "buttons": [
            key("Ultimate", "q", "whatshot", ULT, "Q"),
            key("Ability 2", "e", "flash_on", MANA, "E"),
            key("Melee", "v", "sports_mma", ATTACK, "V"),
            key("Reload", "r", "autorenew", WEAPON, "R"),
            key("Interact", "f", "touch_app", ITEM, "F"),
            key("Weapon 1", "1", "looks_one", WEAPON, "1"),
            key("Weapon 2", "2", "looks_two", WEAPON, "2"),
            key("Comms", "c", "campaign", MOVE, "Hold C", hold=True),
            key("Jump", "SPACE", "north", MOVE, "Space"),
            key("Hero", "h", "groups", INFO, "H select"),
            key("Chat", "ENTER", "chat", MENU, "Enter"),
            key("Score", "TAB", "leaderboard", MENU, "Hold Tab", hold=True),
        ],
    },
    {
        "id": "rocket-league", "name": "Rocket League", "icon": "sports_soccer", "color": "#1f75fe",
        "description": "Ball cam, air roll, the four quick chats, chat, scoreboard, training reset and menu.",
        "buttons": [
            key("Ball cam", "SPACE", "sports_soccer", INFO, "Space"),
            key("Roll left", "q", "rotate_left", MOVE, "Q air roll"),
            key("Roll right", "e", "rotate_right", MOVE, "E air roll"),
            key("Info", "1", "info", MANA, "1 quick chat"),
            key("Compliment", "2", "thumb_up", HEAL, "2 quick chat"),
            key("Reaction", "3", "mood", ULT, "3 quick chat"),
            key("Apology", "4", "sentiment_dissatisfied", ATTACK, "4 quick chat"),
            key("Chat", "t", "chat", MENU, "T"),
            key("Team chat", "y", "forum", MENU, "Y"),
            key("Score", "TAB", "leaderboard", INFO, "Hold Tab", hold=True),
            key("Reset", "BACKSPACE", "restart_alt", ITEM, "Backspace"),
            key("Menu", "ESC", "menu", DANGER, "Esc"),
        ],
    },
    {
        "id": "diablo4", "name": "Diablo IV", "icon": "local_fire_department", "color": "#8b1a1a",
        "description": "Skills 1-4, potion, evade, map, inventory, character, quests, town portal and emotes.",
        "buttons": [
            key("Skill 1", "1", "looks_one", ATTACK, "1"),
            key("Skill 2", "2", "looks_two", ATTACK, "2"),
            key("Skill 3", "3", "looks_3", ULT, "3"),
            key("Skill 4", "4", "looks_4", ULT, "4"),
            key("Potion", "q", "local_drink", HEAL, "Q"),
            key("Evade", "SPACE", "directions_run", MOVE, "Space"),
            key("Map", "TAB", "map", INFO, "Tab"),
            key("Inventory", "i", "backpack", ITEM, "I"),
            key("Character", "c", "person", MENU, "C"),
            key("Quests", "j", "flag", MENU, "J"),
            key("Portal", "t", "home", MANA, "T town portal"),
            key("Emotes", "e", "mood", INFO, "E"),
        ],
    },
    {
        "id": "poe", "name": "Path of Exile", "icon": "diamond", "color": "#7d5a2b",
        "description": "Flasks 1-5, skills on Q W E R T, inventory and the passive tree.",
        "buttons": [
            key("Flask 1", "1", "local_drink", HEAL, "1 life"),
            key("Flask 2", "2", "local_drink", HEAL, "2"),
            key("Flask 3", "3", "local_drink", MANA, "3"),
            key("Flask 4", "4", "local_drink", ITEM, "4"),
            key("Flask 5", "5", "local_drink", ITEM, "5"),
            key("Skill Q", "q", "flash_on", ATTACK, "Q"),
            key("Skill W", "w", "flash_on", ATTACK, "W"),
            key("Skill E", "e", "flash_on", ULT, "E"),
            key("Skill R", "r", "flash_on", ULT, "R"),
            key("Skill T", "t", "flash_on", MOVE, "T"),
            key("Inventory", "i", "backpack", MENU, "I"),
            key("Passives", "p", "account_tree", INFO, "P"),
        ],
    },
    {
        "id": "genshin", "name": "Genshin Impact", "icon": "auto_awesome", "color": "#4a7fb5",
        "description": "Elemental skill and burst, pick up, the four party members, map, bag, characters, party and quests.",
        "buttons": [
            key("Skill", "e", "auto_awesome", MANA, "E"),
            key("Burst", "q", "whatshot", ULT, "Q"),
            key("Pick up", "f", "touch_app", ITEM, "F"),
            key("Member 1", "1", "looks_one", HEAL, "1"),
            key("Member 2", "2", "looks_two", HEAL, "2"),
            key("Member 3", "3", "looks_3", HEAL, "3"),
            key("Member 4", "4", "looks_4", HEAL, "4"),
            key("Map", "m", "map", INFO, "M"),
            key("Bag", "b", "backpack", MOVE, "B"),
            key("Characters", "c", "person", MENU, "C"),
            key("Party", "l", "groups", MENU, "L"),
            key("Quests", "j", "flag", MENU, "J"),
        ],
    },
    {
        "id": "tf2", "name": "Team Fortress 2", "icon": "construction", "color": "#b8383b",
        "description": "Weapon slots, reload, taunt, inspect, call for a medic, the voice menus, scoreboard and drop the intel.",
        "buttons": [
            key("Primary", "1", "looks_one", WEAPON, "1"),
            key("Secondary", "2", "looks_two", WEAPON, "2"),
            key("Melee", "3", "sports_mma", ATTACK, "3"),
            key("Reload", "r", "autorenew", WEAPON, "R"),
            key("Medic!", "e", "medical_services", HEAL, "E"),
            key("Taunt", "g", "celebration", ULT, "G"),
            key("Inspect", "f", "search", INFO, "F"),
            key("Voice 1", "z", "record_voice_over", MOVE, "Z"),
            key("Voice 2", "x", "record_voice_over", MOVE, "X"),
            key("Voice 3", "c", "record_voice_over", MOVE, "C"),
            key("Drop intel", "l", "flag", ITEM, "L"),
            key("Score", "TAB", "leaderboard", MENU, "Hold Tab", hold=True),
        ],
    },
    {
        "id": "tarkov", "name": "Escape from Tarkov", "icon": "backpack", "color": "#5a5a3c",
        "description": "Inventory, lean, interact, grenade, light, night vision, fire mode, prone, inspect, magazine check and time.",
        "buttons": [
            key("Inventory", "TAB", "backpack", MENU, "Tab"),
            key("Lean left", "q", "west", MOVE, "Q"),
            key("Lean right", "e", "east", MOVE, "E"),
            key("Interact", "f", "touch_app", ITEM, "F"),
            key("Grenade", "g", "brightness_high", ATTACK, "G"),
            key("Light", "t", "flashlight_on", INFO, "T"),
            key("Night vis.", "n", "visibility", MANA, "N"),
            key("Fire mode", "b", "tune", WEAPON, "B"),
            key("Prone", "x", "airline_seat_flat", MOVE, "X"),
            key("Inspect", "l", "search", WEAPON, "L"),
            key("Mag check", "t", "inventory", WEAPON, "Alt+T", alt=True),
            key("Time", "o", "schedule", INFO, "O, twice=exits"),
        ],
    },
    {
        "id": "rust", "name": "Rust", "icon": "handyman", "color": "#a0522d",
        "description": "Inventory, crafting, map, chat, use, reload and the hotbar slots 1-6.",
        "buttons": [
            key("Inventory", "TAB", "backpack", MENU, "Tab"),
            key("Craft", "q", "handyman", ITEM, "Q"),
            key("Map", "g", "map", INFO, "Hold G", hold=True),
            key("Chat", "t", "chat", MENU, "T"),
            key("Use", "e", "touch_app", MOVE, "E"),
            key("Reload", "r", "autorenew", WEAPON, "R"),
            key("Slot 1", "1", "looks_one", WEAPON, "1"),
            key("Slot 2", "2", "looks_two", WEAPON, "2"),
            key("Slot 3", "3", "looks_3", WEAPON, "3"),
            key("Slot 4", "4", "looks_4", WEAPON, "4"),
            key("Slot 5", "5", "looks_5", WEAPON, "5"),
            key("Slot 6", "6", "looks_6", WEAPON, "6"),
        ],
    },
    {
        "id": "stardew", "name": "Stardew Valley", "icon": "agriculture", "color": "#4f9a3a",
        "description": "Menu, journal, map, chat and the first eight toolbar slots.",
        "buttons": [
            key("Menu", "e", "menu", MENU, "E"),
            key("Journal", "f", "menu_book", INFO, "F"),
            key("Map", "m", "map", INFO, "M"),
            key("Chat", "t", "chat", MENU, "T"),
            key("Slot 1", "1", "looks_one", HEAL, "1"),
            key("Slot 2", "2", "looks_two", HEAL, "2"),
            key("Slot 3", "3", "looks_3", HEAL, "3"),
            key("Slot 4", "4", "looks_4", HEAL, "4"),
            key("Slot 5", "5", "looks_5", ITEM, "5"),
            key("Slot 6", "6", "looks_6", ITEM, "6"),
            key("Slot 7", "7", "filter_7", ITEM, "7"),
            key("Slot 8", "8", "filter_8", ITEM, "8"),
        ],
    },
    {
        "id": "valheim", "name": "Valheim", "icon": "forest", "color": "#3e5c3a",
        "description": "Inventory, map, use, Forsaken power, sit and the hotbar slots 1-7.",
        "buttons": [
            key("Inventory", "TAB", "backpack", MENU, "Tab"),
            key("Map", "m", "map", INFO, "M"),
            key("Use", "e", "touch_app", ITEM, "E"),
            key("Power", "f", "bolt", ULT, "F Forsaken"),
            key("Sit", "x", "chair", MOVE, "X"),
            key("Slot 1", "1", "looks_one", WEAPON, "1"),
            key("Slot 2", "2", "looks_two", WEAPON, "2"),
            key("Slot 3", "3", "looks_3", WEAPON, "3"),
            key("Slot 4", "4", "looks_4", WEAPON, "4"),
            key("Slot 5", "5", "looks_5", WEAPON, "5"),
            key("Slot 6", "6", "looks_6", WEAPON, "6"),
            key("Slot 7", "7", "filter_7", WEAPON, "7"),
        ],
    },
]

# ---------------- streaming & media: watching, streaming and calls (kind "stream") ----------------
# Browser players (YouTube, Twitch, Netflix) answer while their page has the focus. OBS has no
# default hotkeys: its page sends F13-F24, which no keyboard has, so they never clash; bind each
# one in OBS (Settings > Hotkeys: click the box, then touch the key on the deck).
RED = "#e62117"
TWITCH = "#9146ff"
SPOT = "#1db954"
NFLX = "#e50914"
OBS = "#302e31"
VLC = "#f48b00"
TEAMS = "#5b5fc7"
MEET = "#00897b"
DISC = "#5865f2"
AUD = "#0b5394"
_STREAM = [
    ("youtube", "YouTube", "smart_display", RED,
     "Play / pause, 10 s back and forward, mute, full screen, captions, theater, mini player, next and previous video, volume.", [
        key("Play/pause", "k", "play_arrow", RED, "K"),
        key("Back 10s", "j", "replay_10", VIEW, "J"),
        key("Fwd 10s", "l", "forward_10", VIEW, "L"),
        key("Mute", "m", "volume_off", WIN, "M"),
        key("Full screen", "f", "fullscreen", VIEW, "F"),
        key("Captions", "c", "closed_caption", EDIT, "C"),
        key("Theater", "t", "aspect_ratio", VIEW, "T"),
        key("Mini player", "i", "picture_in_picture", VIEW, "I"),
        key("Next video", "n", "skip_next", GO, "Shift+N", shift=True),
        key("Prev video", "p", "skip_previous", GO, "Shift+P", shift=True),
        key("Vol +", "UP", "volume_up", WIN, "Up"),
        key("Vol -", "DOWN", "volume_down", WIN, "Down"),
    ]),
    ("twitch", "Twitch", "live_tv", TWITCH,
     "Play / pause, mute, full screen, theater mode, clip, volume, and the browser's back, reload, new and close tab.", [
        key("Play/pause", "SPACE", "play_arrow", TWITCH, "Space"),
        key("Mute", "m", "volume_off", WIN, "M"),
        key("Full screen", "f", "fullscreen", VIEW, "F"),
        key("Theater", "t", "aspect_ratio", VIEW, "Alt+T", alt=True),
        key("Clip", "x", "content_cut", CALL, "Alt+X", alt=True),
        key("Vol +", "UP", "volume_up", WIN, "Up"),
        key("Vol -", "DOWN", "volume_down", WIN, "Down"),
        key("Back", "LEFT", "arrow_back", GO, "Alt+Left", alt=True),
        key("Reload", "F5", "refresh", GO, "F5"),
        key("New tab", "t", "add_box", GO, "Ctrl+T", ctrl=True),
        key("Close tab", "w", "close", STOP, "Ctrl+W", ctrl=True),
        media("Play media", "PLAY_PAUSE", "play_circle", TWITCH),
    ]),
    ("obs", "OBS Studio", "videocam", OBS,
     "Stream, record, pause, replay buffer, four scenes and mutes on F13-F24: bind each one in OBS > Settings > Hotkeys.", [
        key("Go live", "F13", "sensors", STOP, "F13"),
        key("End stream", "F14", "sensors_off", DANGER, "F14"),
        key("Record", "F15", "fiber_manual_record", STOP, "F15"),
        key("Stop rec", "F16", "stop", DANGER, "F16"),
        key("Pause rec", "F17", "pause", GIT, "F17"),
        key("Replay", "F18", "replay", CALL, "F18 save"),
        key("Scene 1", "F19", "looks_one", EDIT, "F19"),
        key("Scene 2", "F20", "looks_two", EDIT, "F20"),
        key("Scene 3", "F21", "looks_3", EDIT, "F21"),
        key("Scene 4", "F22", "looks_4", EDIT, "F22"),
        key("Mic", "F23", "mic_off", WIN, "F23 mute"),
        key("Desktop", "F24", "volume_off", WIN, "F24 mute"),
    ]),
    ("discord", "Discord", "headset_mic", DISC,
     "Mute, deafen, answer or decline a call, quick switcher, servers, members, inbox, pins and upload.", [
        key("Mute", "m", "mic_off", DISC, "Ctrl+Shift+M", ctrl=True, shift=True),
        key("Deafen", "d", "headset_off", DISC, "Ctrl+Shift+D", ctrl=True, shift=True),
        key("Answer", "ENTER", "call", RUN, "Ctrl+Enter", ctrl=True),
        key("Decline", "ESC", "call_end", STOP, "Esc"),
        key("Switcher", "k", "search", GO, "Ctrl+K", ctrl=True),
        key("Prev server", "UP", "keyboard_arrow_up", VIEW, "Ctrl+Alt+Up", ctrl=True, alt=True),
        key("Next server", "DOWN", "keyboard_arrow_down", VIEW, "Ctrl+Alt+Down", ctrl=True, alt=True),
        key("Members", "u", "group", EDIT, "Ctrl+U", ctrl=True),
        key("Inbox", "i", "inbox", EDIT, "Ctrl+I", ctrl=True),
        key("Pins", "p", "push_pin", EDIT, "Ctrl+P", ctrl=True),
        key("Upload", "u", "upload", GIT, "Ctrl+Shift+U", ctrl=True, shift=True),
        key("Mark read", "ESC", "done_all", VIEW, "Shift+Esc", shift=True),
    ]),
    ("spotify", "Spotify", "library_music", SPOT,
     "Play / pause, next, previous, volume, shuffle, repeat, search, like, back and the media keys.", [
        media("Play/pause", "PLAY_PAUSE", "play_arrow", SPOT),
        media("Next", "NEXT_TRACK", "skip_next", SPOT),
        media("Previous", "PREVIOUS_TRACK", "skip_previous", SPOT),
        key("Vol +", "UP", "volume_up", WIN, "Ctrl+Up", ctrl=True),
        key("Vol -", "DOWN", "volume_down", WIN, "Ctrl+Down", ctrl=True),
        key("Shuffle", "s", "shuffle", GO, "Ctrl+S", ctrl=True),
        key("Repeat", "r", "repeat", GO, "Ctrl+R", ctrl=True),
        key("Search", "l", "search", EDIT, "Ctrl+L", ctrl=True),
        key("Like", "b", "favorite", CALL, "Alt+Shift+B", alt=True, shift=True),
        key("Back", "LEFT", "arrow_back", VIEW, "Alt+Left", alt=True),
        key("Forward", "RIGHT", "arrow_forward", VIEW, "Alt+Right", alt=True),
        media("Mute", "MUTE", "volume_off", WIN),
    ]),
    ("netflix", "Netflix", "movie", NFLX,
     "Play / pause, full screen, mute, 10 s back and forward, volume, skip intro and exit full screen.", [
        key("Play/pause", "SPACE", "play_arrow", NFLX, "Space"),
        key("Full screen", "f", "fullscreen", VIEW, "F"),
        key("Mute", "m", "volume_off", WIN, "M"),
        key("Back 10s", "LEFT", "replay_10", VIEW, "Left"),
        key("Fwd 10s", "RIGHT", "forward_10", VIEW, "Right"),
        key("Vol +", "UP", "volume_up", WIN, "Up"),
        key("Vol -", "DOWN", "volume_down", WIN, "Down"),
        key("Skip intro", "s", "fast_forward", GO, "S"),
        key("Exit full", "ESC", "fullscreen_exit", STOP, "Esc"),
    ]),
    ("vlc", "VLC", "play_circle", VLC,
     "Play / pause, full screen, mute, next and previous, volume, 10 s jumps, subtitles, audio track and frame by frame.", [
        key("Play/pause", "SPACE", "play_arrow", VLC, "Space"),
        key("Full screen", "f", "fullscreen", VIEW, "F"),
        key("Mute", "m", "volume_off", WIN, "M"),
        key("Next", "n", "skip_next", GO, "N"),
        key("Previous", "p", "skip_previous", GO, "P"),
        key("Vol +", "UP", "volume_up", WIN, "Ctrl+Up", ctrl=True),
        key("Vol -", "DOWN", "volume_down", WIN, "Ctrl+Down", ctrl=True),
        key("Back 10s", "LEFT", "replay_10", VIEW, "Alt+Left", alt=True),
        key("Fwd 10s", "RIGHT", "forward_10", VIEW, "Alt+Right", alt=True),
        key("Subtitles", "v", "closed_caption", EDIT, "V"),
        key("Audio track", "b", "audiotrack", EDIT, "B"),
        key("Frame", "e", "skip_next", CALL, "E next frame"),
    ]),
    ("teams", "Microsoft Teams", "groups", TEAMS,
     "Mute, camera, share, raise hand, accept or decline a call, leave, search, chat and calls.", [
        key("Mute", "m", "mic_off", STOP, "Ctrl+Shift+M", ctrl=True, shift=True),
        key("Camera", "o", "videocam", CALL, "Ctrl+Shift+O", ctrl=True, shift=True),
        key("Share", "e", "screen_share", RUN, "Ctrl+Shift+E", ctrl=True, shift=True),
        key("Hand", "k", "back_hand", GIT, "Ctrl+Shift+K", ctrl=True, shift=True),
        key("Accept video", "a", "video_call", RUN, "Ctrl+Shift+A", ctrl=True, shift=True),
        key("Accept audio", "s", "call", RUN, "Ctrl+Shift+S", ctrl=True, shift=True),
        key("Decline", "d", "call_end", STOP, "Ctrl+Shift+D", ctrl=True, shift=True),
        key("Search", "e", "search", GO, "Ctrl+E", ctrl=True),
        key("Chat", "2", "chat", EDIT, "Ctrl+2", ctrl=True),
        key("Calls", "4", "call", EDIT, "Ctrl+4", ctrl=True),
        media("Vol +", "VOLUME_UP", "volume_up", WIN),
        key("Leave", "h", "call_end", DANGER, "Ctrl+Shift+H", ctrl=True, shift=True),
    ]),
    ("meet", "Google Meet", "video_call", MEET,
     "Mute, camera, raise hand, chat, people, captions, volume and full screen (in the browser).", [
        key("Mute", "d", "mic_off", STOP, "Ctrl+D", ctrl=True),
        key("Camera", "e", "videocam", CALL, "Ctrl+E", ctrl=True),
        key("Hand", "h", "back_hand", GIT, "Ctrl+Alt+H", ctrl=True, alt=True),
        key("Chat", "c", "chat", EDIT, "Ctrl+Alt+C", ctrl=True, alt=True),
        key("People", "p", "group", EDIT, "Ctrl+Alt+P", ctrl=True, alt=True),
        key("Captions", "c", "closed_caption", VIEW, "C"),
        key("Full screen", "F11", "fullscreen", VIEW, "F11"),
        media("Vol +", "VOLUME_UP", "volume_up", WIN),
        media("Vol -", "VOLUME_DOWN", "volume_down", WIN),
        media("Mute PC", "MUTE", "volume_off", WIN),
    ]),
    ("audacity", "Audacity", "graphic_eq", AUD,
     "Record a podcast or voice-over: record, play / stop, pause, split, silence, label, undo, zoom, save and export.", [
        key("Record", "r", "fiber_manual_record", STOP, "R"),
        key("Play/stop", "SPACE", "play_arrow", RUN, "Space"),
        key("Pause", "p", "pause", GIT, "P"),
        key("Split", "i", "content_cut", EDIT, "Ctrl+I", ctrl=True),
        key("Silence", "l", "volume_off", EDIT, "Ctrl+L", ctrl=True),
        key("Label", "b", "label", CALL, "Ctrl+B", ctrl=True),
        key("Undo", "z", "undo", GIT, "Ctrl+Z", ctrl=True),
        key("Zoom in", "1", "zoom_in", VIEW, "Ctrl+1", ctrl=True),
        key("Zoom out", "3", "zoom_out", VIEW, "Ctrl+3", ctrl=True),
        key("Save", "s", "save", EDIT, "Ctrl+S", ctrl=True),
        key("Export", "e", "ios_share", GO, "Ctrl+Shift+E", ctrl=True, shift=True),
        key("Stop", "SPACE", "stop", DANGER, "Space"),
    ]),
]
for _id, _name, _icon, _color, _desc, _buttons in _STREAM:
    TEMPLATES.append({"id": _id, "kind": "stream", "name": _name, "icon": _icon, "color": _color,
                      "description": _desc, "buttons": _buttons})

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
