"""#365: every setting the model code reads or set-up writes is named where a person reads it.

Each name in a module's SETTINGS_READ or SETTINGS_WRITTEN (and the ROUTE_ lines next_model reads
through routing.SETTINGS) must be a line of the starter's `.factory/config.env` or
`.factory/local.env.example` with a comment above it, and in the settings table of
docs/guides/the-gate.md. The names come from those constants, never from reading the code.
A line counts as commented when the lines above it, back to the first line that is no setting,
end in a comment: a group of lines under one comment (`LOCAL_CODING_MODEL`, `LOCAL_FAST_MODEL`)
shares it. In `.factory/local.env.example` an optional setting may itself be a comment
(`# NEXT_MODEL=`).

Starter only: a project's `.factory/config.env` is written once by the installer and an upgrade
never adds lines to it.
"""
import re
from pathlib import Path

import pytest
from setup import models_step

import checker_model
import model_profiles
import next_model
import routing
import spec_review_machine

ROOT = Path(__file__).resolve().parents[2]
FILES = (".factory/config.env", ".factory/local.env.example")
GUIDE = ROOT / "docs" / "guides" / "the-gate.md"
SETTING = re.compile(r"#?\s*([A-Z][A-Z0-9_]*)=")     # a setting, or one commented out
PLAIN = re.compile(r"[A-Z][A-Z0-9_]*=")              # a setting line, not a comment
TABLE_HEAD = "| Setting | Meaning |"


def named() -> set[str]:
    return {*next_model.SETTINGS_READ, *routing.SETTINGS, *model_profiles.SETTINGS_READ,
            *spec_review_machine.SETTINGS_READ, *checker_model.SETTINGS_READ,
            *models_step.SETTINGS_WRITTEN}


def commented(text: str) -> set[str]:
    """The settings of a file that have a comment above them (see the module docstring)."""
    lines = text.splitlines()
    found: set[str] = set()
    for at, line in enumerate(lines):
        match = SETTING.match(line)
        if not match:
            continue
        above = at - 1
        while above >= 0 and PLAIN.match(lines[above]):     # a group of lines under one comment
            above -= 1
        if above >= 0 and lines[above].startswith("#"):
            found.add(match.group(1))
    return found


def table_names() -> set[str]:
    text = GUIDE.read_text(encoding="utf-8")
    assert TABLE_HEAD in text, "the settings table of the-gate.md"
    rows = text.split(TABLE_HEAD, 1)[1].split("\n\n", 1)[0].splitlines()
    names: set[str] = set()
    for row in rows:
        cells = row.split("|")
        if len(cells) > 2:
            names.update(re.findall(r"`([A-Z][A-Z0-9_]*)`", cells[1]))
    return names


def test_the_rule_reads_groups_and_commented_out_lines():
    text = ("# one comment\nA_ONE=1\nA_TWO=2\n\nBARE=3\n# optional\n# OPTIONAL_ONE=\n"
            "# its name\n# OPTIONAL_TWO=\nAFTER_OPTIONAL=4\n")
    assert commented(text) == {"A_ONE", "A_TWO", "OPTIONAL_ONE", "OPTIONAL_TWO", "AFTER_OPTIONAL"}


def test_the_names_come_from_every_module():
    names = named()
    for name in ("SPEC_REVIEW_WHERE", "NEXT_MODEL", "MODEL_PROFILE", "CHECKER_MODEL_URL",
                 "CHECKER_MODEL_NAME", "QUEUE_APPROVERS", "LOCAL_BASE_URL", "ROUTE_OPEN_WEIGHT"):
        assert name in names
    assert "CHECKER_MODEL_KEY" not in names, "the key is no setting: it is never in a file"


def test_every_profile_line_is_a_known_setting():
    for profile in model_profiles.PROFILES:
        assert set(model_profiles.load(profile, ROOT)) <= set(model_profiles.SETTINGS_READ), profile


@pytest.mark.starter_only     # a project's config.env is the installer's, never updated
def test_every_setting_has_a_commented_line_in_the_starters_files():
    have: set[str] = set()
    for name in FILES:
        have |= commented((ROOT / name).read_text(encoding="utf-8"))
    missing = sorted(named() - have)
    assert not missing, f"no commented line in {' or '.join(FILES)}: {', '.join(missing)}"


@pytest.mark.starter_only
def test_next_model_is_in_both_files():
    for name in FILES:
        assert "NEXT_MODEL" in commented((ROOT / name).read_text(encoding="utf-8")), name


@pytest.mark.starter_only
def test_every_setting_is_in_the_settings_table():
    missing = sorted(named() - table_names())
    assert not missing, f"not in the settings table of {GUIDE.name}: {', '.join(missing)}"


@pytest.mark.starter_only     # the template is the starter's: an install does not copy it
def test_the_install_template_names_the_model_settings():
    text = (ROOT / "factory" / "install-templates" / "config.env").read_text(encoding="utf-8")
    lines = text.splitlines()
    for name in ("SPEC_REVIEW_WHERE", "NEXT_MODEL", "MODEL_PROFILE"):
        at = next((i for i, line in enumerate(lines) if line.startswith(f"{name}=")), None)
        assert at is not None, f"no {name} line in the install template"
        assert at > 0 and lines[at - 1].startswith("#"), f"no comment line above {name}"
