"""Turns the spec review (review.json) and the PR's comments into the `factory/spec-review` status.

Standard library only: CI runs it with plain python3 from main. It never calls GitHub; the
workflow posts the state and the description this prints.

Input: the path of review.json (may be missing), a JSON file of the PR's comments (each with
author, body, created_at, updated_at), --pushed-at (the oldest workflow-run time of the head
commit), --head, and the approvers and the agent's login (arguments; else QUEUE_APPROVERS and
AGENT_LOGIN from --config, main's .factory/config.env in CI; else from the environment). --fork:
the change comes from a fork, so no checker read it. --workflow-edited: the head's
spec-review.yml differs from main's, so its review cannot be trusted. --pr and --base-ref: the
review must name this pull request and base branch. --untied: no review run is tied to exactly
this PR into the default branch. --pr-body-file: the PR's description as it is now (final
review I2): a `No spec change: <reason>` line added after the push clears a missing spec
change. --summary: a file the result and the override used are added to (the job summary in
CI). Output: {"state": ..., "description": ...}
on standard output.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from config_file import read_config
from review_input import no_change_reason

OVERRIDE_PREFIX = "I approve the override:"
STATES = ("reviewed", "too_large", "bot_deps_only", "cannot_run")
BLOCKING = ("high", "medium")
LIMIT = 140
FORK = "cannot review a fork PR: a person reviews it before merging"
EDITED = "the change edits spec-review.yml: a person reviews or approves an override"
UNTIED = "cannot tie the review to this PR: a person reviews or approves an override"
# Final review I3: the read job's note when no product, spec or docs file changed.
NO_CHECKER = "no checker ran"
NOTHING = "nothing to review: no product file changed"


@dataclass(frozen=True)
class Override:
    author: str
    reason: str
    created_at: str


def parse_time(value: object) -> datetime | None:
    """A GitHub time as an aware datetime; None when it is not one."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _logins(values: object) -> set[str]:
    return {str(name).strip().lower() for name in values if str(name).strip()}  # type: ignore[attr-defined]


def overrides(comments: list[dict], approvers: set[str], agent: str,
              pushed_at: str) -> list[Override]:
    """The comments that approve an override: first line `I approve the override: <reason>`, by
    an approver who is not the agent, written after the push and never edited."""
    allowed = _logins(approvers) - {agent.strip().lower()}
    pushed = parse_time(pushed_at)
    found = []
    for comment in comments if isinstance(comments, list) else []:
        if not isinstance(comment, dict) or not isinstance(comment.get("body"), str):
            continue
        author = str(comment.get("author") or "").strip()
        first = comment["body"].lstrip("﻿").split("\n", 1)[0].strip()
        reason = first[len(OVERRIDE_PREFIX):].strip()
        created = parse_time(comment.get("created_at"))
        updated = parse_time(comment.get("updated_at"))
        if (not first.startswith(OVERRIDE_PREFIX) or not reason or author.lower() not in allowed
                or pushed is None or created is None or updated is None
                or created < pushed or updated != created):
            continue
        found.append(Override(author, reason, str(comment["created_at"])))
    return found


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= LIMIT else text[:LIMIT - 3].rstrip() + "..."


def _valid(review: dict) -> str | None:
    """Why the review cannot be read, or None."""
    if not isinstance(review.get("head"), str):
        return "head is not text"
    if review.get("state") not in STATES:
        return "state is unknown"
    if not isinstance(review.get("findings"), list) or not all(
            isinstance(f, dict) for f in review["findings"]):
        return "findings is not a list"
    change = review.get("spec_change")
    if not isinstance(change, str) or not (
            change in ("ok", "missing")
            or (change.startswith("no-change:") and change[len("no-change:"):].strip())):
        return "spec_change is unknown"
    if not isinstance(review.get("note", ""), str):
        return "note is not text"
    return None


def _severity(finding: dict) -> str:
    value = finding.get("severity")
    value = value.strip().lower() if isinstance(value, str) else ""
    return value if value in ("high", "medium", "low") else "high"      # unknown counts as high


def _problems(review: dict) -> list[str]:
    """What fails the review, short: the high and medium findings, and a missing spec change."""
    out = []
    for finding in review["findings"]:
        if _severity(finding) in BLOCKING:
            out.append(f"{_severity(finding)} {finding.get('checker') or 'checker'}: "
                       f"{finding.get('issue') or 'no text'}")
    if review["spec_change"] == "missing":
        out.append("spec change missing")
    return out


def judge(review: dict | None, comments: list[dict], approvers: set[str], agent: str,
          pushed_at: str, *, head: str = "", fork: bool = False, workflow_edited: bool = False,
          pr: int | None = None, base_ref: str | None = None, untied: bool = False,
          pr_body: str = "") -> tuple[str, str]:
    """(state, description): state is success, failure or pending; description <= 140 chars."""
    state, description, _ = judged(review, comments, approvers, agent, pushed_at, head=head,
                                   fork=fork, workflow_edited=workflow_edited, pr=pr,
                                   base_ref=base_ref, untied=untied, pr_body=pr_body)
    return state, description


