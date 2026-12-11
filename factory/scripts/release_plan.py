"""What the release job releases, decided before any token is used (issue #406).

release.yml runs this with python3 (the standard library only) on the commit it may tag:

  release_plan.py --event workflow_run|workflow_dispatch --sha <commit> [--conclusion <c>]
                  [--factory on] --notes <file> --output <file> [--root DIR] [--main origin/main]
  release_plan.py --notes-of <version> [--factory on] [--sha <commit>] [--root DIR]
                  (prints the notes alone, for a release made by hand)

- The commit must be on main (`--main`, origin/main of the checkout); otherwise no release.
- After factory-check (`workflow_run`), only where FACTORY_RELEASE is `on` (the starter), and
  only when the commit changes factory/VERSION or factory/RELEASE_TREE against its first
  parent and its version has no tag yet; and then only when that run of factory-check ended
  in success. A red run (or none) means no tag.
- By hand (`workflow_dispatch`, main's HEAD): where FACTORY_RELEASE is `on`, main's HEAD must
  itself be a release commit, or nothing is released (never another commit's version on it;
  to release an earlier release commit, re-run its own release run). In a project, the newest
  version of CHANGELOG.md, as before. The token step checks factory-check's runs on the commit.
- The version: factory/VERSION of the commit where FACTORY_RELEASE is `on`; otherwise the
  newest version of CHANGELOG.md (a project's own release), as before.
- A release of the factory (FACTORY_RELEASE on, or factory/VERSION is the version) needs
  factory/RELEASE_TREE to fit the commit (`release_tree.py --check`): if main moved before the
  merge so it no longer fits, no tag.
- The notes: "## Product" and "## Factory", the version's sections of CHANGELOG.md and
  factory/CHANGELOG.md, for the factory; the product's section alone for a project.

Every file is read from the commit (`git show <commit>:<path>`), never from the folder. It
writes `release=yes|no` (and `version=`) to --output and prints one line that says why. Exit 0:
released or nothing to release; exit 1: no release where one was asked for.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

import changelog_check as cc
import release_tree

GUIDE = "docs/guides/releasing.md"


class NoRelease(Exception):
    """One line: why this commit is not released."""

    def __init__(self, line: str, failed: bool = True) -> None:
        super().__init__(line)
        self.failed = failed


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          check=False)


def shown(root: Path, sha: str, path: str) -> str | None:
    done = _git(root, "show", f"{sha}:{path}")
    return done.stdout if done.returncode == 0 else None


def is_release_commit(root: Path, sha: str) -> bool:
    """Does the commit change factory/VERSION or factory/RELEASE_TREE against its first parent?
    A merge commit or a squash brings both; a rebase merge ends with the record's own commit;
    a record written again after main moved (releasing.md) changes only the record."""
    parent = _git(root, "rev-parse", "-q", "--verify", f"{sha}^1^{{commit}}")
    if parent.returncode != 0:
        return True                                        # the first commit adds them
    return any(shown(root, parent.stdout.strip(), path) != shown(root, sha, path)
               for path in (release_tree.VERSION_FILE, release_tree.RECORD))


def section(root: Path, sha: str, path: str, version: str) -> str | None:
    text = shown(root, sha, path)
    if text is None:
        return None
    try:
        found = cc.sections(text).get(version)
    except cc.ChangelogError:
        return None
    return found.strip("\n") if found and found.strip() else None


def plan(root: Path, event: str, sha: str, conclusion: str, factory: bool,
         main: str = "origin/main") -> tuple[str, str]:
    """(version, notes), or NoRelease."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise NoRelease(f"release: '{sha}' is not a full commit id: no release")
    short = sha[:12]
    if _git(root, "merge-base", "--is-ancestor", sha, main).returncode != 0:
        raise NoRelease(f"release: {short} is not on main: no release")
    if event == "workflow_run":
        if not factory:
            raise NoRelease("release: the repository variable FACTORY_RELEASE is not on: a merge "
                            "releases nothing here", failed=False)
        if not is_release_commit(root, sha):
            raise NoRelease(f"release: {short} does not change {release_tree.VERSION_FILE}: "
                            "nothing to release", failed=False)
        if conclusion != "success":
            raise NoRelease(f"release: factory-check on {short} ended in "
                            f"{conclusion or 'nothing'}: no tag")
    elif event != "workflow_dispatch":
        raise NoRelease(f"release: the event {event or '(none)'} never releases")
    elif factory and not is_release_commit(root, sha):
        raise NoRelease(f"release: {short} (main's HEAD) does not change "
                        f"{release_tree.VERSION_FILE}: no release; to release an earlier "
                        "release commit, re-run its own release run")
    own = (shown(root, sha, release_tree.VERSION_FILE) or "").strip()
    if factory:
        version = own
    else:
        try:
            version = cc.latest(shown(root, sha, cc.FILE) or "") or ""
        except cc.ChangelogError as error:
            raise NoRelease(f"release: {cc.FILE} of {short}: {error}") from None
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        where = release_tree.VERSION_FILE if factory else cc.FILE
        raise NoRelease(f"release: the version in {where} of {short} is not "
                        "<major>.<minor>.<patch>: no release")
    if event == "workflow_run" and _git(root, "rev-parse", "-q", "--verify",
                                        f"refs/tags/v{version}").returncode == 0:
        raise NoRelease(f"release: v{version} is released already: nothing to release",
                        failed=False)
    if factory or own == version:
        code, line = release_tree.check_rev(root, sha)
        if code != 0:
            raise NoRelease(f"release: {line}; no tag ({GUIDE}, 'If main moved')")
    return version, notes(root, sha, version, factory)


