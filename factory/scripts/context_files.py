"""A map and small folder context files for a large repository (plan 7d; `make context-files`).

  context_files.py [--repo <folder>] [--dry-run]

It adds a map block to the top `AGENTS.md` (one row per tracked top folder, each to be filled
in by a person) when the file has no map, and a short `AGENTS.md` in each folder of a gate part
(or, with no parts, in each top folder of at least FOLDER_MIN_LINES lines of source) that has
none. It writes only new files and the one map block, never changes a byte it did not add, and
never commits. It never writes through a symlink, outside the repository, or into `.git`. See
docs/guides/large-code-bases.md.
"""
from __future__ import annotations

import argparse
import os
import secrets
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

import gate_parts
import install_record
import marked_blocks
import source_size
from check import read_config

MAP_BEGIN = ("<!-- factory map: begin. A person fills this in; written once, never changed by "
             "factory/install -->")
MAP_END = "<!-- factory map: end -->"
FILL = "<fill in"
FOLDER_MIN_LINES = 10_000
AGENTS = "AGENTS.md"
CLAUDE = "CLAUDE.md"
MAP_HEADING = "## Map"
ROW_TEXT = f"{FILL}: what it really is, and where its name misleads>"
STEPS = ("lint", "typecheck", "test")
# The factory's own folders: in the map with a fixed row, and never given a context file.
CONTROL = ("factory", ".github", ".githooks", ".factory", ".claude")
CONTROL_ROW = "Control folder: CI, hooks, tool settings or the factory itself. Not product code"
# A folder name with one of these would break the table or add lines to AGENTS.md.
BAD_NAME = ("|", "`", "\n", "\r")


class NotARepository(Exception):
    """The folder is not a git work tree."""


class Refused(Exception):
    """A write that would leave the repository, follow a symlink, or touch .git."""


@dataclass(frozen=True)
class Change:
    path: str                          # from the top of the repository
    kind: Literal["map", "folder"]
    text: str                          # the whole new file


def tracked_files(repo: Path) -> list[str]:
    done = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"], capture_output=True,
                          check=False)
    if done.returncode != 0:
        raise NotARepository(f"{repo} is not a git work tree")
    return [name for name in done.stdout.decode(errors="replace").split("\0") if name]


def _tops(tracked: Sequence[str]) -> set[str]:
    return {path.split("/", 1)[0] for path in tracked
            if "/" in path and not source_size.skipped(path.split("/", 1)[0])}


def top_folders(tracked: Sequence[str]) -> list[str]:
    """The tracked top folders, outside vendored and built folders, sorted. A name that would
    break the map's table is left out."""
    return sorted(name for name in _tops(tracked) if not any(c in name for c in BAD_NAME))


def odd_folders(tracked: Sequence[str]) -> list[str]:
    return sorted(name for name in _tops(tracked) if any(c in name for c in BAD_NAME))


def map_text(text: str) -> str | None:
    """The map of an AGENTS.md text (between the markers, or from `## Map` to the next
    heading of that level), or None when it has none."""
    lines = text.splitlines()
    if MAP_BEGIN in lines and MAP_END in lines:
        start, end = lines.index(MAP_BEGIN), lines.index(MAP_END)
        return "\n".join(lines[start + 1:end]) if start < end else None
    if MAP_HEADING not in lines:
        return None
    start = lines.index(MAP_HEADING)
    end = next((number for number in range(start + 1, len(lines))
                if lines[number].startswith("## ") or lines[number].startswith("# ")),
               len(lines))
    return "\n".join(lines[start:end])


def missing_folders(text: str, folders: Sequence[str]) -> list[str]:
    """The folders the map does not name as `name/`."""
    return [name for name in folders if f"`{name}/`" not in text]


