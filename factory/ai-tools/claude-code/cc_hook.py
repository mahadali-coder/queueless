"""Claude Code adapter: how Claude Code's hook input reads, and where it says the project is.

Run as: hook.sh pre | post | stop | start | prompt | end, with the hook's JSON object on
standard input.
What a hook then does is in factory/scripts/hook_core.py, the same for every AI tool.
"""
from __future__ import annotations

import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path

import guard_secrets
import hook_core
import validators

SCRIPTS = hook_core.SCRIPTS
EVENTS = hook_core.EVENTS
CONTROL = hook_core.CONTROL
WRITE_TOOLS = ("Write", "Edit", "NotebookEdit")
READ_TOOLS = ("Read", "Grep")          # #344: Grep is judged as a search
Result = hook_core.Result


def guard_input(payload: Mapping[str, object]) -> dict[str, object] | None:
    """The tool call in the guard's words, or None for a tool the guard does not judge."""
    tool = payload.get("tool_name")
    data = payload.get("tool_input")
    if not isinstance(data, dict):
        data = {}
    if tool == "Bash":
        return {"tool": "command", "command": data.get("command", "")}
    if tool in WRITE_TOOLS:
        return {"tool": "write", "path": data.get("file_path") or data.get("notebook_path") or ""}
    if tool == "Read":                   # #344: the guard blocks a secret file
        path = data.get("file_path")
        return {"tool": "read", "path": path} if isinstance(path, str) and path else None
    if tool == "Grep":
        # #344 fix round 1 (I3, M7): a search, of its folder (the agent's, if it names none)
        # with its glob. ripgrep leaves hidden files such as .env out; key files it reads.
        return guard_secrets.search_input(data.get("path"), data.get("glob"))
    return None


# Issue #150. The /validate skill's `allowed-tools` grant holds only for the turn that invoked
# the skill. The checkers run as background agents, so `collect` and `report` come in a later
# turn, where `claude -p` refuses them and a person is asked each time. These two steps, and
# only in this exact form, run without asking. `prepare` and `ask` stay with the skill's grant.
VALIDATE_STEP = re.compile(
    r"factory/scripts/validate\.sh(?: --task [A-Za-z0-9][A-Za-z0-9_-]*)?"
    r" (?:collect (?:" + "|".join(validators.NAMES) + r")|report)")
VALIDATE_REASON = "a /validate step after the checkers (factory/ai-tools/claude-code/cc_hook.py)"


def approve(payload: Mapping[str, object], root: Path, environ: Mapping[str, str]) -> str:
    """The answer that runs a `collect` or `report` step of /validate without asking, or "".

    The whole command must be the step: no other word, no second command. It must run in the
    top of the project, named by the call: elsewhere, `factory/scripts/validate.sh` names
    another file. None while a person lets the agent change control files: the agent may
    then have changed validate.py itself."""
    if environ.get(hook_core.CONTROL) == "allow":
        return ""
    data = payload.get("tool_input")
    command = data.get("command") if isinstance(data, dict) else None
    if payload.get("tool_name") != "Bash" or not isinstance(command, str):
        return ""
    if VALIDATE_STEP.fullmatch(command) is None:
        return ""
    folder = payload.get("cwd")
    try:
        # The folders, not their names: on a disk without case (macOS) the call may name the
        # project folder in another case (#385). A folder that cannot be read is another one.
        if not isinstance(folder, str) or not Path(folder).samefile(root):
            return ""
    except OSError:
        return ""
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                              "permissionDecision": "allow",
                                              "permissionDecisionReason": VALIDATE_REASON}})


# #334: the permission modes in which Claude Code shows a person the prompt of a hook's "ask"
# (https://code.claude.com/docs/en/hooks, /permissions, /permission-modes). bypassPermissions
# skips prompts, dontAsk denies them, and plan may run a call without one; an unknown mode or
# none at all is not sure either. A `claude -p` run with no one to answer denies the call.
ASK_MODES = ("default", "acceptEdits", "auto")
ASK_NOTE = "Answer yes only if you asked for it."


def ask(payload: Mapping[str, object], question: str) -> tuple[str, str]:
    """The PreToolUse answer "ask" with the question, or "" and why not."""
    mode = payload.get("permission_mode")
    if mode not in ASK_MODES:
        shown = f"the permission mode {mode}" if isinstance(mode, str) and mode else (
            "no permission mode")
        return "", f"Claude Code shows no sure prompt with {shown}"
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                              "permissionDecision": "ask",
                                              "permissionDecisionReason":
                                                  f"{question} {ASK_NOTE}"}}), ""


TOOL = hook_core.Tool(name="Claude Code", guard_input=guard_input,
                      root_variables=("CLAUDE_PROJECT_DIR",), settings_folder=".claude",
                      project_settings=("settings.json", "settings.local.json"),
                      home_settings=("settings.json",), approve=approve, ask=ask)


def run_edit(root: Path, environ: Mapping[str, str], file: str) -> str:
    return hook_core.run_edit(root, environ, file, SCRIPTS)


def run_gate(root: Path, environ: Mapping[str, str]) -> tuple[int, str]:
    return hook_core.run_gate(root, environ, SCRIPTS)


def agent_env(payload: Mapping[str, object], root: Path,
              environ: Mapping[str, str]) -> dict[str, str]:
    return hook_core.agent_env(payload, root, environ)


def control_set_in_settings(root: Path, home: Path) -> Path | None:
    return hook_core.control_set_in_settings(TOOL, root, home)


def pre(payload: Mapping[str, object], root: Path, environ: Mapping[str, str],
        home: Path) -> Result:
    return hook_core.pre(TOOL, payload, root, environ, home)


def post(payload: Mapping[str, object], root: Path, environ: Mapping[str, str],
         edit: hook_core.Edit = run_edit) -> Result:
    return hook_core.post(TOOL, payload, root, environ, edit)


def stop(payload: Mapping[str, object], root: Path, environ: Mapping[str, str],
         gate: hook_core.Gate = run_gate) -> Result:
    return hook_core.stop(payload, root, environ, gate)


def find_root(payload: Mapping[str, object], environ: Mapping[str, str]) -> Path:
    return hook_core.find_root(TOOL, payload, environ)


def main(argv: list[str] | None = None, stdin: str | None = None,
         environ: Mapping[str, str] | None = None, home: Path | None = None) -> int:
    return hook_core.main(TOOL, argv, stdin, environ, home, run_edit, run_gate)


if __name__ == "__main__":
    sys.exit(main())
