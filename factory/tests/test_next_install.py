"""`make next`, `make start` and `make labels` reach an installed project (Package A design 3.6).

The targets live in factory/factory.mk; the installer copies factory/taskqueue/ and factory/next/
and writes `.factory/next/` into the project's .gitignore block.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest

import install_repo
import marked_blocks
from install_helpers import install, plain_project

pytestmark = pytest.mark.skipif(shutil.which("make") is None, reason="make is not installed")
OUTER_MAKE = ("MAKEFLAGS", "MAKELEVEL", "MFLAGS", "WHY", "FREE", "HELP", "N", "ISSUE", "NAME",
              "STEP")


def clean_env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key not in OUTER_MAKE}


def test_fresh_install_has_next_start_labels(tmp_path):
    target = plain_project(tmp_path)
    code, out, err = install(target)
    assert code == 0, out + err
    for words in (["next"], ["next", "WHY=yes"], ["next", "FREE=7"], ["next", "N=7"],
                  ["next", "HELP=yes"],
                  ["start", "ISSUE=1", "NAME=x", "STEP=P1-S1"], ["labels"]):
        done = subprocess.run(["make", "-s", "-n", *words], cwd=target, capture_output=True,
                              text=True, check=False, env=clean_env())
        assert done.returncode == 0, (words, done.stderr)
        assert done.stdout.strip(), words
    done = subprocess.run([sys.executable, "factory/scripts/next_task.py", "--help"], cwd=target,
                          capture_output=True, text=True, check=False, env=clean_env())
    assert done.returncode == 0, done.stderr
    assert "make next" in done.stdout


def test_installer_copies_taskqueue_and_next(tmp_path):
    assert "factory/taskqueue/" in install_repo.COPIED_DIRS
    assert "factory/next/" in install_repo.COPIED_DIRS
    for name in ("start", "labels", "next"):
        assert name in install_repo.FACTORY_TARGETS
    target = plain_project(tmp_path)
    assert install(target)[0] == 0
    for path in ("factory/taskqueue/queue_rules.py", "factory/taskqueue/queue_reader.py",
                 "factory/next/build-prompt.md", "factory/next/spec-prompt.md",
                 "factory/scripts/next_task.py", "factory/scripts/start_work.py"):
        assert (target / path).is_file(), path


def test_project_makefile_with_start_is_a_conflict(tmp_path):
    target = plain_project(tmp_path)
    text = "build:\n\t@echo built\n\nstart:\n\t@echo ours\n"
    (target / "Makefile").write_text(text)
    code, out, _ = install(target)
    assert code == 1
    assert "conflict Makefile: it already has a target 'start'" in out
    assert (target / "Makefile").read_text() == text


def test_install_gitignore_has_factory_next(tmp_path):
    target = plain_project(tmp_path)
    assert install(target)[0] == 0
    block = marked_blocks.block_of((target / ".gitignore").read_text(), "hash")
    assert ".factory/next/\n" in block
    done = subprocess.run(["git", "-C", str(target), "check-ignore", "-q", "--no-index",
                           ".factory/next/issue-7.md"], check=False)
    assert done.returncode == 0
