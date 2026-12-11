"""Issue #440: a security advisory published after the starter release, at set-up's first push.

The package audit (`dep_audit`) reads the advisory database live, so an advisory published
after a release stops every new project's first push although nothing in the starter changed.
Set-up's first push alone may then go on, and only when all of this holds:

- the gate exited 2 (a fail) and its result lines are all readable: `dep_audit` is `fail`, every
  other step is `pass`, `skipped` or `not run`, and `secret_scan`, `lint`, `typecheck` and `test`
  each have a result (`gate_results`, `audit_only`);
- the project's own `DEP_AUDIT_CMD` is an osv-scanner scan, and run again with `--format json`
  it finds advisories, each with a readable id, package, version and `published` date;
- each of those dates is a later day than the release's: the `## <factory/VERSION> - <date>`
  heading of `factory/CHANGELOG.md`, read from the starter commit the project came from;
- the project has a fresh history (#440 fix round 2, the owner's ruling). Set-up made its first
  commit itself, a root commit, from a starter commit it had checked, and recorded that commit
  as `starter_commit` in `.factory/installed.json`. HEAD must be that root commit alone
  (`git rev-list HEAD` lists one commit). The recorded commit must be the starter's current
  release: in `starter/main` with the same factory/VERSION, or at a test tag the starter
  repository has on it, with the tag's version; and HEAD's `factory/VERSION` and
  `factory/CHANGELOG.md` must be its very files (#440 rereview 2). A kept history has no
  such proof (an own commit could bring back an older release's files), so there the audit
  stops set-up as before #440, and the stop says to fix or accept the advisory first.

Anything that cannot be read, or does not hold, gives a reason, and set-up stops with it. This
module reads no environment variable and no setting of its own: nothing turns it on. The gate,
the pre-push hook and CI never import it, so every later `make check`, push and CI run judges
the package audit as before.

The scan here runs after the gate's lint and tests, so after programs of the commit, which the
gate's own order avoids for anything it trusts. At the first push those programs are the
starter release's own, and the scan can only stop set-up or confirm what the gate's own audit
said; a later push never reaches this code.
"""
from __future__ import annotations

import datetime
import json
import re
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

import install_record
from child_env import child_env
from config_file import parse_config
from setup import fresh_history, state
from setup.new_project_path import history
from setup.stages import Context, Stopped

AUDIT_STEP = "dep_audit"
GATE_FAILED = 2                 # `make check` (and check.sh) when the gate fails
# One result line of the gate (check.py `report`): the result padded to 8, the step, an
# optional reason in brackets, and the time.
RESULT_LINE = re.compile(r"(pass|fail|skipped|not run) +([\w.:-]+)(?: \((.*)\))? \((\d+) ms\)")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# Any line that starts with a result-like word, in any case, after colour codes and blanks are
# taken off, must be a result line in the gate's exact form, for every step (#440 rereview):
# an odd one stops set-up, never is skipped. The gate's other lines (`start  <step>`,
# `== <step> failed ==`, a step's own output) do not start so.
STATUS = r"pass(?:ed|es)?|fail(?:ed|ure|s)?|skip(?:ped|s)?|not run|error|errors|timeout|timed out"
STARTS_LIKE_RESULT = re.compile(rf"(?i:{STATUS})\b")
GO_ON = {"pass", "skipped", "not run"}
MUST_HAVE = ("secret_scan", "lint", "typecheck", "test", AUDIT_STEP)
# A line of `gh run view --log-failed`: the job, the step and a time come first.
CI_PREFIX = re.compile(r"^[^\t\n]*\t[^\t\n]*\t\S+ ", flags=re.M)
VERSION_LINE = re.compile(r"\d+\.\d+\.\d+")
SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,80}")
SAFE_NAME = re.compile(r"@?[A-Za-z0-9][A-Za-z0-9._/+-]{0,200}")
SAFE_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+!:~-]{0,80}")
SAFE_ECOSYSTEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._:-]{0,40}")
FOUND = 1                       # osv-scanner's exit code when it found advisories
TITLE_MAX = 200
ADVISORY_PAGE = "https://osv.dev/vulnerability/{id}"
CONFIG = ".factory/config.env"
RELEASE_FILES = ("factory/VERSION", "factory/CHANGELOG.md")


