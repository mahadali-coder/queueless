"""Check one exact commit of a repository before it is shared: `make release-check`.

  release_check.py --denylist <path> [--source <git url or folder>] [--ref <tag, branch or commit>]
                   [--log <path>] [--test <command>]

It makes a fresh clone with full history in a new temporary folder, checks out the commit and
runs every step on it. Each step says pass, fail, "not run" or "not applicable", with its time.
Any fail or "not run" fails the command (exit 1). No option skips a step. See
docs/guides/releasing.md.

The word list is only read: it is never copied, printed or logged. Only the matching lines are
printed. The scanner settings are those of the factory running the check, never the clone's.
It makes no GitHub call.

The log: line 1 `commit <full id>`, line 2 `tag: <name>|none|ambiguous`, line 3
`date: <YYYY-MM-DD UTC>`, then one line `step <n> <name>: <state> (<s> s)` per step with its
lines below it, and last `result: pass|fail`. Run order: 1, 3, 4, 5, 6, 2, 7 (step 2 reads what
step 6 installed); the log keeps the step numbers.
"""
from __future__ import annotations

import argparse
import datetime
import email.message
import email.parser
import fnmatch
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml

import check
from child_env import child_env

ROOT = Path(__file__).resolve().parents[2]
State = Literal["pass", "fail", "not run", "not applicable"]
# The lab leak check's pattern of private addresses. uv.lock is skipped, as there.
PRIVATE_ADDRESS = re.compile(
    r"\b(10\.[0-9]+|192\.168|172\.(1[6-9]|2[0-9]|3[01]))\.[0-9]+\.[0-9]+\b")
OWN_VARIABLES = ("DENYLIST", "SOURCE", "REF", "LOG", "TEST", "NAME")
LICENSE_FILES = ("LICENSE", "LICENSE.md", "LICENSE.txt")
NOTES_FILE = "factory/licence-notes.yaml"
TOOLS_FILE = "factory/tools.yaml"
HEX_ID = re.compile(r"[0-9a-f]{7,40}")
KEY_VALUE = re.compile(r"^([A-Za-z][A-Za-z0-9-]*): (\S.*)$")
LINK_HOST = re.compile(r"https?://([^/\s<>()\"'\[\]]+)", re.IGNORECASE)
LONGEST = 300          # a printed line is cut here
TAIL = 20              # the last lines of a failed command that are shown


class CheckError(Exception):
    """The check cannot go on. The message says why."""


@dataclass
class StepResult:
    n: int
    name: str
    state: State
    seconds: float = 0.0
    lines: list[str] = field(default_factory=list)


# --- running commands -------------------------------------------------------------------------

def _env(fixed: bool = False) -> dict[str, str]:
    """The environment of a command. `fixed`: git reads no user or system config, so a setting
    such as log.showRoot=false or a textconv driver cannot hide part of the history."""
    env = child_env(also_drop=OWN_VARIABLES, drop_git=True)
    if fixed:
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return env


def run(command: list[str], cwd: Path, fixed: bool = False) -> subprocess.CompletedProcess[str]:
    """Run one command (no shell) and give its result; a missing program is exit 127."""
    try:
        return subprocess.run(command, cwd=cwd, capture_output=True, text=True, errors="replace",
                              check=False, env=_env(fixed))
    except OSError as error:
        return subprocess.CompletedProcess(command, 127, "", str(error))


def git(cwd: Path, *args: str) -> str:
    """git with a fixed config. Only the clone itself reads the user's config (credentials)."""
    done = run(["git", *args], cwd, fixed=True)
    if done.returncode != 0:
        raise CheckError(f"git {' '.join(args)} failed: {_last(done)}")
    return done.stdout


def _last(done: subprocess.CompletedProcess[str]) -> str:
    lines = (done.stdout + done.stderr).strip().splitlines()
    return lines[-1] if lines else f"exit {done.returncode}"


def _tail(done: subprocess.CompletedProcess[str]) -> list[str]:
    lines = (done.stdout + done.stderr).strip().splitlines()
    return [_cut(line) for line in lines[-TAIL:]]


