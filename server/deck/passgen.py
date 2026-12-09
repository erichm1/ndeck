"""Password generator (the Password tab's generator; not the Vault's): a random password, shown on
the web panel and on the deck for TTL seconds, then gone.

The manager makes it with `secrets` (the operating system's random source), sends it to the deck
once (POST /api/password on the deck) and returns it to the page. It is kept nowhere: not in the
database, the cache, the Logs tab or a log line.

Each password has 8 to 14 characters, with at least one lowercase letter, one uppercase letter,
one digit and one symbol. Characters that are easy to misread on the deck's screen (0 O o 1 l I)
are left out, and the symbols are ones every keyboard layout types without dead keys.
"""
import secrets

MIN_LEN, MAX_LEN, DEFAULT_LEN = 8, 14, 14
TTL = 30                                 # seconds on the deck and on the page

LOWER = "abcdefghijkmnpqrstuvwxyz"       # no l, o
UPPER = "ABCDEFGHJKLMNPQRSTUVWXYZ"       # no I, O
DIGITS = "23456789"                      # no 0, 1
SYMBOLS = "!@#$%&*?-_=+"
CLASSES = (LOWER, UPPER, DIGITS, SYMBOLS)


def generate(length=DEFAULT_LEN):
    """A new password of `length` characters (MIN_LEN..MAX_LEN), one of each class at least."""
    if not isinstance(length, int) or isinstance(length, bool) or not MIN_LEN <= length <= MAX_LEN:
        raise ValueError(f"length must be {MIN_LEN} to {MAX_LEN}")
    chars = [secrets.choice(c) for c in CLASSES]                 # one of each
    everything = "".join(CLASSES)
    chars += [secrets.choice(everything) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)                        # the guaranteed ones anywhere
    return "".join(chars)


def send_to_deck(device, password, ttl=TTL):
    """Show it on the deck. Returns "" when the deck took it, else why it didn't (for the page)."""
    from .board import BoardClient, BoardError
    try:
        BoardClient(device)._request("POST", "/api/password", data={"p": password, "t": ttl}, timeout=(3, 4))
        return ""
    except BoardError as e:
        msg = str(e)
        if msg.startswith("cannot reach"):          # off, or on another network: the page says it plainly
            return "the deck didn't answer: is it on and on the same network?"
        if "404" in msg or "not found" in msg.lower():
            return "the deck's firmware is too old to show passwords: update it in the Device tab"
        return msg