@dataclass(frozen=True)
class Advisory:
    id: str
    package: str
    version: str
    ecosystem: str
    published: datetime.date


@dataclass(frozen=True)
class Release:
    version: str
    day: datetime.date


def gate_results(output: str, ci_log: bool = False) -> dict[str, str] | None:
    """Each step's result from the gate's result lines (`ci_log`: a CI log, whose lines start
    with the job, the step and a time). Colour codes and blanks at the ends are taken off first.
    None when a line that starts with a result-like word is not a result line in the gate's
    exact form, or a step has two different results."""
    if ci_log:
        output = CI_PREFIX.sub("", output)
    results: dict[str, str] = {}
    for raw in output.splitlines():
        line = ANSI.sub("", raw).replace("\t", " ").strip()
        found = RESULT_LINE.fullmatch(line)
        if found is None:
            if STARTS_LIKE_RESULT.match(line):
                return None
            continue
        status, step = found.group(1), found.group(2)
        if results.get(step, status) != status:
            return None
        results[step] = status
    return results


def audit_only(results: dict[str, str] | None) -> bool:
    """The package audit failed, every other step passed, was skipped or did not run, and the
    steps that always report did report."""
    if not results or results.get(AUDIT_STEP) != "fail":
        return False
    if any(step not in results for step in MUST_HAVE):
        return False
    return all(status in GO_ON for step, status in results.items() if step != AUDIT_STEP)


def failed_steps(output: str) -> set[str]:
    """The steps the gate's result lines mark `fail` (for messages and tests)."""
    results = gate_results(output, ci_log="\t" in output) or {}
    return {step for step, status in results.items() if status == "fail"}


def _git(root: Path, *args: str) -> tuple[int, str]:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          check=False)
    return done.returncode, done.stdout


def _show(root: Path, ref: str, path: str) -> str | None:
    code, text = _git(root, "show", f"{ref}:{path}")
    return text if code == 0 else None


def _blobs(root: Path, ref: str) -> tuple[str, ...] | None:
    ids = []
    for path in RELEASE_FILES:
        code, text = _git(root, "rev-parse", "--verify", "--quiet", f"{ref}:{path}")
        if code != 0 or not text.strip():
            return None
        ids.append(text.strip())
    return tuple(ids)


class NotPast(Exception):
    """Why set-up does not go past the package audit, in plain words."""


KEPT = ("on a kept history (--keep-history) set-up does not push past the package audit. Fix or "
        "accept the advisory first: update the package, or accept it with a reason in "
        "factory/osv-scanner.toml; then run ./factory-setup again.")
NO_RECORD = ("the starter commit this project came from cannot be read from "
             f"{install_record.RECORD} in the first commit, so the release date is not known.")
NOT_STARTERS = ("the starter commit recorded in {record} ({commit}) is not the starter's: it is "
                "not in starter/main and at no test tag the starter repository has "
                "(or the starter repository cannot be reached).")
FILES_DIFFER = ("factory/VERSION or factory/CHANGELOG.md differ from those of the starter commit "
                "this project came from, so the release date is not known.")
NOT_ALONE = ("HEAD is not set-up's own first commit alone (git rev-list HEAD lists more than one "
             "commit), so the release date is not known.")
NOT_CURRENT = ("the starter commit recorded in {record} is release {version}, not the starter's "
               "current release ({current}), so the release date is not known.")
NO_DATE = "the release and its date cannot be read from the starter commit's factory/CHANGELOG.md."


