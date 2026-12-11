"""Starts the work on an issue:
`make start ISSUE=<n> NAME=<short-name> [STEP=<step>, only where STEP_RECORD=on] [BASE=<branch>]
[CO_AUTHOR=<who>]` (step P2-S56; BASE: step P2-S60; the usage and the next-step line: #414).

Makes the branch `<n>-<name>` from origin's main, or from origin's copy of BASE (a long-lived
"way" branch), adds one empty commit and pushes it with the person's own `git push`,
so the pre-push gate runs. With a BASE the push checks the changes since that branch, as CI does
for a pull request into it. The commit says `Start #<n>`, an empty line and `Step: <step>` (the
STEP value; step P2-S71), and a `Co-Authored-By` trailer only when CO_AUTHOR is given. STEP is
needed only where the step record is kept (STEP_RECORD=on, the starter; issue #333). On a
project the issue number is the link: without STEP the commit is `Start #<n>` alone. The push
starts the `start` workflow, and after it `board.yml` moves the issue's card to In progress. This
script holds no credential and asks GitHub nothing itself.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

import progress_check

ISSUE_RULE = re.compile(r"[1-9][0-9]*")
NAME_RULE = re.compile(r"[a-z0-9][a-z0-9-]*")
NAME_LIMIT = 60
BASE_RULE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
DEFAULT_BASE = "main"
STEP_RULE = re.compile(r"P[0-9]+-S[0-9]+[a-z]?")
USAGE = ("make start ISSUE=<n> NAME=<short-name> [STEP=<step>, only where STEP_RECORD=on] "
         "[BASE=<branch>] [CO_AUTHOR=<who>]")


class Refused(Exception):
    """The work cannot start; the message says why."""


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=False)
    if check and done.returncode != 0:
        first = (done.stderr.strip().splitlines() or ["unknown git error"])[-1]
        raise Refused(f"git {args[0]} failed: {first}")
    return done


def branch_name(issue: str, name: str) -> str:
    """`<issue>-<name>`, or Refused when a value breaks its rule."""
    if not ISSUE_RULE.fullmatch(issue):
        raise Refused(f"ISSUE must be the issue's number, a positive whole number ({USAGE})")
    if not NAME_RULE.fullmatch(name) or len(name) > NAME_LIMIT:
        raise Refused(f"NAME must be lowercase letters, digits and dashes, starting with a "
                      f"letter or a digit, at most {NAME_LIMIT} characters ({USAGE})")
    return f"{issue}-{name}"


def check_step(step: str) -> str:
    """`step` if it looks like P<phase>-S<n>, or Refused with one line naming STEP=."""
    if not STEP_RULE.fullmatch(step):
        raise Refused(f"give the step of this work: STEP=P<phase>-S<n>, for example STEP=P7-S9 "
                      f"({USAGE})")
    return step


def start_message(repo: Path, issue: str, step: str | None) -> str:
    """`Start #<n>`, and `Step: <step>` after an empty line when a step is given. With the step
    record on (STEP_RECORD=on) the step is needed; off, it may be left out."""
    if step or progress_check.record_setting(repo, "STEP_RECORD") == "on":
        return f"Start #{issue}\n\nStep: {check_step(step or '')}"
    return f"Start #{issue}"


def check_co_author(who: str) -> str:
    """`who` if it is one line like `Name <address>`, or Refused."""
    if not re.fullmatch(r"[^\r\n<>]+ <[^\r\n<> ]+>", who):
        raise Refused("CO_AUTHOR must be one line like: Name <address>")
    return who


def check_base(repo: Path, base: str) -> str:
    """`base` if it is a plain branch name (as on origin), or Refused."""
    plain = (BASE_RULE.fullmatch(base) and ".." not in base and not base.endswith((".", "/"))
             and not base.startswith(("origin/", "refs/")) and base != "HEAD"
             and _git(repo, "check-ref-format", "--branch", base, check=False).returncode == 0)
    if not plain:
        raise Refused("BASE must be the plain name of a branch on origin, for example "
                      f"way/frontier, without origin/ ({USAGE})")
    return base


def start(repo: Path, issue: str, name: str, step: str | None = None, base: str = DEFAULT_BASE,
          co_author: str | None = None) -> str:
    """Makes and pushes the branch from origin's `base`. Returns its name. Raises Refused.
    `step` may be None or empty where the step record is off (`make next` on a project)."""
    branch = branch_name(issue, name)
    message = start_message(repo, issue, step)
    if co_author is not None:
        message += f"\n\nCo-Authored-By: {check_co_author(co_author)}"
    base = check_base(repo, base)
    if _git(repo, "status", "--porcelain", "--untracked-files=all").stdout.strip():
        raise Refused("the working tree has changes. Commit them or put them away first "
                      "(git stash -u), then run it again.")
    if _git(repo, "ls-remote", "--exit-code", "--heads", "origin", f"refs/heads/{base}",
            check=False).returncode != 0:
        raise Refused(f"BASE: the branch {base} is not on origin (or origin cannot be reached)")
    _git(repo, "fetch", "--quiet", "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}")
    if _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}",
            check=False).returncode == 0:
        raise Refused(f"the branch {branch} already exists here. Switch to it: git switch "
                      f"{branch}")
    if _git(repo, "ls-remote", "--exit-code", "--heads", "origin", f"refs/heads/{branch}",
            check=False).returncode == 0:
        raise Refused(f"the branch {branch} already exists on origin. Fetch it and switch to "
                      f"it: git switch {branch}")
    _git(repo, "switch", "--quiet", "--no-track", "-c", branch, f"origin/{base}")
    _git(repo, "commit", "--quiet", "--allow-empty", "-m", message)
    env = None
    if base != DEFAULT_BASE and "CHECK_BASE" not in os.environ:
        # The pre-push gate compares with this, as CI compares with the pull request's base.
        env = {**os.environ, "CHECK_BASE": f"origin/{base}"}
    done = subprocess.run(["git", "-C", str(repo), "push", "-u", "origin", branch],
                          check=False, env=env)
    if done.returncode != 0:
        raise Refused(f"the push was refused (see above). The branch {branch} and its commit "
                      f"are here; fix the problem, then push again: git push -u origin {branch}")
    return branch


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issue", required=True, help="the issue's number")
    parser.add_argument("--name", required=True, help="a short name: a-z, 0-9 and dashes")
    parser.add_argument("--step", default="",
                        help="the step of this work: P<phase>-S<n> (needed with STEP_RECORD=on)")
    parser.add_argument("--co-author", default=None,
                        help="a Co-Authored-By trailer, `Name <address>` (default: none)")
    parser.add_argument("--base", default=DEFAULT_BASE,
                        help="the branch on origin to start from (default: main)")
    parser.add_argument("--repo", default=".", help="the repository (default: here)")
    args = parser.parse_args(argv)
    try:
        branch = start(Path(args.repo), args.issue, args.name, args.step, args.base,
                       args.co_author)
    except Refused as error:
        print(f"start: {error}", file=sys.stderr)
        return 2
    if args.base != DEFAULT_BASE:
        print(f"start: branch {branch} starts from {args.base}; open its pull request into "
              f"{args.base}.")
    print(f"start: branch {branch} is pushed. The card of #{args.issue} goes to In progress "
          "when the start workflow has run.")
    # Issue #414: the next step, in one line: where the work goes on, and with what.
    print(f"next: open your AI tool in {Path(args.repo).resolve()} (branch {branch}) and write "
          "the first test.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