def judged(review: dict | None, comments: list[dict], approvers: set[str], agent: str,
           pushed_at: str, *, head: str = "", fork: bool = False, workflow_edited: bool = False,
           pr: int | None = None, base_ref: str | None = None, untied: bool = False,
           pr_body: str = "") -> tuple[str, str, Override | None]:
    """judge, with the override that made the state success (None when none did)."""
    if fork or workflow_edited or untied:
        text = FORK if fork else EDITED if workflow_edited else UNTIED
        return _overridden(text, comments, approvers, agent, pushed_at)
    if not isinstance(review, dict):
        return "pending", "no spec review yet", None
    why = _valid(review)
    if why:
        return "failure", _short(f"spec review output unreadable: {why}"), None
    if head and review["head"] != head:
        return "pending", "no review for this commit yet", None
    if ((pr is not None and review.get("pr") != pr)
            or (base_ref is not None and review.get("base_ref") != base_ref)):
        return "pending", "no review for this pull request and base yet", None
    note = " ".join(str(review.get("note") or "").split())
    state = review["state"]
    if review["spec_change"] == "missing" and (reason := no_change_reason(pr_body)):
        review = {**review, "spec_change": f"no-change:{reason}"}       # final review I2
    if state == "bot_deps_only":
        return "success", _short(note or "only bot dependency changes: nothing to review"), None
    if state == "reviewed":
        problems = _problems(review)
        if not problems:
            lows = sum(1 for f in review["findings"] if _severity(f) == "low")
            if not review["findings"] and NO_CHECKER in note:
                return "success", NOTHING, None             # final review I3
            return "success", (f"spec review passed with {lows} low warning(s)" if lows
                               else "spec review passed"), None
        text = "; ".join(problems)
    else:
        text = note or ("too large to review" if state == "too_large" else "review could not run")
        if state == "too_large" and "too large to review" not in text:
            text = f"too large to review: {text}"
    return _overridden(text, comments, approvers, agent, pushed_at)


def _overridden(text: str, comments: list[dict], approvers: set[str], agent: str,
                pushed_at: str) -> tuple[str, str, Override | None]:
    found = overrides(comments, approvers, agent, pushed_at)
    if found:
        return "success", _short(f"overridden by {found[-1].author}: {text}"), found[-1]
    return "failure", _short(text), None


def _plain(text: str) -> str:
    """Comment text made safe for a Markdown summary: no link, image, tag, code or HTML entity
    (an escaped `&` is read as itself, so `&commat;name` never becomes a mention)."""
    return re.sub(r"([\\`*_\[\]()<>!#|~&])", r"\\\1", " ".join(text.split()))


def summary(state: str, description: str, used: Override | None) -> str:
    out = f"\n## factory/spec-review\n\nstate: {state}\n\n{_plain(description)}\n"
    if used:
        out += (f"\n### Override used\n\n- {_plain(used.author)} at {_plain(used.created_at)}: "
                f"{_plain(used.reason)}\n")
    return out


def _read_json(path: str | None) -> object:
    if not path:
        return None
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def _read_text(path: str | None) -> str:
    """The file's text; "" when there is none (a missing description adds no line)."""
    if not path:
        return ""
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


UNREADABLE = object()


def _read_review(path: str | None) -> object:
    """None when no path is given; UNREADABLE when the file is missing, bad or not an object."""
    if not path:
        return None
    review = _read_json(path)
    return review if isinstance(review, dict) else UNREADABLE


def _names(text: str) -> set[str]:
    return _logins(re.split(r"[\s,]+", text))


def main(argv: list[str] | None = None, environ: dict[str, str] | None = None) -> int:
    env = os.environ if environ is None else environ
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", nargs="?", help="path of review.json (may be missing)")
    parser.add_argument("--comments", help="JSON file of the PR's comments")
    parser.add_argument("--pushed-at", default="")
    parser.add_argument("--head", default="")
    parser.add_argument("--approvers", default=None)
    parser.add_argument("--agent", default=None)
    parser.add_argument("--config", default=None, help="the approvers and the agent, from here")
    parser.add_argument("--fork", action="store_true", help="the change comes from a fork")
    parser.add_argument("--summary", default=None, help="add the result to this file")
    parser.add_argument("--workflow-edited", action="store_true",
                        help="the head's spec-review.yml differs from main's")
    parser.add_argument("--pr", type=int, default=None, help="the review must name this PR")
    parser.add_argument("--untied", action="store_true",
                        help="no review run is tied to exactly this PR")
    parser.add_argument("--base-ref", default=None, help="the review must name this base")
    parser.add_argument("--pr-body-file", default=None, help="the PR's description as it is now")
    args = parser.parse_args(argv)
    if args.config is not None:     # a missing file gives no approver: nothing can override
        env = read_config(Path(args.config))
    approvers = _names(args.approvers if args.approvers is not None
                       else env.get("QUEUE_APPROVERS", ""))
    agent = (args.agent if args.agent is not None else env.get("AGENT_LOGIN", "")).strip().lower()
    comments = _read_json(args.comments)
    review = _read_review(args.review)
    used = None
    if review is UNREADABLE and not (args.fork or args.workflow_edited or args.untied):
        state, description = "failure", "review could not be read"
    else:
        state, description, used = judged(
            None if review is UNREADABLE else review,    # type: ignore[arg-type]
            comments if isinstance(comments, list) else [], approvers, agent, args.pushed_at,
            head=args.head, fork=args.fork, workflow_edited=args.workflow_edited, pr=args.pr,
            base_ref=args.base_ref, untied=args.untied, pr_body=_read_text(args.pr_body_file))
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as out:
            out.write(summary(state, description, used))
    print(json.dumps({"state": state, "description": description}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