def _tags_on(root: Path, commit: str) -> list[str]:
    code, listed = _git(root, "tag", "--points-at", commit, "--list", "v*",
                        "--sort=-version:refname")
    return [tag for tag in listed.split() if code == 0
            and (state.RELEASE.fullmatch(tag) or state.TEST_TAG.fullmatch(tag))]


def _only_commit(root: Path) -> str | None:
    """HEAD when it is the one commit of its history (`git rev-list HEAD` lists it alone): on a
    fresh history's first push that is set-up's own root commit and nothing else, so neither
    a merged second root nor an own commit on top is there (#440 rereview 2)."""
    code, listed = _git(root, "rev-list", "HEAD")
    commits = listed.split() if code == 0 else []
    return commits[0] if len(commits) == 1 else None


def _recorded_commit(root: Path, first: str) -> str | None:
    """`starter_commit` of `.factory/installed.json` in the project's first commit. None for
    a record that cannot be read."""
    text = _show(root, first, install_record.RECORD)
    try:
        commit = json.loads(text).get("starter_commit") if text is not None else None
    except (ValueError, AttributeError):
        return None
    if not isinstance(commit, str) or not install_record.COMMIT.fullmatch(commit):
        return None
    return commit if _git(root, "cat-file", "-e", f"{commit}^{{commit}}")[0] == 0 else None


def _version(root: Path, ref: str) -> str | None:
    version = (_show(root, ref, "factory/VERSION") or "").strip()
    return version if VERSION_LINE.fullmatch(version) else None


def _current_release(ctx: Context, commit: str) -> str | None:
    """The starter's current release, as set-up can prove the commit is the starter's: in the
    starter's main as fetched (never origin/main: after the first push that is the project's
    own), the version of `starter/main`; else at a test tag (`v1.2.3-rc1`) that the starter
    repository has on that very commit, the tag's version. None when neither proves it."""
    main = "refs/remotes/starter/main"
    if _git(ctx.root, "rev-parse", "--verify", "--quiet", main)[0] == 0 and \
            _git(ctx.root, "merge-base", "--is-ancestor", commit, main)[0] == 0:
        return _version(ctx.root, main)
    for tag in _tags_on(ctx.root, commit):
        if not state.TEST_TAG.fullmatch(tag):
            continue
        try:
            if fresh_history._starter_has_tag(ctx, tag, commit):
                return tag[1:].split("-")[0]
        except Stopped:
            return None
    return None


def release(ctx: Context) -> Release:
    """The starter release this project came from: factory/VERSION and the day of its heading
    in factory/CHANGELOG.md (`make release` writes it, in UTC), read from the recorded starter
    commit of a fresh history. Raises NotPast with the reason when that cannot be shown."""
    if history(ctx) != "fresh":
        raise NotPast(KEPT)
    first = _only_commit(ctx.root)
    if first is None:
        raise NotPast(NOT_ALONE)
    commit = _recorded_commit(ctx.root, first)
    if commit is None:
        raise NotPast(NO_RECORD)
    current = _current_release(ctx, commit)
    if current is None:
        raise NotPast(NOT_STARTERS.format(record=install_record.RECORD, commit=commit[:12]))
    if _blobs(ctx.root, "HEAD") is None or _blobs(ctx.root, "HEAD") != _blobs(ctx.root, commit):
        raise NotPast(FILES_DIFFER)
    version = _version(ctx.root, commit)
    changelog = _show(ctx.root, commit, "factory/CHANGELOG.md")
    if version is None or not changelog:
        raise NotPast(NO_DATE)
    if version != current:
        raise NotPast(NOT_CURRENT.format(record=install_record.RECORD, version=version,
                                         current=current))
    found = re.search(rf"^## {re.escape(version)} - (\d{{4}}-\d{{2}}-\d{{2}})\s*$", changelog,
                      flags=re.M)
    if found is None:
        raise NotPast(NO_DATE)
    try:
        return Release(version, datetime.date.fromisoformat(found.group(1)))
    except ValueError:
        raise NotPast(NO_DATE) from None