def _cut(line: str) -> str:
    return line if len(line) <= LONGEST else line[:LONGEST] + " ..."


def _tracked(clone: Path) -> list[str]:
    return [name for name in git(clone, "ls-files", "-z").split("\0") if name]


# --- the clone --------------------------------------------------------------------------------

def _resolve(clone: Path, ref: str) -> str | None:
    """A tag, a branch of the source, or a commit ID. A name is never read as the clone's own
    `origin/<name>`: that would be the source's branch, not the source's remote branch."""
    names = [f"refs/tags/{ref}", f"refs/remotes/origin/{ref}"]
    if HEX_ID.fullmatch(ref):
        names.append(ref)
    for name in names:
        done = run(["git", "rev-parse", "-q", "--verify", f"{name}^{{commit}}"], clone,
                   fixed=True)
        if done.returncode == 0:
            return done.stdout.strip()
    return None


def tag_line(clone: Path, commit: str) -> str:
    tags = [tag for tag in git(clone, "tag", "--points-at", commit).split()
            if fnmatch.fnmatchcase(tag, "v*")]
    if not tags:
        return "none"
    return tags[0] if len(tags) == 1 else "ambiguous"


def fresh_clone(source: str, ref: str, into: Path) -> tuple[str, str]:
    """Clone `source` with full history into `into` (a new folder) and check out `ref`.

    Gives the full commit ID and the tag line value. A folder is cloned with --no-hardlinks,
    so the check never shares a file with it. A commit that only a remote-tracking ref of the
    folder reaches is fetched from there too.
    """
    done = run(["git", "clone", "-q", "--no-hardlinks", "--", source, str(into)], into.parent)
    if done.returncode != 0:
        raise CheckError(f"git clone failed: {_last(done)}")
    commit = _resolve(into, ref)
    if commit is None and HEX_ID.fullmatch(ref) and Path(source).is_dir():
        git(into, "fetch", "-q", source, "+refs/remotes/*:refs/source-remotes/*")
        commit = _resolve(into, ref)
    if commit is None:
        raise CheckError(f"{ref} is not a tag, a branch or a commit of {source}")
    git(into, "checkout", "-q", "--detach", commit)
    return commit, tag_line(into, commit)


# --- step 1: tracked files --------------------------------------------------------------------

def _leaves(clone: Path, name: str) -> bool:
    link = clone / name
    target = os.path.realpath(link.parent / os.readlink(link))
    top = os.path.realpath(clone)
    return os.path.commonpath([top, target]) != top


def step1_tracked(clone: Path) -> StepResult:
    lines = [f"ignored file forced in: {name}" for name in
             git(clone, "ls-files", "-z", "-ci", "--exclude-standard").split("\0") if name]
    for entry in git(clone, "ls-files", "-s", "-z").split("\0"):
        if entry.startswith("120000 "):
            name = entry.split("\t", 1)[1]
            if _leaves(clone, name):
                lines.append(f"link leaves the repository: {name}")
    for name in _tracked(clone):
        base = name.rsplit("/", 1)[-1].lower()
        if base.endswith(".db") or fnmatch.fnmatchcase(base, "*.sqlite*"):
            lines.append(f"database file: {name}")
        if base == ".env" or (base.startswith(".env.") and not base.endswith(".example")):
            lines.append(f"environment file: {name}")
    if not any((clone / name).is_file() and (clone / name).stat().st_size > 0
               for name in LICENSE_FILES):
        lines.append("no LICENSE file at the top, or it is empty")
    try:
        tools = _tools(clone)
    except CheckError as error:
        tools, lines = [], [*lines, str(error)]
    for tool in tools:
        if not str(tool.get("licence") or "").strip():
            lines.append(f"{TOOLS_FILE} entry without licence: {tool.get('name')}")
    return StepResult(1, "tracked files", "fail" if lines else "pass", lines=lines)


