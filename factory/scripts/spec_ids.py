"""Checks that every acceptance point in the spec files is tied to a test.

A test names a point with a comment or name containing `spec: M-1` (or `spec: M-1, M-2`).
A point marked (manual) needs no test. Run on its own with `--root .`; exits 2 on problems.
"""
from __future__ import annotations

import argparse
import itertools
import re
import subprocess
import sys
from collections.abc import Sequence
from fnmatch import fnmatch
from pathlib import Path

from spec_format import SpecFile, load_specs

TEST_FILE_GLOBS = ("**/test_*.py", "**/*_test.py", "**/*.test.ts", "**/*.test.tsx",
                   "**/*.spec.ts", "**/tests/**/*")
TAG = re.compile(r"spec:\s*((?:[A-Z][A-Z0-9]{0,9}-[0-9]{1,4})"
                 r"(?:\s*,\s*[A-Z][A-Z0-9]{0,9}-[0-9]{1,4})*)")


def _is_test_file(name: str) -> bool:
    for glob in TEST_FILE_GLOBS:
        parts = glob.split("**/")
        # each `**/` stands for no folder or any folders
        for fill in itertools.product(("", "*/"), repeat=len(parts) - 1):
            pattern = parts[0] + "".join(f + p for f, p in zip(fill, parts[1:], strict=True))
            if fnmatch(name, pattern):
                return True
    return False


def test_tags(root: Path, files: Sequence[str]) -> dict[str, list[str]]:
    """Maps each spec id named in a test file to the `path:line` places that name it."""
    tags: dict[str, list[str]] = {}
    for name in files:
        if not _is_test_file(name) or not (root / name).is_file():
            continue
        text = (root / name).read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), start=1):
            for found in TAG.finditer(line):
                for spec_id in re.split(r"\s*,\s*", found.group(1)):
                    tags.setdefault(spec_id, []).append(f"{name}:{number}")
    return tags


def problems(specs: list[SpecFile], tags: dict[str, list[str]]) -> list[str]:
    out: list[str] = []
    first_seen: dict[str, str] = {}
    for spec in specs:
        out += [f"{spec.path}:{n}: this point has no id (form: `- [ ] AREA-1: text`)"
                for n in spec.loose]
        for point in spec.points:
            place = f"{point.file}:{point.line}"
            if point.id in first_seen:
                out.append(f"{place}: {point.id} is also used in {first_seen[point.id]}")
                continue
            first_seen[point.id] = place
            if not point.manual and point.id not in tags:
                out.append(f"{place}: {point.id} has no test that names it "
                           f"(add `spec: {point.id}` to a test, or mark it (manual))")
    for spec_id, places in tags.items():
        if spec_id not in first_seen:
            out += [f"{place}: names {spec_id}, which no spec has" for place in places]
    return sorted(out)


def tracked_outside_factory(root: Path) -> list[str]:
    """Every tracked file not under factory/: the starter's own tooling tests hold literal
    `spec: M-1` strings that must never count. No git repository: no files."""
    try:
        listed = subprocess.run(["git", "-C", str(root), "ls-files"], capture_output=True,
                                text=True, check=True).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        return []
    return [name for name in listed if not name.startswith("factory/")]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="the repository to check (default: here)")
    parser.add_argument("--spec-dir", default="docs/specs", help="folder of the spec files")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    tags = test_tags(root, tracked_outside_factory(root))
    found = problems(load_specs(root, args.spec_dir), tags)
    if found:
        print("\n".join(found), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
