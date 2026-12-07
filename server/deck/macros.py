"""Macros: a named list of steps the deck plays over Bluetooth.

Steps (stored as JSON in Macro.steps):
    {"op": "down",  "key": "CTRL"}      press and keep a key down
    {"op": "up",    "key": "CTRL"}      release it
    {"op": "tap",   "key": "a"}         press + release
    {"op": "delay", "ms": 120}          wait
    {"op": "text",  "text": "gg wp"}    type text (\\n = Enter)
    {"op": "media", "media": "MUTE"}    media key

The deck gets compact [op, value] pairs (see macroTick in src/main.cpp):
    1 = key down, 2 = key up, 3 = wait ms, 4 = media (byte0 | byte1 << 8), 5 = type one character,
    6 = end of one step (sequence mode: each touch of the key plays up to the next one)

Play modes (Macro.play_mode, the deck applies them):
    once      the whole macro once per touch (touch again while it plays: stop)
    repeat    the whole macro `repeat` times
    toggle    loops from one touch to the next (the key stays lit while it runs)
    hold      loops while the key is held, stops when the finger lifts
    sequence  each touch plays only the next step
Delay modes (Macro.delay_mode, applied here when the steps become deck ops):
    record    the delay steps as recorded / written
    fixed     the delay steps are dropped; `fixed_ms` between every two steps instead
    none      the delay steps are dropped: as fast as possible
"""
from . import keymap

OP_DOWN, OP_UP, OP_WAIT, OP_MEDIA, OP_CHAR, OP_MARK = 1, 2, 3, 4, 5, 6
PLAY_MODES = ["once", "repeat", "toggle", "hold", "sequence"]   # index = the deck's mode number
DELAY_MODES = ["record", "fixed", "none"]
MAX_BOARD_OPS = 400          # keeps the deck's config small
MAX_DELAY_MS = 60000
MAX_REPEAT = 50
TAP_MS = 20                  # how long a "tap" holds the key

# modifier keys, usable as macro keys (Arduino keyboard codes)
MODIFIER_KEYS = {"CTRL": 0x80, "SHIFT": 0x81, "ALT": 0x82, "WIN": 0x83,
                 "RCTRL": 0x84, "RSHIFT": 0x85, "RALT": 0x86, "RWIN": 0x87}


class MacroError(ValueError):
    pass


def macro_key_code(key: str) -> int:
    upper = (key or "").upper()
    if upper in MODIFIER_KEYS:
        return MODIFIER_KEYS[upper]
    try:
        return keymap.key_code(key)
    except ValueError as e:
        raise MacroError(str(e)) from e


def clean_steps(steps) -> list[dict]:
    """Validate steps from the web page / admin; returns them normalised."""
    if not isinstance(steps, list):
        raise MacroError("steps must be a list")
    out = []
    for i, s in enumerate(steps, 1):
        if not isinstance(s, dict):
            raise MacroError(f"step {i}: not an object")
        op = s.get("op")
        if op in ("down", "up", "tap"):
            macro_key_code(s.get("key", ""))
            out.append({"op": op, "key": str(s["key"])})
        elif op == "delay":
            try:
                ms = int(s.get("ms", 0))
            except (TypeError, ValueError):
                raise MacroError(f"step {i}: delay must be a number")
            out.append({"op": "delay", "ms": max(0, min(ms, MAX_DELAY_MS))})
        elif op == "text":
            text = str(s.get("text", ""))
            if not text:
                raise MacroError(f"step {i}: text is empty")
            out.append({"op": "text", "text": text[:200]})
        elif op == "media":
            if s.get("media") not in keymap.MEDIA_KEYS:
                raise MacroError(f"step {i}: unknown media key")
            out.append({"op": "media", "media": s["media"]})
        else:
            raise MacroError(f"step {i}: unknown step type '{op}'")
    if len(board_ops(out)) > MAX_BOARD_OPS:
        raise MacroError(f"macro too long for the deck (max {MAX_BOARD_OPS} key events)")
    return out


def board_ops(steps, delay_mode="record", fixed_ms=0, sequence=False) -> list[list[int]]:
    """Steps -> [[op, value], ...] for the firmware, with the delay mode applied.
    sequence: a mark after every step (delays dropped: each touch plays one step)."""
    ops = []
    keep_delays = delay_mode == "record" and not sequence
    actions = [s for s in steps if s["op"] != "delay"]
    last_action = actions[-1] if actions else None
    for s in steps:
        op = s["op"]
        if op == "delay" and not keep_delays:
            continue
        n = len(ops)
        if op == "down":
            ops.append([OP_DOWN, macro_key_code(s["key"])])
        elif op == "up":
            ops.append([OP_UP, macro_key_code(s["key"])])
        elif op == "tap":
            code = macro_key_code(s["key"])
            ops += [[OP_DOWN, code], [OP_WAIT, TAP_MS], [OP_UP, code]]
        elif op == "delay":
            if s["ms"] > 0:
                ops.append([OP_WAIT, s["ms"]])
        elif op == "text":
            ops += [[OP_CHAR, ord(c)] for c in s["text"].replace("\\n", "\n") if c == "\n" or 32 <= ord(c) < 127]
        elif op == "media":
            b0, b1 = keymap.MEDIA_KEYS[s["media"]]
            ops.append([OP_MEDIA, b0 | (b1 << 8)])
        if op == "delay" or len(ops) == n:
            continue
        if sequence:
            ops.append([OP_MARK, 0])
        elif delay_mode == "fixed" and fixed_ms > 0 and s is not last_action:
            ops.append([OP_WAIT, min(int(fixed_ms), MAX_DELAY_MS)])
    return ops
