"""`make next`'s worktree `<project>-<n>` when it is still there (#362).

A spec step's worktree is removed when its session ends. When that removal stops part-way (an
interrupt, a file in use), the folder stays, and the next `make next` for the same issue used to
refuse with no way on. Here a leftover that holds no work is removed, and anything else is
refused with the exact commands. A removal also ignores Ctrl-C while git runs, so an interrupt
cannot leave it half done.

No work means all of:
- the folder is a worktree of this repository (git lists it), not on a branch;
- its commit is already on origin/main (no commit made on the detached HEAD);
- `git status` shows only tracked files that are gone, and untracked files under
  `.factory/next/` (the step's own task files). Ignored files (`.venv`, caches) do not count.
"""
from __future__ import annotations

import contextlib
import signal
import subprocess
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

Git = Callable[..., "subprocess.CompletedProcess[str]"]   # git(folder, *args)
TASK_FILES = ".factory/next/"
CHANGED = "contains modified or untracked files"


class Kept(Exception):
    """The folder stays; the message says what is in it and how to remove it."""


def _last_line(done: subprocess.CompletedProcess[str]) -> str:
    lines = (done.stderr or done.stdout or "").strip().splitlines()
    return lines[-1] if lines else f"exit {done.returncode}"


def _commands(wt: Path) -> str:
    return f"git worktree remove --force {wt} && git worktree prune"


def _entry(git: Git, root: Path, wt: Path) -> list[str] | None:
    """The `git worktree list --porcelain` lines for `wt`, or None when git does not list it."""
    listed = git(root, "worktree", "list", "--porcelain")
    if listed.returncode != 0:
        return None
    for block in listed.stdout.strip().split("\n\n"):
        lines = block.splitlines()
        if lines and lines[0].startswith("worktree ") \
                and _same_folder(Path(lines[0][len("worktree "):]), wt):
            return lines
    return None


def _same_folder(one: Path, other: Path) -> bool:
    """One folder, whatever the spelling: on a disk without case (macOS) the typed name and the
    name git reports may differ in case (#385). A folder that cannot be read is not the same."""
    try:
        return one.samefile(other)
    except OSError:
        return False


def _work_in(git: Git, root: Path, wt: Path) -> str | None:
    """What in `wt` would be lost, or None when nothing would."""
    entry = _entry(git, root, wt)
    if entry is None:
        return "a folder git does not know as a worktree of this repository"
    branch = next((line.split()[1] for line in entry if line.startswith("branch ")), None)
    if branch:
        return f"the branch {branch.removeprefix('refs/heads/')}"
    if not (wt / ".git").exists():
        return "a worktree whose .git file is gone, so its files cannot be checked"
    head = git(wt, "rev-parse", "HEAD")
    if head.returncode != 0:
        return f"a worktree git cannot read ({_last_line(head)})"
    on_main = git(root, "merge-base", "--is-ancestor", head.stdout.strip(), "origin/main")
    if on_main.returncode != 0:
        return f"the commit {head.stdout.strip()[:7]}, which is not on origin/main"
    status = git(wt, "status", "--porcelain", "--untracked-files=all")
    if status.returncode != 0:
        return f"a worktree git cannot read ({_last_line(status)})"
    for line in status.stdout.splitlines():
        code, path = line[:2], line[3:]
        if code == " D" or (code == "??" and path.startswith(TASK_FILES)):
            continue
        return f"a changed file: {path}"
    return None


@contextlib.contextmanager
def no_interrupt() -> Iterator[None]:
    """Ctrl-C is ignored here and by the programs started here (an ignored signal stays ignored
    across exec), so a removal runs to its end."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    before = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


def remove(git: Git, root: Path, wt: Path) -> str:
    """Remove the worktree after a session: "" when it is gone, else what to tell the person."""
    with no_interrupt():
        done = git(root, "worktree", "remove", str(wt))
    if done.returncode == 0:
        return ""
    if CHANGED in (done.stderr or ""):
        return f"; worktree kept: {wt} has changes"
    return (f"; the worktree {wt} could not be removed ({_last_line(done)}); the next make next "
            "removes it when nothing is in it")


def clear(git: Git, root: Path, wt: Path) -> str | None:
    """None when there is no folder; a line to show when a leftover was removed. Raises Kept when
    the folder holds work, or cannot be removed."""
    if not wt.exists():
        return None
    work = _work_in(git, root, wt)
    if work is not None:
        raise Kept(f"{wt} exists already and holds {work}: carry on there, or keep what you "
                   f"need and remove it with: {_commands(wt)}")
    with no_interrupt():
        done = git(root, "worktree", "remove", "--force", str(wt))
        git(root, "worktree", "prune")
    if done.returncode != 0 or wt.exists():
        raise Kept(f"{wt} is a leftover worktree with no work in it, but it could not be "
                   f"removed ({_last_line(done)}): remove it with: {_commands(wt)}")
    return f"removed the leftover worktree {wt} (no work in it)"
