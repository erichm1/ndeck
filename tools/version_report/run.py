"""The version & UI report: every release of NDeck compiled, its web panel photographed, in one PDF.

    env\\Scripts\\python tools\\version_report\\run.py [--lang ru]   (the web panel's Version tracker runs it too)

It only ever adds to the report. Each release (git tag) is processed once and kept in
reports/cache/<tag>/ (sizes, code figures, screenshots); a later run handles only the tags that are
not there yet, then rebuilds the one PDF, reports/NDeck-versions-UI-report.pdf (replaced, never
duplicated), or reports/NDeck-versions-UI-report.<lang>.pdf in another language (--lang, LANGS below:
the web panel asks for its own). When releases are added, every language that already has a PDF gets
it rebuilt too; a language with no PDF yet only needs the PDF step. For a new release it:

  1. extracts the release's files from git (git archive) into reports/work/<tag>: the working copy
     and the branches are never touched;
  2. compiles its firmware with PlatformIO, with a placeholder .env (no real WiFi password or API key
     goes into these builds), and keeps the compiler's flash and RAM figures;
  3. measures its code (lines, tests, languages) and keeps its changelog commits;
  4. runs its web panel on a fresh database and photographs it (shoot.py) - unless an earlier release
     has the same manager code, whose screenshots it shares;
  5. deletes the work folder.

Progress goes to reports/progress.json (with a heartbeat every few seconds), which the web panel shows.
Only one run at a time: a second one exits at once.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
REPORTS = Path(os.environ.get("NDECK_REPORT_DIR") or REPO / "reports")
CACHE = REPORTS / "cache"
WORK = REPORTS / "work"
PROGRESS = REPORTS / "progress.json"
PDF = REPORTS / "NDeck-versions-UI-report.pdf"
LANGS = ["en", "pt-BR", "es", "fr", "de", "it", "ja", "zh", "ru", "ar"]     # i18n/<lang>.json, but English
PY = sys.executable
HEARTBEAT_S = 3
STALE_S = 30                    # a progress file not touched for this long: its run is gone
NOFLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

PLACEHOLDER_ENV = """# Written by tools/version_report for a report build only: no real secret in here.
WIFI_SSID=report-build
WIFI_PASSWORD=report-build-pass
AP_SSID=NDeck-Setup
AP_PASSWORD=report-build-pass
DECK_HOSTNAME=ndeck
DECK_API_KEY=nd-report-build-placeholder-key
DECK_LOCK=1
DJANGO_SECRET_KEY=report-build-only-not-a-real-secret-key-0123456789abcdefghijklmnop
DJANGO_DEBUG=1
DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost
DECK_REQUIRE_LOGIN=1
"""


def chrome_path():
    """Chrome, or Edge (also Chromium), where Windows installs them."""
    roots = [os.environ.get(k) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    names = [r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"]
    for n in names:
        for r in roots:
            if r and Path(r, n).is_file():
                return str(Path(r, n))
    return ""


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, encoding="utf-8",
                          creationflags=NOFLAGS).stdout.strip()


def tags():
    """Released versions, oldest first."""
    return [t for t in git("tag", "--sort=creatordate").split() if re.fullmatch(r"v\d+\.\d+\.\d+", t)]


def done(tag):
    return (CACHE / tag / "meta.json").is_file()


def pending():
    return [t for t in tags() if not done(t)]


def pdf_path(lang="en"):
    """The report's PDF in `lang` (English keeps the plain name)."""
    return PDF if lang == "en" else PDF.with_name(f"{PDF.stem}.{lang}.pdf")


def pdf_langs(lang, adding):
    """The PDFs a run builds: the language asked for and, when it adds releases, every other language
    that has a PDF already, so none is left without them."""
    return [lang] + ([l for l in LANGS if l != lang and pdf_path(l).is_file()] if adding else [])


def child_env():
    """This environment without the manager's own secrets and settings (the manager that started this
    run loaded .env into it): an old release's manager or build must see only the placeholder .env."""
    keys = set()
    example = REPO / ".env.example"
    if example.is_file():
        keys = {l.split("=", 1)[0].strip() for l in example.read_text(encoding="utf-8").splitlines()
                if "=" in l and not l.lstrip().startswith("#")}
    keys |= {"DJANGO_SETTINGS_MODULE", "NDECK_REPORT_DIR"}
    return {k: v for k, v in os.environ.items() if k not in keys}


