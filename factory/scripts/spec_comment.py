"""The spec part of an approved spec comment, and its comparison with the spec files (issue #347).

The comment holds `## Spec changes`: one `### <path>` heading per spec file with the whole `## `
sections that change (or, after `### <path> (new file)`, the whole file), or one line
`No spec change: <reason>`. Run by the gate's spec_match step, so standard library only.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field

from spec_format import normal, parse_spec

HEADING = "## Spec changes"
_FILE = re.compile(r"### (\S+\.md)( \(new file\))?")
_NO_CHANGE = re.compile(r"No spec change:(.*)")


class CommentError(ValueError):
    pass


@dataclass
class FileChange:
    path: str
    new: bool
    text: str


@dataclass
class SpecChanges:
    files: list[FileChange] = field(default_factory=list)
    no_change: str | None = None


def parse_comment(body: str) -> SpecChanges:
    lines = body.replace("\r\n", "\n").split("\n")
    try:
        start = next(i for i, line in enumerate(lines) if line.rstrip() == HEADING)
    except StopIteration:
        raise CommentError(f"the approved spec comment has no `{HEADING}` section") from None
    changes = SpecChanges()
    current: tuple[str, bool, list[str]] | None = None
    found: list[tuple[str, bool, list[str]]] = []
    for line in lines[start + 1:]:
        heading = _FILE.fullmatch(line.rstrip())
        if heading:
            current = (heading.group(1), bool(heading.group(2)), [])
            found.append(current)
        elif current is not None:
            current[2].append(line)
        elif no_change := _NO_CHANGE.fullmatch(line.strip()):
            reason = no_change.group(1).strip()
            if not reason:
                raise CommentError("`No spec change:` needs a reason after the colon")
            changes.no_change = reason
    changes.files = [FileChange(path, new, "\n".join(text).strip("\n") + "\n")
                     for path, new, text in found]
    if not changes.files and changes.no_change is None:
        raise CommentError(f"`{HEADING}` lists no spec file and has no "
                           "`No spec change: <reason>` line")
    return changes


def _preamble(text: str) -> str:
    """What comes before the first `## ` heading (title, intro), normalised."""
    kept: list[str] = []
    for line in normal(text).split("\n"):
        if line.startswith("## "):
            break
        kept.append(line)
    return normal("\n".join(kept))


def mismatches(changes: SpecChanges, base: Mapping[str, str], head: Mapping[str, str]) -> list[str]:
    found: list[str] = []
    listed = {change.path for change in changes.files}
    for path, text in head.items():
        counts = Counter(line for line in normal(text).split("\n") if line.startswith("## "))
        found += [f"{path}: heading `{h}` appears twice" for h, n in counts.items() if n > 1]
    for change in changes.files:
        if change.path not in head:
            if change.path in base:
                found.append(f"{change.path}: deleted, but the approved spec gives its text")
            else:
                found.append(f"{change.path}: listed in the approved spec, but the file is missing")
            continue
        if change.new:
            if normal(head[change.path]) != normal(change.text):
                found.append(f"{change.path}: new file is not the approved text")
            continue
        have = parse_spec(head[change.path], change.path).sections
        before = parse_spec(base.get(change.path, ""), change.path).sections
        approved = parse_spec(change.text, change.path).sections
        if _preamble(head[change.path]) != _preamble(base.get(change.path, "")):
            found.append(f"{change.path}: the text before the first section is not the "
                         "approved text")
        for heading, text in approved.items():
            if normal(have.get(heading, "")) != normal(text):
                found.append(f"{change.path}: section `{heading}` is not the approved text")
        for heading, text in have.items():
            if heading not in approved and normal(text) != normal(before.get(heading, "")):
                found.append(f"{change.path}: section `{heading}` changed, but the approved spec "
                             "does not list it")
        found += [f"{change.path}: section `{h}` removed, but the approved spec does not list it"
                  for h in before if h not in have and h not in approved]
    found += [f"{path}: deleted, but the approved spec does not list it"
              for path in base if path not in head and path not in listed]
    for path, text in head.items():
        if path not in listed and normal(text) != normal(base.get(path, "")):
            found.append(f"{path}: changed, but the approved spec does not list it")
    return found
