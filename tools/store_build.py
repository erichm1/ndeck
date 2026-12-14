"""Checks the Store's add-ons (store/addons/*.json) and bundles them into store/catalog.json, the file
the manager reads from GitHub (deck/store.py).

    python tools/store_build.py          check and write the catalog
    python tools/store_build.py --check  only check (exit 1 on a problem or a stale catalog)
"""
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
ADDONS = ROOT / "store" / "addons"
CATALOG = ROOT / "store" / "catalog.json"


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


def render(addons) -> str:
    from deck import store
    return json.dumps({"ndeck_store": store.FORMAT, "addons": addons}, ensure_ascii=False,
                      separators=(",", ":"), sort_keys=False) + "\n"


def main():
    setup()
    addons, out = load()
    for p in out:
        print("PROBLEM", p)
    if out:
        return 1
    text = render(addons)
    if "--check" in sys.argv:
        if not CATALOG.exists() or CATALOG.read_text(encoding="utf-8") != text:
            print("store/catalog.json is out of date: run python tools/store_build.py")
            return 1
        print(f"{len(addons)} add-ons OK")
        return 0
    CATALOG.write_text(text, encoding="utf-8")
    print(f"{len(addons)} add-ons -> {CATALOG.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
