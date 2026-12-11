"""Tests for deploy/service.yaml (the deploy target, owners and targets) and the README tables
that show it. The file is read here with a small strict reader of its own form (no YAML
library): top-level keys, one level of nesting, and inline `{…}` maps and `[…]` lists."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SERVICE = ROOT / "deploy" / "service.yaml"
README = ROOT / "deploy" / "README.md"

# The service name is the project's name: the starter says `app`, and `make new-project` writes
# the new name there. This is NAME_FORM of factory/scripts/new_project.py, copied here because
# the deploy tests do not import from factory/ (a project may remove it).
NAME_FORM = r"[a-z][a-z0-9-]{1,38}[a-z0-9]"

EXPECTED = {
    "owner": "@<owner>",
    "alert_owner": "@<owner>",
    "undo_by": ["alert owner"],
    "copies": {"test": {"port": 3041, "bind": "127.0.0.1"},
               "production": {"port": 3040, "bind": "127.0.0.1"}},
    "deployer": "off",
    "observe": "on",
    "offsite": "off",
    "targets": {
        "production_up_percent": 99,
        "merge_to_live_minutes": {"median": 10, "max": 15},
        "backup_max_age_hours": 26,
        "offsite_max_age_hours": 26,
        "restore_test_max_days": 31,
        "undo_max_seconds": 120,
        "observe_heartbeat_max_minutes": 45,
        "request_p95_seconds": 20,
        "observe_retention_days": 30,
        "observe_data_max_gb": 5,
        "disk_free_min_gb": 5,
    },
}


def scalar(text):
    text = text.strip()
    if text.startswith('"'):
        assert text.endswith('"') and len(text) >= 2, text
        return text[1:-1]
    if text.startswith("{"):
        assert text.endswith("}"), text
        pairs = [part.split(":", 1) for part in text[1:-1].split(",")]
        return {key.strip(): scalar(value) for key, value in pairs}
    if text.startswith("["):
        assert text.endswith("]"), text
        return [scalar(part) for part in text[1:-1].split(",")]
    if re.fullmatch(r"\d+", text):
        return int(text)
    # YAML reads these bare words as true/false: the file must quote them.
    assert text.lower() not in ("on", "off", "yes", "no", "true", "false"), text
    assert re.fullmatch(r"[\w.-]+", text), f"a bare value that is not a plain word: {text!r}"
    return text


def read_service(text):
    found, parent = {}, None
    for line in text.splitlines():
        line = re.sub(r"\s+#.*$", "", line) if not line.lstrip().startswith("#") else ""
        if not line.strip():
            continue
        nested = line.startswith("  ")
        key, sep, value = line.strip().partition(":")
        assert sep and re.fullmatch(r"[a-z0-9_]+", key), line
        if not nested:
            parent = None
            if value.strip():
                found[key] = scalar(value)
            else:
                parent = found[key] = {}
        else:
            assert parent is not None and line.startswith("  ") and not line.startswith("   "), line
            parent[key] = scalar(value)
    return found


def test_service_yaml_values():
    found = read_service(SERVICE.read_text())
    assert re.fullmatch(NAME_FORM, found["service"]), found["service"]
    owners = ("owner", "alert_owner")      # a project sets its own: see the starter-only test
    assert {k: v for k, v in found.items() if k not in ("service", *owners)} == {
        k: v for k, v in EXPECTED.items() if k not in owners}
    # observe, offsite and deployer are strings ("on"/"off"), never YAML's true/false
    for key in ("deployer", "observe", "offsite"):
        assert re.search(rf'^{key}: "(on|off)"', SERVICE.read_text(), re.M), key


@pytest.mark.starter_only
def test_service_yaml_owners_are_the_placeholder():
    found = read_service(SERVICE.read_text())
    assert {k: found[k] for k in ("owner", "alert_owner")} == {
        k: EXPECTED[k] for k in ("owner", "alert_owner")}


def test_service_yaml_has_deployer_off():
    # Package A ruling 7: the watch's deploy and backup checks are not run while it is off.
    # The deployer task turns the default to "on".
    assert read_service(SERVICE.read_text())["deployer"] == "off"


@pytest.mark.parametrize("text", ["observe: on\n", 'service: "a\n', "copies:\n    a: 1\n",
                                  "Bad: 1\n", "targets: {a 1}\n"])
def test_the_reader_is_strict(text):
    with pytest.raises((AssertionError, ValueError)):
        read_service(text)


def row(text, key):
    rows = [line for line in text.splitlines() if line.startswith("|") and f"`{key}`" in line]
    assert len(rows) == 1, f"one table row names `{key}`, found {len(rows)}"
    return rows[0]


@pytest.mark.starter_only
def test_readme_tables_match_service_yaml():
    service = read_service(SERVICE.read_text())
    text = README.read_text()
    for key, value in service["targets"].items():
        line = row(text, key)
        values = value.values() if isinstance(value, dict) else [value]
        for one in values:
            assert f"`{one}`" in line, (key, one)
    for key in ("owner", "alert_owner", "deployer", "observe", "offsite"):
        assert f"`{service[key]}`" in row(text, key), key
    assert all(who in row(text, "undo_by") for who in service["undo_by"])
    for copy, project in (("test", "app-test"), ("production", "app")):
        line = row(text, f"{project}-data")
        settings = service["copies"][copy]
        assert f"`{settings['port']}`" in line and f"`{settings['bind']}`" in line, copy
        assert f"`{project}`" in line, copy
