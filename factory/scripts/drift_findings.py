"""findings.json: the one file the drift check's `read` job hands to its `publish` job (#347).

`read` (spec_review_read.py --whole-main) holds the model secrets and read rights only, and
writes it with dump(). `publish` (drift_publish.py) holds `issues: write` and trusts nothing in
it: load() refuses a file over 256 KB, an unknown or missing field, a wrong type, a path that
is not a plain docs path (it goes into an issue title and a hidden marker), a path given twice,
and text past its limit. Standard library only: the publish job runs it with plain python3.

    {"version": 1, "head": "<40 hex>", "checked": <files checked>,
     "files": [{"path": "docs/specs/m.md", "checker": "spec|docs", "state": "drift|too_large",
                "findings": [{"severity": "high|medium|low", "file": "...", "line": 0,
                              "issue": "...", "evidence": "..."}]}]}

A `drift` entry has 1 to MAX_FINDINGS findings; a `too_large` entry has none.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, cast

LIMIT_BYTES = 256 * 1024
MAX_FILES = 200
MAX_FINDINGS = 10
ISSUE_LIMIT = 500
EVIDENCE_LIMIT = 2000
FILE_LIMIT = 300
CHECKERS = ("spec", "docs")
STATES = ("drift", "too_large")
SEVERITIES = ("high", "medium", "low")
HEAD = re.compile(r"[0-9a-f]{40}")
# A path from the top of the repository: letters, digits, `.`, `_`, `-` and `/` only, so it
# cannot close the hidden marker, mention anyone or break a line; no `..` part, no `--`.
PATH = re.compile(r"(?!.*\.\./)(?!.*--)(?!.*//)[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}"
                  r"\.(md|rst|txt)")


class FindingsError(ValueError):
    """The file is not a findings file the publisher accepts."""


@dataclass(frozen=True)
class Finding:
    severity: str
    file: str
    line: int
    issue: str
    evidence: str


@dataclass(frozen=True)
class Entry:
    path: str
    checker: str
    state: str
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class Findings:
    version: int
    head: str
    checked: int
    files: tuple[Entry, ...]


def as_data(found: Findings) -> dict[str, Any]:
    return {"version": found.version, "head": found.head, "checked": found.checked,
            "files": [{"path": e.path, "checker": e.checker, "state": e.state,
                       "findings": [{"severity": f.severity, "file": f.file, "line": f.line,
                                     "issue": f.issue, "evidence": f.evidence}
                                    for f in e.findings]} for e in found.files]}


def dump(found: Findings) -> bytes:
    return json.dumps(as_data(found), ensure_ascii=True, indent=1).encode() + b"\n"


def _fail(why: str) -> FindingsError:
    return FindingsError(f"findings refused: {why}")


def _object(value: object, names: set[str], where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _fail(f"{where} is not an object")
    found = cast(dict[str, Any], value)
    if set(found) != names:
        extra, missing = sorted(set(found) - names), sorted(names - set(found))
        raise _fail(f"{where}: unknown fields {extra}, missing fields {missing}")
    return found


def _int(value: object, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 10**7:
        raise _fail(f"{where} is not a whole number of zero or more")
    return value


def _text(value: object, where: str, limit: int, pattern: re.Pattern[str] | None = None) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise _fail(f"{where} is not a string of at most {limit} characters")
    if pattern is not None and not pattern.fullmatch(value):
        raise _fail(f"{where} is not of the form {pattern.pattern}")
    return value


def _one_of(value: object, allowed: tuple[str, ...], where: str) -> str:
    if value not in allowed:
        raise _fail(f"{where} is not one of {list(allowed)}")
    return cast(str, value)


def _list(value: object, where: str, limit: int) -> list[object]:
    if not isinstance(value, list) or len(cast(list[object], value)) > limit:
        raise _fail(f"{where} is not a list of at most {limit}")
    return cast(list[object], value)


def _finding(value: object, where: str) -> Finding:
    found = _object(value, {"severity", "file", "line", "issue", "evidence"}, where)
    return Finding(severity=_one_of(found["severity"], SEVERITIES, f"{where}.severity"),
                   file=_text(found["file"], f"{where}.file", FILE_LIMIT),
                   line=_int(found["line"], f"{where}.line"),
                   issue=_text(found["issue"], f"{where}.issue", ISSUE_LIMIT),
                   evidence=_text(found["evidence"], f"{where}.evidence", EVIDENCE_LIMIT))


def _entry(value: object, where: str) -> Entry:
    found = _object(value, {"path", "checker", "state", "findings"}, where)
    state = _one_of(found["state"], STATES, f"{where}.state")
    items = _list(found["findings"], f"{where}.findings", MAX_FINDINGS)
    if state == "drift" and not items:
        raise _fail(f"{where}: drift with no finding")
    if state == "too_large" and items:
        raise _fail(f"{where}: too_large with findings")
    return Entry(path=_text(found["path"], f"{where}.path", 200, PATH),
                 checker=_one_of(found["checker"], CHECKERS, f"{where}.checker"), state=state,
                 findings=tuple(_finding(item, f"{where}.findings[{n}]")
                                for n, item in enumerate(items)))


def load(raw: bytes) -> Findings:
    if len(raw) > LIMIT_BYTES:
        raise _fail(f"{len(raw)} bytes, more than {LIMIT_BYTES}")
    try:
        data: object = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise _fail("not JSON") from None
    top = _object(data, {"version", "head", "checked", "files"}, "the file")
    if top["version"] != 1 or isinstance(top["version"], bool):
        raise _fail("version is not 1")
    files = tuple(_entry(item, f"files[{n}]")
                  for n, item in enumerate(_list(top["files"], "files", MAX_FILES)))
    paths = [entry.path for entry in files]
    if len(paths) != len(set(paths)):
        raise _fail("a path is given twice")
    return Findings(version=1, head=_text(top["head"], "head", 40, HEAD),
                    checked=_int(top["checked"], "checked"), files=files)