def _tools(clone: Path) -> list[dict]:
    path = clone / TOOLS_FILE
    if not path.is_file():
        return []
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    except yaml.YAMLError as error:
        raise CheckError(f"{TOOLS_FILE} is not valid YAML: {str(error).splitlines()[0]}") from None
    if not isinstance(data, list):
        raise CheckError(f"{TOOLS_FILE} is not a list of entries")
    return [entry for entry in data if isinstance(entry, dict)]


# --- step 2: licences -------------------------------------------------------------------------

def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def licence_of(headers: email.message.Message) -> str:
    """License-Expression, else a one-line License of at most 60 characters, else the
    `License ::` classifiers, else unknown."""
    expression = (headers.get("License-Expression") or "").strip()
    if expression:
        return expression
    text = (headers.get("License") or "").strip()
    if text and "\n" not in text and len(text) <= 60 and text.upper() != "UNKNOWN":
        return text
    found = [value.split("::")[-1].strip() for value in headers.get_all("Classifier") or []
             if value.startswith("License ::") and value.count("::") >= 2]
    return "; ".join(found) if found else "unknown"


def _installed(venv: Path) -> dict[str, tuple[str, str]]:
    """{normalised name: (version, licence)} of the packages installed in this environment."""
    found: dict[str, tuple[str, str]] = {}
    for meta in venv.glob("lib/python*/site-packages/*.dist-info/METADATA"):
        headers = email.parser.HeaderParser().parsestr(
            meta.read_text(encoding="utf-8", errors="replace"))
        if headers.get("Name"):
            found[_norm(headers["Name"])] = (str(headers.get("Version", "")).strip(),
                                             licence_of(headers))
    return found


def _notes(clone: Path) -> dict[tuple[str, str], str]:
    path = clone / NOTES_FILE
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    return {(_norm(str(note["package"])), str(note["version"])): str(note["licence"])
            for note in data if isinstance(note, dict) and note.get("licence")}


def _install_missing(clone: Path, uv_locks: list[str], pnpm_locks: list[str]) -> list[str]:
    problems = []
    for lock in uv_locks:
        folder = (clone / lock).parent
        if not (folder / ".venv").is_dir():
            done = run(["uv", "sync", "--frozen", "--project", str(folder)], clone)
            if done.returncode != 0:
                problems.append(f"uv sync failed in {lock}: {_last(done)}")
    for lock in pnpm_locks:
        folder = (clone / lock).parent
        if not (folder / "node_modules").is_dir():
            done = run(["pnpm", "install", "--frozen-lockfile", "--ignore-scripts"], folder)
            if done.returncode != 0:
                problems.append(f"pnpm install failed in {lock}: {_last(done)}")
    return problems


def _python_rows(clone: Path, lock: str) -> Iterator[tuple[str, str, str]]:
    # The lock file as committed: step 6 ran tools in the clone that could rewrite it.
    data = tomllib.loads(git(clone, "show", f"HEAD:{lock}"))
    installed = _installed((clone / lock).parent / ".venv")
    for package in data.get("package", []):
        source = package.get("source", {})
        if "editable" in source or "virtual" in source:
            continue                       # the project itself
        name, version = package["name"], str(package.get("version", ""))
        have = installed.get(_norm(name))
        yield name, version, have[1] if have and have[0] == version else "unknown"


def _pnpm_rows(clone: Path, lock: str) -> tuple[list[tuple[str, str, str]], str | None]:
    done = run(["pnpm", "licenses", "list", "--json"], (clone / lock).parent)
    if done.returncode != 0:
        return [], f"pnpm licenses list failed in {lock}: {_last(done)}"
    try:
        data = json.loads(done.stdout or "{}")
    except json.JSONDecodeError:
        return [], f"pnpm licenses list in {lock} did not print JSON"
    rows = []
    for licence, packages in data.items():
        for package in packages:
            for version in package.get("versions", []):
                known = licence if licence and licence.lower() != "unknown" else "unknown"
                rows.append((package["name"], str(version), known))
    return rows, None


