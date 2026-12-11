"""Release the changelog: every entry file goes under a new version heading (issue #120).

  changelog_release.py --version x.y.z [--which product|factory] [--date YYYY-MM-DD]

`product` (the default) releases `CHANGELOG.md` from `changelog.d/`; `factory` releases
`factory/CHANGELOG.md` from `factory/changelog.d/`. The new heading `## x.y.z - <date>` comes
right after `## Unreleased`, which stays the first heading. Under it go the old lines under
`Unreleased` first, then one line from each entry file, in the order of the file names. The
entry files are then deleted; each folder's README.md stays. With nothing to release, nothing
changes. A version must be new and higher than the newest one. VERSION files are not touched:
a person changes them. Nothing is committed: git is the undo.
"""
from __future__ import annotations

import argparse
import datetime
import re
import sys
from pathlib import Path

import changelog_check as cc

WHICH = {"product": (cc.FILE, cc.ENTRY_DIR), "factory": (cc.FACTORY_FILE, cc.FACTORY_ENTRY_DIR)}
HEADING = re.compile(r"##(?!#)")


class ReleaseError(Exception):
    """The release cannot be made. Nothing was changed."""


def entry_files(root: Path, folder: str) -> list[Path]:
    """The entry files of the folder, sorted by file name."""
    place = root / folder
    if not place.is_dir():
        return []
    return sorted((path for path in place.iterdir()
                   if cc.is_entry(f"{folder}/{path.name}", folder)
                   and (path.is_symlink() or path.is_file())),
                  key=lambda path: path.name)


def released(text: str, version: str, date: str, entries: list[str]) -> str | None:
    """The new text of the changelog, or None when there is nothing to release."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ReleaseError(f"version {version} is not <major>.<minor>.<patch>")
    try:
        newest = cc.latest(text)
    except cc.ChangelogError as error:
        raise ReleaseError(str(error)) from None
    if newest is not None and cc._key(version) <= cc._key(newest):
        raise ReleaseError(f"version {version} is not higher than the newest one, {newest}")
    lines = text.splitlines(keepends=True)
    start = next(i for i, line in enumerate(lines)
                 if HEADING.match(line) and line[2:].strip() == cc.UNRELEASED)
    end = next((i for i in range(start + 1, len(lines)) if HEADING.match(lines[i])), len(lines))
    old = "".join(lines[start + 1:end]).strip("\n")
    body = "\n".join(part for part in (old, *entries) if part)
    if not body:
        return None
    rest = "".join(lines[end:])
    new = "".join(lines[:start]) + f"## {cc.UNRELEASED}\n\n## {version} - {date}\n\n{body}\n"
    return new + (f"\n{rest}" if rest else "")


def release(root: Path, which: str, version: str, date: str) -> list[str]:
    """Writes the changelog and deletes the entry files. Gives what was done, one line each."""
    name, folder = WHICH[which]
    try:
        text = (root / name).read_text(encoding="utf-8")
    except OSError:
        raise ReleaseError(f"{name} is missing") from None
    files = entry_files(root, folder)
    links = [f"{folder}/{path.name}" for path in files if path.is_symlink()]
    if links:
        raise ReleaseError(f"an entry file is a link, which is never followed: {', '.join(links)}")
    entries = {}
    for path in files:
        try:
            entries[f"{folder}/{path.name}"] = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            raise ReleaseError(f"{folder}/{path.name} cannot be read as UTF-8 text") from None
    bad = cc.entry_problems(entries)
    if bad:
        raise ReleaseError("\n".join(bad))
    new = released(text, version, date, [entries[key].strip("\n") for key in entries])
    if new is None:
        return [f"nothing to release: no entry file in {folder}/ and no line under "
                f"'{cc.UNRELEASED}' in {name}"]
    (root / name).write_text(new, encoding="utf-8")
    for path in files:
        try:
            path.unlink()
        except OSError as error:
            raise ReleaseError(
                f"{name} is written, but {folder}/{path.name} could not be deleted "
                f"({error.strerror or error}). The release is half done; git is the undo: "
                f"git checkout -- {name} {folder}") from None
    return [f"{name}: {version} - {date}, {len(files)} entry file(s) moved and deleted",
            *(f"  deleted {key}" for key in entries)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True, help="the new version, x.y.z")
    parser.add_argument("--which", choices=sorted(WHICH), default="product")
    parser.add_argument("--date", default=datetime.date.today().isoformat(),
                        help="the date of the heading (default: today)")
    parser.add_argument("--root", default=".", help="the repository (default: here)")
    args = parser.parse_args(argv)
    try:
        datetime.date.fromisoformat(args.date)
    except ValueError:
        print(f"changelog-release: the date {args.date} is not YYYY-MM-DD", file=sys.stderr)
        return 2
    try:
        done = release(Path(args.root).resolve(), args.which, args.version, args.date)
    except ReleaseError as error:
        tail = "" if "half done" in str(error) else ". Nothing was changed."
        print(f"changelog-release: {error}{tail}", file=sys.stderr)
        return 2
    print("\n".join(done))
    return 0


if __name__ == "__main__":
    sys.exit(main())
