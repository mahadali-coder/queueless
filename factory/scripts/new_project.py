"""Start a real project from the starter. THIS DELETES FILES.

  new_project.py --name <name>   removes every example module, renames the project, starts the
                                 changelog and the progress list again, and runs the gate
  --keep-examples                keeps the example modules as a reference for the first feature
                                 (remove them later with `make remove-example`)

It reads every `examples/*/manifest.yaml` and deletes what the manifests list, then the folder
`examples/<name>/` of each, and its spec `docs/specs/<name>.md` where there is one. Nothing
changes unless `plan` finds no problem: the tree must be the top of a git work tree and clean,
and every manifest must pass `manifest.problems`.

The script changes files; it never commits, and it never runs `git reset` or `git clean`. Git
is the undo: `git reset --hard && git clean -fd`. A person commits the result, as the first
commit of the project's own history: the last lines of a good run say how.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

import manifest as mf
from child_env import child_env

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
NAME_FORM = re.compile(r"[a-z][a-z0-9-]{1,38}[a-z0-9]")
# The production kit names its Compose projects <name>, <name>-test, <name>-proxy and
# <name>-observe, so a project's name never ends like the last three. `app` is the starter's own
# service name (deploy/service.yaml): a project must have its own.
RESERVED_ENDINGS = ("-test", "-proxy", "-observe")
RESERVED_NAMES = ("app",)
SERVICE_FILE = "deploy/service.yaml"
STEP_ID = re.compile(r"P\d+-S\d+[a-z]?\s*")
UNDO = "git reset --hard && git clean -fd"
STEPS = ("Remove the example modules", "Make the API description again",
         "Rename the project", "Start the changelog", "Start the progress list",
         "Run the gate")
Call = Callable[[list[str], Path], int]


class StepError(Exception):
    """A step cannot go on. The message says why."""


def subprocess_call(command: list[str], cwd: Path) -> int:
    """Run one command as a list of arguments (no shell) and give its exit code."""
    env = child_env(also_drop=("NAME",))
    try:
        return subprocess.run(command, cwd=cwd, check=False, env=env).returncode
    except OSError as error:
        print(f"cannot run {command[0]}: {error}", flush=True)
        return 127


def _same_folder(one: Path, other: Path) -> bool:
    """One folder, whatever the spelling: on a disk without case (macOS) the typed name and the
    name git reports may differ in case (#385). A folder that cannot be read is not the same."""
    try:
        return one.samefile(other)
    except OSError:
        return False


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """A git command that only reads. GIT_OPTIONAL_LOCKS=0: `git status` does not write the
    index again to save itself work next time."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    # A file name need not be UTF-8: `surrogateescape` keeps it, and `repr` prints it.
    return subprocess.run(["git", "--literal-pathspecs", "-C", str(root), *args],
                          capture_output=True, encoding="utf-8", errors="surrogateescape",
                          check=False, env=env)


def spec_file(name: str) -> str:
    """The spec of an example module (issue #347). It belongs to the module and goes with it."""
    return f"docs/specs/{name}.md"


def module_paths(root: Path, manifest: mf.Manifest) -> tuple[str, ...]:
    """Everything that goes with a module: its paths, `examples/<name>`, and its spec if any."""
    spec = spec_file(manifest.name)
    return (*manifest.paths, f"examples/{manifest.name}",
            *((spec,) if os.path.lexists(root / spec) else ()))


def spec_problems(root: Path, manifest: mf.Manifest) -> list[str]:
    spec = spec_file(manifest.name)
    if os.path.lexists(root / spec) and (root / spec).resolve() != root.resolve() / spec:
        return [f"'{spec}' is, or is reached by, a link; links are not allowed"]
    return []


def tracked_problems(root: Path, manifest: mf.Manifest) -> list[str]:
    """A path that git does not hold, or a folder with an untracked file inside: git could
    not bring it back."""
    found: list[str] = []
    for path in module_paths(root, manifest):
        held = _git(root, "ls-files", "-z", "--", path)
        if held.returncode != 0 or not held.stdout.strip("\0"):
            found.append(f"'{path}' is not tracked by git; git could not bring it back")
            continue
        extra = _git(root, "ls-files", "-z", "--others", "--exclude-standard", "--", path)
        if extra.returncode != 0 or extra.stdout.strip("\0"):
            found.append(f"'{path}' holds an untracked file; git could not bring it back")
    return found


# Ignored files that may go with a listed folder: caches that a tool makes again. Any other
# ignored file (a `.env`, a note) is not in git, and the undo would not bring it back.
CACHE_FOLDERS = ("__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".hypothesis",
                 ".next", "node_modules", "coverage", "mutants")


CACHE_NAMES_SHOWN = 10


def ignored_files(root: Path, path: str) -> list[str] | None:
    """The ignored files inside a listed path, or None if git cannot say."""
    done = _git(root, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", path)
    if done.returncode != 0:
        return None
    return [name for name in done.stdout.split("\0") if name]


def _is_cache(name: str) -> bool:
    return any(part in CACHE_FOLDERS for part in name.split("/")[:-1])


def ignored_problems(root: Path, manifest: mf.Manifest) -> list[str]:
    found: list[str] = []
    for path in module_paths(root, manifest):
        names = ignored_files(root, path)
        if names is None:
            found.append(f"'{path}': git could not list the ignored files inside")
            continue
        found += [f"{name!r} is an ignored file inside '{path}' and is not a cache file; git "
                  "could not bring it back. Move it away first" for name in names
                  if not _is_cache(name)]
    return found


def own_repository_problems(root: Path, manifest: mf.Manifest) -> list[str]:
    """A repository of its own inside a listed path. The checks above ask the parent repository
    only: they do not see its history, its ignored files or its changes, and the undo would
    bring back an empty folder. Two signs: git holds a path as one entry for a repository (mode
    160000), or a `.git` is on disk anywhere inside, a cache folder too."""
    found: list[str] = []
    for path in module_paths(root, manifest):
        held = _git(root, "ls-files", "-s", "-z", "--", path)
        if held.returncode != 0:
            found.append(f"'{path}': git could not list the files inside")
            continue
        for record in held.stdout.split("\0"):
            head, tab, name = record.partition("\t")
            if tab and head.split(" ")[0] == "160000":
                found.append(f"{name!r} inside '{path}' is a git repository of its own (a "
                             "submodule); git could not bring back what is inside it. Move it "
                             "away first")
        for folder, folders, files in os.walk(root / path):
            if ".git" in folders or ".git" in files:
                inner = (Path(folder) / ".git").relative_to(root).as_posix()
                found.append(f"{inner!r} inside '{path}' belongs to a git repository of its "
                             "own; git could not bring back its history or its files. Move it "
                             "away first")
    return found


# The files the reset writes itself, or through the commands it runs.
WRITTEN = (mf.REGISTRY_FILE, "backend/pyproject.toml", "frontend/package.json", ".env.example",
           "README.md", "CHANGELOG.md", "progress/step-index.txt", "backend/uv.lock",
           "frontend/pnpm-lock.yaml", "backend/openapi.json", "frontend/lib/api/schema.d.ts",
           SERVICE_FILE)


ENTRY_FOLDER = "changelog.d"


def _is_entry(name: str) -> bool:
    """A product changelog entry file of the starter (issue #120): the reset deletes it."""
    parent, _, base = name.rpartition("/")
    return parent == ENTRY_FOLDER and base.endswith(".md") and base != "README.md"


def entry_files(root: Path) -> list[str]:
    """The entry files of changelog.d/ the reset deletes, links too, sorted."""
    folder = root / ENTRY_FOLDER
    if folder.is_symlink() or not folder.is_dir():
        return []
    return sorted(f"{ENTRY_FOLDER}/{path.name}" for path in folder.iterdir()
                  if _is_entry(f"{ENTRY_FOLDER}/{path.name}"))


def entry_problems(root: Path) -> list[str]:
    """An entry file the reset would delete that is a link, or reached by one: the delete
    would stop half way, so it stops the reset before anything changes."""
    if (root / ENTRY_FOLDER).is_symlink():
        return [f"{ENTRY_FOLDER} is a link; links are not allowed"]
    return [f"{path} is a link; a link is never deleted. Replace it with a plain file"
            for path in entry_files(root) if (root / path).is_symlink()]


def flag_problems(root: Path, manifests: list[mf.Manifest]) -> list[str]:
    """A file that the reset deletes or writes and that has a git flag other than the plain
    one. With skip-worktree (`S`) or assume-unchanged (a small letter) git does not look at the
    file: its local text shows in no status, and the undo would not bring it back."""
    done = _git(root, "ls-files", "-v", "-z")
    if done.returncode != 0:
        return ["git could not list the flags of the files"]
    listed = [path for manifest in manifests for path in module_paths(root, manifest)]
    found: list[str] = []
    for record in done.stdout.split("\0"):
        tag, space, name = record.partition(" ")
        if not space or tag == "H":
            continue
        if name in WRITTEN or _is_entry(name) or any(name == path or name.startswith(path + "/")
                                                     for path in listed):
            found.append(f"{name!r} has a git flag that hides local changes (skip-worktree or "
                         f"assume-unchanged; git shows it as {tag!r}); git could not bring "
                         "back its local text. Clear the flag first: git update-index "
                         "--no-skip-worktree --no-assume-unchanged <file>")
    return found


def duplicate_problems(manifests: list[mf.Manifest]) -> list[str]:
    owner: dict[str, str] = {}
    found: list[str] = []
    for manifest in manifests:
        for path in manifest.paths:
            if path in owner:
                found.append(f"two manifests list '{path}': {owner[path]} and {manifest.name}")
            owner[path] = manifest.name
    return found


def plan(root: Path, name: str) -> list[str]:
    """Every problem that stops the reset before anything changes. Empty means go."""
    return check_tree(root, name)[0]


def name_problems(name: str) -> list[str]:
    """What is wrong with the project name: the two checks of the reset. Empty means good."""
    found: list[str] = []
    if not NAME_FORM.fullmatch(name):
        found.append(f"the name {name!r} is not allowed: 3 to 40 letters a-z, digits and '-', "
                     "starting with a letter and not ending with '-'")
    elif name in RESERVED_NAMES or name.endswith(RESERVED_ENDINGS):
        found.append(f"the name {name!r} is reserved: the production kit uses the endings "
                     f"{', '.join(RESERVED_ENDINGS)} for its own projects, and 'app' is the "
                     "starter's own name")
    return found


def check_tree(root: Path, name: str) -> tuple[list[str], list[mf.Manifest]]:
    """`plan` and the manifests it checked: the reset deletes from these, from no second load."""
    found, manifests = tree_problems(root)
    return name_problems(name) + found, manifests


def tree_problems(root: Path) -> tuple[list[str], list[mf.Manifest]]:
    """What stops a change of the tree (the reset, `make remove-example`), and the manifests."""
    found: list[str] = []
    top = _git(root, "rev-parse", "--show-toplevel") if root.is_dir() else None
    if top is None or top.returncode != 0:
        return [*found, f"{root} is not a git repository (or not a folder)"], []
    if not _same_folder(Path(top.stdout.strip()), root):
        return [*found, f"{root} is not the top of the git work tree "
                        f"({top.stdout.strip()})"], []
    # `--ignore-submodules=none`: a setting may tell git to hide a changed submodule.
    status = _git(root, "status", "--porcelain", "--untracked-files=all",
                  "--ignore-submodules=none")
    if status.returncode != 0:
        return [*found, "git status failed"], []
    if status.stdout.strip():
        lines = status.stdout.splitlines()
        found.append(f"the tree is not clean ({len(lines)} changed or untracked files; first: "
                     f"{lines[0]!r}). Commit or undo them first")
    try:
        manifests = mf.load_all(root)
    except mf.ManifestError as error:
        return [*found, str(error)], []
    for manifest in manifests:
        folder = f"examples/{manifest.name}"
        if not mf._resolves_to_itself(folder, root) or (manifest.folder / "manifest.yaml"
                                                        ).is_symlink():
            found.append(f"{folder} is, or is reached by, a link; links are not allowed")
            continue
        found += [f"{manifest.name}: {line}" for line in mf.problems(manifest, root)]
        found += [f"{manifest.name}: {line}" for line in tracked_problems(root, manifest)]
        found += [f"{manifest.name}: {line}" for line in ignored_problems(root, manifest)]
        found += [f"{manifest.name}: {line}"
                  for line in own_repository_problems(root, manifest)]
        found += [f"{manifest.name}: {line}" for line in spec_problems(root, manifest)]
    return (found + entry_problems(root) + flag_problems(root, manifests)
            + duplicate_problems(manifests)), manifests


# --- the text edits: each takes a whole text and gives the new text, or raises StepError

def _lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def _bare(line: str) -> str:
    return line.rstrip("\r\n")


def remove_lines(text: str, wanted: tuple[str, ...], file: str) -> str:
    lines = _lines(text)
    for line in wanted:
        count = sum(_bare(each) == line for each in lines)
        if count != 1:
            raise StepError(f"{file}: the line {line!r} is {count} times in the file, not once")
        lines = [each for each in lines if _bare(each) != line]
    return "".join(lines)


def _drop(lines: list[str], start: int, stop: int) -> list[str]:
    """The lines without lines[start:stop]. Every removal goes through here."""
    return lines[:start] + lines[stop:]


def _depth(line: str) -> int:
    """Open minus closed square brackets of one TOML line, outside strings and comments."""
    depth, quote, i = 0, "", 0
    while i < len(line):
        char = line[i]
        if quote:
            if char == "\\" and quote == '"':
                i += 1
            elif char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "#":
            break
        elif char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
        i += 1
    return depth


def _group_span(lines: list[str], group: str) -> tuple[int, int]:
    start = [i for i, line in enumerate(lines) if _bare(line).strip() == "[dependency-groups]"]
    if len(start) != 1:
        raise StepError("backend/pyproject.toml: [dependency-groups] is not found once")
    end = next((i for i in range(start[0] + 1, len(lines)) if lines[i].startswith("[")),
               len(lines))
    mine = [i for i in range(start[0] + 1, end)
            if re.match(rf"{re.escape(group)}\s*=", lines[i])]
    if len(mine) != 1:
        raise StepError(f"backend/pyproject.toml: the group '{group}' is not found once")
    depth, stop = 0, mine[0]
    while stop < end:
        depth += _depth(lines[stop])
        stop += 1
        if depth <= 0:
            break
    return mine[0], stop


def remove_group(text: str, group: str) -> str:
    lines = _lines(text)
    start, stop = _group_span(lines, group)
    result = "".join(_drop(lines, start, stop))
    try:
        old = tomllib.loads(text)
        new = tomllib.loads(result)
    except tomllib.TOMLDecodeError as error:
        raise StepError(f"backend/pyproject.toml would not be valid TOML ({error})") from None
    expected = {**old, "dependency-groups": {key: value for key, value in
                                              old.get("dependency-groups", {}).items()
                                              if key != group}}
    if new != expected or group not in old.get("dependency-groups", {}):
        raise StepError(f"backend/pyproject.toml: removing the group '{group}' would change "
                        "something else; it is not written")
    return result


def remove_package(text: str, package: str) -> str:
    lines = _lines(text)
    pattern = re.compile(rf'\s*"{re.escape(package)}"\s*:\s*"[^"]*"\s*,?\s*')
    hit = [i for i, line in enumerate(lines) if pattern.fullmatch(_bare(line))]
    if len(hit) != 1:
        raise StepError(f"frontend/package.json: the package '{package}' is on {len(hit)} "
                        "lines, not one")
    had_comma = _bare(lines[hit[0]]).rstrip().endswith(",")
    lines = _drop(lines, hit[0], hit[0] + 1)
    if not had_comma and hit[0] > 0:
        before = hit[0] - 1
        body = _bare(lines[before])
        if body.rstrip().endswith(","):
            lines[before] = body.rstrip()[:-1] + lines[before][len(body):]
    result = "".join(lines)
    try:
        old = json.loads(text)
        new = json.loads(result)
    except ValueError as error:
        raise StepError(f"frontend/package.json would not be valid JSON ({error})") from None
    tables = [key for key, value in old.items() if isinstance(value, dict) and package in value]
    if len(tables) != 1:
        raise StepError(f"frontend/package.json: the package '{package}' is not in one table")
    expected = {**old, tables[0]: {key: value for key, value in old[tables[0]].items()
                                   if key != package}}
    if new != expected:
        raise StepError(f"frontend/package.json: removing '{package}' would change something "
                        "else; it is not written")
    return result


def _setting_names(text: str) -> list[str]:
    return [line.split("=", 1)[0].strip() for line in _lines(text)
            if "=" in line and not line.lstrip().startswith("#")]


def remove_setting(text: str, setting: str) -> str:
    lines = _lines(text)
    hit = [i for i, line in enumerate(lines) if "=" in line and not line.lstrip().startswith("#")
           and line.split("=", 1)[0].strip() == setting]
    if len(hit) != 1:
        raise StepError(f".env.example: the setting '{setting}' is on {len(hit)} lines, not one")
    result = "".join(_drop(lines, hit[0], hit[0] + 1))
    if _setting_names(result) != [n for n in _setting_names(text) if n != setting]:
        raise StepError(f".env.example: removing '{setting}' would change something else; "
                        "it is not written")
    return result


def _replace_one(text: str, pattern: str, new: str, file: str) -> str:
    lines = _lines(text)
    hit = [i for i, line in enumerate(lines) if re.fullmatch(pattern, _bare(line))]
    if len(hit) != 1:
        raise StepError(f"{file}: the line to rename ({pattern}) is found {len(hit)} times, "
                        "not once")
    old = lines[hit[0]]
    lines[hit[0]] = new + old[len(_bare(old)):]
    return "".join(lines)


def rename_pyproject(text: str, name: str) -> str:
    return _replace_one(text, r'name = "[^"]*"\s*', f'name = "{name}-backend"',
                        "backend/pyproject.toml")


def rename_package(text: str, name: str) -> str:
    return _replace_one(text, r'  "name": "[^"]*",\s*', f'  "name": "{name}-frontend",',
                        "frontend/package.json")


def rename_service(text: str, name: str) -> str:
    """The line `service: <name>` of deploy/service.yaml, found once; its comment stays."""
    new, count = re.subn(r"^service: \S+", f"service: {name}", text, flags=re.M)
    if count != 1:
        raise StepError(f"{SERVICE_FILE}: the line 'service: ...' is found {count} times, "
                        "not once")
    return new


def rename_readme(text: str, name: str) -> str:
    lines = _lines(text)
    if not lines or not re.fullmatch(r"# \S.*", _bare(lines[0])):
        raise StepError("README.md: the first line is not a title that starts with '# '")
    lines[0] = f"# {name}" + lines[0][len(_bare(lines[0])):]
    return "".join(lines)


def start_changelog(text: str, name: str) -> str:
    """The head lines, `## Unreleased` and one line. Released versions stay: the changelog
    rule of the gate does not let a released section change."""
    lines = _lines(text)
    hit = [i for i, line in enumerate(lines) if _bare(line).rstrip() == "## Unreleased"]
    if len(hit) != 1:
        raise StepError("CHANGELOG.md: '## Unreleased' is not found once")
    after = next((i for i in range(hit[0] + 1, len(lines))
                  if re.match(r"##(?!#)", lines[i])), len(lines))
    entry = [f"- The project {name} was started from the factory starter.\n"]
    rest = ["\n", *lines[after:]] if after < len(lines) else []
    return "".join([*lines[:hit[0]], "## Unreleased\n", "\n", *entry, *rest])


STARTER_STEPS_MARK = ("# The starter's own steps (kept, so that a merge of starter updates passes "
                      "the progress check). Do not add steps here: each step is a file in "
                      "progress/steps/<step ID>.md.")
# The text of earlier runs; a second run still recognises it (issue #170).
OLD_STARTER_STEPS_MARKS = ("# The starter's own steps (kept, so that a merge of starter updates "
                           "passes the progress check). Add this project's steps above this line.",)


def start_step_index(text: str) -> str:
    """The project's step IDs go; the starter's stay below STARTER_STEPS_MARK (issue #48).

    With no marker yet, every step ID is the starter's. With the marker, the IDs above it are
    the project's own (a second run) and the part below it is kept as it is.
    """
    lines = [line if line.endswith("\n") else line + "\n" for line in _lines(text)]
    known = (STARTER_STEPS_MARK, *OLD_STARTER_STEPS_MARKS)
    marks = [i for i, line in enumerate(lines) if _bare(line) in known]
    if marks:
        head = [line for line in lines[:marks[0]] if not STEP_ID.fullmatch(_bare(line))]
        return "".join(head + lines[marks[0]:])
    ids = [line for line in lines if STEP_ID.fullmatch(_bare(line))]
    rest = [line for line in lines if not STEP_ID.fullmatch(_bare(line))]
    return "".join(rest + [STARTER_STEPS_MARK + "\n"] + ids) if ids else "".join(rest)


BOARD_SETTINGS = ("BOARD_OWNER", "BOARD_PROJECT")
CONFIG = ".factory/config.env"


def empty_board_settings(text: str) -> str:
    """A new project must not point at the starter's board: both settings go back to empty."""
    lines = _lines(text)
    for setting in BOARD_SETTINGS:
        hit = [i for i, line in enumerate(lines) if re.match(rf"{setting}\s*=", line)]
        if len(hit) != 1:
            raise StepError(f"{CONFIG}: the setting '{setting}' is on {len(hit)} lines, not one")
        end = "\n" if lines[hit[0]].endswith("\n") else ""
        lines[hit[0]] = f"{setting}={end}"
    return "".join(lines)


# Issue #333: the step record and the changelog file per change are the starter's own build
# journal. A project links its work by the issue number: both settings go off.
RECORD_SETTINGS = ("STEP_RECORD", "CHANGELOG_RECORD")
RECORD_NOTE = ("# A project keeps no step record and no changelog file per change "
               "(docs/guides/recording-progress.md).")


def project_record_settings(text: str) -> str:
    """STEP_RECORD and CHANGELOG_RECORD set to `off`; a setting with no line gets one at the
    end, under one comment line."""
    lines = _lines(text)
    missing = []
    for setting in RECORD_SETTINGS:
        hit = [i for i, line in enumerate(lines) if re.match(rf"{setting}\s*=", line)]
        if len(hit) > 1:
            raise StepError(f"{CONFIG}: the setting '{setting}' is on {len(hit)} lines, not one")
        if hit:
            end = "\n" if lines[hit[0]].endswith("\n") else ""
            lines[hit[0]] = f"{setting}=off{end}"
        else:
            missing.append(f"{setting}=off\n")
    if missing:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines += ["\n", RECORD_NOTE + "\n", *missing]
    return "".join(lines)


FACTORY_TESTS_LINE = re.compile(r"FACTORY_TESTS\s*=.*")


def project_factory_tests(text: str) -> str:
    """A project runs the factory's own tests only when a change touches a control file
    (issue #331). A missing setting means the same, so only a line that is there is changed."""
    lines = _lines(text)
    for index, line in enumerate(lines):
        if FACTORY_TESTS_LINE.fullmatch(line.rstrip("\n")):
            end = "\n" if line.endswith("\n") else ""
            lines[index] = f"FACTORY_TESTS=when-changed{end}"
    return "".join(lines)


CHANGELOG_RULE_LINE = re.compile(r"FACTORY_CHANGELOG_RULE\s*=.*")


def project_changelog_rule(text: str) -> str:
    """The factory changelog rule is the starter's own (issue #381): a project leaves it empty
    (off), as config.env's comment says and as the installer writes. Only a line that is there
    is changed: a missing setting is off already."""
    lines = _lines(text)
    for index, line in enumerate(lines):
        if CHANGELOG_RULE_LINE.fullmatch(line.rstrip("\n")):
            end = "\n" if line.endswith("\n") else ""
            lines[index] = f"FACTORY_CHANGELOG_RULE={end}"
    return "".join(lines)


# --- the steps

def _inside(root: Path, relative: str) -> None:
    """A file we read or write must be in the tree, with no link on the way."""
    if (root / relative).is_symlink() or not mf._resolves_to_itself(relative, root):
        raise StepError(f"{relative} is, or is reached by, a link; it is not touched")


def _read(root: Path, relative: str) -> str:
    _inside(root, relative)
    try:
        return (root / relative).read_bytes().decode("utf-8")
    except (OSError, ValueError) as error:
        raise StepError(f"{relative}: cannot be read ({type(error).__name__})") from None


def _write(root: Path, relative: str, text: str) -> None:
    _inside(root, relative)
    (root / relative).write_bytes(text.encode("utf-8"))


def _show_changes(relative: str, old: str, new: str) -> None:
    """Print every line that goes (`-`) and every line that comes (`+`), before the write."""
    if old == new:
        return
    _say(f"  {relative}:")
    before, after = _lines(old), _lines(new)
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, before, after,
                                                         autojunk=False).get_opcodes():
        if tag in ("delete", "replace"):
            for line in before[i1:i2]:
                _say(f"    - {_bare(line)}")
        if tag in ("insert", "replace"):
            for line in after[j1:j2]:
                _say(f"    + {_bare(line)}")


def _edit(root: Path, relative: str, change: Callable[..., str], *args: object) -> None:
    old = _read(root, relative)
    new = change(old, *args)
    _show_changes(relative, old, new)
    _write(root, relative, new)


def _remove(root: Path, relative: str) -> None:
    """Delete one file or folder of the tree. A link is refused, and never followed."""
    top = root.resolve()
    parts = relative.split("/")
    if not relative or relative.startswith("/") or ".." in parts or "." in parts:
        raise StepError(f"{relative!r} is not a path inside the tree")
    target = root / relative
    if target.is_symlink():
        raise StepError(f"{relative} is a link; a link is never deleted")
    if not os.path.lexists(target):
        raise StepError(f"{relative} does not exist")
    if target.resolve() != top / relative or not target.resolve().is_relative_to(top):
        raise StepError(f"{relative} is reached by a link or leads outside the tree")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()


def _say(text: str) -> None:
    print(text, flush=True)


def _remove_modules(root: Path, manifests: list[mf.Manifest], removed: list[str]) -> None:
    for manifest in manifests:
        _say(f"Module {manifest.name}:")
        if manifest.registry_file is not None:
            _edit(root, manifest.registry_file, remove_lines, manifest.registry_lines,
                  manifest.registry_file)
        if manifest.backend_dependency_group is not None:
            _edit(root, "backend/pyproject.toml", remove_group,
                  manifest.backend_dependency_group)
        for package in manifest.frontend_packages:
            _edit(root, "frontend/package.json", remove_package, package)
        for setting in manifest.settings:
            _edit(root, ".env.example", remove_setting, setting)
        for path in module_paths(root, manifest):
            _say(f"  delete {path}")
            cache = ignored_files(root, path)
            if cache is None:
                raise StepError(f"git could not list the ignored files inside {path}")
            if cache:
                _say(f"    {len(cache)} ignored cache files inside go with it:")
                for name in cache[:CACHE_NAMES_SHOWN]:
                    _say(f"      {name!r}")
                if len(cache) > CACHE_NAMES_SHOWN:
                    _say(f"      and {len(cache) - CACHE_NAMES_SHOWN} more")
            _remove(root, path)
            removed.append(path)


def next_lines(name: str) -> list[str]:
    """The last lines of a good run: how a person commits the result on top of the kept history
    and sends it to their own repository. The script runs none of this: it never runs a git
    command that writes. `docs/guides/code-skeleton.md` has the same steps, and a test
    compares them."""
    return [
        "Next: run ./factory-setup to finish (it does the steps below), or do them by hand.",
        "  1. make setup (if ./install.sh did not run in this clone: it installs the frontend "
        "packages and the git hooks, which check your commits)",
        "  2. git add -A",
        f'  3. git commit -m "Start {name} from the factory starter"',
        "  4. git remote rename origin starter",
        "  5. git remote add origin <address of your repository>",
        "  6. CHECK_BASE= git push -u origin main",
        "The history of the starter stays under your commit. The push runs the whole gate "
        "first (the pre-push hook).",
    ]


KEPT_NOTE = ("The example modules are kept as a reference for your first feature. Remove them "
             "later with: make remove-example")


def run(root: Path, name: str, *, check: bool, call: Call = subprocess_call,
        keep_examples: bool = False) -> int:
    """0 when done, 2 when stopped. `keep_examples`: the example modules stay as they are."""
    root = root.resolve()
    if keep_examples:
        _say(f"About to reset the project in {root}: it will keep the example modules and "
             f"rename the project to {name!r}.")
    else:
        _say(f"About to reset the project in {root}: it will delete the example modules' "
             f"files and rename the project to {name!r}.")
    try:
        problems, manifests = check_tree(root, name)
    except Exception as error:  # noqa: BLE001 - nothing has changed yet; say why and stop
        problems, manifests = [f"the checks could not be made ({type(error).__name__}: "
                               f"{error})"], []
    if problems:
        for line in problems:
            _say(f"  {line}")
        _say("Nothing was changed.")
        return 2
    removed: list[str] = []
    # The pnpm lock changes only when a package goes; a kept module keeps its packages.
    packages = not keep_examples and any(manifest.frontend_packages for manifest in manifests)

    def command(words: list[str]) -> None:
        _say("  run: " + " ".join(words))
        code = call(words, root)
        if code != 0:
            raise StepError(f"`{' '.join(words)}` ended with exit code {code}")

    def remove_all() -> None:
        if keep_examples:
            _say("  kept (--keep-examples)")
            return
        if not manifests:
            _say("No example module to remove.")
        _remove_modules(root, manifests, removed)

    def api_client() -> None:
        command(["make", "api-client"])

    def rename() -> None:
        _edit(root, "backend/pyproject.toml", rename_pyproject, name)
        _edit(root, "frontend/package.json", rename_package, name)
        _edit(root, "README.md", rename_readme, name)
        if (root / SERVICE_FILE).exists():     # a project that dropped the kit has none
            _edit(root, SERVICE_FILE, rename_service, name)
        command(["uv", "lock", "--project", "backend"])
        if packages:
            command(["pnpm", "--config.ignore-pnpmfile=true", "--dir", "frontend", "install",
                     "--lockfile-only"])

    def changelog() -> None:
        _edit(root, "CHANGELOG.md", start_changelog, name)
        # The starter's entry files are its unreleased changes too (issue #120). README stays.
        for entry in entry_files(root):
            _say(f"  remove {entry}")
            _remove(root, entry)

    def progress() -> None:
        _edit(root, "progress/step-index.txt", start_step_index)
        if (root / CONFIG).exists():     # the board belongs to the starter, not to the project
            _edit(root, CONFIG, empty_board_settings)
            _edit(root, CONFIG, project_record_settings)
            _edit(root, CONFIG, project_factory_tests)
            _edit(root, CONFIG, project_changelog_rule)

    def gate() -> None:
        if check:
            command(["make", "check"])
        else:
            _say("  skipped (--no-check)")

    actions = (remove_all, api_client, rename, changelog, progress, gate)
    for number, (title, action) in enumerate(zip(STEPS, actions, strict=True), 1):
        _say(f"Step {number} of {len(STEPS)}: {title}")
        try:
            action()
        except (Exception, KeyboardInterrupt) as error:  # noqa: BLE001 - any failure stops
            if isinstance(error, KeyboardInterrupt):
                reason = "interrupted by the keyboard (Ctrl-C)"
            elif isinstance(error, StepError):
                reason = str(error)
            else:
                reason = f"{type(error).__name__}: {error}"
            _say(f"Step failed: {title}: {' '.join(reason.split())}")
            _say(f"Stopped. To undo: {UNDO}")
            return 2
    _say(f"Done. Removed {len(removed)} paths: {', '.join(removed) or 'none'}.")
    if keep_examples:
        _say(KEPT_NOTE)
    _say(f"The project is now {name}: {name}-backend, {name}-frontend.")
    _say("The changes are not committed. Look at them with git status.")
    _say(f"To undo: {UNDO}")
    for line in next_lines(name):
        _say(line)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", required=True, help="the new project name, like my-shop")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT,
                        help="the repository to reset (default: the one this script is in); "
                             "for the tests, or to try it on a copy")
    parser.add_argument("--no-check", action="store_true",
                        help="do not run `make check` at the end (for the tests, and for "
                             "./factory-setup, whose first push runs it)")
    parser.add_argument("--keep-examples", action="store_true",
                        help="keep the example modules as a reference for the first feature")
    args = parser.parse_args(argv)
    return run(args.root, args.name, check=not args.no_check, keep_examples=args.keep_examples)


if __name__ == "__main__":
    sys.exit(main())
