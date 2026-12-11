#!/usr/bin/env python3
"""publish: the `publish` job of the watch. It holds `issues: write` only.

    python3 -m deploy.watch.publish findings.json            open, edit, comment on, assign
    python3 -m deploy.watch.publish findings.json --probe    check what the token cannot do

It reads nothing but the `findings.json` of the `read` job, and trusts none of it:
`findings.load` refuses a bad file, and then nothing is written (exit 1). Every issue is made
by `github-actions[bot]`, assigned to ALERT_OWNER and labelled `from-production` (errors) or
`from-monitor` (the checks). The noise rules:

1. One issue per key: the hidden marker `<!-- feedback-key: … -->`; only the bot's issues count.
2. At most 10 new issues a UTC day, counted from GitHub.
3. Keys over the limit are listed by title in one `overflow:<UTC date>` issue, edited as more
   come; never dropped.
4. Body edits do not notify. A comment ("seen again after it was closed", "fine again") is at
   most one per issue a UTC day; a hidden note beside the marker remembers the day.

An error with the agent's checked guess (`check_guess`) gets one line "Agent's guess (model
output, may be wrong)"; it decides nothing.

A check that is fine again gets one "fine again" comment on its open issue; a person closes
it. A check that was not run changes nothing. A label it uses that does not exist stops the
run red before anything is written (`make labels` makes them). A GitHub error on one finding
is printed as `failed <key>`; the other findings go on, and the run ends red.

Environment: GITHUB_TOKEN, GITHUB_REPOSITORY, ALERT_OWNER (a GitHub login; a leading `@` is
dropped). ALERT_OWNER empty or still the placeholder: the issues are made unassigned and the
run fails red. Standard library only; runs on Python 3.12.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast

from . import findings, github
from .findings import Finding, Findings, Guess
from .github import GitHub

LABELS = findings.LABELS
OVERFLOW_LABEL = "from-monitor"
LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
LISTED = re.compile(r"- `(.+)`")
LOOK = "Look: OpenObserve through the tunnel (deploy/observe/README.md)."
SEEN_FIELD = "last seen (UTC)"
GUESS_START = "Agent's guess (model output, may be wrong): "
GUESS_LINE = re.compile(re.escape(GUESS_START)
                        + r"area `[a-z0-9_-]{1,40}`, suspect (`[0-9a-f]{7}`|none)")
# One word per action, so a count by first word is exact.
WORDS = ("created", "updated", "commented", "fine-again", "noted-fine", "unchanged", "fine",
         "not-run", "overflow", "failed")
# GitHub answered with an error, or did not answer: that finding is skipped, the rest go on.
GITHUB_ERRORS = (RuntimeError, OSError, ValueError, KeyError)


def owner_login(raw: str) -> str:
    """The GitHub login in ALERT_OWNER, without a leading `@`; "" when it is not one (empty,
    or the placeholder `@<owner>`)."""
    login = raw.strip().removeprefix("@")
    return login if LOGIN.fullmatch(login) else ""


def check_guess(raw: object, key: str, modules: list[str], shas: list[str]) -> Guess | None:
    """The agent's answer kept only if every field is from a closed list: exactly the fields
    key, area and suspect; the key is this group's; `area` is a module name or `unknown`;
    `suspect` is one of the given sha7s or null. Anything else: None."""
    if not isinstance(raw, dict):
        return None
    answer = cast(dict[str, object], raw)
    if set(answer) != {"key", "area", "suspect"} or answer["key"] != key:
        return None
    area, suspect = answer["area"], answer["suspect"]
    if not isinstance(area, str) or (area not in modules and area != "unknown"):
        return None
    if not findings.AREA.fullmatch(area):
        return None
    if suspect is not None and (not isinstance(suspect, str) or suspect not in shas
                                or not findings.SUSPECT.fullmatch(suspect)):
        return None
    return Guess(area, cast(str | None, suspect))


def guess_line(guess: Guess) -> str:
    suspect = f"`{guess.suspect}`" if guess.suspect else "none"
    return f"{GUESS_START}area `{guess.area}`, suspect {suspect}"


def _old_guess(text: str) -> str | None:
    """The guess line an earlier run wrote, only in exactly the publisher's form."""
    lines = text.replace("\r\n", "\n").split("\n")
    return next((line for line in lines if GUESS_LINE.fullmatch(line)), None)


