"""The rule for CHANGELOG.md, and the reader of the version for the release job.

A change to the product needs a new entry file `changelog.d/<issue>-<short-name>.md` (one line
that starts with `- `), or, as before, one new line under `Unreleased`. One file per change, so
two pull requests never edit the same line (issue #120). A released section may never
change. The file has a title, then `## Unreleased` as its first heading, then the released
versions, newest first,
each as `## <major>.<minor>.<patch> - <YYYY-MM-DD>`. A change is one line that starts with `- `.

The change is what differs from the merge base of `<base>` and HEAD (the same as
`git diff <base>...HEAD`), with the staged and unstaged edits of tracked files added, as
`diff-cover` of the coverage rule reads it. Both rules judge the same set of files.

The rule for CHANGELOG.md runs only where the setting CHANGELOG_RECORD is `on` (issue #333):
on in the starter; off, or no line, on a project, until a team that ships versions to its
customers turns it on. The gate reads it from its own settings (`record_on`).
"""
from __future__ import annotations

import argparse
import datetime
import os
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

import product_paths
import progress_check

FILE = "CHANGELOG.md"
ENTRY_DIR = "changelog.d"
FACTORY_ENTRY_DIR = "factory/changelog.d"
UNRELEASED = "Unreleased"
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+) - (\d{4}-\d{2}-\d{2})")


class ChangelogError(Exception):
    """The file does not have the shape described above."""


# The reason of the gate's `not run  changelog` line (issue #338).
NO_CHANGELOG_RECORD = "no changelog record on this project (CHANGELOG_RECORD)"


def record_on(config: Mapping[str, str]) -> bool:
    """True when the settings keep a changelog entry per change (CHANGELOG_RECORD=on)."""
    return progress_check.record_is_on(config.get("CHANGELOG_RECORD"))


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def sections(text: str) -> dict[str, str]:
    """Heading name (`Unreleased` or the version) to the text under it.

    Trailing white space at the end of a line and blank lines around a section do not count.
    """
    found: dict[str, list[str]] = {}
    name = None
    previous: str | None = None
    for line in text.splitlines():
        if not re.match(r"##(?!#)", line):
            if name is not None:
                found[name].append(line.rstrip())
            continue
        heading = line[2:].strip()
        if heading == UNRELEASED:
            name = UNRELEASED
            if found and UNRELEASED not in found:
                raise ChangelogError(f"{UNRELEASED} must be the first heading in {FILE}.")
        else:
            match = VERSION.fullmatch(heading)
            if not match:
                raise ChangelogError(f"Heading '{line.rstrip()}' in {FILE} is not 'Unreleased' "
                                     "or '<major>.<minor>.<patch> - <YYYY-MM-DD>'.")
            name = ".".join(match.groups()[:3])
            try:
                datetime.date.fromisoformat(match.group(4))
            except ValueError:
                raise ChangelogError(f"Version {name} in {FILE} has a date that does not "
                                     "exist.") from None
            if previous is not None and previous != UNRELEASED and _key(name) >= _key(previous):
                if name in found:
                    raise ChangelogError(f"Version {name} is in {FILE} twice.")
                raise ChangelogError(f"Version {name} is out of order in {FILE}: "
                                     "the newest version comes first.")
        if name in found:
            raise ChangelogError(f"Heading '{name}' is in {FILE} twice.")
        found[name] = []
        previous = name
    if UNRELEASED not in found:
        raise ChangelogError(f"{FILE} has no '## {UNRELEASED}' heading.")
    return {key: "\n".join(lines).strip("\n") for key, lines in found.items()}


def latest(text: str) -> str | None:
    """The newest released version, or None."""
    versions = [name for name in sections(text) if name != UNRELEASED]
    return max(versions, key=_key) if versions else None


def _lines(section: str) -> set[str]:
    return {line for line in section.splitlines() if line.startswith("- ")}


def is_entry(path: str, folder: str) -> bool:
    """True for an entry file: `<folder>/<name>.md` right in the folder, not its README."""
    parent, _, name = path.rpartition("/")
    return parent == folder and name.endswith(".md") and name != "README.md"


# `<issue>-<short-name>.md`: the issue number, then lowercase words joined by `-`.
ENTRY_NAME = re.compile(r"[1-9][0-9]*-[a-z0-9]+(?:-[a-z0-9]+)*\.md")


def entry_problems(entries: dict[str, str | None]) -> list[str]:
    """An entry file is named `<issue>-<short-name>.md` and holds exactly one line, which
    starts with `- ` followed by text. A text of None is a link, which is never followed."""
    found = []
    for path, text in sorted(entries.items()):
        name = path.rpartition("/")[2]
        if not ENTRY_NAME.fullmatch(name):
            found.append(f"{path}: the name is not <issue>-<short-name>.md (the issue number, "
                         "then lowercase words joined by '-', like 42-login-page.md).")
        if text is None:
            found.append(f"{path} is a link, which is never followed. Write a plain file.")
            continue
        lines = text.strip("\n").splitlines()
        if not text.strip():
            found.append(f"{path} is empty. Write one line that starts with '- '.")
        elif len(lines) > 1:
            found.append(f"{path} has more than one line. One file holds one change.")
        elif not lines[0].startswith("- ") or not lines[0][2:].strip():
            found.append(f"{path} does not start with '- ' followed by text.")
    return found


