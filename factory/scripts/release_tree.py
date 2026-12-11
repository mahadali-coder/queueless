"""The starter release's control files, recorded (issue #382): factory/RELEASE_TREE.

The record is one line, `<version> <hash>`. The hash is a SHA-256 of git's listing
(`git ls-tree -r`) of every control file (the guard's list: factory/, .github/, AGENTS.md,
Makefile and the rest) except the record itself and the control files that set-up writes into a
new project (.factory/config.env, CODEOWNERS). The release steps write it
(`release_tree.py --write`, docs/guides/releasing.md) and the release job checks it against the
commit it tags (`release_tree.py --check`).

The gate reads it on a new project's first push: when the project's control files are those of
the release, the factory's own tests passed in the starter's CI already, and only those that
read the project's settings run (pytest -m project_values). No network is used. Anything unsure
(no record, a malformed one, another version, another hash, a change not committed) runs every
test, and one line says why.

  release_tree.py --write [--root DIR]        write the record for HEAD
  release_tree.py --check [--root DIR] [REV]  exit 0 when the record at REV fits REV (HEAD)
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import factory_tests

RECORD = "factory/RELEASE_TREE"
VERSION_FILE = "factory/VERSION"
# The control files set-up writes into a new project (factory/setup/first_push.py): they hold
# the project's own values, so the tests that read them carry the project_values mark instead.
SET_UP_WRITES = (".factory/config.env", "CODEOWNERS")
LINE = re.compile(r"(\d+\.\d+\.\d+) ([0-9a-f]{64})")


def compared(name: str) -> bool:
    """Is this path part of the recorded hash?"""
    lower = name.lower()
    return (factory_tests.is_control(name) and lower != RECORD.lower()
            and lower not in {path.lower() for path in SET_UP_WRITES})


def _git(root: Path, env: Mapping[str, str] | None, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False,
                          env=dict(env) if env is not None else None)


def tree_hash(root: Path, rev: str = "HEAD", env: Mapping[str, str] | None = None) -> str | None:
    """The hash of the compared files at `rev`; None when git cannot list them."""
    done = _git(root, env, "ls-tree", "-r", "-z", "--full-tree", rev)
    if done.returncode != 0:
        return None
    digest = hashlib.sha256()
    for entry in sorted(done.stdout.split(b"\0")):
        if not entry or b"\t" not in entry:
            continue
        name = os.fsdecode(entry.split(b"\t", 1)[1])
        if compared(name):
            digest.update(entry + b"\n")
    return digest.hexdigest()


def read_record(text: str | None) -> tuple[str, str] | None:
    """(version, hash), or None when the text is not one well-formed line."""
    found = LINE.fullmatch((text or "").strip())
    return (found.group(1), found.group(2)) if found else None


def version_at(root: Path) -> str:
    try:
        return (root / VERSION_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def dirty(root: Path, env: Mapping[str, str] | None = None) -> list[str] | None:
    """The compared files that differ on disk from HEAD (changed, staged, new and not ignored).
    None when git cannot say."""
    done = _git(root, env, "status", "--porcelain", "-z", "--untracked-files=all")
    if done.returncode != 0:
        return None
    found: list[str] = []
    fields = done.stdout.split(b"\0")
    i = 0
    while i < len(fields):
        record = fields[i]
        i += 1
        if len(record) < 4:
            continue
        found.append(os.fsdecode(record[3:]))
        if b"R" in record[:2] or b"C" in record[:2]:
            if i < len(fields) and fields[i]:
                found.append(os.fsdecode(fields[i]))
            i += 1
    return [name for name in found if compared(name)]


def record_differs(root: Path, env: Mapping[str, str] | None = None) -> bool:
    """Is the record on disk not the committed one (changed, staged, new or deleted)? The
    hash leaves it out, so this check covers it: a record not committed never counts."""
    done = _git(root, env, "status", "--porcelain", "-z", "--untracked-files=all", "--", RECORD)
    return done.returncode != 0 or bool(done.stdout.strip(b"\0"))


def _record_text(root: Path, gate: Path, env: Mapping[str, str] | None) -> str | None:
    """The record the gate trusts. When the gate is the project's own folder (the local gate
    and the pre-push hook), the committed one, `HEAD:factory/RELEASE_TREE`; otherwise (CI) the
    gate's own copy, checked out from main."""
    try:
        own = gate.resolve() == root.resolve()
    except OSError:
        own = False
    if own:
        shown = _git(root, env, "show", f"HEAD:{RECORD}")
        return shown.stdout.decode("utf-8", errors="replace") if shown.returncode == 0 else None
    try:
        return (gate / RECORD).read_text(encoding="utf-8")
    except OSError:
        return None


