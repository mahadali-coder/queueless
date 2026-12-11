"""Fail when a commit names a step that has no entry in the progress record.

A step is recorded by its own file `progress/steps/<STEP>.md` (issue #120: one file per step,
so two pull requests never edit the same line). No shared list is needed (issue #170). During the
move-over, a project that still has the old list also keeps it: a line (or a progress heading) in
the file PROGRESS_FILE names (`progress/step-index.txt` by default) counts too, if the file exists.

One commit needs no entry: the empty commit `Start #<n>` that `make start` makes (step
P2-S56). It changes no file, so it has nothing to record. It carries a Step line and may carry a
Co-Authored-By trailer (step P2-S71); its step needs no entry yet, as the first task commit adds
it. A bare `Start #<n>` is still accepted, so old history passes; the check does not force the
Step line on a new start commit, `make start` does.

The step record is the starter's own build journal (issue #333). The setting STEP_RECORD of
.factory/config.env says whether a repository keeps it: `on` in the starter; `off`, or no line,
on a project, where the issue number is the link. With it off the check is not run and says so;
a Step line that is there is fine. The gate passes the value of its own settings with
--step-record, so a change cannot turn the check off for itself.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

STEP_ID = r"P\d+-S\d+[a-z]?"
TRAILER_RE = re.compile(rf"^Step:\s*({STEP_ID})\s*$", re.MULTILINE)
HEADING_RE = re.compile(rf"^##\s.*?\b({STEP_ID})\b")
BARE_RE = re.compile(rf"^({STEP_ID})\s*$")
DEFAULT_FILE = "progress/step-index.txt"
STEPS_DIR = "progress/steps"
DEFAULT_RANGE = "origin/main..HEAD"
CONFIG = ".factory/config.env"
NOT_RUN = "progress check: not run: no step record on this project (STEP_RECORD is not on)"
NO_STEP_RECORD = "no step record on this project"
# Exactly what `make start` writes; the bare `Start #<n>` of old history stays accepted.
START_SHAPE_RE = re.compile(
    rf"Start #[1-9][0-9]*(\n\nStep: {STEP_ID}(\n\nCo-Authored-By: [^<>\n]+ <[^<>\n]+>)?)?")


class RangeError(Exception):
    """Git could not list the commits of the given range."""


def steps_in_commits(repo: Path, rev_range: str) -> tuple[dict[str, list[str]], list[str]]:
    """Return ({step id: [short commit ids]}, [short ids of commits with no Step line])."""
    done = subprocess.run(
        ["git", "-C", str(repo), "log", "--no-merges", "--format=%H%x1f%T%x1f%P%x1f%B%x1e",
         rev_range, "--"],
        capture_output=True, text=True,
    )
    if done.returncode != 0:
        first = (done.stderr.strip().splitlines() or ["unknown git error"])[0]
        raise RangeError(f"cannot read commits for range '{rev_range}': {first}")
    steps: dict[str, list[str]] = {}
    without: list[str] = []
    for chunk in done.stdout.split("\x1e"):
        chunk = chunk.strip()
        if "\x1f" not in chunk:
            continue
        sha, tree, parents, body = chunk.split("\x1f", 3)
        if _is_start_commit(repo, tree, parents, body):
            continue
        ids = TRAILER_RE.findall(body)
        if not ids:
            without.append(sha[:10])
        for step in ids:
            steps.setdefault(step, []).append(sha[:10])
    return steps, without


def _is_start_commit(repo: Path, tree: str, parents: str, body: str) -> bool:
    """The empty commit of `make start`: the message is `Start #<n>`, and then only a Step line
    and a Co-Authored-By trailer, it has one parent, and its files are the parent's files."""
    if not START_SHAPE_RE.fullmatch(body.strip()) or len(parents.split()) != 1:
        return False
    done = subprocess.run(["git", "-C", str(repo), "rev-parse", f"{parents.strip()}^{{tree}}"],
                          capture_output=True, text=True)
    return done.returncode == 0 and done.stdout.strip() == tree


def entry_ids(progress_file: Path) -> set[str]:
    """Step IDs that have an entry: a '## ' heading with the ID, or a line that is only the ID."""
    found: set[str] = set()
    for line in progress_file.read_text(encoding="utf-8").splitlines():
        match = HEADING_RE.match(line) or BARE_RE.match(line)
        if match:
            found.add(match.group(1))
    return found


