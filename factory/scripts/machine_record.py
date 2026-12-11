"""What the installer did on this machine: .factory/machine.json.

Git ignores the file. It holds setup keys, tool names, commands of the tool list and file names
of this repository. It never holds an address, a model name or a key: nothing here takes one.
"""
from __future__ import annotations

import dataclasses
import json
import os
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from shell_path import START_FILES

FILE = ".factory/machine.json"
VERSION = 1


class RecordError(Exception):
    """The record is there but cannot be used. The text never holds a part of the file."""


@dataclass(frozen=True)
class Program:
    name: str               # the tool's name in factory/tools.yaml
    command: str            # the command the installer ran
    sudo: bool = False      # a system package: never removed by the uninstall, only named


@dataclass(frozen=True)
class Record:
    setups: tuple[str, ...] = ()
    programs: tuple[Program, ...] = ()
    files: tuple[str, ...] = ()         # from the top of the repository, in the order written
    hooks_known: bool = False           # was the git hooks setting read before it was changed?
    hooks_before: str | None = None     # its value then. None: it was not set
    # The start files in the home folder where set-up added its PATH line (#432): names from
    # shell_path.START_FILES only. Only a run that added the line records it (review S1).
    start_files: tuple[str, ...] = ()
    created_start_files: tuple[str, ...] = ()   # of those, the ones set-up made (review S3)

    def with_setup(self, key: str) -> Record:
        if key in self.setups:
            return self
        return dataclasses.replace(self, setups=(*self.setups, key))

    def with_program(self, program: Program) -> Record:
        if any(old.name == program.name for old in self.programs):
            return self
        return dataclasses.replace(self, programs=(*self.programs, program))

    def with_files(self, names: Iterable[str]) -> Record:
        new = [name for name in dict.fromkeys(names) if name not in self.files]
        return dataclasses.replace(self, files=(*self.files, *new)) if new else self

    def with_start_file(self, name: str, created: bool = False) -> Record:
        record = self
        if name not in record.start_files:
            record = dataclasses.replace(record, start_files=(*record.start_files, name))
        if created and name not in record.created_start_files:
            record = dataclasses.replace(
                record, created_start_files=(*record.created_start_files, name))
        return record

    def with_hooks(self, before: str | None) -> Record:
        """Keeps the first value it is given: a second run sees the installer's own value."""
        if self.hooks_known:
            return self
        return dataclasses.replace(self, hooks_known=True, hooks_before=before)


def to_text(record: Record) -> str:
    data: dict[str, object] = {
        "version": VERSION,
        "setups": list(record.setups),
        "programs": [dataclasses.asdict(program) for program in record.programs],
        "files": list(record.files),
        "git_hooks": {"known": record.hooks_known, "before": record.hooks_before},
    }
    if record.start_files:      # only then: an installer before #432 still reads the record
        data["start_files"] = [{"name": name, "created": name in record.created_start_files}
                               for name in record.start_files]
    return json.dumps(data, indent=2) + "\n"


def _plain(text: str) -> bool:
    """No new line and no terminal code: these names are printed, and one is given to git."""
    return text.isprintable()


def _texts(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) and item and _plain(item)
                                              for item in value):
        raise RecordError(f"{FILE}: {what} must be a list of names")
    return tuple(value)


def _file_names(value: object) -> tuple[str, ...]:
    names = _texts(value, "files")
    for name in names:
        parts = Path(name).parts
        if os.path.isabs(name) or ".." in parts:
            raise RecordError(f"{FILE}: a file name is not inside this repository")
        if os.path.normpath(name) != name:
            # `a/./b` and `a//b` name the file `a/b`, but git would not know them by that name.
            raise RecordError(f"{FILE}: a file name is not in its plain form")
    return names


def _programs(value: object) -> tuple[Program, ...]:
    if not isinstance(value, list):
        raise RecordError(f"{FILE}: programs must be a list")
    found = []
    for item in value:
        if (not isinstance(item, dict) or set(item) != {"name", "command", "sudo"}
                or not isinstance(item["name"], str) or not isinstance(item["command"], str)
                or not _plain(item["name"])
                or not isinstance(item["sudo"], bool)):
            raise RecordError(f"{FILE}: a program needs a name, a command and sudo: true or false")
        found.append(Program(item["name"], item["command"], item["sudo"]))
    return tuple(found)


def _start_files(value: object) -> dict[str, tuple[str, ...]]:
    """start_files: [{"name": <one of START_FILES>, "created": true or false}, ...]."""
    if not isinstance(value, list) or not all(
            isinstance(item, dict) and set(item) == {"name", "created"}
            and isinstance(item["name"], str) and item["name"] in START_FILES
            and isinstance(item["created"], bool) for item in value):
        raise RecordError(f"{FILE}: start_files may name only "
                          + ", ".join(f"~/{name}" for name in START_FILES)
                          + ", each with created: true or false")
    names = tuple(dict.fromkeys(item["name"] for item in value))
    made = tuple(dict.fromkeys(item["name"] for item in value if item["created"]))
    return {"start_files": names, "created_start_files": made}


def from_text(text: str) -> Record:
    try:
        data = json.loads(text)
    except ValueError as error:
        raise RecordError(f"{FILE} is not valid JSON") from error
    if not isinstance(data, dict):
        raise RecordError(f"{FILE} must hold named values")
    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise RecordError(f"{FILE} has no version number")
    if version != VERSION:
        raise RecordError(f"{FILE} is of version {version}; this installer reads version "
                          f"{VERSION}")
    if set(data) - {"start_files"} != {"version", "setups", "programs", "files", "git_hooks"}:
        raise RecordError(f"{FILE} does not hold the five parts of a record")
    hooks = data["git_hooks"]
    if (not isinstance(hooks, dict) or set(hooks) != {"known", "before"}
            or not isinstance(hooks["known"], bool)
            or not (hooks["before"] is None
                    or (isinstance(hooks["before"], str) and _plain(hooks["before"])))):
        raise RecordError(f"{FILE}: git_hooks must hold known and before")
    return Record(setups=_texts(data["setups"], "setups"), programs=_programs(data["programs"]),
                  files=_file_names(data["files"]), hooks_known=hooks["known"],
                  hooks_before=hooks["before"],
                  **_start_files(data.get("start_files", [])))


def load(root: Path) -> Record | None:
    """The record, or None when there is none. RecordError when it is there and cannot be used."""
    path = root / FILE
    if not path.exists():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise RecordError(f"{FILE} cannot be read") from error
    return from_text(text)


def save(root: Path, record: Record) -> bool:
    """Write the record. False when the file already says the same: then it is not touched.

    The text goes to a second file first and is then moved into place, so a run that is cut
    off never leaves half a record.
    """
    path = root / FILE
    text = to_text(record)
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except (OSError, ValueError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    # A draft with a new name each time, made by this call: a link planted at a name known
    # beforehand could send the text to another file.
    handle, draft = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".new")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(draft, path)
    except BaseException:
        Path(draft).unlink(missing_ok=True)
        raise
    return True


def remove(root: Path) -> None:
    (root / FILE).unlink(missing_ok=True)