def map_block(folders: Sequence[str], newline: str = "\n") -> str:
    rows = [f"| `{name}/` | {CONTROL_ROW if name in CONTROL else ROW_TEXT} |"
            for name in folders]
    return newline.join([MAP_BEGIN, MAP_HEADING, "", "| Folder | What it is |", "|---|---|",
                         *rows, MAP_END]) + newline


def _newline(text: str) -> str:
    first = text.find("\n")
    return "\r\n" if first > 0 and text[first - 1] == "\r" else "\n"


def with_map(text: str, block: str) -> str:
    """`text` with `block` after its first line outside every factory block: after the
    factory block's end line when the file starts with that block, else after the first line.
    Build the block with `map_block(folders, _newline(text))`. Every other character stays as
    it was. Raises marked_blocks.MarkerError when the factory block is broken."""
    begin, end = marked_blocks.STYLES["md"]
    marked_blocks.block_of(text, "md")           # raises on broken markers
    lines = text.split("\n")                     # only \n ends a line here, as in git
    at = 1
    if lines[0].rstrip("\r") == begin:
        at = next(number for number, line in enumerate(lines) if line.rstrip("\r") == end) + 1
    newline = _newline(text)
    head = "\n".join(lines[:at])
    rest = "\n".join(lines[at:])
    if at == len(lines):                         # the file ends inside this line: no newline
        head, rest = head + newline, ""
    else:
        head += "\n"
    return head + newline + block + rest


def folder_text(folder: str, part: gate_parts.Part | None) -> str:
    build = ([f"- {step}: `{part.commands[step]}`" for step in STEPS
              if part.commands.get(step)] if part else [])
    if not build:
        build = [f"{FILL}: the commands that build and test only this folder>"]
    return "\n".join([
        f"# Rules for {folder}", "",
        "These rules add to the `AGENTS.md` at the top of the repository. Keep this file short: "
        "only what a model cannot find by itself in a few seconds. A person writes it; cut "
        "what a model drafted.", "",
        "## What this folder is", "",
        f"{FILL}: one or two lines>", "",
        "## Build and test only this part", "",
        *build, "",
        "## Traps", "",
        f"{FILL}: what goes wrong here, and what not to touch>"]) + "\n"


def unsafe(repo: Path, rel: str) -> str | None:
    """Why `rel` may not be written, or None. No part may be `.git` or a symlink (a link may
    lead outside the repository), and the folder it lands in must be inside the repository."""
    parts = rel.split("/")
    if ".git" in parts or "" in parts or "." in parts or ".." in parts:
        return "it is inside .git, or not a plain path"
    path = repo
    for part in parts:
        path = path / part
        if path.is_symlink():
            return (f"{path.relative_to(repo).as_posix()} is a symlink, which may lead outside "
                    "the repository")
    root = repo.resolve()
    real = (repo / rel).parent.resolve()
    if real != root and root not in real.parents:
        return "it is outside the repository"
    return None


def _not_written(rel: str, why: str) -> str:
    return f"advice: {rel} is not written: {why}"


def part_folders(repo: Path) -> tuple[list[tuple[str, gate_parts.Part | None]], list[str]]:
    """The folders of the gate parts that exist, with their part, and advice lines."""
    config_file = repo / ".factory" / "config.env"
    config = read_config(config_file) if config_file.is_file() else {}
    try:
        parts = gate_parts.read_parts(config, repo, ())
    except gate_parts.PartsError as error:
        return [], [f"advice: the gate parts are not read: {error}"]
    found: list[tuple[str, gate_parts.Part | None]] = []
    for part in parts:
        for entry in part.paths:
            if (entry.split("/", 1)[0] not in CONTROL and not source_size.skipped(entry)
                    and (repo / entry).is_dir()):
                found.append((entry, part))
    return found, []


