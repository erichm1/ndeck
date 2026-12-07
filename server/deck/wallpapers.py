"""Wallpapers for the deck: a picture made 320x240 with its formatting (fit, position, zoom, brightness,
contrast, saturation, blur), then turned into the deck's RGB565 format.

File sent to the deck: 320 x 240 pixels, row by row, each pixel RGB565 little-endian (153,600 bytes),
the same byte order as the colour icons. The deck streams the rows it needs from its flash.
RGB565 has 32 levels of red and blue: an ordered (Bayer) dither spreads the rounding so gradients
in photos don't turn into bands.
"""
import hashlib
import io

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

W, H = 320, 240
FILE_SIZE = W * H * 2

# 4x4 Bayer matrix, as offsets -0.5..+0.5 of one RGB565 step
_BAYER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]
_CENTERING = {"center": (0.5, 0.5), "top": (0.5, 0.0), "bottom": (0.5, 1.0), "left": (0.0, 0.5), "right": (1.0, 0.5)}


def _opts(wp, overrides=None):
    o = {k: getattr(wp, k) for k in ("fit", "position", "zoom", "brightness", "contrast", "saturation", "blur")}
    for k, v in (overrides or {}).items():
        if k in o and v not in (None, ""):
            o[k] = v if k in ("fit", "position") else int(v)
    o["zoom"] = min(300, max(100, o["zoom"]))
    return o


def formatted(wp, overrides=None, source=None) -> Image.Image:
    """The wallpaper as the deck shows it, before the RGB565 rounding (RGB, 320x240)."""
    o = _opts(wp, overrides)
    img = Image.open(source or wp.image.path)
    img = ImageOps.exif_transpose(img).convert("RGB")
    centering = _CENTERING.get(o["position"], (0.5, 0.5))
    if o["zoom"] > 100:                            # crop towards the chosen position before fitting
        z = o["zoom"] / 100
        cw, ch = max(1, round(img.width / z)), max(1, round(img.height / z))
        left = round((img.width - cw) * centering[0])
        top = round((img.height - ch) * centering[1])
        img = img.crop((left, top, left + cw, top + ch))
    if o["fit"] == "stretch":
        img = img.resize((W, H), Image.LANCZOS)
    elif o["fit"] == "contain":
        img = ImageOps.pad(img, (W, H), Image.LANCZOS, color=(0, 0, 0), centering=centering)
    else:
        img = ImageOps.fit(img, (W, H), Image.LANCZOS, centering=centering)
    if o["blur"]:
        img = img.filter(ImageFilter.GaussianBlur(o["blur"]))
    if o["saturation"]:
        img = ImageEnhance.Color(img).enhance(1 + o["saturation"] / 100)
    if o["contrast"]:
        img = ImageEnhance.Contrast(img).enhance(1 + o["contrast"] / 100)
    if o["brightness"]:
        img = ImageEnhance.Brightness(img).enhance(1 + o["brightness"] / 100)
    return img


def to_rgb565(img: Image.Image) -> bytes:
    """RGB 320x240 -> RGB565 little-endian, with an ordered dither."""
    px = img.tobytes()
    out = bytearray(FILE_SIZE)
    o = 0
    for y in range(H):
        row = _BAYER[y & 3]
        base = y * W * 3
        for x in range(W):
            d = row[x & 3]
            i = base + x * 3
            # one step is 8 (red, blue) or 4 (green) levels of 255: add a fraction of it, then cut
            r = min(255, px[i] + (d >> 1)) >> 3
            g = min(255, px[i + 1] + (d >> 2)) >> 2
            b = min(255, px[i + 2] + (d >> 1)) >> 3
            v = (r << 11) | (g << 5) | b
            out[o] = v & 0xFF
            out[o + 1] = v >> 8
            o += 2
    return bytes(out)


def from_rgb565(data: bytes) -> Image.Image:
    """The deck's file back into a picture: what the screen really shows."""
    img = Image.new("RGB", (W, H))
    pix = []
    for i in range(0, len(data), 2):
        v = data[i] | (data[i + 1] << 8)
        r, g, b = (v >> 11) & 0x1F, (v >> 5) & 0x3F, v & 0x1F
        pix.append(((r * 527 + 23) >> 6, (g * 259 + 33) >> 6, (b * 527 + 23) >> 6))
    img.putdata(pix)
    return img


def deck_bytes(wp) -> bytes:
    return to_rgb565(formatted(wp))


def file_id(data: bytes) -> str:
    """Short name from the content: the deck keeps it, so an unchanged wallpaper is not sent again."""
    return "w" + hashlib.sha1(data).hexdigest()[:12]


def deck_file(wp):
    """(id, bytes) of what the deck downloads, or ("", b"") without a wallpaper. Cached until the
    wallpaper changes: a sync and the deck's download use the same picture."""
    if wp is None:
        return "", b""
    from django.core.cache import cache
    key = f"ndeck-wp-{wp.pk}-{wp.updated_at.timestamp() if wp.updated_at else 0}-{wp.image.name}"
    hit = cache.get(key)
    if hit is None:
        data = deck_bytes(wp)
        hit = (file_id(data), data)
        cache.set(key, hit, 3600)
    return hit


def preview_png(wp, overrides=None, source=None) -> bytes:
    """PNG of exactly what the deck shows (after the RGB565 rounding)."""
    img = from_rgb565(to_rgb565(formatted(wp, overrides, source)))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
