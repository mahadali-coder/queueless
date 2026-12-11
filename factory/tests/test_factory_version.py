"""The factory layer has one version number and its own changelog."""
import re
from pathlib import Path

import changelog_check

ROOT = Path(__file__).resolve().parents[2]


def test_version_is_one_line_x_y_z():
    text = (ROOT / "factory" / "VERSION").read_text(encoding="utf-8")
    assert re.fullmatch(r"\d+\.\d+\.\d+\n", text)


def test_version_equals_the_newest_released_heading_of_the_factory_changelog():
    version = (ROOT / "factory" / "VERSION").read_text(encoding="utf-8").strip()
    changelog = (ROOT / "factory" / "CHANGELOG.md").read_text(encoding="utf-8")
    assert changelog.startswith("# ")
    assert changelog_check.latest(changelog) == version
    released = changelog_check.sections(changelog)[version]
    assert [line for line in released.splitlines() if line.startswith("- ")]
