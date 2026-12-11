"""Warns about long source files and fails on very long ones.

A file above 300 lines gets a warning. A file above 600 lines fails the check. Only the
source files of the product are read (backend and frontend), and not the generated client.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

import product_paths

WARN = 300
FAIL = 600
FOLDERS = ("backend", "frontend")
KINDS = (*product_paths.SOURCE_KINDS, ".css")
GENERATED = product_paths.GENERATED


def long_files(root: Path, names: Iterable[str]) -> tuple[list[tuple[str, int]],
                                                          list[tuple[str, int]]]:
    """The files to warn about and the files that fail, each with its number of lines.

    `names` are paths from the top of the repository. A name that is no longer a file is skipped.
    """
    warn: list[tuple[str, int]] = []
    fail: list[tuple[str, int]] = []
    for name in names:
        if (name in GENERATED or not name.lower().endswith(KINDS)
                or name.split("/", 1)[0] not in FOLDERS):
            continue
        path = root / name
        if path.is_symlink() or not path.is_file():
            continue
        lines = len(path.read_bytes().splitlines())
        if lines > FAIL:
            fail.append((name, lines))
        elif lines > WARN:
            warn.append((name, lines))
    return warn, fail


def tracked(root: Path) -> list[str]:
    """The files git tracks. Their content is read from the working tree."""
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("GIT_") or key == "GIT_INDEX_FILE"}
    done = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True,
                          check=True, env=env)
    return [os.fsdecode(raw) for raw in done.stdout.split(b"\0") if raw]


def report(root: Path) -> tuple[int, str]:
    """0 and the warnings, or 2 and the failures after the warnings."""
    warn, fail = long_files(root, tracked(root))
    lines = [f"warning: {name} has {count} lines (more than {WARN})" for name, count in warn]
    lines += [f"{name} has {count} lines (more than {FAIL}). Split it: one job per file."
              for name, count in fail]
    return (2 if fail else 0), "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="the repository to check (default: here)")
    args = parser.parse_args(argv)
    code, text = report(Path(args.root).resolve())
    if text:
        print(text, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
