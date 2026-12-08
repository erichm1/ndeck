"""
Pillow image processing for the deck.

Icon file format sent to the board (28x28):
    byte 0     : 1 = mono (4-bit alpha, tinted by the firmware)   2 = colour
    byte 1, 2  : width, height
    mono       : 392 bytes, two 4-bit alpha values per byte (high nibble first)
    colour     : 784 x RGB565 little-endian, then 784 x 8-bit alpha
"""
import io
from pathlib import Path
from functools import lru_cache

from django.conf import settings
from PIL import Image, ImageDraw, ImageFont, ImageOps

ICON_SIZE = 28


@lru_cache
def codepoints() -> dict[str, int]:
    result = {}
    for line in settings.DECK_ICON_CODEPOINTS.read_text().splitlines():
        name, cp = line.split()
        result[name] = int(cp, 16)
    return result


@lru_cache
def _icon_font(size: int):
    return ImageFont.truetype(str(settings.DECK_ICON_FONT), size)


def material_alpha(name: str, size: int = ICON_SIZE) -> Image.Image:
    """Render a Material icon as an 'L' (alpha) image."""
    cp = codepoints().get(name)
    if cp is None:
        raise ValueError(f"unknown icon '{name}'")
    img = Image.new("L", (size, size), 0)
    ImageDraw.Draw(img).text((size / 2, size / 2), chr(cp), font=_icon_font(size),
                             fill=255, anchor="mm")
    return img


