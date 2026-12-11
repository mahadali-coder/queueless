"""Which issues are offered: the shared readiness rules (Package A design 3.2 and 3.3).

One label is enough (release 1.0.5): `ready-for-factory` by an approver; no kind label means
`routine`, no risk label means `risk-low`. Rule 10 applies only where STEP_RECORD is on.

Rules 1-10 of the queue design (9b section 4.2), with rules 2 and 3 made exact, and rule 11
(the spec first). `make next` (level A) calls `check_issue` now; the queue's runner (level B)
calls the same function later with its own reader. This module only reads, through a `Reader`:
it starts no program and writes nothing.

Issue #347: every issue goes through rule 11. With no approved spec comment the step is the
spec; after `spec-approved` on the newest spec comment it is the build. The `spec-first` label
has no effect any more. Rule 7 is checked with rule 11: the spec step needs no done command,
the build takes the approved spec comment's; a done command in the body is only a hint.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from queue_reader import FileMissing, Reader, ReadFailed

# The spec comment's `## Spec changes` part is read by factory/scripts/spec_comment.py, the code
# the gate's spec_match step runs too (issue #347).
_SCRIPTS = str(Path(__file__).resolve().parents[1] / "scripts")
if _SCRIPTS not in sys.path:
    sys.path.append(_SCRIPTS)

from spec_comment import CommentError, parse_comment  # noqa: E402

SPEC_MARKER = "<!-- factory-spec -->"
READY, ROUTINE, JUDGMENT = "ready-for-factory", "routine", "judgment"
SPEC_FIRST, SPEC_APPROVED, IN_FACTORY = "spec-first", "spec-approved", "in-factory"
HOLD_LABELS = ("blocked", "factory-hold", "needs-person")
RISK_LABELS = ("risk-low", "risk-medium", "risk-high")
# Labels that only an approver may add or remove after the counting ready-for-factory event
# (controller ruling, review m5): they decide what is built, how carefully, and whether at all.
GUARDED_LABELS = (SPEC_FIRST, ROUTINE, JUDGMENT, *RISK_LABELS, *HOLD_LABELS)
DEFAULT_RISKS = "risk-low risk-medium"
DEFAULT_RISK = "risk-low"
DEFAULT_PROGRESS_FILE = "progress/step-index.txt"
MAIN = "main"

# The step-ID rule of start_work.py and progress_check.py; a Step: line stays on one line.
# A body saved from the web form ends its lines with CRLF: a \r may end the line.
STEP_ID = r"P[0-9]+-S[0-9]+[a-z]?"
STEP_LINE = re.compile(rf"^[ \t]*Step:[ \t]*({STEP_ID})[ \t\r]*$", re.MULTILINE)
ANY_STEP_LINE = re.compile(r"^[ \t]*Step:", re.MULTILINE)
STEPS_DIR = "progress/steps"
INDEX_HEADING = re.compile(rf"^##\s.*?\b({STEP_ID})\b")
INDEX_BARE = re.compile(rf"^({STEP_ID})\s*$")
BLOCKED_LINE = re.compile(r"^\s*Blocked by\b(.*)$", re.MULTILINE | re.IGNORECASE)
ISSUE_REF = re.compile(r"(?<![\w/])#(\d+)\b")
HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
DONE_HEADING = "how we know it is done"
COMMAND = re.compile(r"`([^`\n]+)`")

EDITED = "edited after approval: a person sets `ready-for-factory` again"
SPEC_CHANGED = "spec changed after approval: a person sets `spec-approved` again"
# The one reason of an issue that passes every rule but waits for its spec's approval.
SPEC_WAITS = "spec waits for `spec-approved`"
# The timeline does not say which comment was deleted: any deletion after the approval may have
# removed the approved spec, so that an older one would be built (fix round 1 of #347).
SPEC_DELETED = ("a comment was deleted after the spec was approved: an approver checks the spec "
                "and sets `spec-approved` again")
OTHER_SPEC_AUTHOR = ("spec comment by an account that may not write specs: "
                     "an approver must post or re-post the spec")
OTHER_IN_FACTORY = ("in-factory changed by an account that may not run specs: "
                    "an approver checks the spec and sets `spec-approved` again")
BAD_SPEC = "the spec comment has no valid ## Spec changes: an approver runs the spec step again"
NO_DONE = "no done command: put one command in backticks under \"How we know it is done\""
MANY_DONE = "more than one done command under \"How we know it is done\""


def _unquote(value: str) -> str:
    """The value without spaces and one pair of matching quotes, as progress_check reads a
    record setting: `"on"` is on, a lone quote (`"on`) stays and so is not on."""
    word = value.strip()
    if len(word) >= 2 and word[0] == word[-1] and word[0] in "\"'":
        word = word[1:-1].strip()
    return word


@dataclass(frozen=True)
class QueueConfig:
    """The settings of `.factory/config.env` that the rules read."""

    approvers: frozenset[str]
    risks: frozenset[str]
    progress_file: str = DEFAULT_PROGRESS_FILE
    # STEP_RECORD=on (the starter): rule 10 applies. Missing or off (a project): it does not.
    step_record: bool = False
    # AGENT_LOGIN (issue #340): the agent's own GitHub login. It never counts as an approver,
    # even when someone lists it in QUEUE_APPROVERS (`make doctor` fails on that).
    agent_login: str = ""

    def is_approver(self, login: str) -> bool:
        login = login.lower()
        return login in self.approvers and login != self.agent_login.lower()

    def may_write_spec(self, login: str) -> bool:
        """An approver, or the agent's own login (review C1: a spec session posts the spec as
        AGENT_LOGIN). The approval is still an approver's later `spec-approved`, and a spec
        posted or edited after it is not approved (rule 11)."""
        agent = self.agent_login.lower()
        return self.is_approver(login) or (bool(agent) and login.lower() == agent)

    @classmethod
    def from_env_text(cls, text: str) -> QueueConfig:
        values: dict[str, str] = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = _unquote(value)
        agent = values.get("AGENT_LOGIN", "").strip().lower()
        approvers = frozenset(login.lower() for login in values.get("QUEUE_APPROVERS", "").split()
                              if login.lower() != agent)
        risks = frozenset((values.get("QUEUE_RISKS") or DEFAULT_RISKS).split())
        return cls(approvers=approvers, risks=risks,
                   progress_file=values.get("PROGRESS_FILE") or DEFAULT_PROGRESS_FILE,
                   # The rule of progress_check.record_is_on (taskqueue imports only its own files).
                   step_record=values.get("STEP_RECORD", "").strip().lower() == "on",
                   agent_login=agent)


@dataclass(frozen=True)
class Verdict:
    ready: bool
    reason: str
    step: Literal["spec", "build"] | None = None
    approved_by: str | None = None
    approved_at: str | None = None
    step_id: str | None = None
    done_command: str | None = None
    spec_comment_id: int | None = None
    issue: int | None = None
    from_production: bool = False
    # Issue #414: the issue is labelled `judgment` (its build runs at the router's judgment level).
    judgment: bool = False


class _NotOffered(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _time(value: object) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError(f"not a time: {value!r}")
    return datetime.fromisoformat(value)


def _actor(event: dict) -> tuple[str, bool]:
    """The login of an event's actor, and whether it is a bot."""
    actor = event.get("actor") or {}
    login = str(actor.get("login") or "")
    bot = actor.get("type") == "Bot" or login.endswith("[bot]") or not login
    return login.lower(), bot