def _agents_text(repo: Path, current: str | None) -> str | None:
    """The top AGENTS.md text to start from, or None when there is none. Raises Refused, with
    the advice line, when the file may not be changed."""
    if current is not None:
        return current
    path = repo / AGENTS
    why = unsafe(repo, AGENTS)
    if why:
        raise Refused(_not_written(AGENTS, why))
    if not os.path.lexists(path):
        return None
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise Refused(f"advice: {AGENTS} is not UTF-8 text, so the map is not added: add it "
                      "by hand") from None
    except OSError as error:
        raise Refused(_not_written(AGENTS, f"it cannot be read ({error.strerror})")) from None


def _map_change(repo: Path, folders: Sequence[str],
                current: str | None) -> tuple[list[Change], list[str]]:
    try:
        text = _agents_text(repo, current)
    except Refused as refused:
        return [], [str(refused)]
    if text is None:
        return [Change(AGENTS, "map", f"# Rules for agents\n\n{map_block(folders)}")], []
    found = map_text(text)
    if found is not None:
        return [], [f"advice: the map in {AGENTS} does not name `{name}/`"
                    for name in missing_folders(found, folders)]
    try:
        return [Change(AGENTS, "map", with_map(text, map_block(folders, _newline(text))))], []
    except marked_blocks.MarkerError as error:
        return [], [f"advice: the factory block of {AGENTS} is broken ({error}), so the map "
                    "is not added"]


def _claude_advice(repo: Path) -> list[str]:
    path = repo / CLAUDE
    if path.is_symlink() or not path.is_file():
        return []
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return []
    if "@AGENTS.md" in text:
        return []
    return [f"advice: {CLAUDE} does not import @AGENTS.md, so Claude Code will not read the map"]


def chosen_folders(repo: Path, tracked: Sequence[str]
                   ) -> tuple[list[tuple[str, gate_parts.Part | None]], list[str]]:
    """The folders that get a context file, with their part, and advice lines: the folders of
    the gate parts, or, with no parts, each top folder of FOLDER_MIN_LINES lines of source."""
    chosen, notes = part_folders(repo)
    if not chosen and not notes:
        size = source_size.count(repo, tracked)
        chosen = [(name, cast(gate_parts.Part | None, None)) for name in top_folders(tracked)
                  if size.by_top.get(name, 0) >= FOLDER_MIN_LINES and name not in CONTROL]
    return chosen, notes


Chosen = tuple[list[tuple[str, gate_parts.Part | None]], list[str]]


def plan(repo: Path, current: str | None = None, tracked: Sequence[str] | None = None,
         chosen_now: Chosen | None = None) -> tuple[list[Change], list[str]]:
    """The changes and the advice lines. `current` is the AGENTS.md text to start from; by
    default the file on disk. `tracked` is git's list of files, and `chosen_now` what
    `chosen_folders` gave, when the caller has them."""
    tracked = tracked_files(repo) if tracked is None else tracked
    folders = top_folders(tracked)
    changes, advice = _map_change(repo, folders, current)
    advice += [f"advice: top folder {name!r} is left out of the map: its name holds |, ` or a "
               "line break" for name in odd_folders(tracked)]
    advice += _claude_advice(repo)
    chosen, notes = chosen_folders(repo, tracked) if chosen_now is None else chosen_now
    advice += notes
    seen: set[str] = set()
    for folder, part in chosen:
        folder = folder.rstrip("/")
        path = f"{folder}/{AGENTS}"
        if path in seen:
            continue
        seen.add(path)
        why = unsafe(repo, path)
        if why:
            advice.append(_not_written(path, why))
        elif os.path.lexists(repo / path):
            continue
        elif os.path.lexists(repo / folder / CLAUDE):
            advice.append(f"advice: {folder}/{CLAUDE} is there, so no {path} is made: the two "
                          "would say different things to different tools")
        else:
            changes.append(Change(path, "folder", folder_text(folder, part)))
    return changes, advice