def picture_rgba(path_or_file, size: int = ICON_SIZE) -> Image.Image:
    """Fit an uploaded picture into a size x size transparent square."""
    with Image.open(path_or_file) as src:
        img = ImageOps.exif_transpose(src).convert("RGBA")
    img.thumbnail((size, size), Image.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(img, ((size - img.width) // 2, (size - img.height) // 2), img)
    return canvas


ICON_FILE_SIZE = 56     # icons are sent at 2x: the deck shows them at 28px (2x2 average,
                        # crisp) or at 56px 1:1 when the text is hidden


def encode_mono(alpha: Image.Image) -> bytes:
    """Type 1: 4-bit alpha, 2 pixels per byte, row by row."""
    n = alpha.width
    px = [round(v * 15 / 255) for v in alpha.tobytes()]
    packed = bytes((px[i] << 4) | px[i + 1] for i in range(0, len(px), 2))
    return bytes([1, n, n]) + packed


def encode_color(rgba: Image.Image) -> bytes:
    """Type 3: row by row, the row's RGB565 pixels (little-endian) then its 4-bit alpha.
    Row order lets the deck stream the icon from flash without loading it whole."""
    n = rgba.width
    raw = rgba.tobytes()                      # R,G,B,A per pixel
    out = bytearray([3, n, n])
    for y in range(n):
        row = raw[y * n * 4:(y + 1) * n * 4]
        for i in range(0, len(row), 4):
            v = ((row[i] >> 3) << 11) | ((row[i + 1] >> 2) << 5) | (row[i + 2] >> 3)
            out += bytes((v & 0xFF, v >> 8))
        a = [round(v * 15 / 255) for v in row[3::4]]
        out += bytes((a[i] << 4) | a[i + 1] for i in range(0, n, 2))
    return bytes(out)


def button_icon_bytes(button) -> bytes | None:
    """The icon file for a Button, or None when it has no icon."""
    if button.icon_image:
        return encode_color(picture_rgba(button.icon_image.path, ICON_FILE_SIZE))
    if button.icon_name:
        return encode_mono(material_alpha(button.icon_name, ICON_FILE_SIZE))
    return None


# ---------------- Previews (PNG) ----------------
SCALE = 3          # previews are drawn 3x bigger than on the device
BTN_W, BTN_H = 74, 64


def _font(size):
    try:
        return ImageFont.truetype("segoeuib.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


# ---- Colours, computed exactly like the firmware does (RGB565, see drawButton in main.cpp) ----
WHITE, BLACK = 0xFFFF, 0x0000
THEME_CLASSIC, THEME_NEON, THEME_GLOSSY, THEME_LIGHT, THEME_EINK, THEME_HD = range(6)
HD_PAGE_BG = 0x0862
THEME_PAGE_BG = {THEME_LIGHT: 0xD69A, THEME_EINK: WHITE, THEME_HD: HD_PAGE_BG}   # others: black
HD_R = 10
HD_FONT = Path("C:/Windows/Fonts/NotoSansSC-VF.ttf")      # the font of src/fonts_hd.h (tools/make_vlw.py)


def vivid565(c):
    """HD theme: 25% more saturation, kept readable (identical to vivid() in main.cpp)."""
    r, g, b = _parts(c)
    r, g, b = r * 255 // 31, g * 255 // 63, b * 255 // 31
    y = (r * 77 + g * 150 + b * 29) >> 8
    cl = lambda v: max(0, min(255, v))
    q = lambda d: int(d * 5 / 4)                  # C integer division truncates towards zero
    r, g, b = cl(y + q(r - y)), cl(y + q(g - y)), cl(y + q(b - y))
    return at_most(at_least(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3), 70), 200)


@lru_cache(maxsize=16)
def _hd_font(px, weight):
    if not HD_FONT.exists():
        return _font(px)
    f = ImageFont.truetype(str(HD_FONT), px)
    try:
        f.set_variation_by_axes([weight])
    except (OSError, AttributeError):
        pass
    return f


def _parts(c):
    return (c >> 11) & 0x1F, (c >> 5) & 0x3F, c & 0x1F


def mix565(a, b, t):
    """t = 0 -> b, 255 -> a (integer maths identical to the firmware)."""
    (ar, ag, ab), (br, bg, bb) = _parts(a), _parts(b)
    r = (ar * t + br * (255 - t) + 127) // 255
    g = (ag * t + bg * (255 - t) + 127) // 255
    bl = (ab * t + bb * (255 - t) + 127) // 255
    return (r << 11) | (g << 5) | bl


def luma565(c):
    r, g, b = _parts(c)
    return ((r * 255 // 31) * 77 + (g * 255 // 63) * 150 + (b * 255 // 31) * 29) >> 8


def on_color(c):
    return 0x18E3 if luma565(c) > 165 else WHITE


def at_least(c, y):
    for _ in range(8):
        if luma565(c) >= y:
            break
        c = mix565(WHITE, c, 48)
    return c


def at_most(c, y):
    for _ in range(8):
        if luma565(c) <= y:
            break
        c = mix565(BLACK, c, 48)
    return c


def darken565(c):
    r, g, b = _parts(c)
    return ((r // 3) << 11) | ((g // 3) << 5) | (b // 3)


def rgb(c):
    """RGB565 -> the 8-bit RGB the panel shows."""
    r, g, b = _parts(c)
    return (r * 255 // 31, g * 255 // 63, b * 255 // 31, 255)


def page_bg_hex(theme):
    r, g, b, _ = rgb(THEME_PAGE_BG.get(theme, BLACK))
    return f"#{r:02x}{g:02x}{b:02x}"


def _gradient(size, top, mid, bot):
    w, h = size
    col = Image.new("RGBA", (1, h))
    for y in range(h):
        t = min(255, y * 256 // h)
        c = mix565(mid, top, t * 2) if t < 128 else mix565(bot, mid, (t - 128) * 2)
        col.putpixel((0, y), rgb(c))
    return col.resize((w, h))


def _deck_theme(device):
    """The theme the deck shows: Optimize allows E-ink only (board.deck_theme)."""
    return THEME_EINK if getattr(device, "optimize", False) else device.theme


def key_opacity(device, theme=None):
    """How solid the key faces are on the deck (%): see-through only over a keys wallpaper, never E-ink."""
    theme = _deck_theme(device) if theme is None else theme
    if not device.wallpaper_keys_id or theme == THEME_EINK:
        return 100
    return max(20, min(100, device.key_opacity or 100))


def button_preview_png(button, theme=None, opacity=None) -> bytes:
    """Render a button the way the deck draws it, in the device's theme.

    opacity < 100 (see-through keys over a wallpaper): the face is drawn translucent without its
    shadow or glow, and the icon and text stay solid, like the deck. The PNG is transparent there,
    so the web panel's wallpaper shows through it."""
    from . import keymap
    s = SCALE
    w, h = BTN_W * s, BTN_H * s
    device = button.page.device
    if theme is None:
        theme = _deck_theme(device)
    if opacity is None:
        opacity = key_opacity(device, theme)
    glass = opacity < 100 and theme != THEME_EINK
    c = keymap.hex_to_rgb565(button.color)
    lift = theme not in (THEME_NEON, THEME_EINK) and not glass
    fw, fh = (BTN_W - 2, BTN_H - 3) if lift else (BTN_W, BTN_H)
    if theme == THEME_HD:
        fw, fh = BTN_W, BTN_H - 3
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    box = lambda x0, y0, x1, y1: (x0 * s, y0 * s, x1 * s - 1, y1 * s - 1)
    r8 = 8 * s

    if theme == THEME_NEON:
        glow = at_least(c, 120)
        face = mix565(c, BLACK, 40)
        d.rounded_rectangle(box(0, 0, fw, fh), radius=r8, fill=rgb(face), outline=rgb(glow), width=2 * s)
        icon = txt = glow
        sub = mix565(txt, face, 170)
    elif theme == THEME_GLOSSY:
        if lift:
            d.rounded_rectangle(box(2, 3, BTN_W, BTN_H), radius=r8, fill=rgb(darken565(c)))
        grad = _gradient((fw * s, fh * s), mix565(WHITE, c, 110), c, mix565(c, BLACK, 150))
        mask = Image.new("L", grad.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, grad.width - 1, grad.height - 1), radius=r8, fill=255)
        img.paste(grad, (0, 0), mask)
        d.rectangle(box(7, 2, fw - 7, 3), fill=rgb(mix565(WHITE, c, 200)))     # shine
        icon = txt = on_color(c)
        sub = mix565(txt, c, 190)
    elif theme == THEME_HD:                        # vivid gradient, sheen, coloured glow, smooth text
        cv = vivid565(c)
        bg = HD_PAGE_BG
        for k, a in enumerate(() if glass else (90, 45, 18)):
            inn = HD_R - 3 + 2 * k
            d.rectangle(box(inn, fh + k, BTN_W - inn, fh + k + 1), fill=rgb(mix565(cv, bg, a)))
        grad = _gradient((fw * s, fh * s), mix565(WHITE, cv, 50), cv, mix565(BLACK, cv, 70))
        mask = Image.new("L", (grad.width * 4, grad.height * 4), 0)        # supersampled: smooth corners
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), radius=HD_R * s * 4, fill=255)
        img.paste(grad, (0, 0), mask.resize(grad.size, Image.LANCZOS))
        d.rectangle(box(HD_R, 1, fw - HD_R, 2), fill=rgb(mix565(WHITE, mix565(WHITE, cv, 50), 90)))
        icon = txt = on_color(cv)
        sub = mix565(txt, cv, 180)
    elif theme == THEME_EINK:                      # black and white only: the colour is not used
        d.rounded_rectangle(box(0, 0, fw, fh), radius=r8, fill=rgb(WHITE), outline=rgb(BLACK), width=2 * s)
        icon = txt = BLACK
        sub = 0x4208
    elif theme == THEME_LIGHT:
        if lift:
            d.rounded_rectangle(box(1, 2, BTN_W, BTN_H), radius=r8, fill=rgb(0xAD55))
        d.rounded_rectangle(box(0, 0, fw, fh), radius=r8, fill=rgb(c))
        d.rounded_rectangle(box(0, 0, fw, fh - 5), radius=r8, fill=rgb(WHITE))
        icon, txt, sub = at_most(c, 150), 0x2945, 0x7BEF
    else:
        if lift:
            d.rounded_rectangle(box(2, 3, BTN_W, BTN_H), radius=r8, fill=rgb(darken565(c)))
        d.rounded_rectangle(box(0, 0, fw, fh), radius=r8, fill=rgb(c))
        icon = txt = on_color(c)
        sub = mix565(txt, c, 190)

    face = None
    if glass:                                      # icon and text go on their own solid layer
        face = img
        face.putalpha(face.getchannel("A").point(lambda v: v * opacity // 100))
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)

    cx = fw * s // 2
    big = button.icon_only
    icon_px = ICON_SIZE * s * (2 if big else 1)
    icon_y = (fh * s - icon_px) // 2 if big else 3 * s
    has_icon = False
    try:
        if button.icon_image:
            pic = picture_rgba(button.icon_image.path, ICON_SIZE)        # 28px like the board,
            pic = pic.resize((icon_px, icon_px), Image.NEAREST)          # then scaled up
            if theme == THEME_EINK:                                      # grey, like the deck
                pic = Image.merge("RGBA", (*[pic.convert("L")] * 3, pic.getchannel("A")))
            img.alpha_composite(pic, (cx - icon_px // 2, icon_y))
            has_icon = True
        elif button.icon_name:
            tint = Image.new("RGBA", (icon_px, icon_px), rgb(icon))
            tint.putalpha(material_alpha(button.icon_name, icon_px))
            img.alpha_composite(tint, (cx - icon_px // 2, icon_y))
            has_icon = True
    except (ValueError, OSError):
        pass
    if has_icon and big:
        pass                                       # icon only: no text
    elif has_icon:
        hd = theme == THEME_HD
        d.text((cx, 40 * s), button.label, font=_hd_font(15 * s, 600) if hd else _font(11 * s), fill=rgb(txt), anchor="mm")
        if button.sublabel:
            d.text((cx, 54 * s), button.sublabel, font=_hd_font(11 * s, 450) if hd else _font(7 * s),
                   fill=rgb(sub), anchor="mm")
    else:
        hd = theme == THEME_HD
        cy = fh * s // 2
        big = _hd_font(22 * s, 700) if hd else _font(16 * s)
        if hd and d.textlength(button.label, font=big) > (BTN_W - 8) * s:
            big = _hd_font(15 * s, 600)
        d.text((cx, cy - (8 * s if button.sublabel else 0)), button.label, font=big, fill=rgb(txt), anchor="mm")
        if button.sublabel:
            d.text((cx, cy + (15 if hd else 16) * s), button.sublabel, font=_hd_font(11 * s, 450) if hd else _font(7 * s),
                   fill=rgb(sub), anchor="mm")
    if face is not None:
        face.alpha_composite(img)
        img = face
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def material_preview_png(name: str, size: int = 48, color="#ffffff") -> bytes:
    alpha = material_alpha(name, size)
    img = Image.new("RGBA", (size, size), _hex(color) + (255,))
    img.putalpha(alpha)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