def _by_approver(event: dict, cfg: QueueConfig) -> bool:
    login, bot = _actor(event)
    return not bot and cfg.is_approver(login)


def _label_events(timeline: list[dict], label: str) -> list[dict]:
    found = []
    for event in timeline:
        if event.get("event") in ("labeled", "unlabeled"):
            name = (event.get("label") or {}).get("name")
            if name is None:
                raise ValueError("a label event without a label name")
            _time(event.get("created_at"))
            if name == label:
                found.append(event)
    return sorted(found, key=lambda e: _time(e["created_at"]))


def counting_event(timeline: list[dict], label: str) -> dict | None:
    """The latest `labeled` event that added `label`; None if a later `unlabeled` removed it."""
    latest = None
    for event in _label_events(timeline, label):
        latest = event if event["event"] == "labeled" else None
    return latest


def _labels(issue: dict) -> set[str]:
    return {str(label["name"]) for label in issue.get("labels", [])}


def _repo(issue: dict) -> str:
    if issue.get("repo"):
        return str(issue["repo"])
    url = str(issue.get("repository_url") or "")
    if "/repos/" in url:
        return url.split("/repos/", 1)[1]
    raise ValueError("the issue names no repository")


def _section(text: str, title: str) -> str | None:
    """The lines under a heading named `title` (any level), up to the next heading."""
    lines: list[str] | None = None
    for line in text.splitlines():
        heading = HEADING.match(line.strip())
        if heading:
            if lines is not None:
                break
            if heading.group(1).strip().lower() == title:
                lines = []
            continue
        if lines is not None:
            lines.append(line)
    return None if lines is None else "\n".join(lines)


