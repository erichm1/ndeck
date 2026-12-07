<!--
Title: a Conventional Commit, it becomes the commit message and the changelog line.
  feat(firmware): Matrix screen saver          -> minor release, "Features"
  fix(manager): sync no longer times out       -> patch release, "Bug Fixes"
  feat(firmware)!: new config format           -> major release, "BREAKING CHANGES"
Scopes: firmware, manager, ui, tools, companion, docs, ci.
-->

## What and why


## How it was tested
- [ ] `python manage.py test deck` passes (in `server/`)
- [ ] Firmware builds (`pio run`) - if `src/` changed
- [ ] Tried on a deck - if `src/` changed (board variant / theme: )
- [ ] Screenshot of the manager attached - if the page changed

## Checklist
- [ ] Title follows Conventional Commits (breaking change: `!` after the type, and explained below)
- [ ] New settings documented in README.md / GUIDE.md; new secrets only in `.env.example`
- [ ] A database change comes with its migration (`python manage.py makemigrations`)
- [ ] No personal data, keys or `.env` values in the code, the docs or the screenshots