def step_files(root: Path) -> set[str]:
    """Step IDs that have their own file `progress/steps/<STEP>.md`."""
    folder = root / STEPS_DIR
    if not folder.is_dir():
        return set()
    return {path.name[:-3] for path in folder.iterdir()
            if path.name.endswith(".md") and re.fullmatch(STEP_ID, path.name[:-3])
            and path.is_file()}


def read_setting(root: Path, name: str, default: str) -> str:
    """The environment wins, then .factory/config.env, then the default."""
    if os.environ.get(name):
        return os.environ[name]
    config = root / ".factory" / "config.env"
    if config.is_file():
        for line in config.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == name and value.strip():
                return value.strip().strip("\"'")
    return default


def _record_word(value: str | None) -> str:
    """The value without spaces and one pair of quotes, in lower case."""
    word = (value or "").strip()
    if len(word) >= 2 and word[0] == word[-1] and word[0] in "\"'":
        word = word[1:-1].strip()
    return word.lower()


def record_is_on(value: str | None) -> bool:
    """The one reader of STEP_RECORD and CHANGELOG_RECORD: on only for `on` in any case
    (`value.strip().lower() == "on"`, as next_task.py's QueueConfig reads it); anything else,
    nothing or a typing slip, is off."""
    return _record_word(value) == "on"


def record_value(value: str | None) -> str:
    """`on` or `off`, by record_is_on."""
    return "on" if record_is_on(value) else "off"


def record_problem(name: str, value: str | None) -> str | None:
    """A value that is not on, off or empty, named in plain words; None when it is one."""
    if _record_word(value) in ("on", "off", ""):
        return None
    return f"{name}={(value or '').strip()} is not on or off: read as off"


def record_reason(reason: str, name: str, value: str | None) -> str:
    """The reason a check is not run, with a bad value named after it."""
    problem = record_problem(name, value)
    return f"{reason}; {problem}" if problem else reason


def raw_record(root: Path, name: str) -> str | None:
    """The value of the last line `<name>=` of the repository's .factory/config.env, as
    written; None with no file or no line. Read from the file only, never the environment."""
    path = root / CONFIG
    found: str | None = None
    try:
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
    except (OSError, UnicodeDecodeError):
        text = ""
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == name and not key.lstrip().startswith("#"):
            found = value
    return found


def record_setting(root: Path, name: str) -> str:
    """STEP_RECORD or CHANGELOG_RECORD of the repository's .factory/config.env, `on` or `off`.
    Read from the file only, never from the environment; no file or no line means `off`."""
    return record_value(raw_record(root, name))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--range", dest="rev_range",
                        default=os.environ.get("PROGRESS_RANGE") or DEFAULT_RANGE)
    parser.add_argument("--step-record", choices=("on", "off"), default=None,
                        help="on or off; default: STEP_RECORD of .factory/config.env")
    args = parser.parse_args(argv)
    root = Path(args.repo).resolve()
    raw = args.step_record or raw_record(root, "STEP_RECORD")
    if not record_is_on(raw):
        print(record_reason(NOT_RUN, "STEP_RECORD", raw))
        return 0

    progress_file = Path(read_setting(root, "PROGRESS_FILE", DEFAULT_FILE))
    if not progress_file.is_absolute():
        progress_file = root / progress_file
    if not progress_file.is_file() and not (root / STEPS_DIR).is_dir():
        print(f"no folder {STEPS_DIR}/ and no old list {progress_file}: add "
              f"{STEPS_DIR}/<step ID>.md for each step")
        return 2

    try:
        steps, without = steps_in_commits(root, args.rev_range)
    except RangeError as error:
        print(error)
        return 2

    known = step_files(root) | (entry_ids(progress_file) if progress_file.is_file() else set())
    missing = {step: shas for step, shas in steps.items() if step not in known}
    for sha in without:
        print(f"commit {sha} has no Step line. End the commit message with: Step: P<phase>-S<step>")
    for step, shas in sorted(missing.items()):
        print(f"step {step} has no entry: add {STEPS_DIR}/{step}.md (or a line in "
              f"{progress_file}) (commits: {', '.join(shas)})")
    if without or missing:
        return 2
    print(f"progress check passed: {len(steps)} step(s) in '{args.rev_range}', all recorded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
