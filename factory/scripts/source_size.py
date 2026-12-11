"""How much source code a repository holds: lines of tracked source files (plan 7d).

Only tracked files with a source ending count, outside vendored and built folders. A file over
MAX_FILE_BYTES is not read: it is counted in `skipped_large`, so a generated or vendored blob
cannot make the count slow. Used by `make context-files` and by `make readiness`.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

ENDINGS = frozenset((
    ".py", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".go", ".rs", ".c", ".h",
    ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".java", ".kt", ".kts", ".scala", ".cs", ".rb",
    ".php", ".swift", ".m", ".mm", ".sh", ".lua", ".pl", ".r", ".jl", ".dart", ".ex", ".exs",
    ".erl", ".hs", ".ml", ".clj", ".groovy", ".sql", ".proto"))
SKIP = ("vendor", "node_modules", "third_party", ".venv", "dist", "build")
MAX_FILE_BYTES = 2_000_000


@dataclass(frozen=True)
class Size:
    lines: int
    by_top: Mapping[str, int]     # top folder (or "" for files at the top) -> lines
    skipped_large: int
    complete: bool                # False when counting stopped past `stop_after`


def skipped(path: str) -> bool:
    """True when any segment of the path is a vendored or built folder."""
    return any(segment in SKIP for segment in path.split("/"))


def is_source(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    dot = name.rfind(".")
    return dot > 0 and name[dot:].lower() in ENDINGS and not skipped(path)


def count(repo: Path, tracked: Sequence[str], stop_after: int | None = None) -> Size:
    """The lines (newline characters) of the tracked source files. With `stop_after`, counting
    stops as soon as the total is above it."""
    total = 0
    large = 0
    by_top: dict[str, int] = {}
    for path in tracked:
        if not is_source(path):
            continue
        file = repo / path
        try:
            if file.is_symlink() or not file.is_file():
                continue
            if file.stat().st_size > MAX_FILE_BYTES:
                large += 1
                continue
            lines = file.read_bytes().count(b"\n")
        except OSError:
            continue
        top = path.split("/", 1)[0] if "/" in path else ""
        by_top[top] = by_top.get(top, 0) + lines
        total += lines
        if stop_after is not None and total > stop_after:
            return Size(total, by_top, large, False)
    return Size(total, by_top, large, True)
