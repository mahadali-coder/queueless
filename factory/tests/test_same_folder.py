"""One folder under two spellings is one folder (issue #385).

On a disk without case (the default on macOS) a person may type `mydemoproject` for the folder
`MyDemoProject`. Python keeps the typed spelling and git answers with the one on disk, so the
two differ as text. The scripts compare the folders (`samefile`), not their names.

CI runs on Linux, where the disk has case. `folding_disk` makes `Path.samefile` answer as a disk
without case does; the spelling in capitals then stands in for what a person typed.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import cc_hook
import pytest

import install_repo
import leftover_worktree
import new_project
import readiness


def other_spelling(folder: Path) -> Path:
    """The same folder as a disk without case reads it, in another spelling."""
    return Path(str(folder).upper())


def folds_case(folder: Path) -> bool:
    probe = folder / "CaseProbe"
    probe.write_text("")
    try:
        return (folder / "caseprobe").exists()
    finally:
        probe.unlink()


@pytest.fixture
def folding_disk(monkeypatch):
    real = Path.samefile

    def samefile(self: Path, other) -> bool:
        try:
            return real(self, other)
        except OSError:
            one, two = os.path.realpath(self), os.path.realpath(other)
            if one.casefold() != two.casefold() or not (os.path.exists(one) or os.path.exists(two)):
                raise
            return True

    monkeypatch.setattr(Path, "samefile", samefile)


def answers_in_capitals(module, monkeypatch) -> None:
    """`git rev-parse --show-toplevel` of `module` gives the top folder in the other spelling."""
    real = module._git

    def fake(folder: Path, *args: str) -> subprocess.CompletedProcess[str]:
        done = real(folder, *args)
        if args == ("rev-parse", "--show-toplevel") and done.returncode == 0:
            done.stdout = str(other_spelling(Path(done.stdout.strip()))) + "\n"
        return done

    monkeypatch.setattr(module, "_git", fake)


def test_the_fake_disk_knows_one_folder_in_two_spellings(tmp_path, folding_disk):
    assert other_spelling(tmp_path).samefile(tmp_path)
    assert not (tmp_path / "a").exists()
    with pytest.raises(OSError):
        (tmp_path / "a").samefile(tmp_path / "b")
    (tmp_path / "a").mkdir()
    assert not (tmp_path / "a").samefile(tmp_path)


@pytest.mark.parametrize("module", [new_project, install_repo, leftover_worktree, readiness])
def test_same_folder_reads_the_folders_not_their_names(tmp_path, module):
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    assert module._same_folder(tmp_path / "link", tmp_path / "real")
    assert not module._same_folder(tmp_path / "real", tmp_path)
    assert not module._same_folder(tmp_path / "none", tmp_path / "real")     # an OSError
    assert not module._same_folder(tmp_path / "none", tmp_path / "none")


# --- the reset (new_project.py) ------------------------------------------------------------------

def test_the_reset_takes_the_top_folder_in_another_spelling(repo, folding_disk, monkeypatch):
    answers_in_capitals(new_project, monkeypatch)
    found, _ = new_project.tree_problems(repo)
    assert not [line for line in found if "not the top of the git work tree" in line], found


def test_the_reset_takes_the_top_folder_through_a_link(repo, tmp_path):
    (tmp_path / "alias").symlink_to(repo)
    found, _ = new_project.tree_problems(tmp_path / "alias")
    assert not [line for line in found if "not the top of the git work tree" in line], found


def test_the_reset_still_refuses_a_folder_inside_the_work_tree(repo, folding_disk):
    (repo / "sub").mkdir()
    found, _ = new_project.tree_problems(repo / "sub")
    assert len(found) == 1 and "is not the top of the git work tree" in found[0]


def test_the_reset_takes_a_typed_spelling_on_a_real_disk_without_case(repo):
    if not folds_case(repo):
        pytest.skip("this disk has case (Linux); the fake disk above stands in")
    found, _ = new_project.tree_problems(other_spelling(repo))
    assert not [line for line in found if "not the top of the git work tree" in line], found


# --- the installer (install_repo.py) -------------------------------------------------------------

def test_the_installer_takes_the_top_folder_in_another_spelling(repo, tmp_path, folding_disk,
                                                                monkeypatch):
    answers_in_capitals(install_repo, monkeypatch)
    assert install_repo.check_target(tmp_path / "starter", str(repo)) == repo.resolve()


def test_the_installer_still_refuses_a_folder_inside_a_repository(repo, tmp_path, folding_disk):
    (repo / "sub").mkdir()
    with pytest.raises(install_repo.Refused, match="a folder inside a repository"):
        install_repo.check_target(tmp_path / "starter", str(repo / "sub"))


def test_the_installer_refuses_the_starter_in_another_spelling(repo, folding_disk):
    with pytest.raises(install_repo.Refused, match="this is the starter itself"):
        install_repo.check_target(other_spelling(repo), str(repo))


def test_the_installer_refuses_the_starter_through_a_link(repo, tmp_path):
    (tmp_path / "alias").symlink_to(repo)
    with pytest.raises(install_repo.Refused, match="this is the starter itself"):
        install_repo.check_target(tmp_path / "alias", str(repo))


def test_the_installer_takes_a_starter_that_does_not_exist(repo, tmp_path):
    assert install_repo.check_target(tmp_path / "none", str(repo)) == repo.resolve()


# --- make next's leftover worktree (leftover_worktree.py) ----------------------------------------

def listed(*folders: Path):
    text = "\n\n".join(f"worktree {folder}\nHEAD 0123\ndetached" for folder in folders)

    def fake(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["git", *args], 0, text + "\n", "")
    return fake


def test_a_worktree_git_lists_in_another_spelling_is_found(tmp_path, folding_disk):
    wt = tmp_path / "Project-7"
    wt.mkdir()
    lines = leftover_worktree._entry(listed(tmp_path, other_spelling(wt)), tmp_path, wt)
    assert lines is not None and lines[0] == f"worktree {other_spelling(wt)}"


def test_another_worktree_is_not_taken_for_it(tmp_path, folding_disk):
    wt, other = tmp_path / "project-7", tmp_path / "project-8"
    wt.mkdir()
    other.mkdir()
    assert leftover_worktree._entry(listed(tmp_path, other), tmp_path, wt) is None
    assert leftover_worktree._entry(listed(tmp_path, tmp_path / "gone"), tmp_path, wt) is None


# --- make readiness (readiness.py) ---------------------------------------------------------------

def test_readiness_runs_the_tests_of_this_repository_in_another_spelling(folding_disk):
    base = readiness.Tools(gh=lambda args: None, run_tests=lambda folder: None)
    assert readiness.tools_for(other_spelling(readiness.DEFAULT_ROOT), False, base).tests_allowed


def test_readiness_does_not_run_the_tests_of_another_repository(tmp_path, folding_disk):
    base = readiness.Tools(gh=lambda args: None, run_tests=lambda folder: None)
    assert not readiness.tools_for(tmp_path, False, base).tests_allowed
    assert not readiness.tools_for(tmp_path / "none", False, base).tests_allowed


# --- the /validate steps of the Claude Code hook (cc_hook.py) ------------------------------------

def step(folder: object) -> dict:
    return {"tool_name": "Bash", "cwd": folder,
            "tool_input": {"command": "factory/scripts/validate.sh report"}}


def test_a_validate_step_in_the_project_folder_in_another_spelling_runs(tmp_path, folding_disk):
    answer = cc_hook.approve(step(str(other_spelling(tmp_path))), tmp_path, {})
    assert json.loads(answer)["hookSpecificOutput"]["permissionDecision"] == "allow"


def test_a_validate_step_through_a_link_to_the_project_folder_runs(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    assert cc_hook.approve(step(str(tmp_path / "link")), tmp_path / "real", {})


def test_a_validate_step_in_another_folder_is_not_approved(tmp_path, folding_disk):
    (tmp_path / "sub").mkdir()
    assert cc_hook.approve(step(str(tmp_path / "sub")), tmp_path, {}) == ""
    assert cc_hook.approve(step(str(tmp_path / "none")), tmp_path, {}) == ""
    assert cc_hook.approve(step(None), tmp_path, {}) == ""
