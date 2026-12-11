"""The weekly count of spec review overrides: the comments the judge would accept, on the pull
requests merged in the week. Read through `gh` (REST issues/{n}/comments, which has created_at,
updated_at and user.login). Never raises on an odd answer."""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import timedelta
from pathlib import Path

import spec_review_judge
import weekly_numbers as numbers

Gh = Callable[[list[str]], tuple[int, str] | None]
NAME = "Spec review overrides"
UNIT = "person-approved overrides on pull requests merged this week"


def _json_values(text: str) -> list[object] | None:
    """Every JSON value in `text`: `--paginate` prints one array per page."""
    decoder, found, at = json.JSONDecoder(), [], 0
    while at < len(text):
        if text[at].isspace():
            at += 1
            continue
        try:
            value, at = decoder.raw_decode(text, at)
        except ValueError:
            return None
        found.append(value)
    return found


def _list(gh: Gh, args: list[str]) -> list[dict] | None:
    got = gh(args)
    if got is None or got[0] != 0:
        return None
    pages = _json_values(got[1])
    if pages is None:
        return None
    items: list[object] = []
    for page in pages:
        if not isinstance(page, list):
            return None
        items += page
    return [item for item in items if isinstance(item, dict)]


def count(week: str, gh: Gh, approvers: set[str], agent: str) -> int | None:
    """The overrides on pull requests merged in `week`; None when gh gave no usable answer.
    The push time is the date of the last commit."""
    start, end = numbers.week_bounds(week)
    day = f"{start:%Y-%m-%d}..{end - timedelta(days=1):%Y-%m-%d}"
    prs = _list(gh, ["pr", "list", "--state", "merged", "--search", f"merged:{day}",
                     "--limit", "200", "--json", "number,mergedAt,commits"])
    if prs is None:
        return None
    total = 0
    for pr in prs:
        merged, number = spec_review_judge.parse_time(pr.get("mergedAt")), pr.get("number")
        if merged is None or not start <= merged < end or not isinstance(number, int):
            continue
        commits = pr.get("commits")
        last = commits[-1] if isinstance(commits, list) and commits else None
        pushed = last.get("committedDate") if isinstance(last, dict) else None
        raw = _list(gh, ["api", f"repos/{{owner}}/{{repo}}/issues/{number}/comments",
                         "--paginate"])
        if raw is None:
            return None
        comments = [{"author": (c["user"].get("login") if isinstance(c.get("user"), dict) else ""),
                     "body": c.get("body"), "created_at": c.get("created_at"),
                     "updated_at": c.get("updated_at")} for c in raw]
        total += len(spec_review_judge.overrides(comments, approvers, agent, pushed or ""))
    return total


def figure(week: str, gh: Gh, root: Path, environ: Mapping[str, str]) -> numbers.Figure:
    """The figure for the report: QUEUE_APPROVERS and AGENT_LOGIN come from the environment
    given or .factory/config.env. Not measured, with a reason, rather than 0."""
    approvers = spec_review_judge._names(numbers.setting(root, environ, "QUEUE_APPROVERS"))
    agent = numbers.setting(root, environ, "AGENT_LOGIN").strip().lower()
    if not approvers:
        return (NAME, numbers.NOT_MEASURED, "no QUEUE_APPROVERS is set")
    try:
        found = count(week, gh, approvers, agent)
    except Exception:
        found = None
    if found is None:
        return (NAME, numbers.NOT_MEASURED, "the code host gave no usable answer")
    return (NAME, found, UNIT)
