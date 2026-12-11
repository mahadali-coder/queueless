"""Gate parts: a change runs only the parts of the repository it touches.

The settings file (.factory/config.env) can name parts, each with its own lint, type check
and test commands (docs/guides/the-gate.md, "Gate parts"):

    GATE_PARTS=core web
    PART_CORE_PATHS=core lib/shared
    PART_CORE_NEEDS=
    PART_CORE_TEST_CMD=go test ./core/...
    PART_WEB_NEEDS=core
    GATE_ALL_PATHS=go.mod go.sum

A change runs the parts whose PATHS it touches, plus every part that needs one of them. A
part that is not chosen is printed `not run`, never pass. With GATE_PARTS empty nothing here
is used, and the gate runs as it always did.

This module reads only the settings and git's list of changed files. It runs no command.
"""
from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

PART_STEPS = ("lint", "typecheck", "test")
# A change under one of these runs every part: the gate's own code and settings live there.
ALWAYS_ALL = (".factory", "factory", ".github", ".githooks", "Makefile", "GNUmakefile",
              "makefile")
COMMAND_KEYS = {"lint": "LINT_CMD", "typecheck": "TYPECHECK_CMD", "test": "TEST_CMD"}
SUFFIXES = ("PATHS", "NEEDS", *COMMAND_KEYS.values())
NAME = re.compile(r"[a-z][a-z0-9_]{0,30}")
GLOB_CHARS = set("*?[]{}")
TOUCHED = "the parts the change touches, and the parts that need them"
NO_BASE = "no base to compare to"


class PartsError(Exception):
    """A setting that would make a part silently never run. The text names the setting, and
    never a command's text."""


@dataclass(frozen=True)
class Part:
    name: str
    paths: tuple[str, ...]
    needs: tuple[str, ...]
    commands: Mapping[str, str]     # step -> command; "" when unset


@dataclass(frozen=True)
class Choice:
    run: tuple[str, ...]        # in GATE_PARTS order
    not_run: tuple[str, ...]    # in GATE_PARTS order
    reason: str
    outside: tuple[str, ...]    # changed (or tracked) files that are in no part


def key(name: str, suffix: str) -> str:
    return f"PART_{name.upper()}_{suffix}"


def _entries(setting: str, value: str) -> tuple[str, ...]:
    """The paths of one setting, each checked for its form. A trailing / is ignored."""
    found: list[str] = []
    for raw in value.split():
        entry = raw.rstrip("/")
        if not entry or entry == ".":
            raise PartsError(f"{setting}: '{raw}' names the whole repository; name folders or "
                             "files from the top")
        if raw.startswith("/"):
            raise PartsError(f"{setting}: '{raw}' starts with /; paths are from the top of the "
                             "repository")
        if ".." in entry.split("/") or "\\" in entry:
            raise PartsError(f"{setting}: '{raw}' leaves the repository or uses \\")
        if {"", "."} & set(entry.split("/")):
            # git never names a file a//b or a/./b, so such an entry could never match.
            raise PartsError(f"{setting}: '{raw}' has an empty or . part; use the plain path "
                             "from the top")
        if GLOB_CHARS & set(entry):
            raise PartsError(f"{setting}: '{raw}' is a pattern; name folders or files, "
                             "patterns are not read")
        found.append(entry)
    return tuple(found)


def all_paths(config: Mapping[str, str]) -> tuple[str, ...]:
    """GATE_ALL_PATHS: a change here runs every part. The entries need not exist."""
    return _entries("GATE_ALL_PATHS", config.get("GATE_ALL_PATHS", ""))


def _owner(setting: str) -> tuple[str, str] | None:
    """('a_b', 'TEST_CMD') for PART_A_B_TEST_CMD; None when no known suffix ends it."""
    for suffix in SUFFIXES:
        if setting.endswith("_" + suffix) and len(setting) > len("PART_") + len(suffix) + 1:
            return setting[len("PART_"):-len(suffix) - 1].lower(), suffix
    return None