def step2_licences(clone: Path, starter: bool) -> StepResult:
    """Name, version and licence of every locked package and every tools.yaml entry.

    `starter` is not used to choose what is read: every repository is read the same way."""
    del starter
    tracked = _tracked(clone)
    uv_locks = [name for name in tracked if name.rsplit("/", 1)[-1] == "uv.lock"]
    pnpm_locks = [name for name in tracked if name.rsplit("/", 1)[-1] == "pnpm-lock.yaml"]
    problems = _install_missing(clone, uv_locks, pnpm_locks)
    notes = _notes(clone)
    rows: list[tuple[str, str, str, str]] = []
    for lock in uv_locks:
        rows += [(lock, *row) for row in _python_rows(clone, lock)]
    for lock in pnpm_locks:
        found, problem = _pnpm_rows(clone, lock)
        rows += [(lock, *row) for row in found]
        problems += [problem] if problem else []
    rows += [(TOOLS_FILE, str(tool.get("name")), str(tool.get("version", "")),
              str(tool.get("licence") or "").strip() or "unknown") for tool in _tools(clone)]
    lines, unknown = [], 0
    for where, name, version, licence in rows:
        if licence == "unknown" and (_norm(name), version) in notes:
            licence = f"{notes[(_norm(name), version)]} (from notes)"
        unknown += licence == "unknown"
        lines.append(f"{where} {name} {version} {licence}")
    lines += [f"{len(rows)} package(s), {unknown} with an unknown licence", *problems]
    state: State = "fail" if unknown or problems else "pass"
    return StepResult(2, "licences", state, lines=lines)


# --- step 3: secrets --------------------------------------------------------------------------

def step3_secrets(clone: Path, ref: str) -> StepResult:
    """The gate's scanner and its settings, on every commit reachable from `ref`."""
    scanner = shutil.which("gitleaks")
    if not scanner:
        return StepResult(3, "secrets", "not run", lines=["gitleaks not found: run make setup"])
    with tempfile.TemporaryDirectory() as tmp:
        # No files checked out: no .gitleaksignore of the clone is read.
        history = Path(tmp) / "history"
        git(Path(tmp), "clone", "-q", "--shared", "--no-checkout", str(clone), str(history))
        # --root: the first commit's diff too. -m: also what a merge commit itself added.
        done = run([scanner, "git", ".", f"--log-opts=--root -m {ref}",
                    *shlex.split(check.scan_flags())], history, fixed=True)
    if done.returncode == 0:
        return StepResult(3, "secrets", "pass")
    return StepResult(3, "secrets", "fail", lines=_tail(done))


# --- step 4: leaks ----------------------------------------------------------------------------