def _unreleased_deletions(deleted: dict[str, str], before: dict[str, str],
                          now: dict[str, str]) -> list[str]:
    """An entry file that was there at the base may go only in a release: its line must
    stand under a version this change adds."""
    added = set().union(*(_lines(now[name]) for name in set(now) - set(before) - {UNRELEASED}))
    return [f"{path} was deleted, but its change is not released. Only a release "
            "(make changelog-release) deletes an entry file; restore it."
            for path, text in sorted(deleted.items()) if text.strip() not in added]


def _released_changes(before: dict[str, str], now: dict[str, str], name: str) -> list[str]:
    return [f"Released version {version} in {name} was changed or removed. "
            "A released section may not change."
            for version, text in before.items()
            if version != UNRELEASED and now.get(version) != text]


def _judge(changed_here: list[str], what: str, name: str, folder: str, old: str | None,
           new: str, entries: dict[str, str | None] | None,
           deleted: dict[str, str] | None,
           edited: dict[str, str | None] | None = None) -> list[str]:
    """The shared rule of both changelogs. `entries`: the entry files of `folder` this change
    adds, each with its text (None for a link). `deleted`: the entry files of the base that
    this change deletes, each with its text at the base. `edited`: the entry files of the base
    this change edits; they are checked, but none is the change's new entry."""
    try:
        now = sections(new)
    except ChangelogError as error:
        return [f"{name}: {error}" if name != FILE else str(error)]
    before: dict[str, str] = {}
    if old is not None:
        try:
            before = sections(old)
        except ChangelogError:
            before = {}      # An unreadable file at the base cannot be compared with.
    entries = entries or {}
    found = []
    added_line = bool(_lines(now[UNRELEASED]) - _lines(before.get(UNRELEASED, "")))
    added_version = bool(set(now) - set(before) - {UNRELEASED})
    if changed_here and not entries and not added_line and not added_version:
        found.append(f"The {what} changed ({', '.join(changed_here)}) but there is no new "
                     f"entry file {folder}/<issue>-<short-name>.md and no new line under "
                     f"'{UNRELEASED}' in {name}. Add the file, with one line that starts "
                     "with '- '.")
    found += entry_problems({**(edited or {}), **entries})
    found += _unreleased_deletions(deleted or {}, before, now)
    found += _released_changes(before, now, name)
    return found


def problems(changed: Sequence[str], old: str | None, new: str,
             entries: dict[str, str | None] | None = None,
             deleted: dict[str, str] | None = None,
             edited: dict[str, str | None] | None = None) -> list[str]:
    """What is wrong with `new`, given the changed paths, the file at the base, and the entry
    files of changelog.d/ that the change adds and deletes."""
    product = [path for path in changed if product_paths.needs_changelog(path)]
    return _judge(product, "product", FILE, ENTRY_DIR, old, new, entries, deleted, edited)


FACTORY_FILE = "factory/CHANGELOG.md"


def factory_problems(changed: Sequence[str], sources: set[str], old: str | None,
                     new: str, entries: dict[str, str | None] | None = None,
                     deleted: dict[str, str] | None = None,
                     edited: dict[str, str | None] | None = None) -> list[str]:
    """The rule for factory/CHANGELOG.md: a change to a file the installer copies or
    generates from needs a new entry file in factory/changelog.d/ or a new line under
    `Unreleased` (or a new version), so it reaches installed projects with its notes. A
    released section may never change."""
    factory = sorted(path for path in changed if path in sources and path != FACTORY_FILE)
    shown = factory[:5] + ([f"and {len(factory) - 5} more"] if len(factory) > 5 else [])
    return _judge(shown, "factory layer", FACTORY_FILE, FACTORY_ENTRY_DIR, old, new, entries,
                  deleted, edited)


def factory_report(root: Path, base: str, setting: str, sources: set[str]) -> tuple[int, str]:
    """0 and "", or 2 and the problems. Off unless the setting FACTORY_CHANGELOG_RULE is
    `required`: on in the starter, off in a project the installer set up."""
    if setting != "required":
        return 0, ""
    changed, problem, start = changed_files(root, base)
    if changed is None:
        return 2, f"factory changelog: {problem}"
    try:
        new = (root / FACTORY_FILE).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 2, f"{FACTORY_FILE} is missing. FACTORY_CHANGELOG_RULE=required needs it."
    done = _git(root, "show", f"{start}:{FACTORY_FILE}")
    old = done.stdout.decode("utf-8", errors="replace") if done.returncode == 0 else None
    found = factory_problems(changed, sources, old, new,
                             *entry_changes(root, start, FACTORY_ENTRY_DIR))
    return (2 if found else 0), "\n".join(found)


def _env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items()
            if not key.startswith("GIT_") or key == "GIT_INDEX_FILE"}


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, env=_env(),
                          check=False)


