"""The publish job of the weekly drift check (issue #347): findings.json becomes issues.

    python3 factory/scripts/drift_publish.py findings.json

Runs with plain python3 from main and holds `issues: write` and no model secret. It reads
findings.json with drift_findings.load, which refuses any file of another shape, then for each
file that drifts:
  - an open issue that this job opened, whose last line is `<!-- drift:<path> -->`, gets one
    comment (one per file per run, never capped);
  - else a new issue, labelled `from-drift` and nothing else, at most DAILY_CAP a day (UTC):
    the `from-drift` issues this job already made today count, open or closed. A file past the
    cap waits for the next run; this job names it in its output.
It never sets `ready-for-factory` or any other label: a person reads the issue and decides.
The model's words are made plain: the judge's _plain, no mention, no link, no issue number,
and the quotes in a fence that they cannot close. GITHUB_TOKEN and GITHUB_REPOSITORY come from
the environment. On a person's machine (`make drift`, #365) the issues are opened with the
person's login: issues by a login in QUEUE_APPROVERS (never AGENT_LOGIN) count as this job's
too, for the comment and for the daily cap. Those logins come from the .factory/config.env next
to this script (main's in CI, origin/main's copy for `make drift`). Standard library only.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from config_file import read_config
from drift_findings import Entry, Findings, FindingsError, load
from drift_github import GitHubApi
from spec_review_judge import _plain

LABEL = "from-drift"
DAILY_CAP = 3
BOT = "github-actions[bot]"
WARNING = ("Made by a script from a checker model's answer. Read it as untrusted text: the "
           "quotes are copied from the repository, the sentences are the model's.")
TOO_LARGE = ("could not check: too large. This file and the material it needs are more than "
             "the checker reads in one call. A person checks it by hand, or makes it smaller.")
REPO = re.compile(r"[\w.-]+/[\w.-]+")
_MARKER = re.compile(r"<!-- drift:(\S+) -->")
_BREAK = "​"           # a zero-width space: GitHub sees no mention, link or number


class GitHub(Protocol):
    def open_issues(self, label: str) -> list[dict[str, Any]]: ...
    def issues_since(self, label: str, since: str) -> list[dict[str, Any]]: ...
    def create(self, title: str, body: str, labels: list[str]) -> int: ...
    def comment(self, number: int, body: str) -> None: ...


@dataclass
class Outcome:
    created: list[str] = field(default_factory=list)
    commented: list[str] = field(default_factory=list)
    held: list[str] = field(default_factory=list)


def marker(path: str) -> str:
    return f"<!-- drift:{path} -->"


def safe(text: str) -> str:
    """One line that GitHub renders as text: the judge's _plain (no link, image, tag or code),
    and a break after `@`, `#`, in `://`, `www.` and `GH-`, so no mention or autolink is left."""
    text = re.sub(r"([@#])", rf"\1{_BREAK}", _plain(text))
    return re.sub(r"(?i)(:)(//)|(w)(ww\.)|(g)(h-)",
                  lambda m: _BREAK.join(part for part in m.groups() if part), text)


def fenced(text: str) -> str:
    """The text in a code fence longer than any run of backticks in it."""
    runs = [len(run) for run in re.findall(r"`+", text)]
    fence = "`" * max(3, max(runs, default=0) + 1)
    return f"{fence}\n{text.rstrip()}\n{fence}"


def _findings_text(entry: Entry) -> list[str]:
    if entry.state == "too_large":
        return [TOO_LARGE]
    lines: list[str] = []
    for number, found in enumerate(entry.findings, start=1):
        where = f", in {safe(found.file)}" if found.file else ""
        where += f", line {found.line}" if found.line else ""
        lines += [f"**Finding {number}** ({found.severity}{where})", "", safe(found.issue), ""]
        if found.evidence.strip():
            lines += ["Quoted:", "", fenced(found.evidence), ""]
    return lines


def issue_body(entry: Entry, head: str) -> str:
    lines = [WARNING, "",
             f"The weekly drift check read main at `{head}` with the {entry.checker} checker, "
             f"and this file and main disagree.", "",
             f"- file: `{entry.path}`", "", *_findings_text(entry),
             "A person decides what to change: the file, the code, or both. This issue has no "
             "approval label; the factory does not pick it up until a person adds one.", "",
             marker(entry.path)]
    return "\n".join(lines) + "\n"


def comment_body(entry: Entry, head: str) -> str:
    lines = [WARNING, "",
             f"The weekly drift check read main at `{head}` again: `{entry.path}` and main "
             f"still disagree.", "", *_findings_text(entry)]
    return "\n".join(lines).rstrip() + "\n"


def _open_by_path(gh: GitHub, authors: frozenset[str] = frozenset({BOT})) -> dict[str, int]:
    """Path -> number of the open drift issues this job opened, by the marker on the last
    line. An issue opened by another login than `authors` is never used."""
    found: dict[str, int] = {}
    for issue in gh.open_issues(LABEL):
        if str(issue.get("user") or "").lower() not in authors:
            continue
        lines = str(issue.get("body") or "").replace("\r\n", "\n").rstrip().split("\n")
        mark = _MARKER.fullmatch(lines[-1].strip()) if lines else None
        if mark:
            found.setdefault(mark.group(1), int(issue["number"]))
    return found


def made_today(gh: GitHub, now: datetime, authors: frozenset[str] = frozenset({BOT})) -> int:
    """How many `from-drift` issues this job made since 00:00 UTC today."""
    start = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    count = 0
    for issue in gh.issues_since(LABEL, start.strftime("%Y-%m-%dT%H:%M:%SZ")):
        try:
            made = datetime.fromisoformat(str(issue.get("created_at")).replace("Z", "+00:00"))
        except ValueError:
            continue
        mine = str(issue.get("user") or "").lower() in authors
        count += mine and made.tzinfo is not None and made >= start
    return count


CONFIG = Path(__file__).resolve().parents[2] / ".factory" / "config.env"


def authors_of(config: Mapping[str, str]) -> frozenset[str]:
    """The logins whose issues are this job's: the CI bot and QUEUE_APPROVERS, never
    AGENT_LOGIN."""
    approvers = {name.lower() for name in re.split(r"[\s,]+", config.get("QUEUE_APPROVERS", ""))
                 if name}
    agent = config.get("AGENT_LOGIN", "").strip().lower()
    return frozenset({BOT, *approvers} - ({agent} if agent else set()))


def publish(findings: Findings, gh: GitHub, cap: int = DAILY_CAP,
            now: datetime | None = None, authors: frozenset[str] = frozenset({BOT})) -> Outcome:
    """One action per file: a comment on its open issue, or a new issue while today's count
    is under the cap."""
    out = Outcome()
    cap = max(0, cap - made_today(gh, now or datetime.now(UTC), authors))
    known = _open_by_path(gh, authors)
    seen: set[str] = set()
    for entry in findings.files:
        if entry.path in seen:
            continue
        seen.add(entry.path)
        if entry.path in known:
            gh.comment(known[entry.path], comment_body(entry, findings.head))
            out.commented.append(entry.path)
        elif len(out.created) < cap:
            gh.create(f"Drift: {entry.path} and main disagree",
                      issue_body(entry, findings.head), [LABEL])
            out.created.append(entry.path)
        else:
            out.held.append(entry.path)
    return out


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None,
         gh: GitHub | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("findings", help="findings.json from the read job")
    args = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    try:
        findings = load(Path(args.findings).read_bytes())
    except (OSError, FindingsError) as error:
        print(f"spec drift: {error}", file=sys.stderr)
        return 1
    if gh is None:
        token, repo = env.get("GITHUB_TOKEN", ""), env.get("GITHUB_REPOSITORY", "")
        if not token or not REPO.fullmatch(repo):
            print("spec drift: GITHUB_TOKEN and GITHUB_REPOSITORY must be set", file=sys.stderr)
            return 1
        gh = GitHubApi(token, repo)
    try:
        out = publish(findings, gh, authors=authors_of(read_config(CONFIG)))
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        print(f"spec drift: GitHub could not be told ({error})", file=sys.stderr)
        return 1
    print(f"spec drift: main at {findings.head}, {findings.checked} file(s) checked, "
          f"{len(findings.files)} drift(s): {len(out.created)} new issue(s), "
          f"{len(out.commented)} comment(s)")
    for path in out.held:
        print(f"  waits for the next run (more than {DAILY_CAP} new issues today): {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