def done_command(text: str) -> str:
    """Exactly one command in backticks under "How we know it is done", not `none`."""
    section = _section(text or "", DONE_HEADING)
    commands = [c.strip() for c in COMMAND.findall(section or "") if c.strip()]
    if len(commands) > 1:
        raise _NotOffered(MANY_DONE)
    if not commands or commands[0].lower().startswith("none"):
        raise _NotOffered(NO_DONE)
    return commands[0]


def done_hint(body: str) -> str | None:
    """The body's one done command, a hint for the spec and the build (issue #347); None when
    the body has none or more than one."""
    try:
        return done_command(body)
    except _NotOffered:
        return None


def _step_id(body: str) -> str:
    """The one well-formed `Step:` line of the body."""
    lines = ANY_STEP_LINE.findall(body)
    if len(lines) > 1:
        raise _NotOffered("more than one Step: line")
    match = STEP_LINE.search(body)
    if not lines or not match:
        raise _NotOffered("no Step: line")
    return match.group(1)


def _step_done_on_main(reader: Reader, repo: str, step: str, cfg: QueueConfig) -> bool:
    """A file progress/steps/<id>.md on main. The old step list (PROGRESS_FILE) counts too, when
    it exists (move-over, issue #170); it is never required."""
    try:
        if _step_in_index(reader.file_at(repo, MAIN, cfg.progress_file), step):
            return True
    except FileMissing:
        pass
    try:
        reader.file_at(repo, MAIN, f"{STEPS_DIR}/{step}.md")
    except FileMissing:
        return False
    return True


def _step_in_index(index_text: str, step: str) -> bool:
    for line in index_text.splitlines():
        match = INDEX_HEADING.match(line) or INDEX_BARE.match(line)
        if match and match.group(1) == step:
            return True
    return False


def _is_spec_comment(comment: dict) -> bool:
    body = str(comment.get("body") or "").lstrip()
    return body.splitlines()[0].strip() == SPEC_MARKER if body else False


def check_issue(issue: dict, reader: Reader, cfg: QueueConfig, claimed: set[int]) -> Verdict:
    """Rules 1-11 in order; the first that fails gives the one-line reason."""
    number = issue.get("number")
    try:
        return _check(issue, reader, cfg, claimed)
    except _NotOffered as stop:
        return Verdict(ready=False, reason=stop.reason, issue=number)
    except ReadFailed as error:
        return Verdict(ready=False, reason=f"not offered: a read failed: {error.reason}",
                       issue=number)
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        return Verdict(ready=False, issue=number,
                       reason=f"not offered: a read did not add up: {error!s}")


