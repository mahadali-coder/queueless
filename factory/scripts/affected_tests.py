"""Only the tests a change can affect, for fast feedback while working (issue #401).

`make check-changed` runs lint and type check, then this. TEST_CMD is read part by part (the
parts joined by `&&`), as the gate reads it:

- The part `pytest factory/tests` and the product parts of `product_check.py test` (backend and
  deploy) run under pytest-testmon. testmon keeps a map of which code each test ran (from
  coverage) and runs only the tests whose code changed since the map was last brought up to
  date, plus those that failed then. The maps live in .testmon/ (git ignores it), one each.
- The frontend runs `vitest run --changed <base>`: Vitest follows the imports of the files that
  changed since the base and on disk.
- A TEST_CMD with any other part runs whole, as one command, unchanged: a part may lean on
  the one before it (`cd app && npm test`). So does the test command of each gate part
  (GATE_PARTS) the change touches: they have no map.

testmon sees only the Python code a test runs in its own process. The files it cannot see have
their hash kept next to the map: the lock file, pyproject.toml, every conftest.py, the other
files of the suite's folder, the files outside it that the tests read (Suite.reads), a module
the tests start as a program (its file name is named in a test), a module the map does not
hold, and for the factory every control file that is not Python. When the map is missing, or
one of those files changed since it was made, the whole suite runs, and one line says why.

This never replaces the gate: `make check` and CI still run every test. A part the change does
not touch is not run; the factory's own tests follow FACTORY_TESTS, as in the gate.

`run` is what other checks call (the fast pre-push stage); `plan` says what `run` would do.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import check
import factory_tests
import gate_parts
import product_check
from config_file import read_config

# The maps and their hashes, at the top of the repository. .gitignore names the folder.
CACHE = ".testmon"
# A test run that ends with one of these leaves a map that is up to date: 0 passed, 1 some
# failed (testmon runs them again next time), 5 nothing was selected.
MAP_KEPT = (0, 1, 5)
NO_TESTS = 5
PROGRAM = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\.py\b")
# The part of TEST_CMD that runs the product parts (product_check.py's test step): exactly
# the starter's own form, word by word; any other form runs whole.
PRODUCT_CALL = ["uv", "run", "--frozen", "--project", "$FACTORY_GATE/factory", "python",
                "$FACTORY_GATE/factory/scripts/product_check.py", "test"]
# The gate's folder, as a whole name only ($FACTORY_GATE_X is another variable).
GATE_NAME = re.compile(r"\$(?:\{FACTORY_GATE\}|FACTORY_GATE(?![A-Za-z0-9_]))")

Runner = Callable[[str, Path, Mapping[str, str]], int]


@dataclass(frozen=True)
class Suite:
    """One Python suite under testmon. `folder` is also pytest's rootdir: the map's names start
    there."""
    name: str
    folder: str                      # a change under it is a change of this suite
    tests: str                       # the folder of its tests
    command: str                     # the whole suite, from the top of the repository
    unseen: tuple[str, ...]          # files the map cannot see, besides the folder's own
    reads: tuple[str, ...] = ()      # files and folders (ending in /) outside it the tests read


FACTORY = Suite("factory", "factory/", "factory/tests",
                "uv run --frozen --project factory pytest factory/tests -q",
                ("factory/uv.lock", "factory/pyproject.toml"))
# The kit's tests run with the backend's packages, as in the gate (product_check.DEPLOY_TEST);
# --rootdir makes testmon map deploy/deploy.py too, not only the tests' folder.
# test_affected_tests.py fails when a test names a top-level path its suite's `reads` lacks.
SUITES = {
    "backend": Suite("backend", "backend/", "backend/tests",
                     "uv run --frozen --project backend pytest backend/tests -q",
                     ("backend/uv.lock", "backend/pyproject.toml"),
                     (".env.example", "deploy/observe/alerts.yaml")),
    "deploy": Suite("deploy", "deploy/", "deploy/tests",
                    "uv run --frozen --project backend pytest deploy/tests -q --rootdir deploy",
                    ("backend/uv.lock", "backend/pyproject.toml"),
                    ("backend/", "frontend/", "factory/", "docs/", ".github/", "README.md")),
}
# A change to one of these runs every frontend test (Vitest reruns them all too).
FRONTEND_SETTINGS = ("frontend/package.json", "frontend/pnpm-lock.yaml",
                     "frontend/pnpm-workspace.yaml", "frontend/vitest.config.*",
                     "frontend/vitest.setup.*", "frontend/tsconfig*.json", "frontend/next.config.*")
FRONTEND_ALL = f"{product_check.PNPM} exec vitest run"


@dataclass
class Run:
    """What one part does: a command (None: it does not run) and the one line saying why."""
    part: str
    line: str
    command: str | None = None
    env: dict[str, str] = field(default_factory=dict)
    stamp: Path | None = None        # where the hashes go once the run leaves the map current
    hashes: dict[str, str] = field(default_factory=dict)
    selects: bool = False            # testmon chooses: "no test ran" is then a stated pass
    error: bool = False              # it could not be planned: the run fails


def _git_names(root: Path) -> list[str]:
    return [*check.tracked_files(root), *check.new_files(root)]


def _hash(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return "missing"


def _covers(name: str, entry: str) -> bool:
    return name.startswith(entry) if entry.endswith("/") else name == entry


def mapped_files(data: Path) -> set[str] | None:
    """The files the map holds, from the suite's folder; None when it cannot be read."""
    try:
        with sqlite3.connect(f"file:{data}?mode=ro", uri=True) as db:
            return {row[0] for row in db.execute("SELECT DISTINCT filename FROM file_fp")}
    except sqlite3.Error:
        return None