def notes(root: Path, sha: str, version: str, factory: bool) -> str:
    """The release notes of `version` as the commit has them, or NoRelease."""
    short = sha[:12]
    product = section(root, sha, cc.FILE, version)
    if not factory:
        if product is None:
            raise NoRelease(f"release: {cc.FILE} of {short} has no section {version}")
        return product + "\n"
    ours = section(root, sha, cc.FACTORY_FILE, version)
    if ours is None:
        raise NoRelease(f"release: {cc.FACTORY_FILE} of {short} has no section {version}: "
                        "no release")
    return f"## Product\n\n{product or 'No change.'}\n\n## Factory\n\n{ours}\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--event")
    parser.add_argument("--sha", default="")
    parser.add_argument("--conclusion", default="")
    parser.add_argument("--factory", default="", help="`on` where this repository releases "
                        "the factory itself (the variable FACTORY_RELEASE)")
    parser.add_argument("--notes", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--notes-of", metavar="VERSION", help="print the release notes of this "
                        "version, as the job builds them, and nothing else (--sha: HEAD)")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--main", default="origin/main")
    args = parser.parse_args(argv)
    factory = args.factory.strip().lower() == "on"
    if args.notes_of is not None:
        sha = args.sha or "HEAD"
        try:
            sys.stdout.write(notes(args.root.resolve(), sha, args.notes_of, factory))
        except NoRelease as why:
            print(why, file=sys.stderr)
            return 1
        return 0
    if args.event is None or args.notes is None or args.output is None:
        parser.error("--event, --notes and --output are required (or give --notes-of)")
    try:
        version, text = plan(args.root.resolve(), args.event, args.sha, args.conclusion,
                              factory, args.main)
    except NoRelease as why:
        with args.output.open("a", encoding="utf-8") as out:
            out.write("release=no\n")
        print(why)
        return 1 if why.failed else 0
    args.notes.write_text(text, encoding="utf-8")
    with args.output.open("a", encoding="utf-8") as out:
        out.write(f"release=yes\nversion={version}\n")
    print(f"release: v{version} on {args.sha[:12]}: "
          + ("factory-check is green and the record fits" if args.event == "workflow_run"
             else "ready; the next step checks factory-check's runs on it"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