def _words(denylist: Path) -> re.Pattern[str] | None:
    """Case-insensitive whole words, as `grep -iwF`. Empty lines are no words."""
    try:
        text = denylist.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise CheckError("the word list is not UTF-8 text") from None
    words = [line.strip() for line in text.splitlines()]
    words = [word for word in words if word]
    if not words:
        return None
    alternatives = "|".join(re.escape(word) for word in sorted(words, key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)", re.IGNORECASE)


def _hits(text: str, words: re.Pattern[str] | None, path: str = "") -> bool:
    if words and words.search(text):
        return True
    return path.rsplit("/", 1)[-1] != "uv.lock" and bool(PRIVATE_ADDRESS.search(text))


def _diff_lines(clone: Path, ref: str) -> Iterator[tuple[str, str, str]]:
    """(commit, path, text) of every line that a commit reachable from `ref` added.

    Every line ever in the history was added by some commit, the first one included, so the
    added lines are enough. --cc also shows what a merge itself added; -a reads binary files
    as text."""
    command = ["git", "log", "-p", "-a", "--cc", "--root", "--no-textconv", "--no-color",
               "--no-ext-diff", "--format=@@commit %H", ref]
    with subprocess.Popen(command, cwd=clone, stdout=subprocess.PIPE, text=True,
                          errors="replace", env=_env(fixed=True)) as reader:
        assert reader.stdout is not None
        commit = path = ""
        width, in_hunk = 1, False
        for raw in reader.stdout:
            line = raw.rstrip("\n")
            if line.startswith("@@commit "):
                commit, path, in_hunk = line.split()[1], "", False
            elif line.startswith(("diff --git ", "diff --cc ", "diff --combined ")):
                path = line.split(" b/", 1)[-1] if line.startswith("diff --git") \
                    else line.split(" ", 2)[2]
                in_hunk = False
            elif line.startswith("@@"):
                width, in_hunk = len(line) - len(line.lstrip("@")) - 1, True
            elif in_hunk and "+" in line[:width]:
                yield commit, path, line[width:]
    if reader.returncode != 0:
        raise CheckError(f"git log -p {ref} failed")


def _paths(clone: Path, ref: str) -> Iterator[tuple[str, str]]:
    """(commit, path) of every path any commit reachable from `ref` touched, renamed and
    deleted ones too."""
    out = git(clone, "-c", "core.quotePath=false", "log", "--root", "-m", "--no-renames",
              "--name-only", "--format=@@commit %H", ref)
    commit = ""
    for line in out.splitlines():
        if line.startswith("@@commit "):
            commit = line.split()[1]
        elif line:
            yield commit, line


def _people(clone: Path, ref: str) -> set[str]:
    """Every author, committer and tagger, as `name <email>`."""
    people = set(git(clone, "log", "--format=%an <%ae>%n%cn <%ce>", ref).splitlines())
    people |= set(git(clone, "for-each-ref", f"--merged={ref}", "refs/tags",
                      "--format=%(taggername) %(taggeremail)").splitlines())
    return {person for person in people if person.strip()}


def step4_leaks(clone: Path, ref: str, denylist: Path) -> StepResult:
    """Words of the list and private addresses in the tracked files at `ref` (names and text),
    every path and every added line of its history, every commit message, the people, the tag
    names and the annotated tag messages."""
    words = _words(denylist)
    lines: list[str] = []
    for name in _tracked(clone):
        if _hits(name, words):
            lines.append(_cut(f"file {name}: name"))
        path = clone / name
        if path.is_symlink() or not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            if _hits(line, words, name):
                lines.append(_cut(f"file {name}:{number}: {line}"))
    for commit, name, line in _diff_lines(clone, ref):
        if _hits(line, words, name):
            lines.append(_cut(f"commit {commit} {name}: {line}"))
    for commit, name in _paths(clone, ref):
        if _hits(name, words):
            lines.append(_cut(f"commit {commit} path: {name}"))
    for commit, message in _messages(clone, ref):
        for line in message.splitlines():
            if _hits(line, words):
                lines.append(_cut(f"commit {commit} message: {line}"))
    lines += [_cut(f"person: {person}") for person in sorted(_people(clone, ref))
              if _hits(person, words)]
    for name, message in _tags(clone, ref):
        if _hits(name, words):
            lines.append(_cut(f"tag {name}: name"))
        for line in message.splitlines():
            if _hits(line, words):
                lines.append(_cut(f"tag {name} message: {line}"))
    lines.append(f"{len(lines)} match(es)")
    return StepResult(4, "leaks", "fail" if len(lines) > 1 else "pass", lines=lines)


def _messages(clone: Path, ref: str) -> list[tuple[str, str]]:
    out = git(clone, "log", "--format=%H%x00%B%x00", ref)
    parts = out.split("\0")
    return [(parts[i].strip(), parts[i + 1]) for i in range(0, len(parts) - 1, 2)]


def _tags(clone: Path, ref: str) -> list[tuple[str, str]]:
    """Every tag that points into the history of `ref`, and its message when annotated."""
    out = git(clone, "for-each-ref", f"--merged={ref}", "refs/tags",
              "--format=%(refname:strip=2)%00%(objecttype)%00%(contents)%00")
    parts = out.split("\0")
    tags = []
    for i in range(0, len(parts) - 2, 3):
        name, kind, message = parts[i].strip(), parts[i + 1], parts[i + 2]
        tags.append((name, message if kind == "tag" else ""))
    return tags


# --- step 5: people and links -----------------------------------------------------------------

def step5_people_and_links(clone: Path, ref: str) -> StepResult:
    """Print only, for a person to approve: authors, committers and taggers; every trailer and
    other `Key: value` line of the commit messages; the hosts of links in commit and tag
    messages."""
    people = _people(clone, ref)
    trailers = {line.strip() for line in
                git(clone, "log", "--format=%(trailers:only,unfold)", ref).splitlines()
                if line.strip()}
    texts = [message for _, message in _messages(clone, ref)]
    texts += [message for _, message in _tags(clone, ref)]
    hosts: set[str] = set()
    for text in texts:
        for line in text.splitlines():
            if KEY_VALUE.match(line.strip()):
                trailers.add(line.strip())
        hosts |= {host.lower() for host in LINK_HOST.findall(text)}
    lines = ["authors, committers and taggers:", *(f"  {p}" for p in sorted(people) if p.strip())]
    lines += ["trailers and other Key: value lines:", *(f"  {_cut(t)}" for t in sorted(trailers))]
    lines += ["link hosts:", *(f"  {host}" for host in sorted(hosts))]
    return StepResult(5, "people and links", "pass", lines=lines)


# --- steps 6 and 7: build and a new project ---------------------------------------------------

def is_starter(clone: Path) -> bool:
    return (clone / "factory" / "factory.mk").is_file() and (clone / "bootstrap.sh").is_file()


def _commands(n: int, name: str, folder: Path, commands: list[list[str]]) -> StepResult:
    lines = []
    for command in commands:
        start = time.monotonic()
        done = run(command, folder)
        took = time.monotonic() - start
        shown = " ".join(command)
        if done.returncode != 0:
            lines += [f"$ {shown}: fail ({took:.1f} s)", *_tail(done)]
            return StepResult(n, name, "fail", lines=lines)
        lines.append(f"$ {shown}: pass ({took:.1f} s)")
    return StepResult(n, name, "pass", lines=lines)


def step6_build(clone: Path, test: str | None) -> StepResult:
    """A starter: ./bootstrap.sh, make setup, make doctor, make check in the clone. Another
    repository: not applicable; its TEST runs instead (step6_test)."""
    del test
    if not is_starter(clone):
        return StepResult(6, "build", "not applicable", lines=["not a starter: TEST runs instead"])
    return _commands(6, "build", clone, [["./bootstrap.sh"], ["make", "setup"],
                                         ["make", "doctor"], ["make", "check"]])


def step6_test(clone: Path, test: str | None) -> StepResult:
    """The repository's own test command, run with sh in the clone."""
    if not test:
        return StepResult(6, "test", "not run", lines=["no TEST given: TEST=\"<command>\""])
    return _commands(6, "test", clone, [["sh", "-c", test]])


def step7_new_project(clone: Path) -> StepResult:
    """A second copy of the clone: make setup, make new-project NAME=trial, make check."""
    if not is_starter(clone):
        return StepResult(7, "new project", "not applicable", lines=["not a starter"])
    copy = clone.parent / "new-project"
    done = run(["git", "clone", "-q", "--no-hardlinks", str(clone), str(copy)], clone.parent)
    if done.returncode != 0:
        return StepResult(7, "new project", "fail", lines=[f"git clone failed: {_last(done)}"])
    try:
        return _commands(7, "new project", copy, [["make", "setup"],
                                                  ["make", "new-project", "NAME=trial"],
                                                  ["make", "check"]])
    finally:
        shutil.rmtree(copy, ignore_errors=True)


# --- the command ------------------------------------------------------------------------------

def _timed(n: int, name: str, step: Callable[..., StepResult], *args) -> StepResult:
    start = time.monotonic()
    try:
        result = step(*args)
    except CheckError as error:
        result = StepResult(n, name, "fail", lines=[str(error)])
    except Exception as error:   # a broken file of the clone: a fail with a reason, no traceback
        reason = str(error).splitlines()[0] if str(error) else ""
        result = StepResult(n, name, "fail", lines=[_cut(f"{type(error).__name__}: {reason}")])
    result.seconds = time.monotonic() - start
    return result


def run_steps(clone: Path, commit: str, denylist: Path, test: str | None,
              show: Callable[[StepResult], None]) -> list[StepResult]:
    """Steps 1, 3, 4, 5, 6, then 2 (it reads what step 6 installed) and 7."""
    results = []

    def add(result: StepResult) -> StepResult:
        results.append(result)
        show(result)
        return result

    add(_timed(1, "tracked files", step1_tracked, clone))
    add(_timed(3, "secrets", step3_secrets, clone, commit))
    add(_timed(4, "leaks", step4_leaks, clone, commit, denylist))
    add(_timed(5, "people and links", step5_people_and_links, clone, commit))
    starter = is_starter(clone)
    built = add(_timed(6, "build", step6_build, clone, test)).state == "pass"
    if not starter or test:
        tested = add(_timed(6, "test", step6_test, clone, test)).state == "pass"
        built = tested and (built or not starter)
    if built:
        add(_timed(2, "licences", step2_licences, clone, starter))
        add(_timed(7, "new project", step7_new_project, clone))
        return results
    add(StepResult(2, "licences", "not run", lines=["step 6 did not pass"]))
    if starter:
        add(StepResult(7, "new project", "not run", lines=["step 6 did not pass"]))
    else:
        add(_timed(7, "new project", step7_new_project, clone))
    return results


def _origin() -> str:
    done = run(["git", "remote", "get-url", "origin"], ROOT)
    if done.returncode != 0 or not done.stdout.strip():
        raise CheckError("this repository has no origin: give SOURCE=<git url or folder>")
    return done.stdout.strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="release_check.py", allow_abbrev=False,
                                     description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--denylist", default="")
    parser.add_argument("--source", default="")
    parser.add_argument("--ref", default="")
    parser.add_argument("--log", default="")
    parser.add_argument("--test", default="")
    args = parser.parse_args(argv)
    if not args.denylist:
        print("release-check: give the word list: make release-check DENYLIST=<path>",
              file=sys.stderr)
        return 2
    denylist = Path(args.denylist)
    try:
        if not denylist.is_file() or _words(denylist) is None:
            print("release-check: the word list (DENYLIST) is missing or empty", file=sys.stderr)
            return 2
    except CheckError as error:
        print(f"release-check: {error}", file=sys.stderr)
        return 2
    try:
        source = args.source or _origin()
    except CheckError as error:
        print(f"release-check: {error}", file=sys.stderr)
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="release-check-"))
    log_path = Path(args.log).resolve() if args.log else tmp / "release-check.log"
    lines: list[str] = []

    def out(line: str) -> None:
        print(line, flush=True)
        lines.append(line)

    def show(result: StepResult) -> None:
        out(f"step {result.n} {result.name}: {result.state} ({result.seconds:.1f} s)")
        for line in result.lines:
            out(f"  {line}")

    clone = tmp / "clone"
    try:
        try:
            commit, tag = fresh_clone(source, args.ref or "main", clone)
        except CheckError as error:
            out("commit unknown")
            out("tag: none")
            out(f"date: {datetime.datetime.now(datetime.UTC).date().isoformat()}")
            out(f"error: {error}")
            out("result: fail")
            return 1
        out(f"commit {commit}")
        out(f"tag: {tag}")
        out(f"date: {datetime.datetime.now(datetime.UTC).date().isoformat()}")
        results = run_steps(clone, commit, denylist, args.test or None, show)
        passed = all(result.state in ("pass", "not applicable") for result in results)
        out(f"result: {'pass' if passed else 'fail'}")
        return 0 if passed else 1
    finally:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        shutil.rmtree(clone, ignore_errors=True)
        print(f"log: {log_path}")


if __name__ == "__main__":
    sys.exit(main())
