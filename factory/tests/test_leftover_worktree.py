"""#362: `make next` and a worktree `<project>-<n>` left from an earlier step. Real git, in a
temporary repository with an `origin`."""
from __future__ import annotations

import signal
import subprocess
from pathlib import Path

import pytest

import leftover_worktree as lw
import next_task


def sh(folder: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True,
                          text=True).stdout


def git(folder: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True,
                          check=False)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    origin = tmp_path / "origin.git"
    sh(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    root = tmp_path / "project"
    sh(tmp_path, "clone", "-q", str(origin), str(root))
    sh(root, "config", "user.email", "t@example.com")
    sh(root, "config", "user.name", "T")
    (root / ".gitignore").write_text(".venv/\n.factory/next/\n")   # as in the starter
    for name in ("a.txt", "b.txt", "c.txt"):
        (root / name).write_text(name)
    sh(root, "add", ".")
    sh(root, "commit", "-q", "-m", "start")
    sh(root, "push", "-q", "origin", "main")
    return root


def spec_worktree(root: Path, n: int = 2) -> Path:
    """What a spec step leaves: a detached worktree at origin/main, with an ignored .venv and
    its task file."""
    wt = root.parent / f"project-{n}"
    sh(root, "worktree", "add", "-q", "--detach", str(wt), "origin/main")
    (wt / ".venv").mkdir()
    (wt / ".venv" / "x").write_text("x")
    (wt / ".factory" / "next").mkdir(parents=True)
    (wt / ".factory" / "next" / f"spec-{n}.md").write_text("spec")
    return wt


def test_no_folder_is_nothing_to_do(root):
    assert lw.clear(git, root, root.parent / "project-2") is None


def test_a_half_removed_spec_worktree_is_removed(root):
    wt = spec_worktree(root)
    (wt / "a.txt").unlink()                     # the removal stopped part-way
    (wt / "b.txt").unlink()
    line = lw.clear(git, root, wt)
    assert line == f"removed the leftover worktree {wt} (no work in it)"
    assert not wt.exists()
    assert str(wt) not in sh(root, "worktree", "list")


@pytest.mark.parametrize("change, holds", [
    ("modify", "a changed file: a.txt"),
    ("untracked", "a changed file: notes.md"),
    ("commit", "which is not on origin/main"),
    ("branch", "the branch 2-goodbye"),
])
def test_a_worktree_with_work_is_kept_with_the_commands(root, change, holds):
    wt = spec_worktree(root)
    if change == "modify":
        (wt / "a.txt").write_text("changed")
    elif change == "untracked":
        (wt / "notes.md").write_text("mine")
    elif change == "commit":
        (wt / "a.txt").write_text("changed")
        sh(wt, "commit", "-q", "-am", "work")
    else:
        sh(wt, "switch", "-q", "-c", "2-goodbye")
    with pytest.raises(lw.Kept) as kept:
        lw.clear(git, root, wt)
    assert holds in str(kept.value)
    assert f"git worktree remove --force {wt} && git worktree prune" in str(kept.value)
    assert wt.exists()


def test_a_plain_folder_is_never_removed(root):
    folder = root.parent / "project-2"
    folder.mkdir()
    (folder / "mine.txt").write_text("mine")
    with pytest.raises(lw.Kept, match="does not know as a worktree"):
        lw.clear(git, root, folder)
    assert (folder / "mine.txt").exists()


def test_a_failed_removal_says_what_git_said(root, tmp_path):
    wt = spec_worktree(root)

    def failing(folder, *args):
        if args[:2] == ("worktree", "remove"):
            return subprocess.CompletedProcess(args, 128, "", "fatal: cannot remove x: busy\n")
        return git(folder, *args)
    assert lw.remove(failing, root, wt) == (
        f"; the worktree {wt} could not be removed (fatal: cannot remove x: busy); the next "
        "make next removes it when nothing is in it")
    (wt / "a.txt").write_text("changed")
    assert lw.remove(git, root, wt) == f"; worktree kept: {wt} has changes"
    with pytest.raises(lw.Kept, match="could not be removed"):
        lw.clear(failing, root, spec_worktree(root, 3))


def test_ctrl_c_is_ignored_while_git_removes(root):
    seen = []

    def watching(folder, *args):
        seen.append(signal.getsignal(signal.SIGINT))
        return git(folder, *args)
    before = signal.getsignal(signal.SIGINT)
    assert lw.remove(watching, root, spec_worktree(root)) == ""
    assert seen == [signal.SIG_IGN] and signal.getsignal(signal.SIGINT) == before


def test_make_next_removes_the_leftover_before_it_starts(root, capsys):
    wt = spec_worktree(root)
    (wt / "c.txt").unlink()
    next_task._clear_leftover(subprocess.run, root, wt)
    assert "removed the leftover worktree" in capsys.readouterr().out
    with pytest.raises(next_task.Refused, match="exists already and holds the branch"):
        wt = spec_worktree(root, 4)
        sh(wt, "switch", "-q", "-c", "4-x")
        next_task._clear_leftover(subprocess.run, root, wt)