def apply(repo: Path, changes: Sequence[Change]) -> None:
    """Write the files of the changes. Commits nothing. Raises Refused, before writing
    anything, for a path that leaves the repository, follows a symlink or touches .git, or
    for a folder file that is already there."""
    for change in changes:
        why = unsafe(repo, change.path)
        if why:
            raise Refused(_not_written(change.path, why))
        if change.kind == "folder" and os.path.lexists(repo / change.path):
            raise Refused(_not_written(change.path, "it is already there"))
    for change in changes:
        path = repo / change.path
        path.parent.mkdir(parents=True, exist_ok=True)
        data = change.text.encode("utf-8")
        if change.kind == "folder":
            with path.open("xb") as handle:      # never through a link made since
                handle.write(data)
        else:                                    # never through a link made since
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
            try:
                handle = os.open(path, flags, 0o644)
            except OSError as error:
                why = "it is a symlink" if path.is_symlink() else "it cannot be opened"
                raise Refused(_not_written(change.path, f"{why} ({error.strerror})")) from None
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)


MAP_KEY = f"{AGENTS}#map"


def record_key(change: Change) -> str:
    """The key of a change in the installer's record: the map is a block of AGENTS.md."""
    return MAP_KEY if change.kind == "map" else change.path


def record_hash(change: Change) -> str:
    """The hash the installer records: the map's own text, or the whole folder file."""
    text = (map_text(change.text) or "") if change.kind == "map" else change.text
    return install_record.sha256(text.encode("utf-8", errors="surrogateescape"))


def record_seeds(repo: Path, changes: Sequence[Change]) -> list[str]:
    """In a repository the installer set up (`.factory/installed.json`), record what was
    written as seeds, as the installer does, so it never writes them again once a person
    deletes them. Gives advice lines; a record that cannot be read is left as it is."""
    try:
        old = install_record.load(repo)
    except install_record.RecordError as error:
        return [f"advice: the files are not recorded in {install_record.RECORD}: {error}"]
    if old is None or not changes:
        return []
    files = dict(old.files)
    for change in changes:
        key = record_key(change)
        try:
            install_record.check_key(repo, key)
        except install_record.RecordError:
            continue
        files.setdefault(key, install_record.Entry("seed", record_hash(change)))
    if files == dict(old.files):
        return []
    record = install_record.Record(old.version, old.tools, old.owner, files, old.new_files,
                                   old.starter_commit)
    path = repo / install_record.RECORD
    # As factory/install writes it: a new file in the same folder, renamed over the record, so
    # a run cut off midway never leaves half a record.
    temp = path.parent / f".{path.name}.context-{secrets.token_hex(8)}.tmp"
    try:
        handle = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(install_record.dump(record))
            os.chmod(temp, 0o644)
            os.replace(temp, path)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    except OSError as error:
        return [f"advice: the files are not recorded in {install_record.RECORD} "
                f"({error.strerror})"]
    return []


def describe(change: Change, folders: int) -> str:
    if change.kind == "folder":
        return f"create {change.path}"
    count = f"{folders} folder{'' if folders == 1 else 's'}"
    if change.text.startswith("# Rules for agents\n\n" + MAP_BEGIN):
        return f"create {AGENTS} with the map ({count})"
    return f"insert the map into {AGENTS} ({count})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="the repository (default: this folder)")
    parser.add_argument("--dry-run", action="store_true", help="say what would change")
    args = parser.parse_args(argv)
    repo = Path(args.repo).resolve()
    try:
        tracked = tracked_files(repo)
        changes, advice = plan(repo, tracked=tracked)
    except NotARepository as error:
        print(error, file=sys.stderr)
        return 2
    folders = len(top_folders(tracked))
    for change in changes:
        print(("would " if args.dry_run else "") + describe(change, folders))
    for line in advice:
        print(line)
    if not changes and not advice:
        print("nothing to do")
    if not args.dry_run:
        try:
            apply(repo, changes)
        except Refused as refused:
            print(refused, file=sys.stderr)
            return 2
        for line in record_seeds(repo, changes):
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
