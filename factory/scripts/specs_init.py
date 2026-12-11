"""make specs-init: an agent writes the first id-tagged specs of an existing project, and a
person approves them in one pull request (issue #347).

It makes the branch `specs-init` in a worktree beside the checkout, commits `SPEC_RULES=on` there
(the agent never writes control files), starts Claude Code with factory/next/specs-init-prompt.md,
and when the agent ends prints what `spec_ids` still finds. Main turns on only when the person
merges the pull request. Exit 0: no problems; 1: problems left; 2: refused.
"""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import next_task
import spec_ids
import spec_rules
from config_file import read_config
from next_task import Refused
from spec_format import load_specs

BRANCH = "specs-init"
PROMPT = next_task.PROMPTS / "specs-init-prompt.md"
TRAILER = "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
FROM_AN_AGENT = ("make specs-init starts an agent session: "
                 "a person runs it in a terminal of their own")
ALREADY_ON = "specs already started: SPEC_RULES is on in .factory/config.env"

Run = Callable[..., "subprocess.CompletedProcess[str]"]
StartAgent = Callable[..., int]


def claude_agent(worktree: Path, prompt: str, *, run: Run = subprocess.run,
                 environ: Mapping[str, str] | None = None, **_: Any) -> int:
    """next_task's way of starting Claude Code: the prompt as the argument, in the worktree."""
    env = next_task._child_env(dict(os.environ if environ is None else environ))
    return run(["claude", prompt], cwd=worktree, env=env, check=False).returncode


def _files(wt: Path, run: Run) -> list[str]:
    """Files git knows or would add, outside factory/ (the starter's own tests hold sample tags)."""
    listed = next_task._must(next_task._git(run, wt, "ls-files", "--cached", "--others",
                                            "--exclude-standard"), "git ls-files")
    return [name for name in listed.splitlines() if not name.startswith("factory/")]


def _commit_switch(wt: Path, run: Run) -> None:
    config = wt / next_task.CONFIG
    text = config.read_text(encoding="utf-8") if config.is_file() else ""
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(text + ("" if text.endswith("\n") or not text else "\n")
                      + "SPEC_RULES=on\n", encoding="utf-8")
    next_task._must(next_task._git(run, wt, "add", str(next_task.CONFIG)), "git add")
    next_task._must(next_task._git(run, wt, "commit", "-m",
                                   "chore(specs): turn on SPEC_RULES for specs-init (#347)"
                                   f"\n\n{TRAILER}"), "git commit")


def _cleanup(wt: Path, reason: str) -> str:
    return (f"{reason}\nthe worktree {wt} and the branch {BRANCH} are left as they are. "
            f"To start again, remove them: git worktree remove {wt} ; git branch -D {BRANCH}")


def _prepare(root: Path, environ: dict[str, str], run: Run) -> Path:
    """Checks, then the worktree on the branch with the switch committed. `environ` is changed
    by next_task.worktree (FACTORY_LOCAL_ENV) and goes on to the agent."""
    if next_task.from_an_agent(environ):
        raise Refused(FROM_AN_AGENT)
    if spec_rules.rules_on(read_config(root / next_task.CONFIG)):
        raise Refused(ALREADY_ON)
    if next_task._git(run, root, "branch", "--list", BRANCH).stdout.strip():
        raise Refused(f"the branch {BRANCH} exists already: carry on there, or delete it")
    wt = next_task._worktree_path(root, BRANCH)  # type: ignore[arg-type]
    if wt.exists():
        raise Refused(f"{wt} exists already: remove it, or carry on there")
    try:
        made = next_task.worktree(root, BRANCH, run, environ)  # type: ignore[arg-type]
    except Refused as error:
        if not wt.exists():                # nothing was made: the reason stands
            raise
        # worktree() advises `make next FREE=<n>`, which is not this flow
        raise Refused(_cleanup(wt, f"make setup failed in {wt}")) from error
    try:
        next_task._must(next_task._git(run, made, "switch", "-c", BRANCH), "git switch")
        _commit_switch(made, run)
    except Refused as error:
        raise Refused(_cleanup(made, str(error))) from error
    return made


def run(root: Path, environ: Mapping[str, str], start_agent: StartAgent = claude_agent,
        run: Run = subprocess.run) -> int:
    env = dict(environ)
    try:
        wt = _prepare(root, env, run)
    except Refused as error:
        for line in str(error).splitlines():
            print(next_task.visible(f"specs-init: {line}"), file=sys.stderr)
        return 2
    prompt = PROMPT.read_text(encoding="utf-8")
    ended = start_agent(wt, prompt, environ=env)
    config = read_config(wt / next_task.CONFIG)
    found = spec_ids.problems(load_specs(wt, spec_rules.spec_dir(config)),
                              spec_ids.test_tags(wt, _files(wt, run)))
    if ended:
        found.append(f"the agent ended with exit {ended}")
    if found:
        print(next_task.visible("\n".join(found)))
        print(f"specs-init: {len(found)} problem(s) left: fix them in {wt}, then open the PR")
        return 1
    print(f"specs-init: no problems. Open one pull request from {BRANCH} in {wt}.")
    return 0


def main() -> int:
    return run(next_task.ROOT, os.environ)


if __name__ == "__main__":
    sys.exit(main())
