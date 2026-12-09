"""Ready-made wallpapers (the Wallpapers tab's Presets): nature scenes, gradients and solid colours,
drawn here with Pillow, so the project ships no picture files and every one fits the deck exactly.

Each preset is drawn at twice the deck's size (640 x 480) and scaled down, which smooths the edges.
The drawings are seeded, so a preset is the same picture every time. Adding one saves it as an
ordinary Wallpaper (PNG): from then on it is formatted, used and deleted like an uploaded picture.
"""
import io
import math
import random
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter

W, H = 640, 480                      # drawn at 2x, saved at the deck's 320 x 240
OUT = (320, 240)


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _vgrad(stops, w=W, h=H):
    """A vertical gradient through [(0..1, "#rrggbb"), ...]."""
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    stops = [(p, _rgb(c)) for p, c in stops]
    for y in range(h):
        t = y / (h - 1)
        for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
            if p0 <= t <= p1:
                d.line([(0, y), (w, y)], fill=_mix(c0, c1, (t - p0) / ((p1 - p0) or 1)))
                break
    return img


def _dgrad(a, b):
    """A diagonal gradient from the top left (a) to the bottom right (b)."""
    small = Image.new("RGB", (64, 48))                    # drawn small and scaled up: smooth, and fast
    px = small.load()
    a, b = _rgb(a), _rgb(b)
    for y in range(48):
        for x in range(64):
            px[x, y] = _mix(a, b, (x / 63 + y / 47) / 2)
    return small.resize((W, H), Image.BICUBIC)


def _over(base, layer, blur=0):
    if blur:
        layer = layer.filter(ImageFilter.GaussianBlur(blur))
    return Image.alpha_composite(base.convert("RGBA"), layer).convert("RGB")


def _layer():
    return Image.new("RGBA", (W, H), (0, 0, 0, 0))


# ---------------- nature ----------------
def sky():
    img = _vgrad([(0, "#2f6fd0"), (0.7, "#8cc3f2"), (1, "#d6ecfb")])
    rnd = random.Random(7)
    clouds = _layer()
    d = ImageDraw.Draw(clouds)
    for cx, cy, s in ((140, 120, 1.0), (470, 90, 0.8), (380, 250, 1.2), (90, 330, 0.7), (560, 360, 0.9)):
        for _ in range(9):
            rx, ry = rnd.randint(40, 90) * s, rnd.randint(22, 40) * s
            x, y = cx + rnd.randint(-80, 80) * s, cy + rnd.randint(-18, 18) * s
            d.ellipse([x - rx, y - ry, x + rx, y + ry], fill=(255, 255, 255, 200))
    return _over(img, clouds, blur=9)


def mountains():
    img = _vgrad([(0, "#1c2a5a"), (0.45, "#e0735a"), (0.7, "#f6c27a"), (1, "#f6c27a")])
    sun = _layer()
    ImageDraw.Draw(sun).ellipse([395, 150, 485, 240], fill=(255, 236, 190, 255))
    img = _over(img, sun, blur=2)
    rnd = random.Random(3)
    for i, (base_y, col) in enumerate(((250, "#6b4a6e"), (300, "#4a3557"), (350, "#2e2340"), (410, "#1a1428"))):
        pts, y = [(0, H)], base_y
        for x in range(0, W + 20, 20):
            y = min(H - 20, max(base_y - 120 + i * 20, y + rnd.randint(-28, 26)))
            pts.append((x, y))
        pts.append((W, H))
        ImageDraw.Draw(img).polygon(pts, fill=_rgb(col))
    return img