def _published(text: object) -> datetime.date | None:
    if not isinstance(text, str):
        return None
    try:
        moment = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(datetime.UTC).date()


def _safe(pattern: re.Pattern[str], value: object) -> str | None:
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def read_scan(text: str) -> list[Advisory] | None:
    """The advisories of osv-scanner's JSON, one per advisory and package version. None when the
    text is not that JSON, holds none, or one of them has no readable `published` date, or an
    id, name, version or ecosystem with characters that do not belong there (they go into the
    issue's Markdown)."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    found: list[Advisory] = []
    try:
        for result in data["results"]:
            for package in result["packages"]:
                about = package["package"]
                name = _safe(SAFE_NAME, about["name"])
                version = _safe(SAFE_VERSION, about["version"])
                ecosystem = _safe(SAFE_ECOSYSTEM, about.get("ecosystem"))
                if name is None or version is None or ecosystem is None:
                    return None
                for advisory in package["vulnerabilities"]:
                    day = _published(advisory.get("published"))
                    ident = _safe(SAFE_ID, advisory.get("id"))
                    if day is None or ident is None:
                        return None
                    found.append(Advisory(ident, name, version, ecosystem, day))
    except (KeyError, TypeError, AttributeError):
        return None
    unique = sorted(set(found), key=lambda one: (one.id, one.package, one.version))
    return unique or None


def _audit_command(root: Path) -> str | None:
    """The project's DEP_AUDIT_CMD from the committed settings, when it is an osv-scanner scan."""
    text = _show(root, "HEAD", CONFIG)
    command = parse_config(text).get("DEP_AUDIT_CMD", "") if text is not None else ""
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    if len(words) < 2 or words[0] != "osv-scanner" or words[1] != "scan" or "--format" in words:
        return None
    return command


def scan(ctx: Context) -> list[Advisory] | None:
    """Run the project's package audit again, as JSON. Its errors are already in the gate's
    output in the log; only the JSON on standard output is read here."""
    command = _audit_command(ctx.root)
    if command is None:
        return None
    env = {**child_env(), "FACTORY_GATE": str(ctx.root)}
    code, output = ctx.run(["sh", "-c", f"{command} --format json 2>/dev/null"], ctx.root,
                           env=env, label="the package audit")
    return read_scan(output) if code == FOUND else None


SCAN_UNREADABLE = ("the package audit's findings could not be read again (osv-scanner's JSON, "
                   "with an id, package, version and published date for each advisory).")
OLDER = ("{id} ({package} {version}) was published on {day}, not after the starter release "
         "{version_made} ({made}). Fix or accept it first: update the package, or accept it with "
         "a reason in factory/osv-scanner.toml.")


def only_new(ctx: Context, results: dict[str, str] | None) -> tuple[Release, list[Advisory]] | None:
    """The release and its advisories when the package audit is the one failed step and every
    advisory it finds was published on a later day than the release. None when the gate failed
    otherwise. Raises NotPast with the reason when the audit is the one failed step but set-up
    may not go past it."""
    if not audit_only(results):
        return None
    made = release(ctx)
    found = scan(ctx)
    if not found:
        raise NotPast(SCAN_UNREADABLE)
    for one in found:
        if one.published <= made.day:
            raise NotPast(OLDER.format(id=one.id, package=one.package, version=one.version,
                                       day=one.published, version_made=made.version,
                                       made=made.day))
    return made, found


# --- what set-up says and the issue it opens

def _name(one: Advisory) -> str:
    return f"{one.package} {one.version}"


def warning_lines(made: Release, found: list[Advisory]) -> list[str]:
    count = "a security advisory" if len(found) == 1 else f"{len(found)} security advisories"
    return [f"Warning: the package audit found {count} published after this starter release "
            f"({made.version}, {made.day}). Nothing in the starter changed, so set-up opens an "
            "issue about it and pushes the first commit anyway, this once:",
            *(f"  {one.id}: {_name(one)} ({one.ecosystem}), published {one.published}"
              for one in found)]


