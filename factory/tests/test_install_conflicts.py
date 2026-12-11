"""The conflict rule: the installer never overwrites an edit (plan 7a, P7-S2).

Each test is one row of the table in Task 2. The link check of Task 1 runs before every row.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import install_record
import install_repo
import marked_blocks
from install_helpers import ROOT, folds_case, install, plain_project, snapshot

RECORD = ".factory/installed.json"
CHECK = "factory/scripts/check.py"


def record_of(target: Path) -> dict:
    return json.loads((target / RECORD).read_text(encoding="utf-8"))


def installed(tmp_path: Path, name: str = "target") -> Path:
    target = plain_project(tmp_path, name)
    assert install(target)[0] == 0
    return target


def new_version() -> bytes:
    return (ROOT / CHECK).read_bytes()


def stale_record(target: Path, path: str) -> None:
    """Make the record say the installed copy of `path` was an older version, so the
    starter's copy is new to this target (as after a starter change)."""
    record = record_of(target)
    old = b"# an older version\n"
    (target / path).write_bytes(old)
    record["files"][path]["sha256"] = install_record.sha256(old)
    (target / RECORD).write_text(json.dumps(record), encoding="utf-8")


def test_edited_owned_file_gets_new_beside_and_survives(tmp_path):
    target = installed(tmp_path)
    old_hash = record_of(target)["files"][CHECK]["sha256"]
    (target / CHECK).write_text("# my edit\n")
    code, out, _ = install(target)
    assert code == 1
    assert f"conflict {CHECK}: edited since the last install" in out
    assert (target / CHECK).read_text() == "# my edit\n"
    assert (target / f"{CHECK}.new").read_bytes() == new_version()
    assert record_of(target)["files"][CHECK]["sha256"] == old_hash


def test_deleted_owned_file_gets_new_and_is_not_put_back(tmp_path):
    target = installed(tmp_path)
    (target / CHECK).unlink()
    code, out, _ = install(target)
    assert code == 1
    assert f"conflict {CHECK}: deleted since the last install" in out
    assert not (target / CHECK).exists()
    assert (target / f"{CHECK}.new").read_bytes() == new_version()


def test_project_file_in_the_way_is_not_overwritten(tmp_path):
    target = plain_project(tmp_path)
    (target / "factory/scripts").mkdir(parents=True)
    (target / CHECK).write_text("# ours\n")
    code, out, _ = install(target)
    assert code == 1
    assert f"conflict {CHECK}: a file of the project is in the way" in out
    assert (target / CHECK).read_text() == "# ours\n"
    assert (target / f"{CHECK}.new").read_bytes() == new_version()
    assert CHECK not in record_of(target)["files"]


def test_edited_block_gets_whole_file_new_and_outside_text_survives(tmp_path):
    target = installed(tmp_path)
    text = (target / "AGENTS.md").read_text()
    edited = text.replace("- Write the test before the code it covers.\n",
                          "- Write the test after the code.\n") + "\nMore of ours.\n"
    (target / "AGENTS.md").write_text(edited)
    record = record_of(target)
    record["files"]["AGENTS.md"]["sha256"] = install_record.sha256(b"an older block\n")
    (target / RECORD).write_text(json.dumps(record))
    code, out, _ = install(target)
    assert code == 1
    assert "conflict AGENTS.md: the block of the factory layer was edited" in out
    assert (target / "AGENTS.md").read_text() == edited
    new = (target / "AGENTS.md.new").read_text()
    # The text outside the block, with the map the first install added (plan 7d), stays.
    begin = "<!-- factory layer: begin"
    assert new.split(begin)[0] == edited.split(begin)[0] and new.endswith("\nMore of ours.\n")
    assert new.startswith("# Our rules\n\n<!-- factory map: begin") and "\nUse tabs.\n" in new
    assert "- Write the test before the code it covers.\n" in new


def test_edited_block_without_a_newer_version_is_a_conflict_too(tmp_path):
    target = installed(tmp_path)
    text = (target / "Makefile").read_text().replace("include factory/factory.mk",
                                                     "include factory/factory.mk\nall: x")
    (target / "Makefile").write_text(text)
    code, out, _ = install(target)
    assert code == 1 and "conflict Makefile: the block of the factory layer was edited" in out
    assert (target / "Makefile").read_text() == text


