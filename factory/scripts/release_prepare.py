"""Prepare a starter release in one command (issue #406): `make release VERSION=x.y.z STEP=<step>`.

Every preparation step of docs/guides/releasing.md, in its order:

  1. `make changelog-release` for the product, then for the factory (WHICH=factory);
  2. `factory/VERSION`;
  3. the line "Version x.y.z." of README.md and of docs/STATUS.md;
  4. the version of the install goldens (factory/tests/golden/install/*/installed.json.golden);
  5. the step file progress/steps/<STEP>.md, where STEP_RECORD=on (one already there is kept);
  then one commit "Release x.y.z";
  6. factory/RELEASE_TREE, last (`release_tree.py --write`), and the commit
     "Release x.y.z: record its control files".

It checks everything before it changes anything, and refuses with one line, changing nothing,
when: the repository is not the starter (FACTORY_CHANGELOG_RULE=required); the version is
not x.y.z or not above the last one (factory/VERSION and both changelogs); the tag vX.Y.Z
exists here or on origin; a file is changed or not tracked; README or docs/STATUS.md has no
single "Version x.y.z." line; an install golden does not say factory/VERSION's version once;
neither changelog has anything to release; STEP is missing
where STEP_RECORD=on. It pushes nothing: the release pull request and its full check follow,
and after the merge the release job tags and publishes.

  release_prepare.py --version x.y.z [--step P9-S1] [--issue N] [--co-author "Name <address>"]
                     [--date YYYY-MM-DD] [--root DIR]
"""
from __future__ import annotations

import argparse
import datetime
import re
import subprocess
import sys
from pathlib import Path

import changelog_check as cc
import changelog_release as cr
import progress_check
import release_tree

VERSION_LINE = re.compile(r"^Version (\d+\.\d+\.\d+)\.", re.MULTILINE)
VERSION_LINE_FILES = ("README.md", "docs/STATUS.md")
GOLDENS = "factory/tests/golden/install"
STEP_RULE = re.compile(r"P[0-9]+-S[0-9]+[a-z]?")
ENTRY_ISSUE = re.compile(r"([0-9]+)-")


class Refused(Exception):
    """The release cannot be prepared. Nothing was changed."""


