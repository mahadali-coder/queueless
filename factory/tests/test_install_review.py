"""Fixes from the review of PRs #69 and #70 (plan 7a, Task 1): record keys after `#`,
non-regular files in the way, a CODEOWNERS that GitHub reads first, the Makefile clash."""
from __future__ import annotations

import json
import os
import re

import pytest

import install_record
import install_repo
import marked_blocks
from install_helpers import OWNER, install, plain_project, snapshot

RECORD = ".factory/installed.json"


# --- I1: the whole key is checked, the part after `#` too -------------------------------------

@pytest.mark.parametrize("key", ["x#/../../../escape", "ok#/etc/passwd", "AGENTS.md#../../x",
                                 "a#b\\c", "AGENTS.md#", "AGENTS.md#map#more"])
def test_a_key_with_a_bad_part_after_the_hash_is_refused(tmp_path, key):
    with pytest.raises(install_record.RecordError):
        install_record.check_key(tmp_path, key)
    target = plain_project(tmp_path)
    install(target)
    record = json.loads((target / RECORD).read_text())
    record["files"][key] = {"kind": "copied", "sha256": "0" * 64}
    (target / RECORD).write_text(json.dumps(record))
    assert install(target)[0] == 2


def test_a_plain_block_name_after_the_hash_is_accepted(tmp_path):
    for key in ("AGENTS.md#map", "docs/AGENTS.md#map-2", "x#a_b.c"):
        install_record.check_key(tmp_path, key)


# --- I2: anything but a regular file in the way is a conflict; nothing is replaced -----------

def test_a_folder_at_a_wanted_path_is_a_conflict(tmp_path):
    target = plain_project(tmp_path)
    (target / ".github/workflows/factory-check.yml").mkdir(parents=True)
    code, out, err = install(target)
    assert code == 1, err
    assert "conflict .github/workflows/factory-check.yml: not a regular file" in out
    assert (target / ".github/workflows/factory-check.yml").is_dir()
    assert (target / RECORD).is_file()


def test_a_file_where_a_parent_folder_is_wanted_is_a_conflict(tmp_path):
    target = plain_project(tmp_path)
    (target / ".githooks").write_text("ours\n")
    code, out, err = install(target)
    assert code == 1, err
    assert "conflict .githooks/pre-commit: .githooks is a file, not a folder" in out
    assert (target / ".githooks").read_text() == "ours\n"
    assert (target / RECORD).is_file()


def test_a_fifo_in_the_way_is_never_replaced(tmp_path):
    target = plain_project(tmp_path)
    os.mkfifo(target / "CODEOWNERS")
    code, out, _ = install(target)
    assert code == 1 and "conflict CODEOWNERS: not a regular file" in out
    assert not (target / "CODEOWNERS").is_file() and (target / "CODEOWNERS").exists()


def test_a_folder_at_dot_new_is_a_conflict(tmp_path):
    target = plain_project(tmp_path)
    (target / "factory/factory.mk.new").mkdir(parents=True)
    code, out, _ = install(target)
    assert code == 1 and "conflict factory/factory.mk: factory/factory.mk.new is not a " \
        "regular file" in out
    assert (target / "factory/factory.mk.new").is_dir()


def test_a_failed_write_exits_2_and_says_so(tmp_path, monkeypatch):
    target = plain_project(tmp_path)
    real = install_repo.write_file
    calls = []

    def failing(*args):
        calls.append(args)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(*args)
    monkeypatch.setattr(install_repo, "write_file", failing)
    code, _, err = install(target)
    assert code == 2
    assert "disk full" in err and "run again" in err


def test_a_link_made_between_plan_and_apply_is_not_followed(tmp_path):
    target = plain_project(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (target / "factory").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(OSError):
        install_repo.write_file(target, "factory/VERSION", b"0\n", 0o644)
    assert list(elsewhere.iterdir()) == []


# --- I3: a CODEOWNERS that GitHub reads first ---------------------------------------------------

@pytest.mark.parametrize("place", [".github/CODEOWNERS", "docs/CODEOWNERS"])
def test_the_block_goes_into_the_codeowners_github_reads(tmp_path, place):
    target = plain_project(tmp_path)
    (target / place).parent.mkdir(parents=True, exist_ok=True)
    (target / place).write_text("* @someone\n")
    code, _, _ = install(target)
    assert code == 0
    assert not (target / "CODEOWNERS").exists()
    text = (target / place).read_text()
    assert text.startswith("* @someone\n")
    block = marked_blocks.block_of(text, "hash")
    assert f"/{place}" in block
    assert re.search(rf"^/\.factory/installed\.json +{OWNER}$", block, re.MULTILINE)
    assert json.loads((target / RECORD).read_text())["files"][place]["kind"] == "block"


def test_github_reads_dot_github_before_the_root_file(tmp_path):
    target = plain_project(tmp_path)
    (target / ".github").mkdir()
    (target / ".github/CODEOWNERS").write_text("* @someone\n")
    (target / "CODEOWNERS").write_text("* @other\n")
    install(target)
    assert marked_blocks.block_of((target / ".github/CODEOWNERS").read_text(), "hash")
    assert (target / "CODEOWNERS").read_text() == "* @other\n"


# --- I5 and M2: the Makefile -----------------------------------------------------------------

@pytest.mark.parametrize("line, name", [("lint check:", "check"), ("check test: deps", "check"),
                                        ("setup doctor:", "setup"),
                                        ("a  b readiness : x", "readiness")])
def test_the_clash_check_reads_every_target_on_a_rule_line(line, name):
    assert install_repo._makefile_clash(f"{line}\n\t@echo ours\n") == name


@pytest.mark.parametrize("line", ["check := 1", "check ?= 1", "check ::= 1", "\tcheck: x",
                                  "# check:", "checks:"])
def test_assignments_recipes_and_comments_are_not_targets(line):
    assert install_repo._makefile_clash(f"{line}\n") is None


def test_a_shared_file_that_is_not_utf8_keeps_its_bytes(tmp_path):
    target = plain_project(tmp_path)
    latin = "# Regeln für alle\n".encode("latin-1")
    (target / "AGENTS.md").write_bytes(latin)
    code, _, err = install(target)
    assert code == 0, err
    assert (target / "AGENTS.md").read_bytes().startswith(latin)


def test_nothing_is_written_when_a_refusal_comes_late(tmp_path):
    target = plain_project(tmp_path)
    begin = marked_blocks.STYLES["hash"][0]
    (target / ".gitignore").write_text(f"{begin}\n")
    before = snapshot(target)
    assert install(target)[0] == 2
    assert snapshot(target) == before
