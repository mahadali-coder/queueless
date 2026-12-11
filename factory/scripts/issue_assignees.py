"""Issue #410: the issue the factory takes is assigned to the person working on it.

When `make next` (or `make start`) takes an issue, the person's login is added as an assignee,
and AGENT_LOGIN's too when that account can be assigned. Each login the factory added (and only
those: not one that was assigned already) is written to `.factory/next/assigned-<n>.txt` in the
main checkout (git-ignored). When the factory gives the issue back, it takes off exactly those
logins, so an assignee a person set always stays. All of it is best effort: a failure gives one
line and never stops the work.

  issue_assignees.py assign --issue <n> [--repo <checkout>]    after `make start`'s push
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import agent_identity
import config_file

Call = Callable[[list[str]], "subprocess.CompletedProcess[str]"]
FOLDER = Path(".factory") / "next"
GH_TIMEOUT_SECONDS = 60


def record_path(root: Path, n: int) -> Path:
    """Where the logins the factory added to issue `n` are kept, one per line."""
    return Path(root) / FOLDER / f"assigned-{n}.txt"


def _recorded(root: Path, n: int) -> list[str]:
    try:
        return record_path(root, n).read_text(encoding="utf-8").split()
    except OSError:
        return []


def _write(root: Path, n: int, logins: list[str]) -> list[str]:
    """Replace the record with `logins` (none: no file). A file error is one line, never
    raised: a lost record leaves the assignee on, the safe way to fail."""
    path = record_path(root, n)
    try:
        if logins:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(f"{login}\n" for login in logins), encoding="utf-8")
        else:
            path.unlink(missing_ok=True)
    except OSError as error:
        return [f"assign: record not kept ({error.strerror or error}); an assignee added for "
                f"#{n} stays on"]
    return []


def _why(done: subprocess.CompletedProcess[str]) -> str:
    lines = (done.stderr or done.stdout or "").strip().splitlines()
    return lines[-1] if lines else f"exit {done.returncode}"


def _gh(call: Call, args: list[str]) -> subprocess.CompletedProcess[str]:
    """The call's result; an exception it raised (a missing gh, a timeout) becomes a failed
    result with its message. Never raises."""
    try:
        return call(args)
    except Exception as error:      # best effort: nothing here stops the work
        return subprocess.CompletedProcess(args, 1, "", str(error) or type(error).__name__)


def _ok(done: subprocess.CompletedProcess[str]) -> bool:
    return done.returncode == 0


def assign(call: Call, root: Path, repo: str, n: int, logins: list[str]) -> list[str]:
    """Add each login that is not assigned yet, and record the ones added. Each claim starts a
    fresh record: a line left from an earlier run is dropped, so it can never take off an
    assignee a person set since. Returns the lines to print: one per login added, one per
    failure."""
    wanted: list[str] = []
    for login in (one.strip().lower() for one in logins):
        if login and login not in wanted:
            wanted.append(login)
    if not wanted:
        return _write(root, n, [])
    read = _gh(call, ["gh", "issue", "view", str(n), "-R", repo, "--json", "assignees",
                      "--jq", ".assignees[].login"])
    if not _ok(read):
        return [f"assign: #{n} not assigned, its assignees could not be read ({_why(read)})",
                *_write(root, n, [])]
    there = {login.lower() for login in read.stdout.split()}
    ours: list[str] = []
    lines: list[str] = []
    for login in wanted:
        if login in there:
            continue        # a person's own assignee: not ours, so never taken off
        done = _gh(call, ["gh", "issue", "edit", str(n), "-R", repo, "--add-assignee", login])
        if _ok(done):
            ours.append(login)
            lines.append(f"assign: #{n} assigned to {login}")
        else:
            lines.append(f"assign: #{n} not assigned to {login} ({_why(done)}); the work goes on")
    return lines + _write(root, n, ours)


def unassign(call: Call, root: Path, repo: str, n: int) -> list[str]:
    """Take off only the logins the factory added (the record), then forget them. A login that
    cannot be taken off stays in the record. Returns the lines to print."""
    kept, lines = [], []
    for login in _recorded(root, n):
        done = _gh(call, ["gh", "issue", "edit", str(n), "-R", repo, "--remove-assignee", login])
        if _ok(done):
            lines.append(f"assign: {login} taken off #{n}")
        else:
            kept.append(login)
            lines.append(f"assign: {login} left on #{n} ({_why(done)}); take it off on GitHub "
                         "if it should go")
    return lines + _write(root, n, kept)


def main_checkout(repo: Path) -> Path:
    """The main checkout of `repo` (a worktree's too), where the record is kept; `repo` itself
    when git cannot say."""
    try:
        done = subprocess.run(["git", "-C", str(repo), "rev-parse", "--path-format=absolute",
                               "--git-common-dir"], capture_output=True, text=True, timeout=10,
                              check=False)
    except (OSError, subprocess.SubprocessError):
        return repo
    common = Path(done.stdout.strip())
    if done.returncode != 0 or common.name != ".git":
        return repo
    return common.parent


def _run_gh(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, check=False,
                          timeout=GH_TIMEOUT_SECONDS)


def main(argv: list[str] | None = None, call: Call = _run_gh) -> int:
    """`assign --issue <n>`, after `make start`'s push. Always 0: the work has started."""
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("assign", help="assign the issue to you (and AGENT_LOGIN)")
    one.add_argument("--issue", required=True, help="the issue's number")
    one.add_argument("--repo", default=".", help="the checkout (default: here)")
    args = parser.parse_args(argv)
    if not args.issue.isdigit():
        return 0
    checkout = Path(args.repo)
    repo = agent_identity.origin_repo(checkout)
    me = _gh(call, ["gh", "api", "user", "--jq", ".login"])
    if not repo or not _ok(me):
        print(f"assign: #{args.issue} not assigned (no GitHub origin or no gh sign-in)")
        return 0
    agent = agent_identity.agent_login(config_file.read_config(checkout / ".factory" /
                                                               "config.env"))
    for line in assign(call, main_checkout(checkout), repo, int(args.issue),
                       [me.stdout.strip(), agent]):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
