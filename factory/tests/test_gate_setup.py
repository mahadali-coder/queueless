import os
import re
import subprocess
from pathlib import Path

import check
from gate_helpers import git
from make_helpers import makefile_text

ROOT = Path(__file__).resolve().parents[2]


def test_this_repository_requires_all_five_steps_and_sets_each_command():
    config = check.read_config(ROOT / ".factory" / "config.env")
    assert check.required_steps(config) == check.STEPS
    for step in check.STEPS:
        assert config.get(check.SETTING[step]), step
    assert config["BASE_REF"] == "origin/main"


def test_make_test_runs_the_tests_of_the_product_parts():
    makefile = makefile_text()
    assert re.search(r"^test:\n\t@.*product_check\.py test$", makefile, re.MULTILINE)
    assert re.search(r"^\.PHONY:.* test ", makefile, re.MULTILINE)


def test_the_hooks_call_the_gate_and_can_run():
    for name, mode in (("pre-commit", "--commit"), ("pre-push", "--pre-push")):
        hook = ROOT / ".githooks" / name
        assert f"factory/scripts/check.sh {mode}" in hook.read_text(), name
        assert os.access(hook, os.X_OK), name
    for script in ("check.sh", "guard.sh"):
        assert os.access(ROOT / "factory" / "scripts" / script, os.X_OK), script


def test_make_check_runs_the_full_gate():
    makefile = makefile_text()
    assert re.search(r"^check:\n\t@factory/scripts/check\.sh --full$", makefile, re.MULTILINE)


def test_a_commit_with_a_lint_error_is_refused_by_the_hook(repo, tmp_path):
    hooks = repo / ".githooks"
    hooks.mkdir()
    config = tmp_path / "config.env"
    config.write_text("LINT_CMD=sh -c 'echo lint-error; exit 1'\nREQUIRED_STEPS=lint\n")
    hook = hooks / "pre-commit"
    hook.write_text(f"#!/bin/sh\nexec python {ROOT}/factory/tests/run_gate.py {config} --commit\n")
    hook.chmod(0o755)
    git(repo, "config", "core.hooksPath", ".githooks")
    (repo / "a.txt").write_text("changed\n")
    git(repo, "add", "a.txt")
    done = subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "x", "-m", "Step: P1-S1"],
                          capture_output=True, text=True, check=False)
    assert done.returncode != 0
    assert "lint-error" in done.stderr
    assert "nothing to commit" not in git(repo, "status")