def _check(issue: dict, reader: Reader, cfg: QueueConfig, claimed: set[int]) -> Verdict:
    number = int(issue["number"])
    repo = _repo(issue)
    labels = _labels(issue)
    body = str(issue.get("body") or "")
    if not cfg.approvers:
        raise _NotOffered("no approvers: add your login to QUEUE_APPROVERS by pull request")

    # Rule 1: open and ready-for-factory. No kind label means routine. A `judgment` issue takes
    # the same path (issue #414): the spec step shows the design, and nothing is built before
    # an approver adds `spec-approved` (rule 11).
    if issue.get("state", "open") != "open":
        raise _NotOffered("not open")
    if READY not in labels:
        raise _NotOffered(f"not labelled `{READY}`")

    # Rule 2: the counting ready-for-factory event is by an approver, not a bot. A kind or risk
    # label added before it is part of what was approved, whoever added it.
    timeline = reader.timeline(repo, number)
    approval = counting_event(timeline, READY)
    if approval is None:
        raise _NotOffered(f"`{READY}` has no labeled event: the timeline does not add up")
    if not _by_approver(approval, cfg):
        raise _NotOffered(f"`{READY}` was not set by an approver: an approver sets it again")
    counting = {READY: approval}
    cut_off = _time(approval["created_at"])

    # Rule 3: body and title unchanged since the cut-off. spec-approved never moves it.
    for event in timeline:
        if event.get("event") in ("edited", "renamed") and _time(event.get("created_at")) > cut_off:
            raise _NotOffered(EDITED)
    edited_at = reader.last_edited_at(repo, number)
    if edited_at is not None and _time(edited_at) > cut_off:
        raise _NotOffered(EDITED)

    # Rules 2-3, continued: after the counting ready-for-factory event, the labels that decide
    # what is built and how are changed only by approvers.
    ready_at = _time(counting[READY]["created_at"])
    for label in GUARDED_LABELS:
        for change in _label_events(timeline, label):
            if _time(change["created_at"]) > ready_at and not _by_approver(change, cfg):
                raise _NotOffered(f"label `{label}` changed by a non-approver: "
                                  "an approver sets the labels again")

    # Rule 4: not held.
    for label in HOLD_LABELS:
        if label in labels:
            raise _NotOffered(f"labelled `{label}`")

    # Rule 5: every blocking issue closed (the dependencies, and the body lines).
    for blocker in reader.dependencies(repo, number) or []:
        raise _NotOffered(f"blocked by #{blocker}, still open")
    for line in BLOCKED_LINE.findall(body):
        for ref in ISSUE_REF.findall(line):
            if reader.is_open(repo, int(ref)):
                raise _NotOffered(f"blocked by #{ref}, still open")

    # Rule 6: not a parent with open sub-issues.
    open_subs = reader.sub_issues_open(repo, number)
    if open_subs:
        raise _NotOffered(f"a parent with {open_subs} open sub-issues")

    # Rule 7 is checked with rule 11 (issue #347): the body's done command is only a hint.

    # Rule 8: the risk label is in QUEUE_RISKS. No risk label means risk-low.
    risks = sorted(labels & set(RISK_LABELS)) or [DEFAULT_RISK]
    for risk in risks:
        if risk not in cfg.risks:
            raise _NotOffered(f"`{risk}` is not in QUEUE_RISKS")

    # Rule 9: nobody holds it.
    if number in claimed:
        raise _NotOffered(f"taken: `{IN_FACTORY}`, a branch `{number}-…` or an open pull request")

    # Rule 10 (controller ruling, P9-S62), only where STEP_RECORD is on (the starter): exactly
    # one well-formed Step: line, and that step is not already done on main. A task adds its own
    # step entry in its own commit, so a new task's step is never on main yet; a mistyped ID is
    # caught later by the gate's step check. On a project there is no step: the issue number links.
    step_id = None
    if cfg.step_record:
        step_id = _step_id(body)
        if _step_done_on_main(reader, repo, step_id, cfg):
            raise _NotOffered(f"step {step_id} is already done on main")

    verdict = {"ready": True, "reason": "ready", "approved_by": _actor(approval)[0],
               "approved_at": approval["created_at"], "step_id": step_id, "issue": number,
               "from_production": "from-production" in labels, "judgment": JUDGMENT in labels}
    # Rule 11: the spec first, for every issue (issue #347).
    step, command, comment_id = _spec_rule(repo, number, timeline, counting[READY],
                                           SPEC_APPROVED in labels, reader, cfg)
    return Verdict(step=step, done_command=command, spec_comment_id=comment_id, **verdict)