def body_of(item: Finding, old: str | None = None) -> str:
    """The body: the warning, the fields, for an alert the line that says where to look, for an
    error the checked guess, and the hidden key marker. An error without a guess keeps the line
    of the issue's old body, unless the agent was asked about it in this run (`agent` is `now`)
    and gave no usable answer: then the old line is cleared."""
    extra = [LOOK] if item.kind == "alert" else []
    if item.kind == "error":
        line = guess_line(item.guess) if item.guess is not None else (
            _old_guess(old) if old and item.agent != "now" else None)
        extra += [line] if line else []
    return github.body(item.key, item.fields, extra or None)


def _seen_at(item: Finding, run_at: str) -> str:
    """When the finding was last seen: the error's own time, else this run."""
    for name, value in item.fields:
        if name == SEEN_FIELD and isinstance(value, str):
            return value
    return run_at


def _index(gh: GitHub, today: date) -> tuple[dict[str, dict[str, Any]], int]:
    """The bot's issues by key, and how many new ones (not the overflow issue) it made today."""
    by_number: dict[int, dict[str, Any]] = {}
    for label in LABELS:
        for issue in gh.issues(label):
            by_number.setdefault(int(issue["number"]), issue)
    known: dict[str, dict[str, Any]] = {}
    made_today = 0
    for number in sorted(by_number):
        issue = by_number[number]
        if issue.get("user") != github.BOT:
            continue
        match = github.MARKER.search(issue.get("body") or "")
        key = match.group(1) if match else ""
        created = github.when(issue.get("created_at"))
        if created and created.date() == today and not key.startswith("overflow:"):
            made_today += 1
        if key:
            known.setdefault(key, issue)
    return known, made_today


def _firing_again(item: Finding, issue: dict[str, Any], gh: GitHub, seen_at: str,
                  today: str) -> str:
    """Edits the body (no notification). A closed issue seen after its closing gets one
    comment per closing, and only when no comment was made on it today."""
    old = issue.get("body") or ""
    notes = github.notes_of(old)
    closed_at = issue.get("closed_at") if issue.get("state") == "closed" else None
    closed, seen = github.when(closed_at), github.when(seen_at)
    comment = bool(closed and seen and seen > closed
                   and notes.get("feedback-commented") != closed_at
                   and notes.get("watch-commented-on") != today)
    kept = {"feedback-commented": closed_at if comment else notes.get("feedback-commented"),
            "watch-commented-on": today if comment else notes.get("watch-commented-on")}
    new = github.with_notes(body_of(item, old), kept)
    if not comment and github.same(old, new):
        return f"unchanged {item.key}"
    gh.edit(issue["number"], new)
    if not comment:
        return f"updated {item.key}"
    gh.comment(issue["number"], f"Seen again after this issue was closed (last {seen_at} UTC). "
                                "It stays closed; a person decides whether to reopen it. Said "
                                "once per closing.")
    return f"commented {item.key}"


def _fine(item: Finding, issue: dict[str, Any] | None, gh: GitHub, run_at: str,
          today: str) -> str:
    """An open issue of a check that is fine again: a note in the body, and one comment
    unless the issue had its comment today."""
    if issue is None or issue.get("state") == "closed":
        return f"fine {item.key}"
    old = issue.get("body") or ""
    notes = github.notes_of(old)
    if notes.get("watch-fine-at"):
        return f"fine {item.key}"
    comment = notes.get("watch-commented-on") != today
    new = {**notes, "watch-fine-at": run_at}
    if comment:
        new["watch-commented-on"] = today
    gh.edit(issue["number"], github.with_notes(old, new))
    if not comment:
        return f"noted-fine {item.key}"
    gh.comment(issue["number"], f"Fine again at {run_at} UTC. The issue stays open; a person "
                                "closes it.")
    return f"fine-again {item.key}"


