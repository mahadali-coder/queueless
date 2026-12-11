"""Qwen Code adapter: how Qwen Code's hook input reads, and where it says the project is.

Run as: hook.sh pre | post | stop | start, with the hook's JSON object on standard input.
What a hook then does is in factory/scripts/hook_core.py, the same for every AI tool.
"""
from __future__ import annotations

import sys
from collections.abc import Mapping
from pathlib import Path

import guard_secrets
import hook_core

SHELL_TOOL = "run_shell_command"
SHELL_FOLDER = "directory"           # optional: the folder the shell tool runs the command in
WRITE_TOOLS = ("write_file", "edit")
READ_TOOL = "read_file"
MANY_TOOL = "read_many_files"                         # `paths` and `include`: names or patterns
SEARCH_TOOLS = ("grep_search", "search_file_content")  # `path`, and `glob` or `include`


def guard_input(payload: Mapping[str, object]) -> dict[str, object] | None:
    """The tool call in the guard's words, or None for a tool the guard does not judge."""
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
        return {"tool": "write", "path": data.get("file_path", "")}
    if tool == READ_TOOL:
        return {"tool": "read", "path": data.get("file_path", "")}
    # #344 fix round 1 (I6): the tools that read many files, or search them.
    if tool == MANY_TOOL:
        paths = [each for name in ("paths", "include") for each in _list(data.get(name))]
        return {"tool": "read", "path": "", "paths": paths, "search": True}
    if tool in SEARCH_TOOLS:
        return guard_secrets.search_input(data.get("path"),
                                          data.get("glob") or data.get("include"))
    return None


def _list(value: object) -> list[str]:
    return [each for each in value if isinstance(each, str)] if isinstance(value, list) else []


# Qwen Code sets both variables for a hook. Its own name comes first.
TOOL = hook_core.Tool(name="Qwen Code", guard_input=guard_input,
                      root_variables=("QWEN_PROJECT_DIR", "CLAUDE_PROJECT_DIR"),
                      settings_folder=".qwen", project_settings=("settings.json",),
                      home_settings=("settings.json",))


def main(argv: list[str] | None = None, stdin: str | None = None,
         environ: Mapping[str, str] | None = None, home: Path | None = None) -> int:
    return hook_core.main(TOOL, argv, stdin, environ, home)


if __name__ == "__main__":
    sys.exit(main())
