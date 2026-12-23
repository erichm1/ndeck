"""Photo library for the standby screen (the clock screen the deck shows when nobody uses it).

The uploads stay on this PC as they are. The deck has 896 KB of flash for everything it keeps (keys,
icons, wallpapers), and a raw 320x240 picture takes 150 KB of it, so photos go there as JPEG: each one
is made 320x240 and compressed until it fits MAX_BYTES. The ESP32 decodes them with the JPEG decoder in
its ROM (baseline, 3 components, no progressive).

A sync only tells the deck which photos it should have ("ph" in the config, see board.py); it downloads
the missing ones by itself from /api/board/wallpaper/photo/?id=<id>, one after the other, and keeps as
many as fit after the icons and the wallpapers (RESERVE stays free for them).
"""
import hashlib
import io

from PIL import Image

from . import wallpapers

MAX_PHOTOS = 12                # on the deck; the library itself has no limit
MAX_BYTES = 20000              # one photo: 5 blocks of the deck's flash
BLOCK = 4096
RESERVE = 65536                # PH_RESERVE in src/main.cpp


def to_jpeg(img: Image.Image) -> bytes:
    """Baseline JPEG of at most MAX_BYTES, in the best quality that fits."""
    for quality in (90, 85, 80, 74, 68, 60, 52, 44, 36, 28, 20, 12, 5):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality, optimize=True, progressive=False, subsampling=2)
        if buf.tell() <= MAX_BYTES:
            break
    return buf.getvalue()


def deck_file(photo):
    """(id, bytes) of what the deck downloads. The id comes from the content, so an unchanged photo
    is not sent again. Cached until the photo changes."""
    from django.core.cache import cache
    key = f"ndeck-photo-{photo.pk}-{photo.updated_at.timestamp()}-{photo.image.name}"
    hit = cache.get(key)
    if hit is None:
        data = to_jpeg(wallpapers.formatted(photo))
        hit = ("p" + hashlib.sha1(data).hexdigest()[:12], data)
        cache.set(key, hit, 86400)
    return hit


def on_deck():
    """The files of the photos chosen for the deck, in order: [(id, bytes)]. A picture that can't be
    read any more (its file was deleted) is left out, and so is one that is there twice."""
    from .models import Photo
    out = {}
    for p in Photo.objects.filter(on_deck=True)[:MAX_PHOTOS]:
        try:
            fid, data = deck_file(p)
        except (OSError, ValueError):
            continue
        out.setdefault(fid, data)
    return list(out.items())


def board_fields(device):
    """The "ph" part of the config: m 0 off, 1 in turn with the clock, 2 photos only; s seconds each;
    x the effect between them (FX_ in src/photo_fx.h); l the photos ([id, bytes]). Off, the deck deletes its photos and has the space back."""
    files = on_deck() if device.photos_mode else []
    return {"m": device.photos_mode, "s": device.photo_seconds, "x": device.photo_effect,
            "l": [[fid, len(data)] for fid, data in files]}


def by_id(fid):
    return next((data for i, data in on_deck() if i == fid), None)


def room(device):
    """Bytes the deck can give to photos, from its last status (None: it never answered)."""
    sto = ((device.last_status or {}).get("storage") or {}) if device else {}
    if not sto.get("fs_total"):
        return None
    dk = device.last_status.get("deck") or {}
    waiting = sum(1 for slot in ("wallpaper_keys", "wallpaper_clock")      # chosen, not downloaded yet
                  if getattr(device, slot + "_id") and not dk.get(slot))
    free = sto["fs_total"] - sto.get("fs_used", 0) + sto.get("photo_bytes", 0)
    return max(0, free - waiting * wallpapers.FILE_SIZE - RESERVE)


def cost(size):
    """What a photo takes on the deck's flash: whole blocks, and one for its entry."""
    return (-(-size // BLOCK) + 1) * BLOCK


def summary(device):
    """For the panel: how many photos are chosen, what they take, and how many of them fit."""
    sizes = [cost(len(data)) for _, data in on_deck()]
    left = room(device)
    fit = len(sizes)
    if left is not None:
        used = 0
        for n, c in enumerate(sizes):
            used += c
            if used > left:
                fit = n
                break
    sto = ((device.last_status or {}).get("storage") or {}) if device else {}
    return {"max": MAX_PHOTOS, "chosen": len(sizes), "bytes": sum(sizes), "room": left, "fit": fit,
            "stored": sto.get("photos")}                 # None: its firmware doesn't know photos yet