# ---------------- progress ----------------
class Progress:
    def __init__(self, total, versions):
        self.state = {"running": True, "pid": os.getpid(), "started": now(), "beat": time.time(),
                      "step": 0, "total": total, "versions": versions, "version": "", "doing": "Starting",
                      "done_versions": [], "error": "", "finished": None, "log": []}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.write()
        threading.Thread(target=self._beat, daemon=True).start()

    def _beat(self):
        while not self._stop.wait(HEARTBEAT_S):
            self.write()

    def write(self):
        with self._lock:
            self.state["beat"] = time.time()
            tmp = PROGRESS.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state), encoding="utf-8")
            os.replace(tmp, PROGRESS)

    def step(self, version, doing, advance=True):
        with self._lock:
            if advance:
                self.state["step"] = min(self.state["step"] + 1, self.state["total"])
            self.state["version"], self.state["doing"] = version, doing
            self.state["log"] = (self.state["log"] + [f"{time.strftime('%H:%M:%S')} {version} {doing}".strip()])[-12:]
        self.write()
        print(version, doing, flush=True)

    def finish(self, error=""):
        self._stop.set()
        with self._lock:
            self.state.update(running=False, finished=now(), error=error,
                              doing="Failed" if error else "Done", step=self.state["step"] if error else self.state["total"])
        self.write()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def running():
    """The progress of a run that is still alive, or None."""
    try:
        p = json.loads(PROGRESS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return p if p.get("running") and time.time() - p.get("beat", 0) < STALE_S else None


# ---------------- one release ----------------
def extract(tag, dest):
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    # to a file first, never through a pipe: the tar reader stops at the archive's end marker and leaves the
    # padding after it unread; when that is more than the pipe holds (Windows: 4 KB), git waits to write it
    # and this waited for git, both for ever (a run stuck on "Extracting the release from git")
    tar = dest.parent / f"{dest.name}.tar"
    try:
        r = subprocess.run(["git", "-C", str(REPO), "archive", "--format=tar", "-o", str(tar), tag],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=NOFLAGS, timeout=600)
        if r.returncode:
            raise RuntimeError(f"git archive {tag} failed: {r.stderr.strip()}")
        with tarfile.open(tar) as tf:
            tf.extractall(dest, filter="data")
    finally:
        tar.unlink(missing_ok=True)
    (dest / ".env").write_text(PLACEHOLDER_ENV, encoding="utf-8")


def compile_firmware(src, log):
    """{rc, flash, flash_max, ram, ram_max}: the compiler's own figures."""
    with open(log, "w", encoding="utf-8", errors="replace") as f:
        rc = subprocess.run([PY, "-m", "platformio", "run", "-e", "cyd", "-d", str(src)], stdout=f,
                            stderr=subprocess.STDOUT, env=child_env(), creationflags=NOFLAGS).returncode
    text = Path(log).read_text(encoding="utf-8", errors="replace")
    out = {"rc": rc}
    for key, name in (("ram", "RAM"), ("flash", "Flash")):
        m = re.search(rf"^{name}:.*?used (\d+) bytes from (\d+) bytes", text, re.M)
        if m:
            out[key], out[key + "_max"] = int(m[1]), int(m[2])
    return out


def lines(p):
    try:
        with open(p, encoding="utf-8", errors="ignore") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def measure(root):
    deck = root / "server" / "deck"
    tests = sum(len(re.findall(r"^    def test_", p.read_text(encoding="utf-8", errors="ignore"), re.M))
                for p in deck.glob("tests*.py"))
    i18n = deck / "static" / "deck" / "i18n"
    return {"fw": lines(root / "src" / "main.cpp"), "panel": lines(deck / "templates" / "deck" / "index.html"),
            "remote": lines(deck / "templates" / "deck" / "remote.html"),
            "py": sum(lines(p) for p in deck.glob("*.py")), "tests": tests,
            "langs": 1 + (len(list(i18n.glob("*.js"))) if i18n.is_dir() else 0)}


def commits(tag, prev):
    """The release's own commits (not the release commit itself): subject and body bullets."""
    if not prev:
        return []
    raw = git("log", "--reverse", "--format=%s%x02%b%x03", f"{prev}..{tag}")
    out = []
    for c in raw.split("\x03"):
        if "\x02" not in c:
            continue
        subj, body = c.strip().split("\x02", 1)
        if not subj or subj.startswith(("chore: release", "Merge ")):
            continue
        bullets = []
        for l in body.splitlines():
            if l.strip().startswith("- "):
                bullets.append(l.strip()[2:].strip())
            elif bullets and l.startswith("  ") and l.strip():     # a bullet that wraps onto the next line
                bullets[-1] += " " + l.strip()
        out.append({"subject": subj, "bullets": bullets})
    return out


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def shots_of(tag, server_tree):
    """The cached release whose screenshots this one shares (same manager code), or None."""
    for t in tags():
        meta = CACHE / t / "meta.json"
        if t != tag and meta.is_file():
            m = json.loads(meta.read_text(encoding="utf-8"))
            if m.get("server_tree") == server_tree and (CACHE / m.get("group", t) / "shots" / "info.json").is_file():
                return m.get("group", t)
    return None


def process(tag, prev, prog, chrome):
    work = WORK / tag
    out = CACHE / tag
    out.mkdir(parents=True, exist_ok=True)
    prog.step(tag, "Extracting the release from git")
    extract(tag, work)
    prog.step(tag, "Compiling the firmware (a few minutes)")
    sizes = compile_firmware(work, out / "build.log")
    prog.step(tag, "Measuring the code")
    meta = {"tag": tag, "date": git("log", "-1", "--format=%cI", tag), "sizes": sizes, "metrics": measure(work),
            "commits": commits(tag, prev), "server_tree": git("rev-parse", f"{tag}:server"), "processed": now()}
    group = shots_of(tag, meta["server_tree"])
    if group:
        prog.step(tag, f"Web panel unchanged since {group}: sharing its screenshots")
    else:
        prog.step(tag, "Running its web panel and taking screenshots")
        shots = out / "shots"
        r = subprocess.run([PY, str(HERE / "shoot.py"), str(work), str(shots), str(free_port()), chrome],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=child_env(),
                           creationflags=NOFLAGS, timeout=900)
        (out / "shoot.log").write_text(r.stdout + r.stderr, encoding="utf-8")
        if not (shots / "info.json").is_file():
            raise RuntimeError(f"{tag}: the screenshots failed (see {out / 'shoot.log'})")
        group = tag
    meta["group"] = group
    (out / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")   # last: the release is done
    shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    lang = argv[argv.index("--lang") + 1] if "--lang" in argv[:-1] else "en"
    if lang not in LANGS:
        print(f"Unknown language {lang!r}: one of {', '.join(LANGS)}")
        return 2
    REPORTS.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(exist_ok=True)
    other = running()
    if other and not other.get("starting"):           # "starting": the manager's mark just before it ran this
        print("A report run is already going.")
        return 2
    todo = pending()
    all_tags = tags()
    langs = pdf_langs(lang, bool(todo))
    prog = Progress(total=4 * len(todo) + len(langs), versions=todo)
    try:
        chrome = chrome_path()
        if not chrome:
            raise RuntimeError("Chrome or Edge is needed for the screenshots and the PDF, and neither was found")
        try:
            import playwright  # noqa: F401
        except ImportError:
            raise RuntimeError("Playwright is missing: env\\Scripts\\python -m pip install -r requirements.txt")
        for tag in todo:
            i = all_tags.index(tag)
            process(tag, all_tags[i - 1] if i else None, prog, chrome)
            prog.state["done_versions"].append(tag)
        for l in langs:
            prog.step(l if len(langs) > 1 else "", "Building the PDF")
            out = pdf_path(l)
            r = subprocess.run([PY, str(HERE / "pdf.py"), str(out), chrome, l], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", env=child_env(), creationflags=NOFLAGS, timeout=1800)
            (REPORTS / "pdf.log").write_text(r.stdout + r.stderr, encoding="utf-8")
            if r.returncode or not out.is_file():
                raise RuntimeError("The PDF could not be built (see reports/pdf.log)")
        prog.finish()
        return 0
    except Exception as e:                            # shown in the web panel; the cache keeps what is done
        prog.finish(str(e) or e.__class__.__name__)
        raise
    finally:
        shutil.rmtree(WORK, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
