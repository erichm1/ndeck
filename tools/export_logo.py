"""Export the NDeck logo as PNG files and a Windows .ico, for buttons, shortcuts and the web panel.

    ./env/Scripts/python.exe tools/export_logo.py

Writes server/deck/static/deck/logo/:
    ndeck-<size>.png             16 ... 1024 px, the rounded green tile with transparent corners
    ndeck-maskable-512.png       green to the edges, the mark inside Android's safe zone
    ndeck.ico                    16 ... 256 px in one file: a Windows shortcut's icon

The shapes are the ones of static/deck/ndeck.svg, drawn by the manager's own renderer
(deck/remote.py, the phone app's icons), so every copy of the logo is the same. The web panel draws
them on request (/logo/ndeck-<size>.png, /favicon.ico), so these files are only for you: they are in
.gitignore (no images in the repository).
"""
import io
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
import os                       # noqa: E402
import django                   # noqa: E402
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "deckmanager.settings")
django.setup()
from deck.remote import _icon   # noqa: E402

OUT = ROOT / "server" / "deck" / "static" / "deck" / "logo"
SIZES = (16, 32, 48, 64, 128, 180, 192, 256, 512, 1024)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for s in SIZES:
        (OUT / f"ndeck-{s}.png").write_bytes(_icon(s))
    (OUT / "ndeck-maskable-512.png").write_bytes(_icon(512, True))
    big = Image.open(io.BytesIO(_icon(256)))
    big.save(OUT / "ndeck.ico", sizes=[(s, s) for s in ICO_SIZES])
    for f in sorted(OUT.iterdir()):
        print(f"{f.relative_to(ROOT)}  {f.stat().st_size} bytes")


if __name__ == "__main__":
    main()