def programs(root: Path, suite: Suite, names: Sequence[str]) -> set[str]:
    """The module names a test of the suite names as a file (`check.py`): it may start them as
    a program, where testmon does not follow."""
    found: set[str] = set()
    for name in names:
        if name.startswith(suite.tests + "/") and name.endswith(".py"):
            try:
                found |= set(PROGRAM.findall((root / name).read_text(errors="replace")))
            except OSError:
                continue
    return found


def unseen_files(root: Path, suite: Suite, names: Sequence[str],
                 mapped: set[str] | None = None) -> list[str]:
    """The files of a suite that testmon cannot see: they are hashed next to its map."""
    found = set(suite.unseen)
    started = programs(root, suite, names)
    for name in names:
        if "__pycache__/" in name or name.endswith(".pyc"):
            continue
        base = name.rsplit("/", 1)[-1]
        if any(_covers(name, entry) for entry in suite.reads):
            found.add(name)
        elif name.startswith(suite.folder):
            python = name.endswith(".py")
            if (not python or base == "conftest.py" or base[:-3] in started
                    or (python and not base.startswith("test_") and mapped is not None
                        and name[len(suite.folder):] not in mapped)):
                found.add(name)
        elif (suite.name == FACTORY.name and not name.endswith(".py")
              and factory_tests.is_control(name)):
            found.add(name)
    return sorted(found)