@pytest.mark.parametrize("broken", ["begin only", "two begins", "end first"])
def test_broken_markers_refuse_the_whole_run_and_write_nothing(tmp_path, broken):
    target = installed(tmp_path)
    begin, end = marked_blocks.STYLES["hash"]
    text = {"begin only": f"all:\n{begin}\n", "two begins": f"{begin}\n{begin}\n{end}\n",
            "end first": f"all:\n{end}\n{begin}\n"}[broken]
    (target / ".gitignore").write_text(text)
    (target / CHECK).write_text("# my edit\n")               # would be a conflict
    before = snapshot(target)
    code, _, err = install(target)
    assert code == 2 and ".gitignore" in err and "line 2" in err
    assert snapshot(target) == before


def test_makefile_target_clash_skips_the_include_and_names_the_target(tmp_path):
    target = plain_project(tmp_path)
    (target / "Makefile").write_text("build:\n\t@echo built\n\ncheck: build\n\t@echo ours\n")
    code, out, _ = install(target)
    assert code == 1
    assert ("conflict Makefile: it already has a target 'check'. Rename it, or include "
            "factory/factory.mk yourself") in out
    assert (target / "Makefile").read_text() == \
        "build:\n\t@echo built\n\ncheck: build\n\t@echo ours\n"
    assert not (target / "Makefile.new").exists()
    assert "Makefile" not in record_of(target)["files"]
    assert (target / "factory/factory.mk").is_file()


def test_applying_the_new_file_by_hand_resolves_the_conflict(tmp_path):
    target = installed(tmp_path)
    stale_record(target, CHECK)
    (target / CHECK).write_text("# my edit\n")
    assert install(target)[0] == 1
    (target / CHECK).write_bytes((target / f"{CHECK}.new").read_bytes())
    code, out, _ = install(target)
    assert code == 0
    assert f"{CHECK}.new is no longer needed" in out
    assert record_of(target)["files"][CHECK]["sha256"] == install_record.sha256(new_version())
    assert f"{CHECK}.new" not in record_of(target)["new_files"]
    code, out, _ = install(target)
    assert code == 0 and out.strip() == "nothing to change"     # named once


def test_second_run_with_an_open_conflict_changes_nothing(tmp_path):
    target = installed(tmp_path)
    (target / CHECK).write_text("# my edit\n")
    assert install(target)[0] == 1
    before = snapshot(target)
    code, out, _ = install(target)
    assert code == 1 and f"conflict {CHECK}" in out
    assert snapshot(target) == before


def test_a_stale_installer_new_is_replaced_by_the_newer_one(tmp_path):
    target = installed(tmp_path)
    (target / CHECK).write_text("# my edit\n")
    assert install(target)[0] == 1
    # The installer's .new is from an older starter: its hash is the one recorded.
    stale = b"# an older new version\n"
    (target / f"{CHECK}.new").write_bytes(stale)
    record = record_of(target)
    record["new_files"][f"{CHECK}.new"] = install_record.sha256(stale)
    (target / RECORD).write_text(json.dumps(record))
    code, _, _ = install(target)
    assert code == 1
    assert (target / f"{CHECK}.new").read_bytes() == new_version()
    assert record_of(target)["new_files"][f"{CHECK}.new"] == install_record.sha256(new_version())


def test_a_project_file_named_dot_new_is_never_overwritten(tmp_path):
    target = plain_project(tmp_path)
    (target / "factory/scripts").mkdir(parents=True)
    (target / CHECK).write_text("# ours\n")
    (target / f"{CHECK}.new").write_text("# also ours\n")
    code, out, _ = install(target)
    assert code == 1
    assert f"conflict {CHECK}: {CHECK}.new exists and is not ours; move it away" in out
    assert (target / f"{CHECK}.new").read_text() == "# also ours\n"
    assert (target / CHECK).read_text() == "# ours\n"


def test_a_half_merged_new_is_never_overwritten(tmp_path):
    target = installed(tmp_path)
    (target / CHECK).write_text("# my edit\n")
    assert install(target)[0] == 1
    half = (target / f"{CHECK}.new").read_text() + "# half merged by hand\n"
    (target / f"{CHECK}.new").write_text(half)
    code, out, _ = install(target)
    assert code == 1 and "exists and is not ours; move it away" in out
    assert (target / f"{CHECK}.new").read_text() == half