def read_parts(config: Mapping[str, str], gate: Path,
               required: tuple[str, ...]) -> tuple[Part, ...]:
    """The parts of the settings, checked. () when GATE_PARTS is empty.

    `gate` is the gate's own tree (main in CI, this repository on a person's machine): a PATHS
    entry missing there stops the gate. One missing only in the change's tree does not
    (missing_in).
    """
    names = config.get("GATE_PARTS", "").split()
    if not names:
        return ()
    seen: list[str] = []
    for name in names:
        if not NAME.fullmatch(name):
            raise PartsError(f"GATE_PARTS: '{name}' is not a part name: lower-case letters, "
                             "digits and _, starting with a letter, at most 31 characters")
        if name in seen:
            raise PartsError(f"GATE_PARTS: '{name}' is listed twice")
        seen.append(name)
    for setting in config:
        if not setting.startswith("PART_"):
            continue
        owner = _owner(setting)
        if owner is None:
            raise PartsError(f"{setting}: not a part setting; a part has "
                             f"{', '.join('PART_<NAME>_' + s for s in SUFFIXES)}")
        if owner[0] not in seen:
            raise PartsError(f"{setting}: the part '{owner[0]}' is not listed in GATE_PARTS")
    all_paths(config)
    parts: list[Part] = []
    for name in names:
        setting = key(name, "PATHS")
        paths = _entries(setting, config.get(setting, ""))
        if not paths:
            raise PartsError(f"{setting} is empty or missing: every part names its paths")
        for entry in paths:
            if not (gate / entry).exists():
                raise PartsError(f"{setting}: '{entry}' does not exist in the gate's tree "
                                 "(main in CI, this repository on your machine)")
        needs = tuple(config.get(key(name, "NEEDS"), "").split())
        for need in needs:
            if need not in seen:
                raise PartsError(f"{key(name, 'NEEDS')}: '{need}' is not a part in GATE_PARTS")
        commands = {step: config.get(key(name, setting_key), "").strip()
                    for step, setting_key in COMMAND_KEYS.items()}
        for step in PART_STEPS:
            if step in required and not commands[step]:
                raise PartsError(f"{key(name, COMMAND_KEYS[step])} is empty, but {step} is a "
                                 "required step (REQUIRED_STEPS)")
        parts.append(Part(name, paths, needs, commands))
    return tuple(parts)


def missing_in(root: Path, parts: Sequence[Part]) -> list[tuple[str, str]]:
    """Each (setting, path) whose path is missing in the change's tree, such as a renamed
    folder. The caller then runs every part, with one warning per entry."""
    return [(key(part.name, "PATHS"), entry) for part in parts for entry in part.paths
            if not (root / entry).exists()]


def covers(path: str, entry: str) -> bool:
    return path == entry or path.startswith(entry + "/")


def _outside(parts: Sequence[Part], files: Sequence[str]) -> tuple[str, ...]:
    return tuple(path for path in files
                 if not any(covers(path, entry) for part in parts for entry in part.paths))


def _every(parts: Sequence[Part], reason: str, outside: tuple[str, ...]) -> Choice:
    return Choice(tuple(part.name for part in parts), (), reason, outside)


def choose(parts: Sequence[Part], changed: Sequence[str] | None, all_paths: tuple[str, ...],
           why_none: str = NO_BASE) -> Choice:
    """The parts a change runs. `changed` None (no base, or git failed) runs every part."""
    if changed is None:
        return _every(parts, why_none, ())
    outside = _outside(parts, changed)
    for path in changed:
        if any(covers(path, entry) for entry in (*ALWAYS_ALL, *all_paths)):
            return _every(parts, f"{path} changed, and every part depends on it", outside)
    chosen = {part.name for part in parts
              if any(covers(path, entry) for path in changed for entry in part.paths)}
    grew = True
    while grew:     # the parts that need a chosen part, transitively; a cycle ends here too
        grew = False
        for part in parts:
            if part.name not in chosen and chosen.intersection(part.needs):
                chosen.add(part.name)
                grew = True
    return Choice(tuple(part.name for part in parts if part.name in chosen),
                  tuple(part.name for part in parts if part.name not in chosen),
                  TOUCHED, outside)


def everything(parts: Sequence[Part], tracked: Sequence[str]) -> Choice:
    """The complete stage: every part. `outside` holds the tracked files in no part."""
    return _every(parts, "complete stage", _outside(parts, tracked))


def staged_files(root: Path, env: Mapping[str, str] | None = None) -> list[str] | None:
    """What a commit would hold. A rename counts as both paths. None when git fails."""
    done = subprocess.run(["git", "-C", str(root), "diff", "--cached", "--name-only",
                           "--no-renames", "-z"], capture_output=True, check=False, env=env)
    if done.returncode != 0:
        return None
    return [os.fsdecode(raw) for raw in done.stdout.split(b"\0") if raw]
