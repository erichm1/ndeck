"""Pictures of NUI.os for the README: one release's web panel, run on demo data and photographed.

    python tools/release_screens.py <out folder> [tag]          (tag: HEAD when left out)

The release is taken from git into a throwaway folder (with the version report's placeholder .env, so no
real secret, database or account is seen) and photographed by tools/version_report/shoot.py. The
pictures get fixed names (SHOTS) in <out>, compressed (256-colour PNG: about a third of the size). The workflow .github/workflows/screens.yml attaches them to
every GitHub release, and README.md shows releases/latest/download/<name>: the README always shows the
newest version, and no picture is kept in git.

Needs Chrome or Edge (CHROME=<path or name> to choose) and Playwright (requirements.txt)."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "version_report"))
import run  # noqa: E402  (the version report: extract, child_env, free_port, chrome_path)

# shoot.py's file (or "tab:<tab name>") -> the name the release carries. (shoot.py blocks /api/geo/, so a
# PC's real position never shows; the Clock screen tab is left out all the same.)
SHOTS = {
    "keys.png": "nuios-keys.png",
    "deck.png": "nuios-deck.png",
    "phone_remote.png": "nuios-phone.png",
    "tab:Music": "nuios-music.png",
}


def compress(src, dest):
    """A 256-colour PNG, optimised: a flat UI keeps its look at about a third of the size."""
    from PIL import Image
    with Image.open(src) as im:
        im.convert("RGB").quantize(256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(
            dest, optimize=True)


def chrome():
    import os
    want = os.environ.get("CHROME", "")
    if want:
        return shutil.which(want) or want
    return run.chrome_path() or next((p for p in map(shutil.which, ("google-chrome", "chromium", "chromium-browser",
                                                                    "msedge")) if p), "")


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    out, tag = Path(argv[1]), (argv[2] if len(argv) > 2 else "HEAD")
    browser = chrome()
    if not browser:
        print("Chrome or Edge is needed: set CHROME to its path")
        return 1
    tmp = Path(tempfile.mkdtemp(prefix="nuios-screens-"))
    try:
        work, shots = tmp / "release", tmp / "shots"
        run.extract(tag, work)
        r = subprocess.run([sys.executable, str(run.HERE / "shoot.py"), str(work), str(shots), str(run.free_port()),
                            browser], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=run.child_env(), stdin=subprocess.DEVNULL, timeout=900)
        info = shots / "info.json"
        if r.returncode or not info.is_file():
            print(r.stdout[-4000:], r.stderr[-4000:], sep="\n")
            print(f"{tag}: the screenshots failed")
            return 1
        tabs = json.loads(info.read_text(encoding="utf-8")).get("tabs", [])
        out.mkdir(parents=True, exist_ok=True)
        saved = []
        for src, name in SHOTS.items():
            if src.startswith("tab:"):
                i = tabs.index(src[4:]) if src[4:] in tabs else -1
                src = f"tab_{i:02d}.png" if i >= 0 else ""
            if src and (shots / src).is_file():
                compress(shots / src, out / name)
                saved.append(name)
        print(f"{tag}: " + ", ".join(saved))
        return 0 if "nuios-keys.png" in saved else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