def _show(root: Path, ref: str) -> str | None:
    done = _git(root, "show", f"{ref}:{FILE}")
    return done.stdout.decode("utf-8", errors="replace") if done.returncode == 0 else None


def entry_changes(root: Path, start: str,
                  folder: str) -> tuple[dict[str, str | None], dict[str, str],
                                        dict[str, str | None]]:
    """The entry files of `folder` added since `start` (committed, staged, unstaged, or new and
    not yet known to git), each with its text (None for a link, never followed); and the
    entry files of `start` that are gone, each with its text at `start`; and the entry files
    of `start` that were edited or changed kind (M, T), read as the added ones. Only an added
    file is a new entry; an edited one is still checked."""
    listed = _git(root, "diff", "--no-renames", "--name-status", "-z", start, "--", folder)
    others = _git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", folder)
    words = [os.fsdecode(raw) for raw in listed.stdout.split(b"\0") if raw]
    pairs = list(zip(words[::2], words[1::2], strict=False))
    pairs += [("A", os.fsdecode(raw)) for raw in others.stdout.split(b"\0") if raw]
    added: dict[str, str | None] = {}
    deleted: dict[str, str] = {}
    edited: dict[str, str | None] = {}
    for status, path in pairs:
        if not is_entry(path, folder):
            continue
        full = root / path
        into = added if status == "A" else edited if status in ("M", "T") else None
        if into is not None and full.is_symlink():
            into[path] = None
        elif into is not None and full.is_file():
            into[path] = full.read_bytes().decode("utf-8", errors="replace")
        elif status == "D":
            done = _git(root, "show", f"{start}:{path}")
            deleted[path] = done.stdout.decode("utf-8", errors="replace")
    return added, deleted, edited


def changed_files(root: Path, base: str, *,
                  deleted: bool = True,
                  untracked: bool = False) -> tuple[list[str] | None, str, str]:
    """The paths that differ from the merge base of `base` and HEAD, and that merge base.

    The staged and unstaged edits of tracked files count. With `deleted=False` a path that
    was deleted is left out. With `untracked=True` the new files git does not know yet, and
    does not ignore, count too (issue #140: the gate parts). When git cannot answer, the list
    is None and the text says why.
    """
    merge_base = _git(root, "merge-base", base, "HEAD")
    if merge_base.returncode != 0:
        return None, (f"cannot compare with '{base}' in this repository. Run: git fetch origin, "
                      "or, in a new repository, push the default branch first "
                      "(see the install guide)"), ""
    start = merge_base.stdout.decode().strip()
    # --no-renames: a rename is a deletion and an addition, so both paths are judged.
    kinds = () if deleted else ("--diff-filter=d",)
    names = _git(root, "diff", "--no-renames", "--name-only", "-z", *kinds, start)
    if names.returncode != 0:
        return None, f"git could not list the changed files: {names.stderr.decode()}", start
    listed = names.stdout
    if untracked:
        others = _git(root, "ls-files", "--others", "--exclude-standard", "-z")
        if others.returncode != 0:
            return None, f"git could not list the new files: {others.stderr.decode()}", start
        listed += b"\0" + others.stdout
    return [os.fsdecode(raw) for raw in listed.split(b"\0") if raw], "", start


def report(root: Path, base: str) -> tuple[int, str]:
    """0 and "", or 2 and the problems."""
    changed, problem, start = changed_files(root, base)
    if changed is None:
        return 2, f"changelog: {problem}"
    try:
        new = (root / FILE).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 2, f"{FILE} is missing. Every change keeps it."
    found = problems(changed, _show(root, start), new, *entry_changes(root, start, ENTRY_DIR))
    return (2 if found else 0), "\n".join(found)


def main(argv: list[str] | None = None) -> int:
    """The raw rule: `--base` checks whatever CHANGELOG_RECORD says. The gate goes through
    product_check.py, which runs the rule only where CHANGELOG_RECORD is on."""
    parser = argparse.ArgumentParser(description=__doc__)
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--base", help="compare <base>...HEAD")
    what.add_argument("--latest", action="store_true", help="print the newest released version")
    what.add_argument("--section", metavar="VERSION", help="print the text of one version")
    parser.add_argument("--root", default=".", help="the repository (default: here)")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.base is not None:
        code, text = report(root, args.base)
        if text:
            print(text, file=sys.stderr)
        return code
    try:
        parsed = sections((root / FILE).read_text(encoding="utf-8"))
    except (OSError, ChangelogError) as error:
        print(error, file=sys.stderr)
        return 2
    if args.latest:
        version = latest((root / FILE).read_text(encoding="utf-8"))
        if version is None:
            print(f"No released version in {FILE}.", file=sys.stderr)
            return 2
        print(version)
        return 0
    if args.section == UNRELEASED or args.section not in parsed:
        print(f"No released version {args.section} in {FILE}.", file=sys.stderr)
        return 2
    print(parsed[args.section])
    return 0


if __name__ == "__main__":
    sys.exit(main())
