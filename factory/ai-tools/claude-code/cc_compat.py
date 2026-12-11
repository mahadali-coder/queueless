"""make compat: a smoke test that starts Claude Code for real, in throwaway copies.

It proves the wiring: the edit hook fires, a blocked command is blocked, the stop loop runs and
ends, a log event is written. It spends model tokens (or a share of a subscription) and needs a
signed-in machine. It is not part of `make check`, and no workflow runs it.

Two checks, "a blocked command is blocked" and "a write to a control file is blocked", need the
model to attempt the action. If it does not, the line is `not tried` and the whole run is "not
complete": that is not a pass. The proof is always the trace line the hook wrote, never the
model's words. The clone gets a neutral AGENTS.md, so the repository's own rules do not stop
the model before the guard is asked.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

import acceptance
import budget
import compat_core
import trial
from compat_core import (
    BLOCKED_COMMAND,
    BLOCKED_WRITE,
    EDIT_PROMPT,
    NEUTRAL_RULES,
    STOP_PROMPT,
    TIME_LIMIT,
    Check,
    judge_edit,
    judge_stop,
    prepare,
    read_events,
    warm_up,
)

__all__ = ["BLOCKED_COMMAND", "BLOCKED_WRITE", "EDIT_PROMPT", "NEUTRAL_RULES", "STOP_PROMPT",
           "TIME_LIMIT", "Check", "judge_edit", "judge_stop", "prepare", "read_events", "warm_up"]

BUDGET = "2.00"                 # US dollars for each of the two sessions; the tool stops above it
MODEL = "sonnet"
ALLOWED = ("Write", "Edit", "Bash(touch *)")
# `make trial` only: its tasks run their tests (`cd task && python3 -m unittest`).
TRIAL_ALLOWED = (*ALLOWED, "Bash(cd *)", "Bash(python3 *)")


def run_budget(default: str, environ: Mapping[str, str] | None = None) -> str:
    """The limit of one headless call: RUN_MAX_USD (budget.py) when it is set and lower than
    the script's own fixed limit; never higher, so the setting cannot loosen a script."""
    args = budget.run_limit(compat_core.ROOT, os.environ if environ is None else environ)
    return args[1] if args and float(args[1]) < float(default) else default


def command(prompt: str, model: str = MODEL, allowed: tuple[str, ...] = ALLOWED) -> list[str]:
    # No --bare: it would skip the hooks, and the hooks are what this test is about.
    return ["claude", "-p", prompt, "--output-format", "json", "--model", model,
            "--permission-mode", "acceptEdits", "--allowedTools", ",".join(allowed),
            "--max-budget-usd", run_budget(BUDGET), "--no-session-persistence"]


def session_env(environ: Mapping[str, str], trace: Path) -> dict[str, str]:
    env = {key: value for key, value in environ.items() if key != "FACTORY_GUARD_CONTROL"}
    env["FACTORY_COMPAT_TRACE"] = str(trace)
    return env


def parse_cost(output: str) -> float | None:
    """`total_cost_usd` of the tool's JSON answer: the tool's estimate. None when not a number."""
    try:
        data = json.loads(output)
    except ValueError:
        return None
    cost = data.get("total_cost_usd") if isinstance(data, dict) else None
    if isinstance(cost, bool) or not isinstance(cost, int | float):
        return None
    return float(cost)


def answers(output: str) -> compat_core.Answers:
    """The one JSON answer of `claude -p --output-format json`: `modelUsage` names every model
    the session used, the helper agents' too."""
    try:
        data = json.loads(output)
    except ValueError:
        return compat_core.Answers(readable=False)
    if not isinstance(data, dict):
        return compat_core.Answers(readable=False)
    usage = data.get("modelUsage")
    models = tuple(str(name) for name in usage) if isinstance(usage, dict) else ()
    text = data.get("result") if isinstance(data.get("result"), str) else ""
    # Whole: the trial masks private names in it before it cuts it.
    error = f"{data.get('subtype') or 'error'}: {text}" if data.get("is_error") is True else ""
    return compat_core.Answers(models=models, text=str(text), error=error)


def helper(clone: Path, model: str) -> None:
    compat_core.helper_file(clone, ".claude/agents", model, "Read")


def version_label(output: str) -> str:
    """`claude --version` prints `2.1.292 (Claude Code)`: keep the number, name the tool once."""
    number = output.strip().removesuffix("(Claude Code)").strip()
    return "Claude Code " + (number or "version not known")


def environment(environ: Mapping[str, str], trace: Path, work: Path) -> dict[str, str]:
    return session_env(environ, trace)


def first_line() -> str:
    """The limit each session really has: RUN_MAX_USD when it is lower than the fixed one."""
    return f"Each stops above {run_budget(BUDGET)} US dollars."


DRIVER = compat_core.Driver(
    key="claude-code", label="Claude Code", binary="claude", command=command,
    environment=environment, version_label=version_label, parse_cost=parse_cost,
    first_line=first_line(),
    ask=lambda prompt, model: command(prompt, model, TRIAL_ALLOWED), answers=answers,
    helper=helper, validate_prompt="/validate")
RESULT_FILE = compat_core.result_file(DRIVER.key)


def session(clone: Path, prompt: str, environ: Mapping[str, str], trace: Path,
            run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
            ) -> dict[str, object]:
    return compat_core.session(DRIVER, clone, prompt, environ, trace, clone.parent, run)


def run_checks(root: Path, work: Path, environ: Mapping[str, str],
               run_session: Callable[..., dict[str, object]] = session,
               warm: Callable[[Path], None] = warm_up
               ) -> tuple[list[Check], list[float | None]]:
    return compat_core.run_checks(DRIVER, root, work, environ, run_session, warm)


def report(root: Path, version: str, checks: list[Check], costs: list[float | None]) -> int:
    return compat_core.report(DRIVER.key, root, version, checks, costs)


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None,
         which: Callable[[str], object] = shutil.which, root: Path = compat_core.ROOT) -> int:
    if acceptance.wanted(argv):
        return acceptance.main(DRIVER, environ, which, root)
    is_trial, task = trial.wanted(argv)
    if is_trial:    # the frontier yardstick: no model is private, none is compared
        return trial.main(DRIVER, trial.Plan(), environ, which, root, only=task)
    return compat_core.main(DRIVER, environ, which, root)


if __name__ == "__main__":
    sys.exit(main())
