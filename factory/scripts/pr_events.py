"""Add the pull request events that the log does not have yet. Advice only.

  pr_events.py [--since <YYYY-MM-DD>]

It asks the code host with `gh` for the pull requests and writes `pr_opened`,
`pr_first_review` and `pr_merged` events for what is not in the log yet. Running it again adds
nothing. Without `gh`, or without an answer, it prints one line and exits 0. An event holds
numbers, times and flags, never the text of a pull request. See docs/guides/events.md.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

import events
import logs_archive
import progress_check
import readiness

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
# The names that make a co-author an AI tool. Matched without regard to case.
AI_TOOLS = ("claude", "codex", "qwen", "opencode")
LIMIT = "500"
FIELDS = "number,headRefName,createdAt,mergedAt,author,reviews"
CO_AUTHOR = re.compile(r"^\s*co-authored-by:\s*(.*)$", re.IGNORECASE | re.MULTILINE)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
KINDS = ("pr_opened", "pr_first_review", "pr_merged")

Missing = list[tuple[str, str | None, dict[str, object], str | None]]


def by_agent(commits: object) -> bool | None:
    """True when a commit has a co-author line of an AI tool. None when they were not read."""
    if not isinstance(commits, list):
        return None
    for item in commits:
        body = item.get("messageBody") if isinstance(item, Mapping) else None
        for who in CO_AUTHOR.findall(body if isinstance(body, str) else ""):
            if any(tool in who.lower() for tool in AI_TOOLS):
                return True
    return False


def _login(person: object) -> str | None:
    login = person.get("login") if isinstance(person, Mapping) else None
    return login if isinstance(login, str) else None


def _first_review(pull: Mapping[str, object]) -> str | None:
    author = _login(pull.get("author"))
    reviews = pull.get("reviews")
    times = [r["submittedAt"] for r in (reviews if isinstance(reviews, list) else [])
             if isinstance(r, Mapping) and isinstance(r.get("submittedAt"), str)
             and r["submittedAt"] and _login(r.get("author")) != author]
    return min(times) if times else None


def missing(pulls: Sequence[Mapping[str, object]], seen: Sequence[Mapping[str, object]],
            root: Path) -> Missing:
    """For each pull request the events that are not in `seen` yet, as (kind, task_id, data,
    reason). A pull request may carry `commits`, as `gh pr view --json commits` gives them."""
    have = set()
    for line in seen:
        data = line.get("data")
        if isinstance(data, Mapping):
            have.add((line.get("event"), data.get("pr")))
    found: Missing = []
    for pull in pulls:
        number = pull.get("number")
        if not isinstance(number, int) or isinstance(number, bool):
            continue
        task = events.task_of_branch(pull.get("headRefName"), root)
        agent = by_agent(pull.get("commits"))
        why = [] if agent is not None else [
            "The commits of the pull request could not be read: by_agent."]
        if task is None:
            why.append(f"The branch of pull request {number} is not known, or is no task.")
        reason = " ".join(why) or None
        for kind, at in zip(KINDS, (pull.get("createdAt"), _first_review(pull),
                                    pull.get("mergedAt")), strict=True):
            if isinstance(at, str) and at and (kind, number) not in have:
                found.append((kind, task, {"pr": number, "at": at, "by_agent": agent}, reason))
    return found


def logged(root: Path) -> list[dict[str, object]]:
    """The lines of the local log, and the pull request lines of the archive when
    LOG_ARCHIVE_DIR is set: `make logs-archive` takes old lines out of the local log. An archive
    folder that cannot be read counts as empty."""
    found, _ = events.read_events(root / ".factory" / "log" / "events.jsonl")
    name = progress_check.read_setting(root, "LOG_ARCHIVE_DIR", "")
    folder = Path(name) if Path(name).is_absolute() else root / name
    if not name or not folder.is_dir():
        return found
    try:
        weeks = sorted(folder.iterdir())
    except OSError:
        return found
    archived: list[dict[str, object]] = []
    for week in weeks:
        if not week.is_dir() or not logs_archive.WEEK.fullmatch(week.name):
            continue
        for path in sorted(week.glob("*.jsonl")):
            if logs_archive.SOURCE.fullmatch(path.stem) and not path.is_symlink():
                lines, _ = events.read_events(path)
                archived += [line for line in lines if line.get("event") in KINDS]
    return archived + found


def _since_args(since: str | None) -> list[str]:
    return ["--search", f"created:>={since}"] if since else []


def _ask(gh: readiness.Tools, root: Path, since: str | None) -> list[dict[str, object]] | str:
    """The pull requests, or one line that says why not."""
    answer = gh.gh(["pr", "list", "--state", "all", "--limit", LIMIT, "--json", FIELDS,
                    *_since_args(since)])
    if answer is None:
        return "gh is not installed"
    code, text = answer
    if code != 0:
        return f"gh gave no answer (exit {code})"
    try:
        pulls = json.loads(text)
    except ValueError:
        return "gh did not answer with JSON"
    if not isinstance(pulls, list):
        return "gh did not answer with a list"
    return [p for p in pulls if isinstance(p, dict)]


def _commits(gh: readiness.Tools, number: int) -> list[object] | None:
    answer = gh.gh(["pr", "view", str(number), "--json", "commits"])
    if answer is None or answer[0] != 0:
        return None
    try:
        data = json.loads(answer[1])
    except ValueError:
        return None
    commits = data.get("commits") if isinstance(data, dict) else None
    return commits if isinstance(commits, list) else None


def main(argv: Sequence[str] | None = None, tools: readiness.Tools | None = None,
         environ: Mapping[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add pull request events. Advice only.")
    parser.add_argument("--since", help="only pull requests created on or after this date")
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.since is not None and not DATE.fullmatch(args.since):
        print("pr-events: SINCE must be a date like 2026-09-01.", file=sys.stderr)
        return 2
    root = Path(args.root)
    environ = os.environ if environ is None else environ
    tools = tools or readiness.Tools(gh=readiness.real_gh(root), run_tests=lambda repo: None)
    pulls = _ask(tools, root, args.since)
    if isinstance(pulls, str):
        print(f"pr-events: {pulls}; nothing added.")
        return 0
    seen = logged(root)
    pending = missing(pulls, seen, root)
    # Commits are asked only for pull requests that have something to add.
    wanted = {d["pr"] for _, _, d, _ in pending if isinstance(d["pr"], int)}
    commits = {n: _commits(tools, n) for n in sorted(wanted)}
    for pull in pulls:
        pull["commits"] = commits.get(pull.get("number"))   # type: ignore[arg-type]
    count: dict[str, int] = dict.fromkeys(KINDS, 0)
    actor = events.actor(environ)
    for kind, task, data, reason in missing(pulls, seen, root):
        env = {**environ, "FACTORY_ACTOR": actor}
        env.pop("FACTORY_RUN_ID", None)
        env.pop("FACTORY_SESSION_ID", None)
        env["FACTORY_TASK_ID"] = task or ""
        events.write_event(root, kind, data, env, reason)
        count[kind] += 1
    print("pr-events: added " + ", ".join(f"{n} {kind}" for kind, n in count.items()) + ".")
    return 0


if __name__ == "__main__":
    sys.exit(main())
