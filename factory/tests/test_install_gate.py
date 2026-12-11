"""An installed project's own gate runs (plan 7a, P7-S1 and the table of Task 1b).

These run the real `make` targets in an installed copy of the sample project, so they take a
while: the copy gets its own factory/.venv.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from gate_helpers import MAKE_FROZEN
from install_helpers import git, install, plain_project

COMMANDS = {"LINT_CMD": "true", "TYPECHECK_CMD": "true", "TEST_CMD": "true",
            "DEP_AUDIT_CMD": "true", "BASE_REF": ""}


def make(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items()
           if key not in ("VIRTUAL_ENV", "CHECK_BASE", "BASE_REF", "PROGRESS_RANGE", "MAKEFLAGS",
                          "MAKELEVEL", "MFLAGS") and not key.startswith("GIT_")}
    return subprocess.run(["make", "-s", *args, MAKE_FROZEN], cwd=root, capture_output=True,
                          text=True, env=env, check=False, timeout=900)


def set_commands(root: Path) -> None:
    path = root / ".factory/config.env"
    text = path.read_text(encoding="utf-8")
    for name, value in COMMANDS.items():
        text = re.sub(rf"^{name}=.*$", f"{name}={value}", text, flags=re.MULTILINE)
    path.write_text(text, encoding="utf-8")


def test_installed_repo_runs_the_gate(tmp_path):
    installed = plain_project(tmp_path)
    assert install(installed)[0] == 0
    first = make(installed, "check")
    assert first.returncode == 2
    assert "LINT_CMD is empty, but lint is a required step" in first.stderr

    set_commands(installed)
    for step in ("P0-S1", "P0-S2"):
        (installed / f"progress/steps/{step}.md").write_text(f"## {step}\n", encoding="utf-8")
    git(installed, "add", "-A")
    git(installed, "commit", "-q", "-m", "Install the factory layer\n\nStep: P0-S2")
    done = make(installed, "check")
    assert done.returncode == 0, done.stdout + done.stderr
    lines = done.stdout.splitlines()
    for step in ("secret_scan", "dep_audit", "lint", "typecheck", "test"):
        assert any(re.match(rf"pass +{step} \(", line) for line in lines), step
    # An installed project keeps no step record (STEP_RECORD=off): the check does not run.
    assert any(re.match(r"not run +progress \(no step record on this project\)", line)
               for line in lines), lines
    # Task 1b's table: what did not run never shows as pass.
    assert any(re.match(r"not run +routing \(", line) for line in lines), lines
    assert any(re.match(r"skipped +issue_link \(", line) for line in lines), lines

    readiness = make(installed, "readiness")
    assert readiness.returncode == 0, readiness.stderr
    assert re.search(r"^Readiness: \d+ out of 100$", readiness.stdout, re.MULTILINE), \
        readiness.stdout
    progress = make(installed, "progress-check", "PROGRESS_RANGE=HEAD~1..HEAD")
    assert progress.returncode == 0, progress.stdout + progress.stderr
    assert "progress check: not run: no step record on this project" in progress.stdout