def _overflow(titles: list[str], issue: dict[str, Any] | None, gh: GitHub,
              assignees: list[str], today: date) -> str:
    key = f"overflow:{today.isoformat()}"
    old = (issue or {}).get("body") or ""
    listed = [m.group(1) for line in old.replace("\r\n", "\n").split("\n")
              for m in [LISTED.fullmatch(line)] if m]
    listed += [title for title in titles if title not in listed]
    text = "\n".join([
        github.WARNING, "",
        f"More than {github.DAILY_LIMIT} new issues on {today.isoformat()} (UTC). These were "
        "not opened; each gets its own issue on a later day if it is still seen:", "",
        *[f"- {github.plain(title)}" for title in listed], "",
        f"<!-- feedback-key: {key} -->"]) + "\n"
    if issue is None:
        gh.create(f"Overflow: more than {github.DAILY_LIMIT} new issues on "
                  f"{today.isoformat()}", text, [OVERFLOW_LABEL], assignees)
        return f"created {key} ({len(listed)} listed)"
    if github.same(old, text):
        return f"unchanged {key} ({len(listed)} listed)"
    gh.edit(issue["number"], text)
    return f"updated {key} ({len(listed)} listed)"


def publish(f: Findings, gh: GitHub, owner: str, today: date) -> list[str]:
    """Opens, edits or comments, one line per finding."""
    login = owner_login(owner)
    assignees = [login] if login else []
    known, made_today = _index(gh, today)
    day = today.isoformat()
    lines: list[str] = []
    over: list[str] = []
    for item in f.items:
        issue = known.get(item.key)
        try:
            if item.state == "not-run":
                lines.append(f"not-run {item.key}")
            elif item.state == "fine":
                lines.append(_fine(item, issue, gh, f.run_at, day))
            elif issue is not None:
                lines.append(_firing_again(item, issue, gh, _seen_at(item, f.run_at), day))
            elif made_today >= github.DAILY_LIMIT:
                over.append(item.title)
                lines.append(f"overflow {item.key}")
            else:
                gh.create(item.title, body_of(item), [item.label], assignees)
                made_today += 1
                lines.append(f"created {item.key}")
        except GITHUB_ERRORS as error:
            lines.append(f"failed {item.key} ({type(error).__name__}: {error})")
    if over:
        try:
            lines.append(_overflow(over, known.get(f"overflow:{day}"), gh, assignees, today))
        except GITHUB_ERRORS as error:
            lines.append(f"failed overflow:{day} ({type(error).__name__}: {error})")
    return lines


def missing_labels(gh: GitHub) -> list[str]:
    """The labels publish uses that the repository does not have (`make labels` makes them)."""
    return [label for label in LABELS if not gh.label_exists(label)]


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None,
         github_api: Callable[[Mapping[str, str]], Any] | None = None,
         today: Callable[[], date] = lambda: datetime.now(UTC).date()) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("findings", help="the read job's findings.json")
    parser.add_argument("--probe", action="store_true", help="check what the token cannot do")
    args = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    repo = env.get("GITHUB_REPOSITORY", "")
    gh = (github_api or (lambda e: github.GitHubApi(e.get("GITHUB_TOKEN", ""), repo,
                                                    e.get("GITHUB_API_URL") or github.API)))(env)
    if args.probe:
        rows, ok = github.probe_github(gh, repo, github.PUBLISH_CALLS)
        github.print_probe(rows, ok)
        return 0 if ok else 1
    try:
        found = findings.load(Path(args.findings).read_bytes())
    except (OSError, findings.FindingsError) as error:
        print(f"publish: {error}; nothing written to GitHub", file=sys.stderr)
        return 1
    try:
        missing = missing_labels(gh)
    except GITHUB_ERRORS as error:
        print(f"publish: the labels could not be read ({error}); nothing written to GitHub",
              file=sys.stderr)
        return 1
    if missing:
        print(f"publish: the label {', '.join(missing)} does not exist in this repository, so "
              "nothing was written to GitHub. The owner runs: make labels", file=sys.stderr)
        return 1
    owner = env.get("ALERT_OWNER", "")
    try:
        lines = publish(found, gh, owner, today())
    except GITHUB_ERRORS as error:
        print(f"publish: the issues could not be read ({error}); nothing written to GitHub",
              file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    print(", ".join(f"{sum(line.startswith(word + ' ') for line in lines)} {word}"
                    for word in WORDS))
    code = 0
    if any(line.startswith("failed ") for line in lines):
        print("publish: GitHub refused some of the findings (the lines marked failed)",
              file=sys.stderr)
        code = 1
    if not owner_login(owner):
        print("publish: ALERT_OWNER is empty or not a GitHub login, so the issues are not "
              "assigned. The owner sets it: gh variable set ALERT_OWNER", file=sys.stderr)
        code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
