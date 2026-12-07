"""Reads the .env file at the project root: the manager's secrets and private settings live there,
never in the code. Values already set in the environment win over the file."""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


def load(path: Path) -> None:
    """KEY=value lines into os.environ ('#' comments, optional quotes around the value)."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


def required(key: str) -> str:
    value = os.environ.get(key, "")
    if not value:
        raise ImproperlyConfigured(f"{key} is not set: copy .env.example to .env at the project root and fill it in.")
    return value


def flag(key: str, default: bool = False) -> bool:
    return os.environ.get(key, "1" if default else "0").strip().lower() in ("1", "true", "yes", "on")


def listing(key: str, default: str = "") -> list[str]:
    return [v.strip() for v in os.environ.get(key, default).split(",") if v.strip()]
