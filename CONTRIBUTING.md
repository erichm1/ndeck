# Contributing to NDeck

Thanks for helping. This file covers:
- how the project is laid out;
- how to work on it;
- how a change gets from your branch into a release, with its version number and changelog entry.

To set up and use a deck, see [GUIDE.md](GUIDE.md). For each feature, see [README.md](README.md).

## Project layout

| Path | What it is |
|---|---|
| `src/` | Firmware (C++, Arduino on ESP32, PlatformIO). `main.cpp` is the deck, `buttons.h` the built-in pages, `fonts_hd.h` generated fonts |
| `server/` | NDeck Manager: Django + Django REST Framework. The app is `server/deck/`; the web page is `server/deck/templates/deck/index.html` |
| `server/deck/tests.py` | Manager tests (also check the firmware version, the changelog and that no secret is in the code) |
| `tools/` | Build scripts (`pio_dotenv.py`, `pio_flash_screen.py`), generators (`make_icons.py`, `make_vlw.py`), `check_js.py`, `set_wifi.py` |
| `companion/` | Optional USB-serial companion (older alternative to program keys) |
| `.github/` | CI, release and PR-title workflows, Dependabot, the PR template |
| `CHANGELOG.md`, `version.txt`, `release-please-config.json`, `.release-please-manifest.json` | Versions and release notes: written by the release, see below |

## Set up a development copy

Follow [GUIDE.md](GUIDE.md) steps 2 to 4: clone, create `env`, `pip install -r requirements.txt`, then create `.env`. After that:

```
cd server
..\env\Scripts\python manage.py migrate
..\env\Scripts\python manage.py runserver 0.0.0.0:8000   # http://127.0.0.1:8000; 0.0.0.0 so the deck can reach it
```

Each check, and the command that runs it (the same ones CI runs):

| Check | Command |
|---|---|
| Manager tests | `cd server` then `..\env\Scripts\python manage.py test deck` |
| Missing migrations | `cd server` then `..\env\Scripts\python manage.py makemigrations --check --dry-run` |
| Page JavaScript syntax | `env\Scripts\python tools\check_js.py` (needs Node.js) |
| Firmware build | `env\Scripts\python -m platformio run` |
| Flash and watch the deck | `env\Scripts\python -m platformio run -t upload`, then `env\Scripts\python -m platformio device monitor` |

Use `python -m platformio` rather than `env\Scripts\pio.exe`: Windows 11 Smart App Control blocks that unsigned launcher (*Application Control policy blocked this file*). It's the same PlatformIO.

## Making a change

1. **Branch** from the default branch: for example `feat/matrix-speed` or `fix/sync-timeout`.
2. **Code**, following what is already there:
   - **Firmware:**
     - RAM is tight (about 30 KB free while running). Avoid big buffers, and allocate in the deck's existing patterns.
     - Only one download runs at a time (`weatherBusy`, `stocksBusy`, `claudeBusy`…): keep a new download behind those guards.
     - Test on a real board, and if your change touches drawing, test with at least two themes, HD and E-ink included.
   - **Manager:**
     - A model change needs its migration (`makemigrations`).
     - A new endpoint needs a test.
     - Text in the web page is plain and short, written for people who aren't developers.
   - **Settings and secrets:**
     - A new private value goes in `.env.example` (empty), is read through `dotenv`, and is documented in README.md.
     - Never put a real value in the code or the docs.
3. **Document** what users see in README.md (and GUIDE.md if it changes the setup).
4. **Open a pull request.** Its **title must be a Conventional Commit** (see the next section). The PR template has the checklist.
5. **CI must be green**, then the PR is **squash-merged**. The PR title becomes the commit on the default branch and the changelog line.

Don't edit `FW_VERSION`, `version.txt`, the versions in README.md or released CHANGELOG.md entries in a feature PR: the release does it.

## Commit messages and PR titles: Conventional Commits

```
<type>(<scope>)<!>: <summary>
```

- **Summary:** what changes, written for the reader of the changelog, in the imperative ("add", "fix"). It is shown on the release page and in the version tracker.
- **Scope:** the part of the project. Use one of `firmware`, `manager`, `ui` (the web page), `tools`, `companion`, `docs`, `ci`.

| Type | Use it for | Changelog section | Version bump |
|---|---|---|---|
| `feat` | A new feature | Features | **minor** 3.3.0 → 3.4.0 |
| `fix` | A bug fix | Bug Fixes | **patch** 3.3.0 → 3.3.1 |
| `perf` | Faster, or less RAM / flash | Performance | patch |
| `revert` | Undo an earlier change | Reverts | patch |
| `deps` | Dependency updates (Dependabot uses it) | Dependencies | patch |
| `docs` | Documentation only | Documentation | none by itself |
| `refactor` | Code change with the same behaviour | Code Refactoring | none by itself |
| `test`, `build`, `ci`, `style`, `chore` | Tests, build, CI, formatting, upkeep | hidden | none |

**Breaking changes** bump the **major** version (3.x → 4.0.0). Mark one in either of two ways:
- add `!` after the type: `feat(firmware)!: new config format`;
- add a footer to the commit body: `BREAKING CHANGE: decks on 3.x must be flashed before syncing`.

The footer text appears under **⚠ Breaking changes**. Write what users must do.

Examples:

```
feat(firmware): Matrix screen saver over the clock screen
fix(manager): say when the deck restarted during a sync
perf(firmware): draw the HD keys 30% faster
docs: explain the HD theme fonts
feat(manager)!: profiles keep their own theme
```

A PR check (`PR title`) rejects other titles. The commits inside a PR can be anything, because only the title reaches the default branch.

## Releases and versions

