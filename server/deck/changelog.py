"""What each version added - read from CHANGELOG.md at the project root and shown in the manager's
version tracker (web page only).

CHANGELOG.md is written by release-please (see CONTRIBUTING.md) from the Conventional Commit
messages merged into main: one "## <version> (<date>)" heading per release, then "### Features",
"### Bug Fixes"... with one "* **scope:** text ([sha](link))" line per change. An optional
"> title" line right under a version heading gives that release a short name.

The project uses semantic versioning (MAJOR.MINOR.PATCH). Older decks report two-part versions
("3.3"): normalize() makes them "3.3.0" so they compare equal to the release.
"""
import re
from functools import lru_cache
from pathlib import Path

from django.conf import settings

_HEAD = re.compile(r"^##\s+\[?v?(?P<version>\d+\.\d+(?:\.\d+)?(?:-[0-9A-Za-z.-]+)?)\]?"
                   r"(?:\((?P<url>[^)\s]+)\))?\s*(?:\((?P<date>\d{4}-\d{2}-\d{2})\))?")
_SECTION = re.compile(r"^###\s+(?P<name>.+?)\s*$")
_ITEM = re.compile(r"^[*-]\s+(?P<text>.+)$")
_TITLE = re.compile(r"^>\s*(?P<title>.+?)\s*$")
_SCOPE = re.compile(r"^\*\*(?P<scope>[^*]+?):\*\*\s*")
_COMMIT = re.compile(r"\s*\(\[(?P<sha>[0-9a-f]{7,40})\]\((?P<url>https?://[^)\s]+)\)\)")
_ISSUE = re.compile(r"\s*\(\[#(?P<num>\d+)\]\((?P<url>https?://[^)\s]+)\)\)")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")

# section name -> kind (the web page picks an icon and a colour per kind)
KINDS = {"breaking": "breaking", "features": "feat", "bug fixes": "fix", "performance": "perf",
         "performance improvements": "perf", "reverts": "revert", "documentation": "docs",
         "code refactoring": "refactor", "dependencies": "deps", "tests": "test", "build system": "build",
         "continuous integration": "ci", "miscellaneous chores": "chore", "styles": "style"}


def normalize(version):
    """'v3.3' / '3.3' -> '3.3.0'; anything that isn't a version is returned stripped (or None)."""
    if version is None:
        return None
    v = str(version).strip().lstrip("vV")
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?(-[0-9A-Za-z.-]+)?", v)
    if not m:
        return v or None
    return f"{int(m[1])}.{int(m[2])}.{int(m[3] or 0)}{m[4] or ''}"


def parse_version(version):
    """'3.4.1' -> (3, 4, 1); None if it is not a version."""
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", normalize(version) or "")
    return tuple(int(x) for x in m.groups()) if m else None


def bump(new, old):
    """'major' / 'minor' / 'patch' between two versions; None when one of them is unknown."""
    a, b = parse_version(new), parse_version(old)
    if not a or not b:
        return None
    return "major" if a[0] != b[0] else "minor" if a[1] != b[1] else "patch"


def _kind(section):
    name = re.sub(r"[^a-z ]", "", section.lower()).strip()
    return "breaking" if "breaking" in name else KINDS.get(name, "other")


def _item(text):
    """'**firmware:** Matrix saver ([#12](..)) ([abc1234](..))' -> dict with scope, text, links."""
    item = {"scope": None, "text": "", "sha": None, "commit_url": None, "issue": None, "issue_url": None}
    m = _SCOPE.match(text)
    if m:
        item["scope"], text = m["scope"].strip(), text[m.end():]
    m = _COMMIT.search(text)
    if m:
        item["sha"], item["commit_url"] = m["sha"][:7], m["url"]
        text = text[:m.start()] + text[m.end():]
    m = _ISSUE.search(text)
    if m:
        item["issue"], item["issue_url"] = int(m["num"]), m["url"]
        text = text[:m.start()] + text[m.end():]
    item["text"] = _LINK.sub(r"\1", text).strip()   # other markdown links: keep their text
    return item


def parse(markdown):
    """CHANGELOG.md text -> releases, newest first (the order of the file)."""
    releases, rel, section, item = [], None, None, None
    for raw in markdown.splitlines():
        line = raw.rstrip()
        m = _HEAD.match(line)
        if m:
            rel = {"version": normalize(m["version"]), "date": m["date"] or "", "url": m["url"] or None,
                   "title": "", "sections": []}
            releases.append(rel)
            section = item = None
            continue
        if rel is None or not line.strip():
            item = None if not line.strip() else item
            continue
        m = _TITLE.match(line)
        if m and not rel["sections"] and not rel["title"]:
            rel["title"] = m["title"]
            continue
        m = _SECTION.match(line)
        if m:
            section = {"name": m["name"].replace("⚠", "").strip(), "kind": _kind(m["name"]), "items": []}
            rel["sections"].append(section)
            item = None
            continue
        m = _ITEM.match(line.strip()) if line[:1] in "*-" else None
        if m:
            if section is None:       # a change listed before any "###": count it as a feature
                section = {"name": "Changes", "kind": "other", "items": []}
                rel["sections"].append(section)
            item = {"raw": m["text"]}
            section["items"].append(item)
        elif item is not None and raw[:1] in " \t":   # a wrapped line of the previous item
            item["raw"] += " " + line.strip()
    for rel in releases:                                # links are read once each item is whole
        for s in rel["sections"]:
            s["items"] = [_item(it["raw"]) for it in s["items"]]
    for i, rel in enumerate(releases):
        older = releases[i + 1]["version"] if i + 1 < len(releases) else None
        rel["bump"] = bump(rel["version"], older)
        rel["breaking"] = any(s["kind"] == "breaking" for s in rel["sections"])
        rel["changes"] = [it["text"] for s in rel["sections"] for it in s["items"]]   # flat list
        if not rel["title"]:
            feats = [it["text"] for s in rel["sections"] if s["kind"] == "feat" for it in s["items"]]
            rel["title"] = feats[0] if len(feats) == 1 else ""
    return releases


def changelog_path() -> Path:
    return Path(settings.DECK_ROOT) / "CHANGELOG.md"


@lru_cache(maxsize=4)
def _cached(path: str, mtime: float):
    return parse(Path(path).read_text(encoding="utf-8"))


def releases():
    """Every release in CHANGELOG.md, newest first ([] if the file is missing). Re-read when it changes."""
    p = changelog_path()
    try:
        return _cached(str(p), p.stat().st_mtime)
    except OSError:
        return []


def entry(version):
    v = normalize(version)
    return next((r for r in releases() if r["version"] == v), None)