def stale_reason(root: Path, stamp: Path, hashes: Mapping[str, str], suite: str) -> str | None:
    """Why the map cannot be trusted, or None. The first changed file is named. A file that
    left the list because the map holds it now is no change; one that is gone is."""
    try:
        kept = json.loads(stamp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"no test map of the {suite} tests yet: all of them run, and make it"
    if not isinstance(kept, dict):
        return f"the test map of the {suite} tests is unreadable: all of them run again"
    for name in sorted(set(hashes) | set(kept)):
        if name not in hashes and (root / name).exists():
            continue
        if kept.get(name) != hashes.get(name):
            return (f"{name} changed since the {suite} test map was made (testmon cannot "
                    "trace it): all of them run")
    return None


def python_run(root: Path, suite: Suite, names: Sequence[str]) -> Run:
    cache = root / CACHE
    data, stamp = cache / f"{suite.name}.db", cache / f"{suite.name}.json"
    mapped = mapped_files(data) if data.is_file() else None
    hashes = {name: _hash(root / name) for name in unseen_files(root, suite, names, mapped)}
    reason = (None if mapped is not None
              else f"no test map of the {suite.name} tests yet: all of them run, and make it")
    reason = reason or stale_reason(root, stamp, hashes, suite.name)
    selects = reason is None
    if reason:
        # --testmon-noselect runs every test and records the map as it goes.
        command = f"{suite.command} --testmon-noselect"
    else:
        command = f"{suite.command} --testmon"
        reason = "only the tests whose code changed since the last run (testmon)"
    return Run(suite.name, f"{suite.name}: {reason}", command, {"TESTMON_DATAFILE": str(data)},
               stamp, hashes, selects)


def _touches(changed: Sequence[str] | None, entries: Sequence[str]) -> bool:
    if changed is None:
        return True
    return any(name.startswith(entry) or name == entry for name in changed for entry in entries)


def frontend_run(changed: Sequence[str] | None, base: str) -> Run:
    if changed is None or not base:
        return Run("frontend", "frontend: no base to compare to: every frontend test runs",
                   FRONTEND_ALL)
    settings = [name for name in changed
                if any(fnmatch.fnmatch(name, pattern) for pattern in FRONTEND_SETTINGS)]
    if settings:
        return Run("frontend", f"frontend: {settings[0]} changed: every frontend test runs",
                   FRONTEND_ALL)
    return Run("frontend", f"frontend: only the tests of what changed since {base} (Vitest)",
               f"{FRONTEND_ALL} --changed {base} --passWithNoTests")


def mapped_part(part: str) -> bool:
    """A part of TEST_CMD this script can narrow and run on its own: the factory's tests or
    the product parts' call, each one plain command that leans on no part before it (no `cd`,
    `export`, assignment, `source`, subshell or other shell form)."""
    if factory_tests.SHELL_SIGNS.search(GATE_NAME.sub("", part)):
        return False
    try:
        words = shlex.split(GATE_NAME.sub("$FACTORY_GATE", part))
    except ValueError:
        return False
    if not words or words[0] != "uv":
        return False
    return factory_tests._is_factory_tests(part) or words == PRODUCT_CALL


def split_test_cmd(command: str) -> tuple[list[str] | None, str]:
    """TEST_CMD's parts, when each is a mapped, plain command; else None and why the whole
    TEST_CMD runs as one command (its parts may lean on each other: `cd sub && npm test`)."""
    parts = [part.strip() for part in command.split(factory_tests.JOIN)]
    for part in parts:
        if not mapped_part(part):
            return None, (f"tests: `{part}` has no test map, or the parts may lean on each "
                          "other: the whole TEST_CMD runs as one command")
    return parts, ""


def product_runs(root: Path, config: Mapping[str, str], changed: Sequence[str] | None,
                 base: str, names: Sequence[str]) -> list[Run]:
    runs: list[Run] = []
    for part in product_check.parts(config):
        if part == "frontend":
            runs.append(frontend_run(changed, base) if _touches(changed, ("frontend/",))
                        else Run("frontend", "frontend: not run, the change touches no file in "
                                 "frontend/"))
            continue
        suite = SUITES[part]
        if _touches(changed, (suite.folder, *suite.unseen, *suite.reads)):
            runs.append(python_run(root, suite, names))
        else:
            runs.append(Run(part, f"{part}: not run, the change touches no file it reads"))
    return runs


def gate_part_runs(root: Path, config: Mapping[str, str],
                   changed: Sequence[str] | None) -> list[Run]:
    """The test command of each gate part the change touches, whole: it has no map."""
    try:
        parts = gate_parts.read_parts(config, root, ())
        if not parts:
            return []
        choice = gate_parts.choose(parts, changed, gate_parts.all_paths(config))
    except gate_parts.PartsError as error:
        return [Run("gate parts", f"gate parts: cannot read them: {error}", error=True)]
    runs = []
    for part in parts:
        command = part.commands.get("test", "")
        if part.name in choice.run and command:
            runs.append(Run(part.name, f"{part.name}: gate part the change touches; its test "
                            "command has no test map: it runs whole", command))
        else:
            why = "no test command" if not command else "the change does not touch it"
            runs.append(Run(part.name, f"{part.name}: not run, {why}"))
    return runs


def plan(root: Path, base: str, config: Mapping[str, str]) -> list[Run]:
    """What `run` does, part by part, with one line each. Nothing is left out unsaid: a part
    it cannot narrow runs whole."""
    changed = check.changed_since(root, base)
    names = _git_names(root)
    command = config.get("TEST_CMD", "").strip()
    runs: list[Run] = []
    parts, why = split_test_cmd(command) if command else ([], "")
    if parts is None:
        runs.append(Run("tests", why, command))
        parts = []
    elif not command:
        runs.append(Run("tests", "tests: TEST_CMD is empty: no test to run"))
    for part in parts:
        if factory_tests._is_factory_tests(part):     # the gate's own reading of the part
            if factory_tests.needed(config, changed, "changed"):
                runs.append(python_run(root, replace(FACTORY, command=part), names))
            else:
                runs.append(Run("factory", f"factory: not run, {factory_tests.NOT_TOUCHED}"))
        else:
            runs += product_runs(root, config, changed, base, names)
    return runs + gate_part_runs(root, config, changed)


def shell(command: str, cwd: Path, env: Mapping[str, str]) -> int:
    # VIRTUAL_ENV is the factory's own (this script runs in it); each `uv run --project` finds
    # its own environment and would warn about the one it inherits. TEST_CMD may name
    # $FACTORY_GATE, the gate's folder: on this machine that is the repository itself.
    inherited = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    inherited.setdefault("FACTORY_GATE", str(cwd))
    return subprocess.run(command, shell=True, cwd=cwd, env={**inherited, **env},
                          check=False).returncode


def execute(item: Run, root: Path, runner: Runner = shell) -> int:
    """Run one part's command; keep the hashes once the map is current. The test's own exit
    code comes back."""
    if item.command is None:
        return 2 if item.error else 0
    if item.part == "frontend":
        # The gate's own install first: it puts back a node_modules that is missing.
        code = runner(product_check.FRONTEND_INSTALL, root, item.env)
        return code if code else runner(item.command, root, item.env)
    if item.stamp is not None:
        item.stamp.parent.mkdir(parents=True, exist_ok=True)
    code = runner(item.command, root, item.env)
    if item.stamp is not None and code in MAP_KEPT:
        item.stamp.write_text(json.dumps(item.hashes, indent=0, sort_keys=True),
                              encoding="utf-8")
    return code


def say_now(line: str) -> None:
    """Printed at once: the tests' own output follows on the same terminal."""
    print(line, flush=True)


def run(root: Path, base: str, config: Mapping[str, str], runner: Runner = shell,
        say: Callable[[str], None] = say_now) -> int:
    """Run the affected tests of every part. 0 when they pass, 2 when any fails. The tests'
    own output goes straight through. "No test ran" passes only where testmon chose so."""
    failed: list[str] = []
    for item in plan(root, base, config):
        say(item.line)
        code = execute(item, root, runner)
        if code == NO_TESTS and item.selects:
            say(f"{item.part}: no test runs the code that changed (testmon)")
        elif code != 0:
            failed.append(item.part)
    if failed:
        say(f"affected tests: fail ({', '.join(failed)}). The full check: make check")
        return 2
    say("affected tests: pass. CI and make check still run every test")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0],
                                     allow_abbrev=False)
    parser.add_argument("--root", default=None, help="the repository (default: this one)")
    parser.add_argument("--base", default=None,
                        help="compare with this point (default: CHECK_BASE, else BASE_REF)")
    args = parser.parse_args(argv)
    root = check.find_root(args.root)
    config = read_config(root / ".factory" / "config.env")
    if args.base is not None:
        base = args.base
    elif "CHECK_BASE" in os.environ:
        base = os.environ["CHECK_BASE"]
    else:
        base, note = check.unpushed_base(root, config.get("BASE_REF", "origin/main"))
        if note:
            print(note, file=sys.stderr)
    problem = check.base_problem(root, base)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    try:
        return run(root, base, config)
    except product_check.ProductError as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
