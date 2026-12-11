"""A passed full check is kept as a stamp, and the pre-push hook reuses it (issue #399).

The stamp lets the hook skip only the exact commit that passed, with a clean tree and the same
gate, base and factory version. Anything else runs the hook's stage as before."""
import io
import json

import pytest

import pass_stamp
from gate_helpers import FAIL, git, run_with_gate, settings

ZERO = "0" * 40


@pytest.fixture(autouse=True)
def not_in_ci(monkeypatch):
    """CI never keeps a stamp; these tests play a person's machine."""
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("CHECK_BASE", raising=False)


@pytest.fixture
def work(tree, tmp_path):
    """The `tree` repository on its branch `feature`, with one committed change."""
    (tree / "a" / "x.go").write_text("// changed\n")
    commit(tree)
    return tree


def commit(repo, message="Change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message, "-m", "Step: P1-S1")


def config(tmp_path, **values):
    """Lint counts its runs in a file outside the repository, so a run is seen. The same
    settings for `make check` and the push, unless a test changes one."""
    counter = tmp_path / "lint-runs"
    values = {"PRE_PUSH_STAGE": "full", **values}
    return settings(tmp_path, LINT_CMD=f"echo x >> {counter}", **values)


def lint_runs(tmp_path):
    path = tmp_path / "lint-runs"
    return len(path.read_text().splitlines()) if path.exists() else 0


def full(capsys, repo, tmp_path, **values):
    """`make check`: the full check never reads PRE_PUSH_STAGE, but it is part of the settings
    file whose hash the stamp keeps."""
    return run_with_gate(capsys, repo, config(tmp_path, **values), repo, "--full", "--base",
                         "main")


def push(capsys, monkeypatch, repo, tmp_path, sha=None, **values):
    sha = sha or git(repo, "rev-parse", "HEAD").strip()
    monkeypatch.setattr("sys.stdin", io.StringIO(
        f"refs/heads/feature {sha} refs/heads/feature {ZERO}\n"))
    return run_with_gate(capsys, repo, config(tmp_path, **values), repo, "--pre-push",
                         "--base", "main")


def stamp_file(repo):
    return pass_stamp.path(repo)


def test_a_passed_full_check_writes_a_stamp_in_the_git_folder(capsys, work, tmp_path):
    code, _, _ = full(capsys, work, tmp_path)
    assert code == 0
    found = stamp_file(work)
    assert found is not None and found.is_file()
    assert git(work, "rev-parse", "--absolute-git-dir").strip() in str(found)
    data = json.loads(found.read_text())
    head = git(work, "rev-parse", "HEAD").strip()
    assert data["commit"] == head
    assert data["tree"] == git(work, "rev-parse", "HEAD^{tree}").strip()
    assert data["base"] == "main"
    assert data["base_sha"] == git(work, "rev-parse", "main").strip()
    assert len(data["gate"]) == 64 and "factory_version" in data
    assert git(work, "status", "--porcelain").strip() == ""


@pytest.mark.parametrize("stage", ["fast", "full"])
def test_the_push_of_the_passed_commit_skips(capsys, monkeypatch, work, tmp_path, stage):
    full(capsys, work, tmp_path, PRE_PUSH_STAGE=stage)
    before = lint_runs(tmp_path)
    code, out, err = push(capsys, monkeypatch, work, tmp_path, PRE_PUSH_STAGE=stage)
    assert code == 0
    assert lint_runs(tmp_path) == before
    lines = (out + err).strip().splitlines()
    head = git(work, "rev-parse", "HEAD").strip()
    assert len(lines) == 1
    assert lines[0].startswith("full check not run: this commit passed make check at ")
    assert lines[0].endswith(f"({head[:12]})")


def ran(capsys, monkeypatch, work, tmp_path, **values):
    before = lint_runs(tmp_path)
    code, out, err = push(capsys, monkeypatch, work, tmp_path, **values)
    assert "full check not run" not in out + err
    return lint_runs(tmp_path) > before


def test_a_new_commit_runs_the_check(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    (work / "a" / "y.go").write_text("// more\n")
    commit(work)
    assert ran(capsys, monkeypatch, work, tmp_path)


def test_an_amended_message_with_the_same_tree_runs_the_check(capsys, monkeypatch, work,
                                                              tmp_path):
    full(capsys, work, tmp_path)
    git(work, "commit", "-q", "--amend", "-m", "Other words", "-m", "Step: P1-S1")
    assert ran(capsys, monkeypatch, work, tmp_path)


def test_a_dirty_tree_runs_the_check(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    (work / "a" / "x.go").write_text("// not committed\n")
    assert ran(capsys, monkeypatch, work, tmp_path)


def test_a_changed_control_file_runs_the_check(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    # The settings file the gate runs from is another one now.
    assert ran(capsys, monkeypatch, work, tmp_path, COMPLETE_STAGE="nightly")


def test_a_changed_gate_file_runs_the_check(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    (work / ".githooks").mkdir()
    (work / ".githooks" / "pre-push").write_text("#!/bin/sh\n")
    # Ignored for git, so the tree is clean; the gate's own file still changed.
    (work / ".git" / "info" / "exclude").write_text(".githooks/\n")
    assert ran(capsys, monkeypatch, work, tmp_path)


def test_a_moved_base_runs_the_check(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    git(work, "switch", "-q", "main")
    (work / "c" / "w.go").write_text("// main moved\n")
    commit(work)
    git(work, "switch", "-q", "feature")
    assert ran(capsys, monkeypatch, work, tmp_path)


def test_a_deleted_stamp_runs_the_check(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    stamp_file(work).unlink()
    assert ran(capsys, monkeypatch, work, tmp_path)


@pytest.mark.parametrize("text", ["", "{", "[]", '{"version": 1}', "\x00\xff"])
def test_a_stamp_that_cannot_be_read_runs_the_check(capsys, monkeypatch, work, tmp_path, text):
    full(capsys, work, tmp_path)
    stamp_file(work).write_text(text, errors="surrogateescape")
    assert ran(capsys, monkeypatch, work, tmp_path)


def test_a_push_of_another_commit_runs_the_check(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    other = git(work, "rev-parse", "HEAD~1").strip()
    before = lint_runs(tmp_path)
    push(capsys, monkeypatch, work, tmp_path, sha=other)
    assert lint_runs(tmp_path) > before


def test_a_failing_full_check_writes_none_and_removes_the_old_one(capsys, work, tmp_path):
    full(capsys, work, tmp_path)
    assert stamp_file(work).is_file()
    code, _, _ = run_with_gate(capsys, work, settings(tmp_path, LINT_CMD=FAIL), work, "--full",
                               "--base", "main")
    assert code == 2
    assert not stamp_file(work).exists()


def test_a_failing_push_removes_the_stamp(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    (work / "a" / "y.go").write_text("// more\n")
    commit(work)
    monkeypatch.setattr("sys.stdin", io.StringIO(
        f"refs/heads/feature {git(work, 'rev-parse', 'HEAD').strip()} refs/heads/feature "
        f"{ZERO}\n"))
    code, _, _ = run_with_gate(capsys, work, settings(tmp_path, LINT_CMD=FAIL), work,
                               "--pre-push", "--base", "main")
    assert code == 2
    assert not stamp_file(work).exists()


@pytest.mark.parametrize("args", [["--commit"], ["--quick", "--base", "main"],
                                  ["--edit", "a/x.go"]])
def test_a_partial_check_never_writes_a_stamp(capsys, work, tmp_path, args):
    code, _, _ = run_with_gate(capsys, work, config(tmp_path), work, *args)
    assert code == 0
    assert not stamp_file(work).exists()


def test_the_fast_stage_never_writes_a_stamp(capsys, monkeypatch, work, tmp_path):
    code, _, _ = push(capsys, monkeypatch, work, tmp_path, PRE_PUSH_STAGE="fast")
    assert code == 0
    assert not stamp_file(work).exists()


def test_the_full_stage_of_the_hook_writes_one(capsys, monkeypatch, work, tmp_path):
    code, _, _ = push(capsys, monkeypatch, work, tmp_path, PRE_PUSH_STAGE="full")
    assert code == 0
    assert stamp_file(work).is_file()
    code, out, _ = push(capsys, monkeypatch, work, tmp_path, PRE_PUSH_STAGE="full")
    assert code == 0 and "full check not run: this commit passed" in out


@pytest.mark.parametrize("dirty", ["tracked", "new"])
def test_a_pass_on_a_tree_with_uncommitted_work_writes_none(capsys, work, tmp_path, dirty):
    name = "a/x.go" if dirty == "tracked" else "a/new.go"
    (work / name).write_text("// on disk only\n")
    code, _, _ = full(capsys, work, tmp_path)
    assert code == 0
    assert not stamp_file(work).exists()


def test_ci_never_writes_a_stamp(capsys, monkeypatch, work, tmp_path):
    monkeypatch.setenv("CI", "true")
    code, _, _ = full(capsys, work, tmp_path)
    assert code == 0
    assert not stamp_file(work).exists()


def test_a_stamp_is_kept_per_worktree(capsys, work, tmp_path):
    other = tmp_path / "other"
    git(work, "worktree", "add", "-q", str(other), "main")
    assert pass_stamp.path(work) != pass_stamp.path(other)


# --- fix round 1 (review of #399) ----------------------------------------------------------------

def test_a_commit_made_while_the_check_runs_gets_no_stamp(capsys, work, tmp_path):
    """The stamp names the commit the check read, never one made while it ran."""
    before = git(work, "rev-parse", "HEAD").strip()
    late = (f"printf 'late\\n' > {work}/a/late.go && git -C {work} add -A && "
            f"git -C {work} commit -q -m Late -m 'Step: P1-S1'")
    code, _, _ = run_with_gate(capsys, work, config(tmp_path, TEST_CMD=late), work, "--full",
                               "--base", "main")
    assert code == 0 and git(work, "rev-parse", "HEAD").strip() != before
    assert not stamp_file(work).exists()


def test_a_tree_made_clean_while_the_check_runs_gets_no_stamp(capsys, work, tmp_path):
    (work / "a" / "x.go").write_text("// on disk only\n")
    tidy = f"git -C {work} checkout -q -- a/x.go"
    code, _, _ = run_with_gate(capsys, work, config(tmp_path, TEST_CMD=tidy), work, "--full",
                               "--base", "main")
    assert code == 0 and git(work, "status", "--porcelain").strip() == ""
    assert not stamp_file(work).exists()


def test_a_base_that_moves_while_the_check_runs_gets_no_stamp(capsys, work, tmp_path):
    move = f"git -C {work} branch -f main HEAD"
    code, _, _ = run_with_gate(capsys, work, config(tmp_path, TEST_CMD=move), work, "--full",
                               "--base", "main")
    assert code == 0
    assert not stamp_file(work).exists()


@pytest.mark.parametrize("name", ["PYTEST_ADDOPTS", "PYTEST_PLUGINS", "RUFF_CONFIG",
                                  "MYPYPATH", "GITLEAKS_CONFIG", "PROGRESS_FILE",
                                  "CHECK_BASE", "PYTHONPATH"])
def test_a_check_in_a_changed_environment_keeps_no_stamp(capsys, monkeypatch, work, tmp_path,
                                                         name):
    values = {"CHECK_BASE": "main", "PROGRESS_FILE": "progress/step-index.txt"}
    monkeypatch.setenv(name, values.get(name, "x"))
    code, _, err = full(capsys, work, tmp_path)
    assert code == 0
    assert not stamp_file(work).exists()
    assert f"note: no pass stamp kept for the push: {name} is set" in err


def test_pytest_s_own_variables_do_not_count(capsys, monkeypatch, work, tmp_path):
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw0")
    code, _, err = full(capsys, work, tmp_path)
    assert code == 0 and stamp_file(work).is_file() and "no pass stamp" not in err


def test_a_push_of_several_refs_with_another_commit_runs(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    head = git(work, "rev-parse", "HEAD").strip()
    other = git(work, "rev-parse", "HEAD~1").strip()
    monkeypatch.setattr("sys.stdin", io.StringIO(
        f"refs/heads/feature {head} refs/heads/feature {ZERO}\n"
        f"refs/heads/old {other} refs/heads/old {ZERO}\n"))
    before = lint_runs(tmp_path)
    run_with_gate(capsys, work, config(tmp_path), work, "--pre-push", "--base", "main")
    assert lint_runs(tmp_path) > before


def test_an_annotated_tag_of_the_commit_runs(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    git(work, "tag", "-a", "-m", "Release", "v9")
    tag = git(work, "rev-parse", "v9").strip()
    monkeypatch.setattr("sys.stdin", io.StringIO(f"refs/tags/v9 {tag} refs/tags/v9 {ZERO}\n"))
    before = lint_runs(tmp_path)
    run_with_gate(capsys, work, config(tmp_path), work, "--pre-push", "--base", "main")
    assert lint_runs(tmp_path) > before


def test_a_staged_change_runs_the_check(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    (work / "a" / "x.go").write_text("// staged\n")
    git(work, "add", "a/x.go")
    assert ran(capsys, monkeypatch, work, tmp_path)


def test_a_changed_local_file_runs_the_check(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    (tmp_path / "local.env").write_text("PRE_PUSH_STAGE=full\n")
    assert ran(capsys, monkeypatch, work, tmp_path)


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_a_file_hidden_from_git_status_keeps_no_stamp(capsys, work, tmp_path, flag):
    git(work, "update-index", flag, "a/x.go")
    (work / "a" / "x.go").write_text("// hidden change\n")
    code, _, _ = full(capsys, work, tmp_path)
    assert code == 0
    assert not stamp_file(work).exists()


def test_a_failed_write_leaves_no_temp_file(work, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(pass_stamp.json, "dump", broken)
    now = {"commit": "c", "tree": "t", "gate": "g", "base": "", "base_sha": "",
           "factory_version": ""}
    assert not pass_stamp.write(work, now)
    folder = stamp_file(work).parent
    assert not [p for p in folder.iterdir() if p.name.startswith(pass_stamp.NAME)]


# --- re-review 1 ---------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["UV_PYTHON", "VIRTUAL_ENV", "LD_PRELOAD", "BASH_ENV",
                                  "NPM_CONFIG_REGISTRY", "npm_config_registry"])
def test_more_variables_that_change_the_check_keep_no_stamp(capsys, monkeypatch, work,
                                                            tmp_path, name):
    monkeypatch.setenv(name, str(tmp_path / "elsewhere"))
    code, _, err = full(capsys, work, tmp_path)
    assert code == 0
    assert not stamp_file(work).exists()
    assert f"note: no pass stamp kept for the push: {name} is set" in err


def test_what_uv_run_sets_itself_does_not_count(capsys, monkeypatch, work, tmp_path):
    import sys
    monkeypatch.setenv("UV", "/somewhere/uv")
    monkeypatch.setenv("UV_RUN_RECURSION_DEPTH", "1")
    monkeypatch.setenv("VIRTUAL_ENV", sys.prefix)
    code, _, err = full(capsys, work, tmp_path)
    assert code == 0 and stamp_file(work).is_file() and "no pass stamp" not in err


def test_another_path_runs_the_check(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    (tmp_path / "bin").mkdir()
    import os
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    assert ran(capsys, monkeypatch, work, tmp_path)


def test_another_home_runs_the_check(capsys, monkeypatch, work, tmp_path):
    full(capsys, work, tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert ran(capsys, monkeypatch, work, tmp_path)


def test_git_s_own_folder_in_front_of_path_still_skips(capsys, monkeypatch, work, tmp_path):
    """git puts its exec path first in PATH when it runs a hook; `make` and check.sh put the
    same folders in front twice. Neither is another PATH."""
    import os
    full(capsys, work, tmp_path)
    exec_path = git(work, "--exec-path").strip()
    first = os.environ["PATH"].split(os.pathsep)[0]
    monkeypatch.setenv("PATH", os.pathsep.join([exec_path, first, os.environ["PATH"]]))
    code, out, _ = push(capsys, monkeypatch, work, tmp_path)
    assert code == 0 and "full check not run: this commit passed" in out


def test_an_edit_run_takes_no_snapshot(capsys, monkeypatch, work, tmp_path):
    def never(*args, **kwargs):
        raise AssertionError("snapshot taken")
    monkeypatch.setattr(pass_stamp, "snapshot", never)
    code, _, _ = run_with_gate(capsys, work, config(tmp_path), work, "--edit", "a/x.go")
    assert code == 0


def test_an_empty_path_entry_counts_as_the_current_folder(capsys, monkeypatch, work, tmp_path):
    """`:$PATH` makes the shell search the current folder first: another PATH."""
    import os
    full(capsys, work, tmp_path)
    monkeypatch.setenv("PATH", os.pathsep + os.environ["PATH"])
    assert ran(capsys, monkeypatch, work, tmp_path)
    assert (pass_stamp.environment_hash({"PATH": "/a::/b", "HOME": "/h"}, work)
            == pass_stamp.environment_hash({"PATH": "/a:.:/b", "HOME": "/h"}, work)
            != pass_stamp.environment_hash({"PATH": "/a:/b", "HOME": "/h"}, work))
