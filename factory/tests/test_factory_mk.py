"""The make targets a project needs live in factory/factory.mk; the Makefile includes it.

The expected commands are what `make -n` printed on main before the move: the move changed
no command. `ai-tools-local` changed later, in plan 7a's Task 1.
"""
import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FACTORY_MK = ROOT / "factory" / "factory.mk"

BEFORE = {
    "setup": [
        "command -v uv >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/0.12.7/install.sh | sh",
        "uv run --frozen --project factory python factory/scripts/install_tools.py",
    ],
    "doctor": ["uv run --frozen --project factory python factory/scripts/doctor.py"],
    "check": ["factory/scripts/check.sh --full"],
    "readiness": ["uv run --locked --project factory python factory/scripts/readiness.py  "],
    "progress-check": ["uv run --locked --project factory python factory/scripts/progress_check.py"
                       ' --range "$PROGRESS_RANGE"'],
    # Plan 7a, Task 1: the per-machine files of the tools in .factory/installed.json.
    "ai-tools-local": ["uv run --locked --project factory python factory/scripts/install_repo.py "
                       "machine-files "],
}


def dry_run(target: str) -> list[str]:
    env = {key: value for key, value in os.environ.items()
           if key not in ("MAKEFLAGS", "MAKELEVEL", "MFLAGS", "AI_TOOLS_ARGS", "REPO",
                          "RUN_TESTS", "PROGRESS_RANGE")}
    done = subprocess.run(["make", "-s", "-n", "-C", str(ROOT), target], capture_output=True,
                          text=True, env=env, check=True)
    return done.stdout.splitlines()


@pytest.mark.parametrize("target", sorted(BEFORE))
def test_the_moved_targets_print_the_same_commands(target):
    assert dry_run(target) == BEFORE[target]


def test_factory_mk_holds_the_targets_and_the_makefile_includes_it():
    text = FACTORY_MK.read_text(encoding="utf-8")
    for target in BEFORE:
        assert re.search(rf"^{re.escape(target)}:", text, re.MULTILINE), target
    for line in ("SHELL := /bin/sh", "PROGRESS_RANGE ?= origin/main..HEAD",
                 "FACTORY_RUN := uv run --locked --project factory",
                 "FACTORY_RUN_ANY_LOCK := uv run --frozen --project factory",
                 "export PNPM_HOME := $(HOME)/.local/share/pnpm",
                 "export PATH := $(HOME)/.local/bin:$(PNPM_HOME):$(PNPM_HOME)/bin:$(PATH)"):
        assert line in text.splitlines(), line
    assert re.search(r"^UV_VERSION := \S+$", text, re.MULTILINE)
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    first = next(line for line in makefile.splitlines()
                 if line.strip() and not line.startswith("#"))
    assert first == "include factory/factory.mk"


def test_the_makefile_keeps_no_second_copy_of_the_moved_targets():
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    for target in BEFORE:
        assert not re.search(rf"^{re.escape(target)}:", makefile, re.MULTILINE), target
    assert not re.search(r"^UV_VERSION :=", makefile, re.MULTILINE)
