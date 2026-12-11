"""Reads a spec file: its `## ` sections and its acceptance points.

A point is a line `- [ ] <ID>: <text>` or `- [ ] <ID> (manual): <text>` (a ticked box counts
the same) under the heading `## Acceptance points`. Run by the spec checks and the judge job,
so it uses the standard library only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

ID = re.compile(r"[A-Z][A-Z0-9]{0,9}-[0-9]{1,4}")
POINTS_HEADING = "## Acceptance points"
_BOX = re.compile(r"- \[[ xX]\]")
_POINT = re.compile(rf"- \[[ xX]\] ({ID.pattern})( \(manual\))?: (.*)")


@dataclass(frozen=True)
class Point:
    id: str
    text: str
    manual: bool
    file: str
    line: int


@dataclass
class SpecFile:
    path: str
    sections: dict[str, str]
    points: list[Point]
    loose: list[int]


def normal(text: str) -> str:
    """Same text with every line break that str.splitlines() knows turned into LF, no trailing
    spaces and exactly one final newline."""
    lines = [line.rstrip(" \t") for line in text.splitlines()]
    return "\n".join(lines).rstrip("\n") + "\n"


def parse_spec(text: str, path: str) -> SpecFile:
    sections: dict[str, str] = {}
    points: list[Point] = []
    loose: list[int] = []
    heading = None
    for number, line in enumerate(normal(text).split("\n")[:-1], start=1):
        if line.startswith("## "):
            heading = line
            sections[heading] = ""
        if heading is not None:
            sections[heading] += line + "\n"
        if heading != POINTS_HEADING or not _BOX.match(line):
            continue
        found = _POINT.fullmatch(line)
        if found:
            points.append(Point(found.group(1), found.group(3), bool(found.group(2)), path, number))
        else:
            loose.append(number)
    return SpecFile(path, sections, points, loose)


def load_specs(root: Path, spec_dir: str) -> list[SpecFile]:
    files = sorted(p for p in (root / spec_dir).rglob("*.md") if p.name != "README.md")
    return [parse_spec(p.read_text("utf-8"), p.relative_to(root).as_posix()) for p in files]
