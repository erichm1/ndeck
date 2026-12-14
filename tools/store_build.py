"""Checks the Store's add-ons (store/addons/*.json) and bundles them into store/catalog.json, the file
the manager reads from GitHub (deck/store.py).

    python tools/store_build.py          check and write the catalog
    python tools/store_build.py --check  only check (exit 1 on a problem or a stale catalog)

The catalog has a version: it goes up (1.0.0 -> 1.1.0) each time an add-on is added, changed or
removed, and the README's Store section shows it with the add-ons (between the store-catalog marks).
"""
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
ADDONS = ROOT / "store" / "addons"
CATALOG = ROOT / "store" / "catalog.json"
README = ROOT / "README.md"
MARK_A, MARK_B = "<!-- store-catalog: written by tools/store_build.py -->", "<!-- /store-catalog -->"


def setup():
    sys.path.insert(0, str(ROOT / "server"))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "deckmanager.settings")
    import django
    django.setup()


def load():
    """(add-ons sorted by id, problems)"""
    from deck import store
    addons, out = [], []
    for f in sorted(ADDONS.glob("*.json")):
        try:
            a = json.loads(f.read_text(encoding="utf-8"))
        except ValueError as e:
            out.append(f"{f.name}: not JSON ({e})")
            continue
        out += [f"{f.name}: {p}" for p in store.problems(a)]
        if isinstance(a, dict) and a.get("id") != f.stem:
            out.append(f"{f.name}: the file must be named after its id ({a.get('id')}.json)")
        addons.append(a)
    ids = [a.get("id") for a in addons if isinstance(a, dict)]
    out += [f"id '{i}' is used twice" for i in sorted({i for i in ids if ids.count(i) > 1})]
    return addons, out


def render(addons, version) -> str:
    from deck import store
    return json.dumps({"ndeck_store": store.FORMAT, "version": version, "addons": addons}, ensure_ascii=False,
                      separators=(",", ":"), sort_keys=False) + "\n"


def current():
    """(version, add-ons) of the catalog written last."""
    try:
        old = json.loads(CATALOG.read_text(encoding="utf-8"))
        return old.get("version") or "", old.get("addons") or []
    except (OSError, ValueError):
        return "", []


def next_version(addons):
    """The catalog's version for these add-ons: the same while they don't change, the next minor when they do."""
    old, old_addons = current()
    if not old:
        return "1.0.0"
    if old_addons == addons:
        return old
    major, minor = (old.split(".") + ["0"])[:2]
    return f"{int(major)}.{int(minor) + 1}.0"


def readme_block(addons, version) -> str:
    rows = "\n".join(f"| {a['name']} | {a['version']} | {a['category']} |" for a in sorted(addons, key=lambda a: a["name"].lower()))
    return (f"{MARK_A}\n**Catalog version {version}** · {len(addons)} add-on{'' if len(addons) == 1 else 's'}\n\n"
            f"| Add-on | Version | Category |\n| --- | --- | --- |\n{rows}\n{MARK_B}")


def readme_with(block):
    """README.md with the Store block replaced (None: the marks are missing)."""
    text = README.read_text(encoding="utf-8")
    a, b = text.find(MARK_A), text.find(MARK_B)
    if a < 0 or b < a:
        return None
    return text[:a] + block + text[b + len(MARK_B):]


def main():
    setup()
    addons, out = load()
    for p in out:
        print("PROBLEM", p)
    if out:
        return 1
    version = next_version(addons)
    text = render(addons, version)
    readme = readme_with(readme_block(addons, version))
    if readme is None:
        print(f"README.md has no Store block ({MARK_A} ... {MARK_B})")
        return 1
    if "--check" in sys.argv:
        if not CATALOG.exists() or CATALOG.read_text(encoding="utf-8") != text:
            print("store/catalog.json is out of date: run python tools/store_build.py")
            return 1
        if README.read_text(encoding="utf-8") != readme:
            print("README.md shows an old Store catalog: run python tools/store_build.py")
            return 1
        print(f"{len(addons)} add-ons OK, catalog {version}")
        return 0
    CATALOG.write_text(text, encoding="utf-8", newline="\n")
    README.write_text(readme, encoding="utf-8", newline="\n")
    print(f"{len(addons)} add-ons -> {CATALOG.relative_to(ROOT)}, catalog {version} (also in README.md)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