def matches(root: Path, gate: Path, env: Mapping[str, str] | None = None) -> tuple[bool, str]:
    """Do the control files of `root` equal the starter release recorded in RELEASE_TREE (the
    committed one, or the gate's copy in CI)? (yes, the release's version) or (no, why: one
    short reason)."""
    if record_differs(root, env):
        return False, f"{RECORD} differs from the last commit"
    text = _record_text(root, gate, env)
    if text is None:
        return False, f"{RECORD} is missing"
    record = read_record(text)
    if record is None:
        return False, f"{RECORD} is not one line '<version> <hash>'"
    version, recorded = record
    current = version_at(root)
    if version != current:
        return False, f"{RECORD} names {version}, but {VERSION_FILE} is {current or 'missing'}"
    changed = dirty(root, env)
    if changed is None:
        return False, "git could not list the files not committed"
    if changed:
        more = f" and {len(changed) - 1} more" if len(changed) > 1 else ""
        return False, f"a control file differs from the last commit: {changed[0]}{more}"
    found = tree_hash(root, "HEAD", env)
    if found != recorded:
        return False, f"the control files differ from those of the starter release {version}"
    return True, version


def write(root: Path) -> tuple[int, str]:
    version = version_at(root)
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        return 2, f"{VERSION_FILE} does not hold a version x.y.z"
    changed = dirty(root)
    if changed is None or changed:
        return 2, ("commit the release's changes first: the record describes the last commit; "
                   f"not committed: {', '.join((changed or ['(git could not say)'])[:3])}")
    found = tree_hash(root)
    if found is None:
        return 2, "git could not list the files of HEAD"
    (root / RECORD).write_text(f"{version} {found}\n", encoding="utf-8")
    return 0, f"{RECORD}: {version} {found}. Commit it with the release."


def check_rev(root: Path, rev: str) -> tuple[int, str]:
    shown = _git(root, None, "show", f"{rev}:{RECORD}")
    if shown.returncode != 0:
        return 2, f"{RECORD} is missing at {rev}. Run: python3 factory/scripts/release_tree.py " \
                  "--write, and commit it"
    record = read_record(shown.stdout.decode("utf-8", errors="replace"))
    if record is None:
        return 2, f"{RECORD} at {rev} is not one line '<version> <hash>'"
    version = _git(root, None, "show", f"{rev}:{VERSION_FILE}").stdout.decode().strip()
    if record[0] != version:
        return 2, f"{RECORD} names {record[0]}, but {VERSION_FILE} at {rev} is {version}"
    found = tree_hash(root, rev)
    if found != record[1]:
        return 2, (f"{RECORD} does not fit {rev}: a control file changed after it was written. "
                   "Run: python3 factory/scripts/release_tree.py --write on that commit, and "
                   "commit it")
    return 0, f"{RECORD} fits {rev}: {version}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="write the record for HEAD")
    mode.add_argument("--check", action="store_true", help="check the record at REV")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("rev", nargs="?", default="HEAD")
    args = parser.parse_args(argv)
    code, line = write(args.root) if args.write else check_rev(args.root, args.rev)
    print(line, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main())