def _spec_rule(repo: str, number: int, timeline: list[dict], ready_event: dict,
               approved_spec: bool, reader: Reader,
               cfg: QueueConfig) -> tuple[Literal["spec", "build"], str | None, int | None]:
    specs = [c for c in reader.comments(repo, number) if _is_spec_comment(c)]
    for spec in specs:
        if not cfg.may_write_spec(str(spec.get("author") or "")):
            raise _NotOffered(OTHER_SPEC_AUTHOR)

    if not approved_spec:
        if specs:
            raise _NotOffered(SPEC_WAITS)
        return "spec", None, None

    event = counting_event(timeline, SPEC_APPROVED)
    if event is None:
        raise _NotOffered(f"`{SPEC_APPROVED}` has no labeled event: the timeline does not add up")
    if not _by_approver(event, cfg):
        raise _NotOffered(f"`{SPEC_APPROVED}` was not set by an approver: "
                          "an approver sets it again")
    approved_at = _time(event["created_at"])
    for change in timeline:
        if (change.get("event") == "comment_deleted"
                and _time(change.get("created_at")) >= approved_at):
            raise _NotOffered(SPEC_DELETED)
    if not specs:
        raise _NotOffered("spec-approved but no spec comment")

    start = _time(ready_event["created_at"])
    for change in _label_events(timeline, IN_FACTORY):
        if start <= _time(change["created_at"]) <= approved_at and not _by_approver(change, cfg):
            raise _NotOffered(OTHER_IN_FACTORY)

    newest = max(specs, key=lambda c: _time(c["created_at"]))
    if _time(newest["created_at"]) >= approved_at:
        raise _NotOffered(SPEC_CHANGED)
    if newest.get("last_edited_at") and _time(newest["last_edited_at"]) > approved_at:
        raise _NotOffered(SPEC_CHANGED)

    # The approved spec says what changes in docs/specs/ (the gate's spec_match compares).
    spec_text = str(newest.get("body") or "")
    try:
        parse_comment(spec_text)
    except CommentError:
        raise _NotOffered(BAD_SPEC) from None

    # Rule 7 for the build: the approved spec's one done command (the body's is a hint).
    return "build", done_command(spec_text), int(newest["id"])


def claimed_now(reader: Reader, repo: str, issues: list[dict]) -> set[int]:
    """Level A's claim view: `in-factory`, a branch `<n>-…`, or an open pull request naming it.

    A read that fails counts as claimed: an issue is never offered on an unknown.
    """
    claimed: set[int] = set()
    for issue in issues:
        number = int(issue["number"])
        if IN_FACTORY in _labels(issue):
            claimed.add(number)
            continue
        try:
            if reader.branches_for(repo, number) or reader.open_prs_for(repo, number):
                claimed.add(number)
        except ReadFailed:
            claimed.add(number)
    return claimed


def order(verdicts: list[Verdict]) -> list[Verdict]:
    """The ready verdicts, oldest approval first; `from-production` first among equals."""
    ready = [v for v in verdicts if v.ready]
    return sorted(ready, key=lambda v: (_time(v.approved_at), not v.from_production,
                                        v.issue or 0))
