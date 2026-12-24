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
| `server/` | NUI.os: Django + Django REST Framework. The app is `server/deck/`; the web page is `server/deck/templates/deck/index.html` |
| `server/deck/tests.py` | Manager tests (also check the firmware version, the changelog and that no secret is in the code) |
| `tools/` | Build scripts (`pio_dotenv.py`, `pio_flash_screen.py`), generators (`make_icons.py`, `make_vlw.py`), `check_js.py`, `set_wifi.py`, `flash.py`, `release.py` (the release on main) |
| `companion/` | Optional USB-serial companion (older alternative to program keys) |
| `.github/` | CI, release and PR-title workflows, the PR template |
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
4. **Commit to `main`.** All work goes straight on `main`; no branch is made for you, by a person or by a workflow. The **commit message must be a Conventional Commit** (see the next section): it becomes the changelog line. If you make a branch by hand, open a pull request: it is squash-merged, so its title must be the Conventional Commit.
5. **CI must be green** on that commit; the release follows by itself.

Don't edit `FW_VERSION`, `version.txt`, the versions in README.md or released CHANGELOG.md entries: the release does it.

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
| `deps` | Dependency updates | Dependencies | patch |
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

A commit with another message still lands, but it is left out of the changelog and never starts a release. For a pull request (from a branch made by hand) the `PR title` check rejects other titles; the commits inside it can be anything, because only the title reaches `main`.

## Releases and versions

NDeck has **one version for the whole project**: the firmware, the manager and the docs ship together. It follows [Semantic Versioning](https://semver.org): `MAJOR.MINOR.PATCH`.

- `FW_VERSION` in `src/main.cpp` is what the deck reports. The manager compares it with the deck: this is the green or amber badge.
- `version.txt` and `.release-please-manifest.json` hold the same version, and so do the firmware and manager versions at the top of README.md (lines marked `x-release-please-version`). A test checks that they all match.
- Decks with older firmware report two-part versions (`3.3`). The manager reads those as `3.3.0`.

Releases are **fully automatic and only on `main`**: `tools/release.py`, run by `.github/workflows/release.yml`. No release branch, no release pull request; nobody tags by hand:

1. A commit lands on `main` and **CI passes** on it. If newer commits arrived meanwhile, only the newest one is released, after its own CI run.
2. `tools/release.py prepare` works out the next version from the commit types since the last tag and writes:
   - the new CHANGELOG.md entry: grouped by type, with the scope in bold and a link to each commit;
   - the new version in `version.txt`, `.release-please-manifest.json`, `FW_VERSION` and README.md (the lines marked `x-release-please-version`).

   Only `feat`, `fix`, `perf`, `revert`, `deps` and breaking changes start a release; `docs` and `refactor` are listed when one happens.
3. The workflow runs the version and changelog tests on those files.
4. `tools/release.py publish` commits **`chore: release X.Y.Z`** on `main`, tags `vX.Y.Z` (one atomic push: both land or neither) and publishes the GitHub release with the same notes. A push by the workflow doesn't start CI again.
5. The workflow then builds the firmware at the tag as a check and adds "Update your deck" steps to the release notes.

So every `feat`, `fix`, `perf`… commit on `main` is released within minutes. To release several changes together, push them together: a release only starts once CI passes on the newest commit. If a release step fails, fix the cause and run **Actions → Release → Run workflow** on `main`. To see what the next release would be, run `python tools/release.py prepare --dry-run`.

After pulling, `git pull --rebase` keeps your local commits on top of the release commits the workflow pushes.
3. Users update as described in [GUIDE.md](GUIDE.md#10-updating). The manager's version tracker shows the new entry straight from CHANGELOG.md, and the badge turns amber on decks that need flashing.

**Rich changelog.** CHANGELOG.md is the single source of the release notes, the GitHub releases and the manager's version tracker. The tracker shows:
- the sections (Features, Bug Fixes, Performance, ⚠ Breaking changes) with icons;
- a chip with each change's scope, and a filter by scope;
- links to each commit, PR and compare view;
- a *major / minor / patch* badge for each release.

To give a release a short name in the tracker, add a `> title` line right under its version heading. Do this on `main` after the release, in a `chore: name release X.Y.Z` commit. If you leave it out, a release with one feature uses that feature as its name.

**Choosing the version yourself:**
- *A specific version:* add a `Release-As: 4.0.0` footer to a commit.
- *A pre-release:* tag it by hand as `v4.0.0-rc.1`.

No firmware file is attached to a release. Each build includes the builder's own WiFi, setup password and API key from `.env`, so everybody builds and flashes their own.

## Continuous integration

| Workflow | When | What it checks |
|---|---|---|
| `CI` | Every push to `main` (and every PR) | Manager tests on Windows (Python 3.15) and Linux (3.12), the Django system check and missing migrations, page JavaScript syntax, a firmware build with throw-away settings, and the firmware's RAM / flash use in the job summary |
| `Mac` | Every push to `main` (and every PR) | The same manager tests on macOS (Python 3.15). Releases don't wait for it: GitHub is often short of Macs, and cancels a job that gets none |
| `PR title` | Every PR (from a branch made by hand) | The title is a Conventional Commit |
| `Release` | After `CI` passes on `main` (or by hand) | Writes the version and changelog, runs their tests, commits `chore: release X.Y.Z` on `main`, tags, publishes the release, builds the firmware at the tag |

There is no Dependabot: it would open its own branches. Update dependencies by hand in a `deps:` commit.

CI has no `.env`: it uses throw-away values that are never flashed to a deck. Nothing secret is needed to run CI.

## Repository settings (maintainers, once)

1. **Default branch:** `main`. Everything is committed there; the workflows release only `main`.
2. **Settings → Actions → General → Workflow permissions:** choose **Read and write permissions**. The Release workflow pushes the release commit and the tag to `main` with the built-in `GITHUB_TOKEN`.
3. **No branch protection that blocks pushes to `main`** (no "require a pull request"): the release commit is pushed straight to `main`. To keep a rule, allow GitHub Actions to bypass it.
4. **Pull requests** (only from branches made by hand): allow **squash merging** and choose **Default to pull request title** as the commit message.

## Reporting bugs and security issues

- **Bugs:** open an issue with:
  - the version (the manager's firmware badge);
  - the board variant;
  - the steps to reproduce;
  - logs from the **Logs** tab or `pio device monitor`.

  Remove any `.env` value, IP address or personal data first.
- **Security problems** (for example a way past the API key, or a manager endpoint reachable from the network): don't open a public issue. Contact the maintainers privately through the repository's **Security → Report a vulnerability**. Maintainers turn this on under *Settings → Code security → Private vulnerability reporting*.
