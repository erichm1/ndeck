"""The Version & UI report, started from the web panel's Version tracker (admins, on this PC only).

The work is done by tools/version_report/run.py, in its own process: it compiles each release's
firmware, photographs each release's web panel and builds one PDF (reports/). It only adds the
releases that are not in the report yet, so pressing Build again never duplicates anything; with
nothing new it is refused ("up to date"). Its progress (reports/progress.json, with a heartbeat)
is what GET /api/report/ shows.

    GET  /api/report/        what is in the report, what is new, the progress of a run
    POST /api/report/build/  start a run (409 while one runs, 400 when up to date)
    GET  /api/report/pdf/    the PDF (?download=1 to save it)

Each takes ?lang= (the panel sends its own language; run.LANGS, English otherwise): the PDF is made
per language. A language without a PDF yet is not up to date, and its run only builds the PDF.

It also starts by itself right after a firmware update of the deck finishes (firmware._run ->
after_update): the new release's tag is fetched, then it is added, in the language of the last run.
"""
import importlib.util
import json
import logging
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user
from django.http import FileResponse
from rest_framework.decorators import api_view
from rest_framework.response import Response

_lock = threading.Lock()
_mod = None
log = logging.getLogger(__name__)


def tool_dir():
    return Path(settings.DECK_ROOT) / "tools" / "version_report"


def runner():
    """tools/version_report/run.py as a module (its paths, tag list and progress reader)."""
    global _mod
    if _mod is None:
        spec = importlib.util.spec_from_file_location("ndeck_version_report", tool_dir() / "run.py")
        _mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_mod)
    return _mod


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def _last_progress(R):
    try:
        return json.loads(R.PROGRESS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def lang_of(request):
    """The report language a request asks for (?lang= or a posted "lang"), English when unknown."""
    lang = request.GET.get("lang") or (request.data.get("lang") if hasattr(request, "data") and hasattr(request.data, "get") else None)
    return lang if lang in runner().LANGS else "en"


def status(lang="en"):
    R = runner()
    tags = R.tags()
    pending = [t for t in tags if not R.done(t)]
    live = R.running()
    last = live or _last_progress(R)
    pdf = None
    path = R.pdf_path(lang)
    if path.is_file():
        st = path.stat()
        q = "" if lang == "en" else f"?lang={lang}"
        pdf = {"size": st.st_size, "modified": _iso(st.st_mtime), "url": f"/api/report/pdf/{q}"}
    if last and last.get("running") and not live:           # its process is gone without saying so
        last = {**last, "running": False, "error": last.get("error") or "The run stopped (the manager or the PC restarted?)"}
    return {"running": bool(live), "progress": last, "releases": len(tags), "in_report": len(tags) - len(pending),
            "pending": pending, "pdf": pdf, "lang": lang, "up_to_date": not pending and pdf is not None}


class ReportError(Exception):
    def __init__(self, msg, status_code):
        super().__init__(msg)
        self.status_code = status_code


def start(lang="en"):
    """Start tools/version_report/run.py in its own process, for the report in `lang`."""
    R = runner()
    with _lock:
        if R.running():
            raise ReportError("A report is already being built", 409)
        s = status(lang)
        if s["up_to_date"]:
            raise ReportError("The report is up to date: there is no new release to add", 400)
        R.REPORTS.mkdir(parents=True, exist_ok=True)
        mark = {"running": True, "starting": True, "pid": None, "started": _iso(time.time()), "beat": time.time(),
                "step": 0, "total": 4 * len(s["pending"]) + len(R.pdf_langs(lang, bool(s["pending"]))),
                "versions": s["pending"], "version": "", "lang": lang,
                "doing": "Starting", "done_versions": [], "error": "", "finished": None, "log": []}
        R.PROGRESS.write_text(json.dumps(mark), encoding="utf-8")
        try:
            log = open(R.REPORTS / "run.log", "w", encoding="utf-8")
            subprocess.Popen([sys.executable, str(tool_dir() / "run.py"), "--lang", lang], cwd=settings.DECK_ROOT, stdout=log,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=dict(os.environ),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                             | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        except OSError as e:
            R.PROGRESS.write_text(json.dumps({**mark, "running": False, "starting": False, "error": str(e)}),
                                  encoding="utf-8")
            raise ReportError(f"Could not start the report: {e}", 500)
        return mark


def after_update(version):
    """The deck now runs `version`: add the new release to the report, in the background. The tag of a
    release is made on GitHub (release-please): fetch the tags first. Up to date, or a run already
    going: nothing to do."""
    def go():
        try:
            subprocess.run(["git", "-C", str(settings.DECK_ROOT), "fetch", "--tags", "--quiet"], capture_output=True,
                           timeout=60, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired):
            pass                                        # offline: the tags the PC has
        lang = (_last_progress(runner()) or {}).get("lang") or "en"
        try:
            start(lang)
            log.info("Version & UI report started after the update to v%s (%s)", version, lang)
        except ReportError as e:
            log.info("Version & UI report after the update to v%s: %s", version, e)
        except Exception:
            log.exception("Version & UI report after the update to v%s", version)
    threading.Thread(target=go, daemon=True, name="report-after-update").start()


def _admin(request):
    user = get_user(request._request)
    return user.is_authenticated and user.is_active and user.is_staff


def _denied():
    return Response({"error": "Only admins can build the version report"}, status=403)


@api_view(["GET"])
def report_status(request):
    if not _admin(request):
        return _denied()
    r = Response(status(lang_of(request)))
    r["Cache-Control"] = "no-store"
    return r


@api_view(["POST"])
def report_build(request):
    if not _admin(request):
        return _denied()
    lang = lang_of(request)
    try:
        start(lang)
    except ReportError as e:
        return Response({"error": str(e)}, status=e.status_code)
    return Response(status(lang), status=202)


@api_view(["GET"])
def report_pdf(request):
    if not _admin(request):
        return _denied()
    path = runner().pdf_path(lang_of(request))
    if not path.is_file():
        return Response({"error": "No report yet: build it first"}, status=404)
    return FileResponse(open(path, "rb"), content_type="application/pdf",
                        as_attachment=request.GET.get("download") == "1", filename=path.name)
