"""Codex adapter: how Codex's hook input reads. Only the hook before a tool call is wired.

Codex changes files through commands and through its patch tool. Its hook before a tool call
fires for both (Codex 0.163.0): a command goes to the guard as a command, and a patch as one
write per file it names. See README.md.
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path

import hook_core
import patch_hook

SHELL_TOOL = "Bash"
PATCH_TOOL = "apply_patch"      # the patch text is in tool_input.command


def guard_input(payload: Mapping[str, object]) -> dict[str, object] | None:
    """The tool call in the guard's words, or None for a tool the guard does not judge.

    A patch names many files: `main` asks the guard once per file. Here it shows the first.
    """
    tool = payload.get("tool_name")
    data = payload.get("tool_input")
    if not isinstance(data, dict):
        return None
    if tool == SHELL_TOOL:
        return {"tool": "command", "command": data.get("command", "")}
    if tool == PATCH_TOOL:
        return patch_hook.as_write(data.get("command"))
    return None


# hook.sh sets the variable: Codex was not seen to give the project folder to a hook.
TOOL = hook_core.Tool(name="Codex", guard_input=guard_input,
                      root_variables=("FACTORY_PROJECT_DIR",), settings_folder=".codex")


# Issue #437: `make next` names the file of a build session here; Codex cannot take an id at
# start, so its hook records the one Codex gives, for `codex resume` after a review.
SESSION_ENV = "FACTORY_NEXT_SESSION_FILE"
SESSION_FILE = re.compile(r"session-[1-9][0-9]*-codex\.txt")
SESSION_ID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                        r"[0-9a-fA-F]{12}")


def record_session(raw: str, environ: Mapping[str, str]) -> None:
    """Write the session id to the file `make next` named, only a `session-<n>-codex.txt` in a
    `.factory/next` folder and only an id of UUID form. Never fails the hook."""
    target = environ.get(SESSION_ENV)
    if not target:
        return
    try:
        session = json.loads(raw).get("session_id")
    except (ValueError, AttributeError):
        return
    path = Path(target)
    if not (isinstance(session, str) and SESSION_ID.fullmatch(session)
            and SESSION_FILE.fullmatch(path.name) and path.parent.name == "next"
            and path.parent.parent.name == ".factory" and not path.is_symlink()):
        return
    try:
        if path.is_file() and path.read_text(encoding="utf-8").strip() == session:
            return
        path.write_text(session + "\n", encoding="utf-8")
    except OSError:
        pass


def main(argv: list[str] | None = None, stdin: str | None = None,
         environ: Mapping[str, str] | None = None, home: Path | None = None) -> int:
    raw = sys.stdin.buffer.read().decode("utf-8", "replace") if stdin is None else stdin
    record_session(raw, os.environ if environ is None else environ)
    return patch_hook.main(TOOL, PATCH_TOOL, "command", argv, raw, environ, home)


if __name__ == "__main__":
    sys.exit(main())
