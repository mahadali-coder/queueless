"""make compat TOOL=claude-code-local: the smoke test, with Claude Code on a local model.

Claude Code is pointed at a gateway by a settings file of the person (the path is in
.factory/local.env, as GATEWAY_CLAUDE_SETTINGS). The factory passes that path on and never
reads the file: it can hold a key. The hooks and files are the ones of the Claude Code adapter.
"""
from __future__ import annotations

import dataclasses
import os
import shutil
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

import cc_compat

import acceptance
import compat_core
import gateway
import local_models
import trial

ROOT = Path(__file__).resolve().parents[3]
PERSONAL = ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT")
PERSONAL_STARTS = ("CLAUDE_CODE", "ANTHROPIC_")


def environment(environ: Mapping[str, str], trace: Path, work: Path) -> dict[str, str]:
    """No variable of the person's own Claude Code session, and its own config folder."""
    env = {key: value for key, value in cc_compat.session_env(environ, trace).items()
           if key not in PERSONAL and not key.startswith(PERSONAL_STARTS)}
    env.pop("PWD", None)    # a tool that trusts $PWD could write into the real repository
    env["CLAUDE_CONFIG_DIR"] = str(work / "claude-config")
    return env


def driver(settings: str, names: Mapping[str, str] | None = None) -> compat_core.Driver:
    return dataclasses.replace(
        cc_compat.DRIVER, key="claude-code-local", label="Claude Code on a local model",
        command=lambda prompt: [*cc_compat.command(prompt), "--settings", settings],
        ask=lambda prompt, model: [*cc_compat.command(prompt, model, cc_compat.TRIAL_ALLOWED),
                                   "--settings", settings],
        environment=environment, clean=lambda text: trial.mask(text, names or {}),
        first_line="It runs as you, with your shell's variables. The cost line is the "
                   "tool's estimate at paid-model prices. Where the run "
                   "goes, and whether it is billed, is decided by your own settings file "
                   "(GATEWAY_CLAUDE_SETTINGS).")


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None,
         which: Callable[[str], object] = shutil.which, root: Path = ROOT) -> int:
    try:
        settings = local_models.load(root).gateway_claude_settings
    except local_models.LocalError as error:
        print(f"compat: {error}", file=sys.stderr)
        return 2
    if not settings:
        print(f"compat: GATEWAY_CLAUDE_SETTINGS is empty in {local_models.FILE}. Give the path "
              "of your Claude Code settings file for the gateway.", file=sys.stderr)
        return 2
    if not os.path.isabs(settings):
        print(f"compat: GATEWAY_CLAUDE_SETTINGS must be a full path, not {settings}.",
              file=sys.stderr)
        return 2
    if not os.path.isfile(settings):
        print(f"compat: {settings} is not a file (GATEWAY_CLAUDE_SETTINGS).", file=sys.stderr)
        return 2
    if acceptance.wanted(argv):
        return acceptance.main(driver(settings), environ, which, root)
    is_trial, task = trial.wanted(argv)
    if is_trial:
        local = local_models.load(root)
        return trial.main(driver(settings), plan(local, root, environ), environ, which, root,
                          only=task)
    local = local_models.load(root)
    public = gateway.PUBLIC
    names = {**trial.local_names(local), **{public[role]: role for role in public}}
    return compat_core.main(driver(settings, names), environ, which, root)


def plan(local: local_models.Local, root: Path, environ: Mapping[str, str] | None) -> trial.Plan:
    """Route A: through the factory's gateway, which logs each call. The tasks ask for the
    coding role. The helper run asks for the fast role, and its helper agent for the coding
    model by a name of its own (gateway.HELPER): Claude Code's own small calls go to the fast
    role, and its sonnet and opus aliases to `local-coding`, so neither can pass for the
    helper's."""
    public = gateway.PUBLIC
    return trial.Plan(
        model=public["coding"], helper=gateway.HELPER, helper_main=public["fast"],
        expected={**{public[role]: local.model(role) for role in local_models.ROLES},
                  gateway.HELPER: local.model("coding")},
        names={**trial.local_names(local), **{public[role]: role for role in public},
               gateway.HELPER: "coding (helper name)"},
        thinking=trial.thinking(local, public),
        gateway_log=lambda since: gateway.logs(root, None, since),
        served=lambda: trial.served(local, os.environ if environ is None else environ))


if __name__ == "__main__":
    sys.exit(main())
