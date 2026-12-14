"""Key / media codes understood by the deck firmware (ESP32 BLE Keyboard library)."""

ACTION_TYPES = {          # must match ActType in src/buttons.h
    "none": 0,
    "keys": 1,
    "hold": 2,
    "media": 3,
    "text": 4,
    "pc": 5,
    "app": 6,
    "sleep": 7,
    "macro": 8,
    "player": 9,
    "claude": 10,
    "markets": 11,
    "prompt": 12,
    "monitor": 13,
}

MOD_BITS = {"ctrl": 1, "shift": 2, "alt": 4, "gui": 8}

SPECIAL_KEYS = {
    "ESC": 0xB1, "TAB": 0xB3, "ENTER": 0xB0, "BACKSPACE": 0xB2, "SPACE": 0x20,
    "INSERT": 0xD1, "DELETE": 0xD4, "HOME": 0xD2, "END": 0xD5,
    "PAGEUP": 0xD3, "PAGEDOWN": 0xD6,
    "UP": 0xDA, "DOWN": 0xD9, "LEFT": 0xD8, "RIGHT": 0xD7,
    "CAPSLOCK": 0xC1, "PRTSC": 0xCE,
    "NUM0": 0xEA, "NUM1": 0xE1, "NUM2": 0xE2, "NUM3": 0xE3, "NUM4": 0xE4,
    "NUM5": 0xE5, "NUM6": 0xE6, "NUM7": 0xE7, "NUM8": 0xE8, "NUM9": 0xE9,
    "NUM/": 0xDC, "NUM*": 0xDD, "NUM-": 0xDE, "NUM+": 0xDF, "NUMENTER": 0xE0, "NUM.": 0xEB,
}
SPECIAL_KEYS.update({f"F{i}": 0xC2 + i - 1 for i in range(1, 13)})
SPECIAL_KEYS.update({f"F{i}": 0xF0 + i - 13 for i in range(13, 25)})

MEDIA_KEYS = {
    "NEXT_TRACK": (1, 0),
    "PREVIOUS_TRACK": (2, 0),
    "STOP": (4, 0),
    "PLAY_PAUSE": (8, 0),
    "MUTE": (16, 0),
    "VOLUME_UP": (32, 0),
    "VOLUME_DOWN": (64, 0),
    "WWW_HOME": (128, 0),
    "LOCAL_MACHINE_BROWSER": (0, 1),
    "CALCULATOR": (0, 2),
    "WWW_BOOKMARKS": (0, 4),
    "WWW_SEARCH": (0, 8),
    "WWW_STOP": (0, 16),
    "WWW_BACK": (0, 32),
    "CONSUMER_CONTROL_CONFIGURATION": (0, 64),
    "EMAIL_READER": (0, 128),
}


def key_code(key: str) -> int:
    """'F1' / 'ESC' / 'a' / '1' -> firmware key code. Raises ValueError if unknown."""
    if not key:
        raise ValueError("key is required")
    upper = key.upper()
    if upper in SPECIAL_KEYS:
        return SPECIAL_KEYS[upper]
    if len(key) == 1 and 32 < ord(key) < 127:
        return ord(key.lower())
    raise ValueError(f"unknown key '{key}'")


def hex_to_rgb565(color: str) -> int:
    color = color.lstrip("#")
    r, g, b = int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


def rgb565_to_hex(v: int) -> str:
    r = ((v >> 11) & 0x1F) * 255 // 31
    g = ((v >> 5) & 0x3F) * 255 // 63
    b = (v & 0x1F) * 255 // 31
    return f"#{r:02x}{g:02x}{b:02x}"
