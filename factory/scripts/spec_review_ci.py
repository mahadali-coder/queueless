"""The small steps of the spec-review judge job (spec-review.yml, issue #347).

    python3 spec_review_ci.py trusted-run RUNS --head SHA --repo R --pr N --default-branch B
    python3 spec_review_ci.py pushed-at RUNS --head SHA --pr N --default-branch B
    python3 spec_review_ci.py comments PAGES                                  the judge's comments
    python3 spec_review_ci.py status-body JUDGED [--url URL]                  the status to post

Standard library only: CI runs main's copy with plain python3. It never calls GitHub: the job
saves what `gh api --paginate` prints (one JSON value per page) and passes the file.

A run is tied to the PR when its pull_requests holds exactly one entry: this PR, into the
default branch. trusted-run: the newest tied run of spec-review.yml on a `pull_request` of this
repository for the head, the only run whose artifact the judge reads: "<id> <status>"; "untied
none" when there are runs and none is tied; "none none" when there is no run. pushed-at: when
the head was last pushed to this PR, the newest tied `pull_request` run of any workflow; ""
when there is none, so no override counts.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

WORKFLOW = ".github/workflows/spec-review.yml"
CONTEXT = "factory/spec-review"
STATES = ("success", "failure", "pending")
LIMIT = 140
UNREADABLE = "the judge's answer could not be read"
SHA = re.compile(r"[0-9a-f]{40}")


def items(text: str, key: str | None = None) -> list:
    """The items of every page: a page is a list, or an object whose `key` is a list."""
    decoder, found, at = json.JSONDecoder(), [], 0
    while True:
        while at < len(text) and text[at].isspace():
            at += 1
        if at == len(text):
            return found
        page, at = decoder.raw_decode(text, at)
        if isinstance(page, dict) and key:
            page = page.get(key)
        if isinstance(page, list):
            found += page


def _runs(text: str, head: str) -> list[dict]:
    return [run for run in items(text, "workflow_runs")
            if isinstance(run, dict) and run.get("head_sha") == head]


def parse_time(value: object) -> datetime | None:
    """A GitHub time as an aware datetime; None when it is not one."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _tied(run: dict, pr: int, default_branch: str) -> bool:
    """The run names exactly one PR: this one, into the default branch (rulings C1b, I3).
    GitHub lists every open PR of the head's branch, so two PRs from one branch tie neither."""
    prs = run.get("pull_requests")
    if not isinstance(prs, list) or len(prs) != 1 or not isinstance(prs[0], dict):
        return False
    one, base = prs[0], prs[0].get("base")
    return (type(one.get("number")) is int and one["number"] == pr and isinstance(base, dict)
            and base.get("ref") == default_branch)


def _moment(run: dict) -> tuple[datetime, int]:
    moment = parse_time(run.get("created_at")) or datetime.min.replace(tzinfo=UTC)
    return moment, run["id"] if isinstance(run.get("id"), int) else 0


def trusted_run(text: str, head: str, repo: str, pr: int, default_branch: str
                ) -> tuple[str, int, str]:
    """("run", id, status) of the newest run of spec-review.yml on a pull_request of this
    repository for head that is tied to this PR; ("untied", 0, "none") when such runs exist and
    none is tied; ("none", 0, "none") when there is no such run."""
    ours = [run for run in _runs(text, head)
            if run.get("path") == WORKFLOW and run.get("event") == "pull_request"
            and isinstance(run.get("head_repository"), dict)
            and str(run["head_repository"].get("full_name", "")).lower() == repo.lower()
            and isinstance(run.get("id"), int)]
    if not ours:
        return "none", 0, "none"
    tied = [run for run in ours if _tied(run, pr, default_branch)]
    if not tied:
        return "untied", 0, "none"
    newest = max(tied, key=_moment)
    return "run", newest["id"], str(newest.get("status") or "unknown")


def pushed_at(text: str, head: str, pr: int, default_branch: str) -> str:
    """created_at of the NEWEST pull_request run for head tied to this PR (ruling I3: a head
    pushed again, A-B-A, needs a new override); "" when none, so no override counts."""
    runs = [run for run in _runs(text, head)
            if parse_time(run.get("created_at")) and run.get("event") == "pull_request"
            and _tied(run, pr, default_branch)]
    return str(max(runs, key=_moment)["created_at"]) if runs else ""


def comments(text: str) -> list[dict]:
    """REST issue comments as the judge reads them: author, body, created_at, updated_at."""
    out = []
    for comment in items(text):
        if not isinstance(comment, dict):
            continue
        user = comment.get("user")
        user = user if isinstance(user, dict) else {}
        out.append({"author": str(user.get("login") or ""), "body": comment.get("body"),
                    "created_at": comment.get("created_at"),
                    "updated_at": comment.get("updated_at")})
    return out


def status_body(judged: object, url: str) -> dict:
    """The body of POST /statuses/<sha>. An answer that is not the judge's is a failure."""
    if (not isinstance(judged, dict) or judged.get("state") not in STATES
            or not isinstance(judged.get("description"), str)):
        return {"state": "failure", "description": UNREADABLE, "context": CONTEXT}
    text = " ".join(judged["description"].split())
    body = {"state": judged["state"],
            "description": text if len(text) <= LIMIT else text[:LIMIT - 3] + "...",
            "context": CONTEXT}
    if url:
        body["target_url"] = url
    return body


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("trusted-run", "pushed-at"):
        one = sub.add_parser(name)
        one.add_argument("file")
        one.add_argument("--head", required=True)
        if name == "trusted-run":
            one.add_argument("--repo", required=True)
        one.add_argument("--pr", type=int, required=True)
        one.add_argument("--default-branch", required=True)
    sub.add_parser("comments").add_argument("file")
    body = sub.add_parser("status-body")
    body.add_argument("file")
    body.add_argument("--url", default="")
    args = parser.parse_args(argv)
    if args.command in ("trusted-run", "pushed-at") and not SHA.fullmatch(args.head):
        print(f"spec_review_ci: the head is not a commit: {args.head!r}", file=sys.stderr)
        return 2
    text = _read(args.file)
    try:
        if args.command == "status-body":
            judged = json.loads(text) if text is not None else None
            print(json.dumps(status_body(judged, args.url)))
            return 0
        if text is None:
            raise ValueError("missing")
        if args.command == "trusted-run":
            kind, run_id, status = trusted_run(text, args.head, args.repo, args.pr,
                                               args.default_branch)
            print(f"{run_id} {status}" if kind == "run" else f"{kind} none")
        elif args.command == "pushed-at":
            print(pushed_at(text, args.head, args.pr, args.default_branch))
        else:
            print(json.dumps(comments(text)))
    except ValueError:
        if args.command == "status-body":
            print(json.dumps(status_body(None, "")))
            return 0
        print("none none" if args.command == "trusted-run" else "[]" if
              args.command == "comments" else "")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