NDeck has **one version for the whole project**: the firmware, the manager and the docs ship together. It follows [Semantic Versioning](https://semver.org): `MAJOR.MINOR.PATCH`.

- `FW_VERSION` in `src/main.cpp` is what the deck reports. The manager compares it with the deck: this is the green or amber badge.
- `version.txt` and `.release-please-manifest.json` hold the same version, and so do the firmware and manager versions at the top of README.md (lines marked `x-release-please-version`). A test checks that they all match.
- Decks with older firmware report two-part versions (`3.3`). The manager reads those as `3.3.0`.

Releases are **fully automatic**, with [release-please](https://github.com/googleapis/release-please) in `.github/workflows/release.yml`. Nobody merges a release pull request or pushes a tag by hand:

1. A pull request is merged into the default branch, and **CI passes** on that commit. If newer commits arrived meanwhile, only the newest one is released, after its own CI run.
2. release-please opens or updates the pull request **`chore: release X.Y.Z`**. It contains:
   - the next version, worked out from the commit types since the last release;
   - the new CHANGELOG.md entry: grouped by type, with the scope in bold and links to each commit and PR;
   - the new version in `version.txt`, the manifest, `FW_VERSION` and README.md.

   Commits that change nothing users see (`chore`, `ci`, `test`, `build`, `style`) don't start a release.
3. The workflow **checks** that pull request (one version everywhere, a CHANGELOG entry, the version and changelog tests) and **squash-merges** it.
4. It then:
   - tags `vX.Y.Z` and publishes a GitHub release with the same notes;
   - builds the firmware at the tag as a check;
   - adds "Update your deck" steps to the release notes.

So every merged `feat`, `fix`, `perf`, `docs`… pull request is released within minutes. To release several changes together, merge them close together: a release only starts once CI passes on the newest commit. If a release step fails, fix the cause and run **Actions → Release → Run workflow** on the default branch.
3. Users update as described in [GUIDE.md](GUIDE.md#10-updating). The manager's version tracker shows the new entry straight from CHANGELOG.md, and the badge turns amber on decks that need flashing.

**Rich changelog.** CHANGELOG.md is the single source of the release notes, the GitHub releases and the manager's version tracker. The tracker shows:
- the sections (Features, Bug Fixes, Performance, ⚠ Breaking changes) with icons;
- a chip with each change's scope, and a filter by scope;
- links to each commit, PR and compare view;
- a *major / minor / patch* badge for each release.

To give a release a short name in the tracker, add a `> title` line right under its version heading. Do this on the default branch after the release, in a `chore: name release X.Y.Z` commit: the release PR is rewritten on every merge, so an edit there is lost. If you leave it out, a release with one feature uses that feature as its name.

**Choosing the version yourself:**
- *A specific version:* add a `Release-As: 4.0.0` footer to a commit.
- *A pre-release:* tag it by hand as `v4.0.0-rc.1`.

No firmware file is attached to a release. Each build includes the builder's own WiFi, setup password and API key from `.env`, so everybody builds and flashes their own.

## Continuous integration

| Workflow | When | What it checks |
|---|---|---|
| `CI` | Every PR and push to the default branch | Manager tests on Windows (Python 3.15) and Linux (3.12), the Django system check and missing migrations, page JavaScript syntax, a firmware build with throw-away settings, and the firmware's RAM / flash use in the job summary |
| `PR title` | Every PR | The title is a Conventional Commit |
| `Release` | After `CI` passes on the default branch (or by hand) | Opens the release PR, checks and merges it, tags, publishes the release, builds the firmware at the tag |
| Dependabot | Weekly | Python packages and GitHub Actions, as `deps:` / `ci:` PRs |

CI has no `.env`: it uses throw-away values that are never flashed to a deck. Nothing secret is needed to run CI.

## Repository settings (maintainers, once)

1. **Default branch:** `main` (rename `master` if needed). The workflows accept both, but release-please follows the default branch.
2. **Settings → General → Pull Requests:**
   - allow **squash merging** only;
   - choose **Default to pull request title** as the commit message.
3. **Settings → Actions → General → Workflow permissions:**
   - choose **Read and write permissions**;
   - tick **Allow GitHub Actions to create and approve pull requests**. Release-please needs both.
4. **Branch protection (rules) on the default branch:**
   - require a pull request;
   - require these checks: `Manager · windows-latest · Python 3.15`, `Manager · ubuntu-latest · Python 3.12`, `Manager page JavaScript`, `Firmware build (CYD)`, `conventional-commit`.
5. **Optional, recommended:** add a repository secret **`RELEASE_PLEASE_TOKEN`**.
   - What it is: a fine-grained personal access token for this repository only, with *Contents* and *Pull requests* set to read and write.
   - Why: a pull request opened with the default `GITHUB_TOKEN` doesn't start other workflows. With this token, CI also runs on the release PR, so it can be a required check.
   - **Needed if you require status checks (step 4):** the Release workflow merges the release PR by itself. Without this token no check ever runs on that PR, so the required checks would block the merge. With it, the workflow turns on auto-merge and the PR merges as soon as its checks pass. Also tick **Settings → General → Pull Requests → Allow auto-merge**.
6. **Labels:** release-please adds `autorelease: pending` / `autorelease: tagged` to its PRs. Leave them; it uses them to find its PR.

## Reporting bugs and security issues

- **Bugs:** open an issue with:
  - the version (the manager's firmware badge);
  - the board variant;
  - the steps to reproduce;
  - logs from the **Logs** tab or `pio device monitor`.

  Remove any `.env` value, IP address or personal data first.
- **Security problems** (for example a way past the API key, or a manager endpoint reachable from the network): don't open a public issue. Contact the maintainers privately through the repository's **Security → Report a vulnerability**. Maintainers turn this on under *Settings → Code security → Private vulnerability reporting*.