def _git(root: Path, *args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          check=check)


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def check_version(root: Path, version: str) -> str:
    """The last version; Refused when `version` is not x.y.z above it, or its tag exists."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise Refused(f"the version '{version}' is not x.y.z")
    last = release_tree.version_at(root)
    known = [last] if re.fullmatch(r"\d+\.\d+\.\d+", last) else []
    for name in (cc.FILE, cc.FACTORY_FILE):
        try:
            newest = cc.latest((root / name).read_text(encoding="utf-8"))
        except (OSError, cc.ChangelogError) as error:
            raise Refused(f"{name} cannot be read: {error}") from None
        if newest:
            known.append(newest)
    top = max(known, key=_key) if known else None
    if top and _key(version) <= _key(top):
        raise Refused(f"version {version} is not above the last, {top}")
    tag = f"v{version}"
    if _git(root, "rev-parse", "-q", "--verify", f"refs/tags/{tag}").returncode == 0:
        raise Refused(f"the tag {tag} exists")
    if _git(root, "remote", "get-url", "origin").returncode == 0:
        asked = _git(root, "ls-remote", "--tags", "origin", f"refs/tags/{tag}")
        if asked.returncode != 0:
            first = (asked.stderr.strip().splitlines() or ["no answer"])[0]
            raise Refused(f"could not ask origin whether the tag {tag} exists: {first}")
        if asked.stdout.strip():
            raise Refused(f"the tag {tag} exists on origin")
    return top or ""


def check_clean(root: Path) -> None:
    status = _git(root, "status", "--porcelain", "--untracked-files=all")
    if status.returncode != 0:
        raise Refused("git could not say whether the tree is clean")
    changed = [line[3:] for line in status.stdout.splitlines() if line.strip()]
    if changed:
        more = f" and {len(changed) - 1} more" if len(changed) > 1 else ""
        raise Refused(f"commit or stash your changes first: {changed[0]}{more}")


def version_lines(root: Path) -> dict[str, str]:
    """README.md and docs/STATUS.md, each with exactly one "Version x.y.z." line."""
    texts = {}
    for name in VERSION_LINE_FILES:
        try:
            text = (root / name).read_text(encoding="utf-8")
        except OSError:
            raise Refused(f"{name} is missing") from None
        if len(VERSION_LINE.findall(text)) != 1:
            raise Refused(f"{name} has not exactly one line that starts 'Version x.y.z.'")
        texts[name] = text
    return texts


def pending(root: Path) -> tuple[list[str], list[str]]:
    """(the entry files of both changelogs, the issues they name). Refused when neither
    changelog has anything to release."""
    names: list[str] = []
    something = False
    for log, folder in cr.WHICH.values():
        files = cr.entry_files(root, folder)
        names += [path.name for path in files]
        try:
            text = (root / log).read_text(encoding="utf-8")
            unreleased = cc.sections(text).get(cc.UNRELEASED, "")
        except (OSError, cc.ChangelogError) as error:
            raise Refused(f"{log} cannot be read: {error}") from None
        if files or unreleased.strip():
            something = True
    if not something:
        raise Refused("nothing to release: no entry file and no line under 'Unreleased' in "
                      "either changelog")
    issues = sorted({int(m.group(1)) for name in names if (m := ENTRY_ISSUE.match(name))})
    return names, [f"#{n}" for n in issues]


def check_starter(root: Path) -> None:
    """Only the starter releases the factory layer: FACTORY_CHANGELOG_RULE=required. A project
    (set-up, `make new-project` and the installer leave it empty) never changes factory/VERSION."""
    if progress_check._record_word(progress_check.raw_record(root, "FACTORY_CHANGELOG_RULE")) \
            != "required":
        raise Refused("make release releases the starter itself (FACTORY_CHANGELOG_RULE="
                      "required); a project releases its own version with make "
                      "changelog-release")


def step_needed(root: Path, step: str) -> str:
    if progress_check.record_setting(root, "STEP_RECORD") != "on":
        return step
    if not STEP_RULE.fullmatch(step):
        raise Refused("this repository keeps a step record (STEP_RECORD=on): give the step, "
                      "STEP=P<phase>-S<n>")
    return step


def golden_texts(root: Path) -> dict[Path, tuple[str, str]]:
    """The install goldens, each with exactly one `"version": "<factory/VERSION>"`: a golden
    that says another version would be left behind silently, and only the full check of the
    pull request would find it, half an hour later. {path: (that line, text)}."""
    old = f'"version": "{release_tree.version_at(root)}"'
    goldens = {path: (old, path.read_text(encoding="utf-8"))
               for path in sorted((root / GOLDENS).glob("*/installed.json.golden"))}
    wrong = [path.parent.name for path, (_, text) in goldens.items() if text.count(old) != 1]
    if wrong:
        raise Refused(f"the install golden of {', '.join(wrong)} does not say {old} once "
                      f"({GOLDENS})")
    return goldens


def step_text(step: str, version: str, date: str, issues: list[str]) -> str:
    named = f" ({', '.join(issues)})" if issues else ""
    return (
        f"## {date} · {step} · Release {version}{named}\n\n"
        "- **Who / approved by:** written by `make release`; the person who merges the release "
        "pull request approves it.\n"
        f"- **Did / expected:** `make release VERSION={version}` moved both changelogs under "
        f"{version}; `factory/VERSION`, README, `docs/STATUS.md` and the install goldens say "
        f"{version}; `factory/RELEASE_TREE` is written last. After the merge the release job "
        f"tags `v{version}` and publishes the release, once main's `factory-check` on the "
        "merge is green and the record fits.\n"
        "- **Proof:** the full check on the release pull request; the release job's run.\n"
        "- **Time and AI cost:** not measured.\n"
        "- **Problems and fixes:** none.\n"
        "- **Tools added or changed:** none.\n"
        "- **Lesson:** none.\n")


def message(subject: str, body: str, issue: str, step: str, co_author: str) -> str:
    trailers = [f"Refs #{issue}"] if issue else []
    trailers += [f"Step: {step}"] if step else []
    text = subject + (f"\n\n{body}" if body else "")
    text += ("\n\n" + "\n".join(trailers)) if trailers else ""
    return text + (f"\n\nCo-Authored-By: {co_author}" if co_author else "")


def commit(root: Path, text: str, what: str) -> None:
    _git(root, "add", "-A", check=True)
    done = subprocess.run(["git", "-C", str(root), "commit", "-q", "-F", "-"], input=text,
                          text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"the commit '{what}' failed (the hook's lines are above). The files "
                           "are written: fix what it names, commit them, then run "
                           "python3 factory/scripts/release_tree.py --write and commit it")


def prepare(root: Path, version: str, step: str = "", issue: str = "", co_author: str = "",
            date: str | None = None) -> list[str]:
    date = date or datetime.date.today().isoformat()
    if issue and not re.fullmatch(r"[1-9][0-9]*", issue):
        raise Refused(f"ISSUE must be a number, not '{issue}'")
    if co_author and not re.fullmatch(r"[^\r\n<>]+ <[^\r\n<> ]+>", co_author):
        raise Refused("CO_AUTHOR must be one line like: Name <address>")
    # Every check first: a refusal changes nothing.
    check_starter(root)
    check_clean(root)
    check_version(root, version)
    step = step_needed(root, step)
    texts = version_lines(root)
    _, issues = pending(root)
    goldens = golden_texts(root)
    done = []
    for which in ("product", "factory"):                     # 1. both changelogs
        try:
            done += cr.release(root, which, version, date)
        except cr.ReleaseError as error:
            raise RuntimeError(f"changelog-release {which}: {error}. The release is half "
                               "done; git is the undo (git status shows what changed)") from None
    (root / release_tree.VERSION_FILE).write_text(f"{version}\n", encoding="utf-8")   # 2.
    done.append(f"{release_tree.VERSION_FILE}: {version}")
    for name, text in texts.items():                         # 3. README and STATUS
        new = VERSION_LINE.sub(f"Version {version}.", text, count=1)
        (root / name).write_text(new, encoding="utf-8")
        done.append(f"{name}: Version {version}.")
    for path, (old, text) in goldens.items():                # 4. the install goldens
        path.write_text(text.replace(old, f'"version": "{version}"'), encoding="utf-8")
    done.append(f"install goldens: {len(goldens)} now say {version}")
    if step:                                                 # 5. the step file
        step_file = root / progress_check.STEPS_DIR / f"{step}.md"
        if step_file.exists():
            done.append(f"{progress_check.STEPS_DIR}/{step}.md: kept as it is")
        elif progress_check.record_setting(root, "STEP_RECORD") == "on":
            step_file.parent.mkdir(parents=True, exist_ok=True)
            step_file.write_text(step_text(step, version, date, issues), encoding="utf-8")
            done.append(f"{progress_check.STEPS_DIR}/{step}.md: written; add what you know")
    body = (f"Both changelogs moved under {version}; factory/VERSION, README, docs/STATUS.md "
            f"and the install goldens say {version}.")
    commit(root, message(f"Release {version}", body, issue, step, co_author),
           f"Release {version}")
    code, line = release_tree.write(root)                    # 6. the record, last
    if code != 0:
        raise RuntimeError(f"release_tree.py --write: {line}")
    commit(root, message(f"Release {version}: record its control files", "", issue, step,
                         co_author), f"Release {version}: record its control files")
    done.append(line.removesuffix(" Commit it with the release."))
    return done + [
        "",
        f"Next: push this branch and open a pull request titled 'Release {version}'. It runs "
        "the full check like every pull request.",
        f"After the merge, release.yml tags v{version} and publishes the release once main's "
        "factory-check on the merge is green and factory/RELEASE_TREE fits "
        "(repository variable FACTORY_RELEASE=on; otherwise start it by hand). See "
        "docs/guides/releasing.md.",
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True)
    parser.add_argument("--step", default="")
    parser.add_argument("--issue", default="")
    parser.add_argument("--co-author", default="")
    parser.add_argument("--date", default=None)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.date is not None:
        try:
            datetime.date.fromisoformat(args.date)
        except ValueError:
            print(f"release: the date {args.date} is not YYYY-MM-DD. Nothing was changed.",
                  file=sys.stderr)
            return 2
    try:
        lines = prepare(root, args.version, args.step, args.issue, args.co_author, args.date)
    except Refused as error:
        print(f"release: {error}. Nothing was changed.", file=sys.stderr)
        return 2
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        print(f"release: {error}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