def test_a_link_at_dot_new_is_never_written_through(tmp_path):
    target = installed(tmp_path)
    (target / CHECK).write_text("# my edit\n")
    outside = tmp_path / "outside.txt"
    outside.write_text("theirs\n")
    (target / f"{CHECK}.new").symlink_to(outside)
    code, out, _ = install(target)
    assert code == 1 and f"conflict {CHECK}: a link" in out
    assert outside.read_text() == "theirs\n"


def test_a_new_equal_to_the_new_version_is_taken_as_ours(tmp_path):
    # Review N1: a .new written by a run cut off before the record is the installer's.
    target = installed(tmp_path)
    (target / CHECK).write_text("# my edit\n")
    (target / f"{CHECK}.new").write_bytes(new_version())
    assert install(target)[0] == 1
    assert record_of(target)["new_files"][f"{CHECK}.new"] == install_record.sha256(new_version())


def test_conflicts_exit_1_and_everything_else_is_written(tmp_path):
    target = plain_project(tmp_path)
    (target / "factory/scripts").mkdir(parents=True)
    (target / CHECK).write_text("# ours\n")
    code, out, _ = install(target)
    assert code == 1
    record = record_of(target)
    for path in record["files"]:
        # A key with `#` names a block of a file (the map, plan 7d).
        assert (target / install_record.file_part(path)).is_file(), path
    assert len(record["files"]) > 100
    assert out.count("conflict ") == 1


def test_last_lines_say_to_merge_or_delete_every_new_before_committing(tmp_path):
    target = installed(tmp_path)
    (target / CHECK).write_text("# my edit\n")
    _, out, _ = install(target)
    assert "merge or delete every .new file before you commit" in out


def test_a_run_cut_off_midway_converges(tmp_path, monkeypatch):
    target = plain_project(tmp_path)
    real = install_repo.write_file
    calls = []

    def cut(*args):
        calls.append(args)
        if len(calls) == 3:
            raise OSError("cut off")
        return real(*args)
    monkeypatch.setattr(install_repo, "write_file", cut)
    assert install(target)[0] == 2           # stopped while writing, and says so
    monkeypatch.setattr(install_repo, "write_file", real)
    assert not (target / RECORD).exists()
    code, out, _ = install(target)
    assert code == 0 and "conflict" not in out
    assert install(target)[1].strip() == "nothing to change"


# --- review of #69/#70: I4 (a removed block) and M3 (GNUmakefile) ------------------------------

def test_a_deleted_block_file_is_a_conflict_and_is_not_put_back(tmp_path):
    target = installed(tmp_path)
    (target / "CLAUDE.md").unlink()
    code, out, _ = install(target)
    assert code == 1
    assert "conflict CLAUDE.md: deleted since the last install" in out
    assert not (target / "CLAUDE.md").exists()
    assert "@AGENTS.md" in (target / "CLAUDE.md.new").read_text()


def test_a_removed_block_is_a_conflict_and_is_not_put_back(tmp_path):
    target = installed(tmp_path)
    (target / "AGENTS.md").write_text("# Our rules\n\nUse tabs.\n")
    code, out, _ = install(target)
    assert code == 1
    assert "conflict AGENTS.md: the block of the factory layer was removed" in out
    assert (target / "AGENTS.md").read_text() == "# Our rules\n\nUse tabs.\n"
    assert marked_blocks.block_of((target / "AGENTS.md.new").read_text(), "md")
    before = snapshot(target)
    assert install(target)[0] == 1
    assert snapshot(target) == before


@pytest.mark.parametrize("name", ["GNUmakefile", "makefile"])
def test_a_makefile_that_make_reads_first_gets_no_include(tmp_path, name):
    if name == "makefile" and folds_case(tmp_path):
        # test_case_insensitive_disk.py holds the cases of such a disk.
        pytest.skip("this disk holds makefile and Makefile as one file (macOS)")
    target = plain_project(tmp_path)
    (target / name).write_text("all:\n\t@echo ours\n")
    code, out, _ = install(target)
    assert code == 1
    assert (f"conflict Makefile: make reads {name} before Makefile. Add 'include "
            f"factory/factory.mk' to {name} yourself") in out
    assert (target / name).read_text() == "all:\n\t@echo ours\n"
    assert (target / "Makefile").read_text() == "build:\n\t@echo built\n"
