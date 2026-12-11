"""The hook before a patch, for an AI tool whose patch tool names several files (OpenCode,
Codex): the guard is asked once per file, as a write. A patch that names no file is blocked."""
from __future__ import annotations

import dataclasses
import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path

import hook_core

NO_FILE = "guard: blocked. The patch names no file the guard can read."

# A patch names a file on an Add, Update or Delete File line, and on a Move to line. HEADER is
# looser, so a header line the strict pattern misses cannot hide (the space after `:` is optional).
_NAMES = r"(?:add\s*file|update\s*file|delete\s*file|move\s*to)"
HEADER = re.compile(r"^[ \t]*\*\*\*[ \t]*" + _NAMES, re.MULTILINE | re.IGNORECASE)
PATCH_PATH = re.compile(r"^[ \t]*\*\*\*[ \t]*" + _NAMES + r"[ \t]*:[ \t]*(\S.*?)[^\S\n]*$",
                        re.MULTILINE | re.IGNORECASE)


def patch_paths(patch: str) -> list[str] | None:
    """Every file a patch names, in order. None (block it): none, or a header with no path."""
    paths = [path.strip() for path in PATCH_PATH.findall(patch)]
    return paths if paths and len(paths) == len(HEADER.findall(patch)) else None


def as_write(patch: object) -> dict[str, object]:
    """A patch in the guard's words: a write of its first file. `pre` asks about all of them."""
    paths = patch_paths(patch) if isinstance(patch, str) else None
    return {"tool": "write", "path": (paths or [""])[0]}


def pre(tool: hook_core.Tool, args: list[str], payload: Mapping[str, object], patch: object,
        environ: Mapping[str, str] | None, home: Path | None) -> int:
    """Ask the guard about every file of the patch. The first `no` blocks the patch."""
    paths = patch_paths(patch) if isinstance(patch, str) else None
    if not paths:
        print(NO_FILE, file=sys.stderr)
        return 2
    for path in paths:
        def one(_payload: Mapping[str, object], path: str = path) -> dict[str, object]:
            return {"tool": "write", "path": path}
        code = hook_core.main(dataclasses.replace(tool, guard_input=one), args,
                              json.dumps(payload), environ, home)
        if code != 0:
            return code
    return 0


def main(tool: hook_core.Tool, patch_tool: str, field: str, argv: list[str] | None = None,
         stdin: str | None = None, environ: Mapping[str, str] | None = None,
         home: Path | None = None) -> int:
    """An adapter's hook entry: a call of `patch_tool` before it runs goes to `pre`, with the
    patch text from `tool_input[field]`; everything else goes to the hook core."""
    args = sys.argv[1:] if argv is None else argv
    raw = sys.stdin.buffer.read().decode("utf-8", "replace") if stdin is None else stdin
    try:
        payload = json.loads(raw)
    except ValueError:
        payload = None
    if args[:1] == ["pre"] and isinstance(payload, dict) and payload.get("tool_name") == patch_tool:
        data = payload.get("tool_input")
        patch = data.get(field) if isinstance(data, dict) else None
        return pre(tool, args, payload, patch, environ, home)
    return hook_core.main(tool, args, raw, environ, home)