def snow():
    img = _vgrad([(0, "#0b1736"), (0.6, "#2c4b7d"), (1, "#7d9cc4")])
    d = ImageDraw.Draw(img)
    d.ellipse([-200, 360, 520, 640], fill=_rgb("#e8f0fb"))
    d.ellipse([260, 380, 900, 660], fill=_rgb("#d4e2f5"))
    rnd = random.Random(11)
    for x in (110, 170, 520, 580):                         # pine trees on the hills
        base = 410 if x < 300 else 420
        for k in range(4):
            w = 46 - k * 9
            d.polygon([(x - w, base - k * 26), (x + w, base - k * 26), (x, base - k * 26 - 50)], fill=_rgb("#163b33"))
    flakes = _layer()
    fd = ImageDraw.Draw(flakes)
    for _ in range(420):
        x, y, r = rnd.randint(0, W), rnd.randint(0, H), rnd.choice((1.5, 2, 2.5, 3, 4))
        fd.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, rnd.randint(150, 255)))
    return _over(img, flakes, blur=0.6)


def bubbles():
    img = _vgrad([(0, "#03304a"), (1, "#0a8aa0")])
    rnd = random.Random(5)
    layer = _layer()
    d = ImageDraw.Draw(layer)
    for _ in range(38):
        r = rnd.choice((10, 14, 20, 28, 38, 52, 70))
        x, y = rnd.randint(-20, W + 20), rnd.randint(-20, H + 20)
        d.ellipse([x - r, y - r, x + r, y + r], fill=(160, 230, 255, 35), outline=(200, 245, 255, 170), width=3)
        d.ellipse([x - r * 0.55, y - r * 0.6, x - r * 0.15, y - r * 0.25], fill=(255, 255, 255, 150))
    return _over(img, layer, blur=1)


def dandelion():
    img = _vgrad([(0, "#2d5a3d"), (0.6, "#7fae6e"), (1, "#c9dfa4")])
    bokeh = _layer()
    rnd = random.Random(2)
    bd = ImageDraw.Draw(bokeh)
    for _ in range(30):
        r, x, y = rnd.randint(14, 46), rnd.randint(0, W), rnd.randint(0, H)
        bd.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 220, rnd.randint(25, 60)))
    img = _over(img, bokeh, blur=8)
    d = ImageDraw.Draw(img)
    cx, cy = 400, 190
    for t in range(0, 101):                                # the stem: a gentle curve down
        u = t / 100
        x, y = cx - 50 * math.sin(u * 1.4) , cy + u * (H - cy)
        d.ellipse([x - 3, y - 3, x + 3, y + 3], fill=_rgb("#5f7f3c"))
    head = _layer()
    hd = ImageDraw.Draw(head)
    for k in range(150):                                   # the seed head: thin rays with a tuft at the tip
        a = k * 2.399963                                   # golden angle: evenly spread
        r = 70 + rnd.randint(-6, 8)
        ex, ey = cx + r * math.cos(a), cy + r * math.sin(a)
        hd.line([(cx, cy), (ex, ey)], fill=(255, 255, 255, 120), width=1)
        hd.ellipse([ex - 4, ey - 4, ex + 4, ey + 4], fill=(255, 255, 255, 210))
    hd.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], fill=(170, 150, 110, 255))
    for _ in range(14):                                    # seeds flying away
        x, y = rnd.randint(40, 330), rnd.randint(40, 300)
        a = rnd.uniform(-0.6, 0.6)
        hd.line([(x, y), (x + 14 * math.cos(a), y + 14 * math.sin(a))], fill=(255, 255, 255, 160), width=1)
        for j in range(7):
            b = a + math.pi + (j - 3) * 0.35
            hd.line([(x, y), (x + 9 * math.cos(b), y + 9 * math.sin(b))], fill=(255, 255, 255, 170), width=1)
    return _over(img, head, blur=0.5)


