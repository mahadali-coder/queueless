"""OpenCode adapter: how a tool call of OpenCode reads.

OpenCode has no hook settings. A plugin (.opencode/plugins/factory-guard.js) calls this script
before each tool call, with `{"tool_name", "tool_input", "session_id", "cwd"}` on standard
input and the project folder in FACTORY_PROJECT_DIR. Only `pre` is wired: see README.md.
"""
from __future__ import annotations

import sys
from collections.abc import Mapping
from pathlib import Path

import guard_secrets
import hook_core
import patch_hook

SHELL_TOOL = "bash"
SHELL_FOLDER = "workdir"             # optional: the folder the shell tool runs the command in
WRITE_TOOLS = ("write", "edit")      # one path in `filePath`
PATCH_TOOL = "apply_patch"           # patch text in `patchText`, naming one or more files
READ_TOOL = "read"
SEARCH_TOOL = "grep"                 # `path` and `include`, a pattern of names


def guard_input(payload: Mapping[str, object]) -> dict[str, object] | None:
    """The tool call in the guard's words, or None for a tool the guard does not judge.

    A patch names many files: `main` asks the guard once per file. Here it shows the first.
    """
    tool = payload.get("tool_name")
    data = payload.get("tool_input")
    if not isinstance(data, dict):
        data = {}
    if tool == SHELL_TOOL:
        found: dict[str, object] = {"tool": "command", "command": data.get("command", "")}
        folder = data.get(SHELL_FOLDER)
        if isinstance(folder, str) and folder:
            found["cwd"] = folder       # the hook core judges the command from this folder
        return found
    if tool in WRITE_TOOLS:
        return {"tool": "write", "path": data.get("filePath", "")}
    if tool == PATCH_TOOL:
        return patch_hook.as_write(data.get("patchText"))
    if tool == READ_TOOL:
        return {"tool": "read", "path": data.get("filePath", "")}
    if tool == SEARCH_TOOL:              # #344 fix round 1 (I6); glob only lists names
        return guard_secrets.search_input(data.get("path"), data.get("include"))
    return None


TOOL = hook_core.Tool(name="OpenCode", guard_input=guard_input,
                      root_variables=("FACTORY_PROJECT_DIR",), settings_folder=".opencode")


def main(argv: list[str] | None = None, stdin: str | None = None,
         environ: Mapping[str, str] | None = None, home: Path | None = None) -> int:
    return patch_hook.main(TOOL, PATCH_TOOL, "patchText", argv, stdin, environ, home)


if __name__ == "__main__":
    sys.exit(main())