ISSUE_LINE = ("Issue #{number} says what to do: update the package, or accept the advisory with a "
              "reason in factory/osv-scanner.toml. Until then every later make check, push hook "
              "of the whole gate and CI run fails on it.")


def issue_title(found: list[Advisory]) -> str:
    named = ", ".join(dict.fromkeys(f"`{one.id}` (`{one.package}`)" for one in found))
    title = f"Package audit: {named}"
    if len(title) <= TITLE_MAX:
        return title
    return f"Package audit: {len({one.id for one in found})} advisories published after the " \
           "starter release"


def issue_body(made: Release, found: list[Advisory]) -> str:
    # read_scan let only plain characters through (no `|`, no backtick): each goes in as code,
    # so a scoped npm name such as `@types/node` is not read as a mention.
    rows = "\n".join(f"| [`{one.id}`]({ADVISORY_PAGE.format(id=one.id)}) | `{one.package}` | "
                     f"`{one.version}` | {one.ecosystem} | {one.published} |" for one in found)
    return "\n\n".join([
        "The package audit (`dep_audit` in `make check`) reports security advisories that were "
        "published after the starter release this project came from "
        f"({made.version}, {made.day}). They were not known when the release was made, so "
        "set-up pushed the first commit anyway, this once (issue #440 of the starter).",
        "Every later `make check`, every push hook that runs the whole gate, and every CI run "
        "still fail on them until each one is handled.",
        "| Advisory | Package | Version | Ecosystem | Published |\n"
        f"|---|---|---|---|---|\n{rows}",
        "## What to do",
        "For each advisory, one of these:",
        "- **Update the package** to a version that fixes it (the advisory's page names it), "
        "then run `make check`.\n"
        "- **Accept it, with a reason**, in `factory/osv-scanner.toml`: an `[[IgnoredVulns]]` "
        "entry with its `id`, an `ignoreUntil` date to look at it again, and a `reason`, for "
        "example when the package is a development tool that never sees input from outside "
        "and no fixed version exists yet. The file is a control file: a person makes this "
        "change, not an agent.",
        "Close this issue when `make check` passes again.",
    ]) + "\n"


def _open_issue_number(ctx: Context, repo: str, title: str, after: str) -> str | None:
    code, text = ctx.run(["gh", "issue", "list", "--repo", repo, "--state", "open", "--limit",
                          "100", "--json", "number,title"], ctx.root)
    try:
        issues = json.loads(text) if code == 0 else None
    except ValueError:
        issues = None
    if not isinstance(issues, list):
        raise Stopped(f"the open issues of {repo} cannot be read, so the issue about the "
                      f"advisories was not opened, {after}. See {ctx.log}.")
    return next((str(one["number"]) for one in issues
                 if isinstance(one, dict) and one.get("title") == title
                 and isinstance(one.get("number"), int)), None)


def open_issue(ctx: Context, repo: str, made: Release, found: list[Advisory],
               after: str = "so nothing was pushed") -> str:
    """The issue's number: an open issue with the same title, or a new one. `after` ends the
    stop's sentence: what that means at this point of set-up."""
    title = issue_title(found)
    number = _open_issue_number(ctx, repo, title, after)
    if number is not None:
        return number
    code, output = ctx.run(["gh", "issue", "create", "--repo", repo, "--title", title,
                            "--body", issue_body(made, found)], ctx.root)
    got = re.search(r"/issues/(\d+)", output) if code == 0 else None
    if got is None:
        line = next((one.strip() for one in output.splitlines() if one.strip()), "no reason")
        raise Stopped(f"the issue about the advisories could not be opened ({line}), {after}.")
    return got.group(1)
