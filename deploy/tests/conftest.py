"""The tests of the production kit (deploy/). This file is also a marker of the part `deploy`
(factory/scripts/product_check.py): the part fails when it is missing.

They run with the backend's environment, from the repository's top folder:
  uv run --frozen --project backend pytest deploy/tests
They use the standard library and pytest only. The Compose tests render files with
`docker compose config`; they never start a container or bind a port.
"""
import shutil
import tomllib
from pathlib import Path

import pytest


def is_starter(root: Path) -> bool:
    # A copy of factory/tests/starter_only.py, which this folder cannot import (a project may
    # remove factory/). test_starter_only.py checks that the two give the same answers.
    try:
        text = (root / "backend" / "pyproject.toml").read_text(encoding="utf-8")
        return tomllib.loads(text).get("project", {}).get("name") == "backend"
    except (OSError, ValueError):
        return False


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "starter_only: pins the starter's own README, LICENSE or owner placeholders; "
        "skipped in a project")


def pytest_collection_modifyitems(config, items):
    if is_starter(Path(__file__).resolve().parents[2]):
        return
    skip = pytest.mark.skip(reason="starter's own text; a project changes it")
    for item in items:
        if item.get_closest_marker("starter_only"):
            item.add_marker(skip)


def pytest_terminal_summary(terminalreporter):
    """Say in the gate's output when the Compose tests could not render (no docker on PATH)."""
    if shutil.which("docker") is None:
        terminalreporter.write_line(
            "deploy: docker not installed: Compose not rendered (those tests are skipped; "
            "the file-reading tests ran)")
