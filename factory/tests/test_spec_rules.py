"""The gate's spec steps behind SPEC_RULES (issue #347, part 1, task 3)."""
from pathlib import Path

import pytest

from gate_helpers import git, run, settings
from spec_rules import OFF_WHY, change_step, ids_step, rules_on

ON = {"SPEC_RULES": "on", "SPEC_DIR": "docs/specs"}
POINT = "## Acceptance points\n- [ ] M-1: x\n"


def write(root, name, text):
    path = Path(root) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_rules_on_only_for_on():
    assert rules_on({"SPEC_RULES": "on"})
    assert not any(rules_on(c) for c in ({}, {"SPEC_RULES": "off"}, {"SPEC_RULES": "ON"}))


def test_rules_off_gives_not_run():
    r = ids_step(Path("."), {"SPEC_RULES": "off"})
    assert (r.step, r.result, r.why) == ("spec_ids", "not_run", OFF_WHY)
    c = change_step(["backend/src/app/main.py"], {})
    assert (c.step, c.result, c.why) == ("spec_change", "not_run", OFF_WHY)


def test_ids_step_fails_on_a_problem(tmp_path):
    write(tmp_path, "docs/specs/m.md", POINT)
    r = ids_step(tmp_path, ON)
    assert r.result == "fail" and "M-1 has no test" in r.detail


def test_spec_dir_defaults_to_docs_specs(tmp_path):
    write(tmp_path, "docs/specs/m.md", POINT)
    r = ids_step(tmp_path, {"SPEC_RULES": "on"})
    assert r.result == "fail" and "M-1 has no test" in r.detail


def test_ids_step_passes_when_a_test_names_the_point(tmp_path):
    git(tmp_path, "init", "-q")
    write(tmp_path, "docs/specs/m.md", POINT)
    write(tmp_path, "backend/tests/test_m.py", "# spec: M-1\n")
    git(tmp_path, "add", "-A")
    r = ids_step(tmp_path, ON)
    assert (r.result, r.detail) == ("pass", "")


def test_the_factorys_own_tests_never_count(tmp_path):
    git(tmp_path, "init", "-q")
    write(tmp_path, "docs/specs/m.md", POINT)
    write(tmp_path, "factory/tests/test_x.py", "# spec: Z-1\n# spec: M-1\n")
    git(tmp_path, "add", "-A")
    r = ids_step(tmp_path, ON)
    assert "names Z-1" not in r.detail
    assert r.result == "fail" and "M-1 has no test" in r.detail


def test_product_change_without_spec_change_warns():
    r = change_step(["backend/src/app/main.py"], ON)
    assert r.result == "pass" and r.detail.startswith("warning: spec_change:")


def test_spec_changed_too_is_quiet():
    r = change_step(["backend/src/app/main.py", "docs/specs/m.md"], ON)
    assert (r.result, r.detail) == ("pass", "")


def test_a_non_product_change_is_quiet():
    assert change_step(["README.md"], ON).detail == ""


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "t@example.org")
    git(tmp_path, "config", "user.name", "T")
    write(tmp_path, "README.md", "x\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "first")
    return tmp_path


def test_full_run_fails_on_a_point_with_no_test(capsys, repo, tmp_path):
    write(repo, "docs/specs/m.md", POINT)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "spec", "-m", "Step: P1-S1")
    config = settings(tmp_path, SPEC_RULES="on", STEP_RECORD="off")
    code, out, _ = run(capsys, repo, config, "--full", "--base", "main")
    assert code == 2
    assert "fail     spec_ids" in out
    assert "pass     spec_change" in out or "spec_change" in out


def test_full_run_with_rules_off_says_not_run(capsys, repo, tmp_path):
    config = settings(tmp_path, STEP_RECORD="off")
    code, out, _ = run(capsys, repo, config, "--full", "--base", "main")
    assert code == 0
    assert "not run  spec_ids" in out and "not run  spec_change" in out
