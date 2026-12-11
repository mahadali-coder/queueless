"""FACTORY_TESTS (docs/guides/the-gate.md, "Settings"): when the full check runs the factory's
own tests (factory/tests).

`always` (the starter) runs them in every full check. `when-changed` (a project; also a missing
setting) runs them only when the change touches a control file (factory/, .github/, AGENTS.md
and the rest: the guard's list, which AGENTS.md names), since those are what they read. The
split is made here, in the gate: the part of TEST_CMD that runs `pytest factory/tests` is left
out, and the rest runs. A TEST_CMD the gate cannot split for sure runs whole. The complete stage
always runs them; with no GATE_PARTS, factory-nightly runs the complete stage on main.

On a new project's first push, when its control files equal the starter release it came from
(release_tree.py), only the factory tests marked `project_values` run: those read the files
set-up fills in. The same cut is made here (`only_project_values`).
"""
from __future__ import annotations

import posixpath
import re
import shlex
from collections.abc import Mapping, Sequence

import guard

SETTING = "FACTORY_TESTS"
VALUES = ("always", "when-changed")
DEFAULT = "when-changed"
JOIN = " && "
# The tests that read what set-up writes into a project (factory/tests/project_values.txt).
MARK = "project_values"
# A part of TEST_CMD with any of these is another shell form: the gate does not split it.
SHELL_SIGNS = re.compile(r"[;|&<>()`$\n\\]")
NOT_TOUCHED = (f"the change touches no control file (AGENTS.md lists them); {SETTING} is "
               "when-changed")
ONLY_FACTORY = ("TEST_CMD holds only the factory's own tests, left out: the change touches no "
                "control file")


def problem(config: Mapping[str, str]) -> str | None:
    value = config.get(SETTING, "")
    if value and value not in VALUES:
        return (f"{SETTING} is '{value}'; it must be {' or '.join(VALUES)} "
                f"(empty means {DEFAULT})")
    return None


def _is_factory_paths(word: str) -> bool:
    """A path inside factory/tests, written plainly: a `..` step could lead anywhere."""
    if ".." in word.split("/"):
        return False
    path = posixpath.normpath(word)
    return path == "factory/tests" or path.startswith("factory/tests/")


def _is_factory_tests(part: str) -> bool:
    """True only for a part that runs the factory's tests and nothing else, like
    `uv run --frozen --project factory pytest factory/tests -q`: after `pytest` come only
    options without a value (`-q`, `--maxfail=3`) and paths under factory/tests. Anything else
    (another path, an option with a value of its own) is not sure, so the part runs whole."""
    if SHELL_SIGNS.search(part):
        return False
    try:
        words = shlex.split(part)
    except ValueError:
        return False
    found = [index for index, word in enumerate(words) if word.rsplit("/", 1)[-1] == "pytest"]
    if len(found) != 1:
        return False
    after = words[found[0] + 1:]
    paths = [word for word in after if not word.startswith("-")]
    return bool(paths) and all(_is_factory_paths(word) for word in paths)


def without_factory_tests(command: str) -> str | None:
    """TEST_CMD without its factory tests: "" when nothing is left, None when it holds no part
    the gate can leave out for sure (then it runs whole)."""
    parts = command.split(JOIN)
    for part in parts:
        try:
            shlex.split(part)
        except ValueError:      # a quote that opens in one part and closes in the next
            return None
    kept = [part for part in parts if not _is_factory_tests(part)]
    if len(kept) == len(parts):
        return None
    return JOIN.join(part.strip() for part in kept)


def only_project_values(command: str) -> str | None:
    """TEST_CMD with its factory tests narrowed to `-m project_values`; None when it holds no
    part the gate can narrow for sure (then it runs whole). A mark that selects no test makes
    pytest exit 5, so the step fails: it never passes on nothing."""
    parts = command.split(JOIN)
    for part in parts:
        try:
            shlex.split(part)
        except ValueError:
            return None
    narrowed = [f"{part.strip()} -m {MARK}" if _is_factory_tests(part) else part.strip()
                for part in parts]
    if not any(_is_factory_tests(part) for part in parts):
        return None
    return JOIN.join(narrowed)


def is_control(name: str) -> bool:
    """A control file, by the guard's own list (names in lower case, as the guard reads them)."""
    lower = name.lower()
    return (lower in guard.CONTROL_FILES or lower.split("/", 1)[0] in guard.CONTROL_DIRS
            or any(lower.startswith(prefix + "/") for prefix in guard.CONTROL_PREFIXES))


def may_leave_out(config: Mapping[str, str]) -> bool:
    """Can a full check of these settings leave the factory's tests out?"""
    return (config.get(SETTING, "") != "always"
            and bool(without_factory_tests(config.get("TEST_CMD", "")) is not None))


def needed(config: Mapping[str, str], changed: Sequence[str] | None, stage: str) -> bool:
    """Must this full check run the factory's tests? Unsure (no list of changes) means yes."""
    if stage == "complete" or config.get(SETTING, "") == "always" or changed is None:
        return True
    return any(is_control(name) for name in changed)