def roses():
    img = _vgrad([(0, "#1a0b10"), (1, "#3b1220")])
    rnd = random.Random(9)
    layer = _layer()
    d = ImageDraw.Draw(layer)
    for cx, cy, s in ((170, 170, 1.0), (430, 120, 0.8), (500, 330, 1.15), (230, 370, 0.85), (360, 250, 0.6)):
        for lx, ly in ((-70, 40), (60, 55)):               # two leaves
            d.ellipse([cx + lx * s - 40 * s, cy + ly * s - 16 * s, cx + lx * s + 40 * s, cy + ly * s + 16 * s],
                      fill=(36, 92, 48, 255))
        for k in range(16, 0, -1):                         # petals: rings from the outside in, darker inside
            r = 8 + k * 4.6 * s
            t = k / 16
            col = _mix(_rgb("#5e0b1d"), _rgb("#e0384f"), t)
            off = rnd.uniform(-4, 4) * s
            d.ellipse([cx - r + off, cy - r * 0.85, cx + r + off, cy + r * 0.85], fill=col + (255,),
                      outline=_mix(col, (20, 0, 5), 0.5) + (255,), width=2)
        for k in range(5):                                 # the spiral in the middle
            a0 = k * 72
            r = 10 * s + k * 3 * s
            d.arc([cx - r, cy - r, cx + r, cy + r], a0, a0 + 200, fill=(70, 5, 20, 255), width=3)
    return _over(img, layer, blur=0.8)


def aurora():
    img = _vgrad([(0, "#020814"), (1, "#0b1e33")])
    rnd = random.Random(4)
    stars = ImageDraw.Draw(img)
    for _ in range(160):
        x, y = rnd.randint(0, W), rnd.randint(0, 300)
        stars.point((x, y), fill=(255, 255, 255))
    glow = _layer()
    d = ImageDraw.Draw(glow)
    for band, (col, alpha, amp, y0) in enumerate((((40, 255, 150), 120, 50, 150), ((70, 230, 200), 80, 40, 215),
                                                  ((170, 90, 255), 45, 30, 110))):
        for x in range(0, W, 3):
            y = y0 + amp * math.sin(x / 90 + band) + 20 * math.sin(x / 31)
            d.line([(x, y), (x, y + 110)], fill=col + (alpha,), width=4)
    img = _over(img, glow, blur=14)
    ImageDraw.Draw(img).polygon([(0, H), (0, 400), (120, 360), (260, 410), (420, 350), (640, 400), (W, H)], fill=(4, 10, 18))
    return img


def ocean():
    img = _vgrad([(0, "#7cc6f0"), (0.42, "#d7eef9"), (0.43, "#1677a8"), (1, "#053a5c")])
    d = ImageDraw.Draw(img)
    rnd = random.Random(8)
    for y in range(215, H, 11):                            # wave crests, bigger and fewer towards the front
        near = (y - 205) / (H - 205)
        for _ in range(int(14 - 8 * near)):
            w = rnd.randint(14, 30) * (1 + 2.5 * near)
            x = rnd.randint(-20, W)
            d.arc([x, y + rnd.randint(-4, 4), x + w, y + 8 + 6 * near], 200, 340,
                  fill=_mix((120, 190, 220), (235, 250, 255), near), width=1 + round(2 * near))
    sun = _layer()
    ImageDraw.Draw(sun).ellipse([280, 120, 360, 200], fill=(255, 250, 220, 255))
    return _over(img, sun, blur=3)


def starry_night():
    img = _vgrad([(0, "#05040f"), (0.7, "#1b1446"), (1, "#3a2a6b")])
    rnd = random.Random(12)
    layer = _layer()
    d = ImageDraw.Draw(layer)
    for _ in range(320):
        x, y, r = rnd.randint(0, W), rnd.randint(0, H), rnd.choice((0.8, 1, 1.2, 1.6, 2.4))
        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, rnd.randint(120, 255)))
    d.ellipse([470, 60, 560, 150], fill=(250, 240, 210, 255))
    d.ellipse([495, 50, 585, 140], fill=(0, 0, 0, 0))     # the crescent: the layer is cleared there, the sky shows
    return _over(img, layer)


