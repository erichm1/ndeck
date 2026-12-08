"""
NDeck releases, straight on main: no release branch, no pull request.

Run by .github/workflows/release.yml after CI passes on a push to main:

    python tools/release.py prepare     # work out the next version and write the release files
    (the workflow runs the version and changelog tests on them)
    python tools/release.py publish     # commit "chore: release X.Y.Z" on main, tag vX.Y.Z, push, GitHub release

The next version comes from the Conventional Commits since the last release tag:
  "!" after the type, or "BREAKING CHANGE" in the body -> major
  feat -> minor
  fix, perf, revert, deps -> patch
  docs, refactor -> listed in the changelog, but no release by themselves
  chore, ci, test, build, style -> not listed, no release (see "hidden" in release-please-config.json)
  a "Release-As: 4.0.0" footer -> that version

The release writes: version.txt, .release-please-manifest.json, the new CHANGELOG.md entry and the
version on every line marked "x-release-please-version" (FW_VERSION in src/main.cpp, README.md).
The file and marker names come from release-please, which made the releases before this script.

A version that is in the files but has no tag yet (a release commit that was never published) is
tagged and published first.

Try it without changing anything:  python tools/release.py prepare --dry-run
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "release-please-config.json"
MANIFEST = ROOT / ".release-please-manifest.json"
VERSION_TXT = ROOT / "version.txt"
CHANGELOG = ROOT / "CHANGELOG.md"
MARKER = "x-release-please-version"
STATE = Path(os.environ.get("RUNNER_TEMP", ROOT)) / "ndeck-release.json"   # prepare -> publish
CC = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]+)\))?(?P<bang>!)?:\s*(?P<desc>.+)$")
SEMVER = re.compile(r"\d+\.\d+\.\d+")
RELEASES = {"feat": "minor", "fix": "patch", "perf": "patch", "revert": "patch", "deps": "patch"}
BREAKING_FOOTER = re.compile(r"^BREAKING[ -]CHANGE:\s*(.+)", re.M | re.S)
RELEASE_AS = re.compile(r"^Release-As:\s*v?(\d+\.\d+\.\d+)\s*$", re.M | re.I)
BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")


def git(*args, check=True):
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if check and r.returncode:
        sys.exit(f"git {' '.join(args)} failed:\n{r.stderr}")
    return r.stdout.strip()


def output(**values):
    """Step outputs for the workflow (and printed for a person)."""
    for k, v in values.items():
        print(f"{k}={v}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.writelines(f"{k}={v}\n" for k, v in values.items())


def repo_url():
    if os.environ.get("GITHUB_REPOSITORY"):
        return f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{os.environ['GITHUB_REPOSITORY']}"
    url = git("remote", "get-url", "origin")
    url = re.sub(r"^git@([^:]+):", r"https://\1/", url)
    return re.sub(r"\.git$", "", url)


def tag_exists(tag):
    return bool(git("tag", "--list", tag))


def current_version():
    return json.loads(MANIFEST.read_text(encoding="utf-8"))["."]


def bump(version, level):
    major, minor, patch = map(int, version.split("."))
    if level == "major":
        return f"{major + 1}.0.0"
    if level == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def commits_since(base):
    """[(sha, subject, body)] after base (a tag or sha), oldest first, merges left out."""
    log = git("log", "--no-merges", "--reverse", "--format=%H%x1f%s%x1f%b%x1e", f"{base}..HEAD" if base else "HEAD")
    out = []
    for rec in log.split("\x1e"):
        if rec.strip():
            sha, subject, body = (rec.strip("\n").split("\x1f") + ["", ""])[:3]
            out.append((sha, subject.strip(), body))
    return out


def plan(commits, sections):
    """The changes to list and the bump: ({section: [line]}, breaking lines, level or None, Release-As)."""
    visible = {s["type"]: s["section"] for s in sections if not s.get("hidden")}
    grouped, breaking, level, release_as = {}, [], None, None
    rank = {None: 0, "patch": 1, "minor": 2, "major": 3}
    url = repo_url()
    for sha, subject, body in commits:
        m = CC.match(subject)
        if not m or subject.startswith("chore: release "):
            continue
        t, scope, desc = m["type"], m["scope"], m["desc"]
        footer = BREAKING_FOOTER.search(body)
        link = f" ([{sha[:7]}]({url}/commit/{sha}))"
        prefix = f"**{scope}:** " if scope else ""
        line = f"* {prefix}{desc}{link}"
        if m["bang"] or footer:                      # under BREAKING CHANGES: what users must do
            what = " ".join(footer.group(1).split()) if footer else desc
            breaking.append(f"* {prefix}{what}{link}")
            level = "major"
        ra = RELEASE_AS.search(body)
        if ra:
            release_as = ra.group(1)
        if t not in visible:
            continue
        grouped.setdefault(visible[t], []).append(line)
        want = RELEASES.get(t)
        if rank[want] > rank[level]:
            level = want
    return grouped, breaking, level, release_as


def entry(version, previous, grouped, breaking, sections):
    url, today = repo_url(), datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    head = f"## [{version}]({url}/compare/v{previous}...v{version}) ({today})"
    parts = []
    if breaking:
        parts.append("### ⚠ BREAKING CHANGES\n\n" + "\n".join(breaking))
    order = [s["section"] for s in sections if not s.get("hidden")]
    for name in order:
        if grouped.get(name):
            parts.append(f"### {name}\n\n" + "\n".join(grouped[name]))
    body = "\n\n\n".join(parts)
    return head, body


def changelog_entry(version):
    """The notes already in CHANGELOG.md for a version (to publish a release that was never tagged)."""
    text = CHANGELOG.read_text(encoding="utf-8")
    m = re.search(rf"^## \[?{re.escape(version)}\]?.*?$\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else ""


def write_files(version, head, body):
    VERSION_TXT.write_text(version + "\n", encoding="utf-8", newline="\n")
    MANIFEST.write_text(json.dumps({".": version}, indent=2) + "\n", encoding="utf-8", newline="\n")
    for path in (ROOT / "src" / "main.cpp", ROOT / "README.md"):
        lines = path.read_text(encoding="utf-8").split("\n")
        lines = [SEMVER.sub(version, l) if MARKER in l else l for l in lines]
        path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    text = CHANGELOG.read_text(encoding="utf-8")
    at = text.find("\n## ")
    new = f"{head}\n\n\n{body}\n"
    text = text.rstrip("\n") + "\n\n" + new if at < 0 else text[:at + 1] + new + "\n" + text[at + 1:]
    CHANGELOG.write_text(text, encoding="utf-8", newline="\n")


def prepare(dry_run):
    sections = json.loads(CONFIG.read_text(encoding="utf-8"))["changelog-sections"]
    version = current_version()
    state = {"pending": None, "release": None}
    base = f"v{version}"
    if not tag_exists(base):
        # in the files, never tagged: tag the commit that released it, then go on from there
        sha = git("log", "-1", "--format=%H", "--fixed-strings", f"--grep=chore: release {version}")
        if sha:
            state["pending"] = {"version": version, "sha": sha, "notes": changelog_entry(version)}
            base = sha
            print(f"v{version} was released in {sha[:7]} but never tagged: it is published first")
        else:
            base = git("describe", "--tags", "--abbrev=0", "--match", "v*", check=False) or None
    elif not release_exists(base):
        # tagged (by hand: see publish) but never published: only its GitHub release is missing
        state["pending"] = {"version": version, "sha": None, "notes": changelog_entry(version)}
        print(f"{base} is tagged but has no GitHub release: it is published first")
    grouped, breaking, level, release_as = plan(commits_since(base), sections)
    if release_as and release_as != version:
        level = level or "as"
    if level:
        new = release_as if release_as and release_as != version else bump(version, level)
        head, body = entry(new, version, grouped, breaking, sections)
        state["release"] = {"version": new, "notes": body}
        print(f"Next release: {version} -> {new} ({level})\n\n{head}\n\n{body}\n")
        if not dry_run:
            write_files(new, head, body)
    else:
        print(f"Nothing to release since {base} (no feat / fix / perf / revert / deps commit)")
    last = state["release"] or state["pending"]
    if not dry_run:
        STATE.write_text(json.dumps(state), encoding="utf-8")
    output(released="true" if last else "false", version=last["version"] if last else "",
           tag=f"v{last['version']}" if last else "", new="true" if state["release"] else "false")


def gh_release(tag, notes):
    notes_file = STATE.with_suffix(".md")
    notes_file.write_text(notes + "\n", encoding="utf-8")
    subprocess.run(["gh", "release", "create", tag, "--title", tag, "--notes-file", str(notes_file), "--verify-tag"],
                   cwd=ROOT, check=True)


def release_exists(tag):
    """Has the tag a GitHub release? (Asked with gh; without gh, as on a PC, it is taken as yes.)"""
    try:
        r = subprocess.run(["gh", "release", "view", tag, "--json", "tagName"], cwd=ROOT, capture_output=True, text=True)
    except FileNotFoundError:
        return True
    return r.returncode == 0


def publish():
    state = json.loads(STATE.read_text(encoding="utf-8"))
    name, email = BOT
    ident = ["-c", f"user.name={name}", "-c", f"user.email={email}"]
    published = []
    p = state["pending"]
    if p and p["sha"]:
        # Its own push, before the release: an old commit can have older workflow files than main, and
        # GitHub never lets the workflow's token create a ref that "changes" a workflow file. Then it is
        # tagged from a PC (the owner may), and the next run publishes its GitHub release.
        tag = f"v{p['version']}"
        git(*ident, "tag", "-a", tag, p["sha"], "-m", tag)
        r = subprocess.run(["git", "push", "origin", f"refs/tags/{tag}"], cwd=ROOT, capture_output=True,
                           text=True, encoding="utf-8")
        if r.returncode:
            lines = r.stderr.strip().splitlines() or ["no reason given"]
            why = next((l for l in lines if "rejected" in l or "refusing" in l), lines[-1]).strip()
            print(f"::warning title={tag} not tagged::GitHub refused the tag ({why}). "
                  f"Tag it from your PC: git tag -a {tag} {p['sha'][:7]} -m {tag} && git push origin {tag} "
                  f"- the next Release run publishes it.")
            p = None
    if state["release"]:
        v = state["release"]["version"]
        git("add", "version.txt", ".release-please-manifest.json", "CHANGELOG.md", "README.md", "src/main.cpp")
        git(*ident, "commit", "-m", f"chore: release {v}")
        git(*ident, "tag", "-a", f"v{v}", "-m", f"v{v}")
        # one push: main and its tag land together, or neither does (main moved on: its own run releases)
        git("push", "--atomic", "origin", "HEAD:refs/heads/main", f"refs/tags/v{v}")
    if p:
        gh_release(f"v{p['version']}", p["notes"])
        published.append(f"v{p['version']}")
    if state["release"]:
        gh_release(f"v{state['release']['version']}", state["release"]["notes"])
        published.append(f"v{state['release']['version']}")
    print("Published:", ", ".join(published) if published else "nothing")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="NDeck release on main (see the docstring)")
    ap.add_argument("step", choices=["prepare", "publish"])
    ap.add_argument("--dry-run", action="store_true", help="prepare: only print what would be released")
    a = ap.parse_args()
    prepare(a.dry_run) if a.step == "prepare" else publish()
