"""How the gate reads .factory/config.env: KEY=value lines; the last line of a key wins.

Only the standard library, so a CI step can call it before any setup (factory-nightly.yml).
"""
from __future__ import annotations

from pathlib import Path


def read_config(path: Path) -> dict[str, str]:
    return parse_config(path.read_text(encoding="utf-8")) if path.is_file() else {}


def parse_config(text: str) -> dict[str, str]:
    """The settings of a config.env's text (`git show` gives one with no file)."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep:
            continue
        value = value.strip()
        # Only a pair of quotes around the whole value is removed: a command may end in one.
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values
