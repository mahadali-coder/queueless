"""Tells the starter from a project made of it, for the tests marked `starter_only`.

A test with that marker pins the starter's own README, LICENSE or owner placeholders. Another copy
of `is_starter` is in deploy/tests/conftest.py, which cannot import from here; keep them equal
(test_starter_only.py checks that).
"""
import tomllib
from pathlib import Path


def is_starter(root: Path) -> bool:
    """True only when backend/pyproject.toml names the project `backend`: the reset renames it
    to `<name>-backend`. A project may keep the example module (issue #314), so the manifests
    do not tell."""
    try:
        text = (root / "backend" / "pyproject.toml").read_text(encoding="utf-8")
        return tomllib.loads(text).get("project", {}).get("name") == "backend"
    except (OSError, ValueError):
        return False