def forest():
    img = _vgrad([(0, "#cfe6d8"), (0.5, "#8fbf9e"), (1, "#2b5c3f")])
    rnd = random.Random(6)
    for row, (col, base, h) in enumerate((("#5f8f72", 300, 110), ("#3f7256", 360, 140), ("#244c37", 430, 170), ("#13301f", 500, 200))):
        d = ImageDraw.Draw(img)
        x = -30
        while x < W + 30:
            hh = h + rnd.randint(-25, 25)
            w = hh * 0.36
            d.polygon([(x - w, base), (x + w, base), (x, base - hh)], fill=_rgb(col))
            x += rnd.randint(34, 60)
    fog = _layer()
    ImageDraw.Draw(fog).rectangle([0, 250, W, 340], fill=(230, 245, 235, 70))
    return _over(img, fog, blur=20)


def sunset():
    img = _vgrad([(0, "#2b1055"), (0.5, "#d53a9d"), (0.75, "#ff9a5a"), (1, "#ffd27a")])
    d = ImageDraw.Draw(img)
    d.ellipse([240, 260, 400, 420], fill=_rgb("#ffe7a8"))
    d.rectangle([0, 340, W, H], fill=_rgb("#3a1840"))
    for y in range(350, H, 12):                            # the sun's reflection on the water
        w = 70 - (y - 350) / 3
        d.line([(320 - w, y), (320 + w, y)], fill=_rgb("#ffb46b"), width=3)
    return img


# ---------------- gradients and solid colours ----------------
def _grad(a, b):
    return lambda: _dgrad(a, b)


def _solid(c):
    return lambda: Image.new("RGB", (W, H), _rgb(c))


PRESETS = [
    # id, name, group, draw
    ("dandelion", "Dandelion", "nature", dandelion),
    ("roses", "Roses", "nature", roses),
    ("sky", "Sky", "nature", sky),
    ("mountains", "Mountains", "nature", mountains),
    ("snow", "Snow", "nature", snow),
    ("bubbles", "Bubbles", "nature", bubbles),
    ("aurora", "Aurora", "nature", aurora),
    ("ocean", "Ocean", "nature", ocean),
    ("starry-night", "Starry night", "nature", starry_night),
    ("forest", "Forest", "nature", forest),
    ("sunset", "Sunset", "nature", sunset),
    ("grad-ndeck", "NDeck green", "gradient", _grad("#0c3d10", "#44d62c")),
    ("grad-ocean", "Deep sea", "gradient", _grad("#0f2027", "#2c7da0")),
    ("grad-sunrise", "Sunrise", "gradient", _grad("#ff5f6d", "#ffc371")),
    ("grad-violet", "Violet", "gradient", _grad("#2a0845", "#c86dd7")),
    ("grad-steel", "Steel", "gradient", _grad("#1f2933", "#7b8794")),
    ("solid-black", "Black", "solid", _solid("#000000")),
    ("solid-graphite", "Graphite", "solid", _solid("#2b2b30")),
    ("solid-navy", "Navy", "solid", _solid("#0f1e46")),
    ("solid-forest", "Forest green", "solid", _solid("#123d2a")),
    ("solid-wine", "Wine", "solid", _solid("#4a0f1f")),
    ("solid-purple", "Purple", "solid", _solid("#35195e")),
    ("solid-teal", "Teal", "solid", _solid("#0b4f55")),
    ("solid-sand", "Sand", "solid", _solid("#c8b28a")),
    ("solid-white", "White", "solid", _solid("#f2f2f2")),
]
GROUPS = {"nature": "Nature", "gradient": "Gradients", "solid": "Solid colours"}
_BY_ID = {p[0]: p for p in PRESETS}


def catalog():
    return [{"id": i, "name": n, "group": g, "group_name": GROUPS[g], "preview_url": f"/api/wallpaper-presets/{i}.png"}
            for i, n, g, _ in PRESETS]


def exists(preset_id):
    return preset_id in _BY_ID


def name(preset_id):
    return _BY_ID[preset_id][1]


@lru_cache(maxsize=None)
def png(preset_id):
    """The preset at the deck's size, as PNG bytes (drawn once per run of the manager)."""
    img = _BY_ID[preset_id][3]().resize(OUT, Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
