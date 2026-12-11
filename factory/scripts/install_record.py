"""The record of what `factory/install` placed in a repository: `.factory/installed.json`.

Every file it writes is listed with the hash of what it wrote: a copied or generated file, a
marked block in a shared file (the hash of the block's text only), or a seed file (written
once; its hash is never compared). The record has no time stamp, so a second run that
changes nothing leaves it byte for byte the same.

The record is trusted for ownership: a hash in it tells the installer which file it may
replace. Every path in it is checked before anything is done with it.
"""
from __future__ import annotations

import hashlib
import json
import posixpath
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Literal

RECORD = ".factory/installed.json"
KINDS = ("copied", "generated", "block", "seed")
Kind = Literal["copied", "generated", "block", "seed"]


class RecordError(Exception):
    """The record cannot be read, or a path in it points outside the repository."""


@dataclass(frozen=True)
class Entry:
    kind: Kind
    sha256: str


@dataclass(frozen=True)
class Record:
    version: str
    tools: tuple[str, ...]
    owner: str
    files: Mapping[str, Entry] = field(default_factory=dict)
    new_files: Mapping[str, str] = field(default_factory=dict)
    # The starter commit the files came from: the version number alone does not pin the
    # content. Empty in a record of an earlier installer.
    starter_commit: str = ""


COMMIT = re.compile(r"[0-9a-f]{40}")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_part(key: str) -> str:
    """The path of a record key. A key may name a block of a file: `AGENTS.md#map`."""
    return key.split("#", 1)[0]


def check_key(target: Path, key: str) -> None:
    """A key must be a plain relative path inside the target: no `..`, no backslash."""
    path, sep, block = key.partition("#")
    # The part after `#` names a block, never a path: a plain word, nothing else.
    if sep and (not re.fullmatch(r"[A-Za-z0-9_.-]+", block) or block in (".", "..")):
        raise RecordError(f"{RECORD}: the key {key!r} names no plain block after '#'")
    pure = PurePosixPath(path)
    if (not path or "\\" in key or pure.is_absolute() or ".." in pure.parts
            or path.startswith("~") or "\0" in key):
        raise RecordError(f"{RECORD}: the path {key!r} is not a path inside the repository")
    # Read as text, never through the disk: a link on the way is the link check's business,
    # and it is checked before anything is read or written there.
    normal = posixpath.normpath(path)
    if normal == "." or normal.startswith("../") or normal == "..":
        raise RecordError(f"{RECORD}: the path {key!r} leads outside the repository")
    # One spelling per path: `a//b`, `./a`, `a/` or `a/.` would name a wanted file a second
    # way, and an upgrade would remove it as "dropped".
    if normal != path or "//" in path or path.endswith("/"):
        raise RecordError(f"{RECORD}: the path {key!r} is not in normal form")
    # Git's own folders (any .git, nested too) are never the installer's: nothing there is
    # replaced or removed.
    if any(part.lower() == ".git" for part in pure.parts):
        raise RecordError(f"{RECORD}: the path {key!r} is under .git, which is git's own")


def load(target: Path) -> Record | None:
    """The record of `target`, or None when there is none."""
    path = target / RECORD
    if path.is_symlink():
        raise RecordError(f"{RECORD} is a link; the installer does not read through links")
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        version = data["version"]
        tools = tuple(data["tools"])
        owner = data.get("owner", "")
        files = {str(key): Entry(value["kind"], value["sha256"])
                 for key, value in data["files"].items()}
        new_files = {str(key): str(value) for key, value in data.get("new_files", {}).items()}
        commit = data.get("starter_commit", "")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise RecordError(f"{RECORD} cannot be read: {error}") from None
    if not isinstance(version, str) or not all(isinstance(tool, str) for tool in tools):
        raise RecordError(f"{RECORD} cannot be read: version and tools must be text")
    if not isinstance(owner, str):
        raise RecordError(f"{RECORD} cannot be read: owner must be text")
    if not isinstance(commit, str) or (commit and not COMMIT.fullmatch(commit)):
        raise RecordError(f"{RECORD} cannot be read: starter_commit must be a full commit ID")
    for key, entry in files.items():
        if entry.kind not in KINDS or not isinstance(entry.sha256, str):
            raise RecordError(f"{RECORD}: the entry {key!r} has an unknown kind or hash")
    for key in (*files, *new_files):
        check_key(target, key)
    return Record(version, tools, owner, files, new_files, commit)


def dump(record: Record) -> str:
    data = {
        "version": record.version,
        "tools": list(record.tools),
        "owner": record.owner,
        "files": {key: {"kind": entry.kind, "sha256": entry.sha256}
                  for key, entry in sorted(record.files.items())},
        "new_files": dict(sorted(record.new_files.items())),
    }
    if record.starter_commit:
        data["starter_commit"] = record.starter_commit
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def leftover_new(target: Path) -> list[str]:
    """Each `<path>.new` the installer wrote that is still there: a conflict nobody settled.
    Nothing when there is no record, or it cannot be read (the installer says why)."""
    try:
        record = load(target)
    except RecordError:
        return []
    if record is None:
        return []
    return sorted(path for path in record.new_files
                  if (target / path).is_file() and not (target / path).is_symlink())
