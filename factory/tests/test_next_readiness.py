"""The shared readiness rules of make next and the queue (Package A design 3.2 and 3.3)."""

import ast
from pathlib import Path

import pytest
from queue_reader import FileMissing, ReadFailed
from queue_rules import (
    BAD_SPEC,
    SPEC_MARKER,
    QueueConfig,
    Verdict,
    check_issue,
    claimed_now,
    counting_event,
    order,
)

RULES_FILE = Path(__file__).resolve().parents[1] / "taskqueue" / "queue_rules.py"
REPO = "owner-a/project"
CFG = QueueConfig.from_env_text("QUEUE_APPROVERS=approver-a approver-b\nSTEP_RECORD=on\n")
PROJECT = QueueConfig.from_env_text("QUEUE_APPROVERS=approver-a approver-b\n")

BODY = """## What to build

A small thing.

## How we know it is done

`make test`

## Notes

Step: P1-S1
"""

SPEC_BODY = """## What to build

A thing that needs a spec first.

## How we know it is done

none: the spec writes it

Step: P1-S1
"""

SPEC_TEXT = f"""{SPEC_MARKER}
## What to build

The spec.

## How we know it is done

`make spec-test`

## Spec changes

No spec change: a test fixture
"""


def ev(event, label=None, actor="approver-a", at="2026-10-20T10:00:00Z", kind="User", **more):
    item = {"event": event, "actor": {"login": actor, "type": kind}, "created_at": at}
    if label is not None:
        item["label"] = {"name": label}
    item.update(more)
    return item


def approved(at1="2026-10-20T10:00:00Z", at2="2026-10-20T10:05:00Z"):
    return [ev("labeled", "ready-for-factory", at=at1), ev("labeled", "routine", at=at2)]


def issue(number=7, labels=("ready-for-factory", "routine", "risk-low"), body=BODY, state="open"):
    return {"number": number, "title": f"Task {number}", "body": body, "state": state,
            "labels": [{"name": name} for name in labels], "repo": REPO}


def comment(cid, author="approver-a", at="2026-10-21T09:00:00Z", edited=None, body=SPEC_TEXT):
    return {"id": cid, "author": author, "created_at": at, "last_edited_at": edited, "body": body}


class FakeReader:
    def __init__(self, timeline=None, edited=None, comments=None, deps=(), subs=0, prs=(),
                 branches=(), index="P0-S1\n", step_files=(), open_issues=(), fail=None):
        self._timeline = {7: list(timeline if timeline is not None else approved())}
        self._edited = edited
        self._comments = list(comments or [])
        self._deps = deps
        self._subs = subs
        self._prs = list(prs)
        self._branches = list(branches)
        self._index = index
        self._step_files = set(step_files)
        self._open = set(open_issues)
        self._fail = fail or set()

    def _check(self, name):
        if name in self._fail:
            raise ReadFailed(f"{name}: HTTP 502")

    def ready_issues(self, repo):
        self._check("ready_issues")
        return []

    def timeline(self, repo, number):
        self._check("timeline")
        return self._timeline.get(number, [])

    def last_edited_at(self, repo, number):
        self._check("last_edited_at")
        return self._edited

    def comments(self, repo, number):
        self._check("comments")
        return self._comments

    def dependencies(self, repo, number):
        self._check("dependencies")
        return None if self._deps is None else list(self._deps)

    def sub_issues_open(self, repo, number):
        self._check("sub_issues_open")
        return self._subs

    def open_prs_for(self, repo, number):
        self._check("open_prs_for")
        return [pr for pr in self._prs if pr["issue"] == number]

    def branches_for(self, repo, number):
        self._check("branches_for")
        return [b for b in self._branches if b.startswith(f"{number}-")]

    def file_at(self, repo, ref, path):
        self._check("file_at")
        assert ref == "main"
        if path == "progress/step-index.txt":
            return self._index
        assert path.startswith("progress/steps/") and path.endswith(".md"), path
        if path.removeprefix("progress/steps/").removesuffix(".md") in self._step_files:
            return "## a step entry\n"
        raise FileMissing(f"{path}: HTTP 404")

    def is_open(self, repo, number):
        self._check("is_open")
        return number in self._open


def check(item=None, reader=None, cfg=CFG, claimed=frozenset()):
    return check_issue(item or issue(), reader or FakeReader(), cfg, set(claimed))


def spec_issue(extra=()):
    return issue(labels=("ready-for-factory", "routine", "risk-low", "spec-first", *extra),
                 body=SPEC_BODY)


def spec_approved_timeline(at="2026-10-22T10:00:00Z", actor="approver-a", kind="User"):
    return [*approved(), ev("labeled", "spec-first", at="2026-10-20T10:06:00Z"),
            ev("labeled", "spec-approved", actor=actor, kind=kind, at=at)]


def built(item=None, spec_text=SPEC_TEXT, **reader):
    """An issue with `spec-approved` and an approved spec comment: offered as a build."""
    item = item or issue()
    item["labels"].append({"name": "spec-approved"})
    timeline = [*approved(), ev("labeled", "spec-approved", at="2026-10-22T10:00:00Z")]
    return check(item, FakeReader(timeline=timeline, comments=[comment(11, body=spec_text)],
                                  **reader))


# --- the good case ---------------------------------------------------------------------------

def test_a_good_issue_is_offered_as_a_build_step():
    # #347: every issue goes through the spec step
    verdict = check()
    assert verdict == Verdict(ready=True, reason="ready", step="spec", approved_by="approver-a",
                              approved_at="2026-10-20T10:00:00Z", step_id="P1-S1",
                              done_command=None, spec_comment_id=None, issue=7,
                              from_production=False)
    build = built()
    assert build == Verdict(ready=True, reason="ready", step="build", approved_by="approver-a",
                            approved_at="2026-10-20T10:00:00Z", step_id="P1-S1",
                            done_command="make spec-test", spec_comment_id=11, issue=7,
                            from_production=False)


# --- rules 1 to 10 ---------------------------------------------------------------------------

@pytest.mark.parametrize("item, reason", [
    (issue(state="closed"), "not open"),
    (issue(labels=("routine", "risk-low")), "not labelled `ready-for-factory`"),
])
def test_rule_1_open_ready_and_routine(item, reason):
    verdict = check(item)
    assert not verdict.ready and verdict.reason == reason


@pytest.mark.parametrize("timeline, reason", [
    ([ev("labeled", "ready-for-factory", actor="other-a"), ev("labeled", "routine")],
     "`ready-for-factory` was not set by an approver: an approver sets it again"),
    ([ev("labeled", "routine")],
     "`ready-for-factory` has no labeled event: the timeline does not add up"),
])
def test_rule_2_ready_label_by_an_approver(timeline, reason):
    verdict = check(reader=FakeReader(timeline=timeline))
    assert not verdict.ready and verdict.reason == reason


def test_rule_3_body_edited_after_approval():
    verdict = check(reader=FakeReader(edited="2026-10-20T11:00:00Z"))
    assert not verdict.ready
    assert verdict.reason == "edited after approval: a person sets `ready-for-factory` again"


@pytest.mark.parametrize("label", ["blocked", "factory-hold", "needs-person"])
def test_rule_4_hold_labels(label):
    verdict = check(issue(labels=("ready-for-factory", "routine", "risk-low", label)))
    assert not verdict.ready and verdict.reason == f"labelled `{label}`"


def test_rule_5_blocked_by_an_open_issue():
    by_api = check(reader=FakeReader(deps=[3]))
    assert not by_api.ready and by_api.reason == "blocked by #3, still open"
    body = BODY + "\nBlocked by #4\n"
    by_line = check(issue(body=body), FakeReader(open_issues={4}))
    assert not by_line.ready and by_line.reason == "blocked by #4, still open"
    closed = check(issue(body=body), FakeReader(open_issues=set()))
    assert closed.ready


def test_rule_6_parent_with_open_sub_issues():
    verdict = check(reader=FakeReader(subs=2))
    assert not verdict.ready and verdict.reason == "a parent with 2 open sub-issues"


@pytest.mark.parametrize("section, reason", [
    ("none: the acceptance points only",
     "no done command: put one command in backticks under \"How we know it is done\""),
    ("`make a` or `make b`",
     "more than one done command under \"How we know it is done\""),
    ("`none`",
     "no done command: put one command in backticks under \"How we know it is done\""),
])
def test_rule_7_one_done_command(section, reason):
    # #347: every issue goes through the spec step
    # The body's done command is only a hint: the spec step is offered without one, and the
    # build takes the one done command of the approved spec comment.
    body = BODY.replace("`make test`", section)
    verdict = check(issue(body=body))
    assert verdict.ready and verdict.step == "spec" and verdict.done_command is None
    no_command = SPEC_TEXT.replace("`make spec-test`", section)
    build = built(issue(body=body), spec_text=no_command)
    assert not build.ready and build.reason == reason


@pytest.mark.parametrize("labels, reason", [
    (("ready-for-factory", "routine", "risk-high"), "`risk-high` is not in QUEUE_RISKS"),
    (("ready-for-factory", "routine", "risk-low", "risk-high"),
     "`risk-high` is not in QUEUE_RISKS"),
])
def test_rule_8_risk_label(labels, reason):
    verdict = check(issue(labels=labels))
    assert not verdict.ready and verdict.reason == reason


def test_rule_9_claimed():
    verdict = check(claimed={7})
    assert not verdict.ready
    assert verdict.reason == "taken: `in-factory`, a branch `7-…` or an open pull request"


@pytest.mark.parametrize("body, reason", [
    (BODY.replace("Step: P1-S1", ""), "no Step: line"),
    (BODY.replace("Step: P1-S1", "Step: P1-S1\nStep: P1-S2"), "more than one Step: line"),
    (BODY.replace("Step: P1-S1", "Step: P1-S1A"), "no Step: line"),
    (BODY.replace("Step: P1-S1", "Step: p1-s1"), "no Step: line"),
    (BODY.replace("Step: P1-S1", "Step: P6-S5bc"), "no Step: line"),
    (BODY.replace("Step: P1-S1", "Step:\nP1-S1"), "no Step: line"),
    (BODY.replace("Step: P1-S1", "Step:\n\nP9-S62"), "no Step: line"),
])
def test_rule_10_exactly_one_well_formed_step_line(body, reason):
    verdict = check(issue(body=body))
    assert not verdict.ready and verdict.reason == reason


@pytest.mark.parametrize("index, step_files", [
    ("P1-S1\n", ()),
    ("# Progress\n\n## 2026-10-20 · P1-S1 · A step\n", ()),
    ("P0-S1\n", ("P1-S1",)),
])
def test_rule_10_step_already_done_on_main(index, step_files):
    verdict = check(reader=FakeReader(index=index, step_files=step_files))
    assert not verdict.ready and verdict.reason == "step P1-S1 is already done on main"


@pytest.mark.parametrize("step", ["P1-S1", "P9-S70", "P6-S5b"])
def test_rule_10_new_step_is_offered(step):
    body = BODY.replace("Step: P1-S1", f"Step: {step}")
    verdict = check(issue(body=body), FakeReader(index="P1-S2\nP9-S7\n", step_files=("P1-S2",)))
    assert verdict.ready and verdict.step_id == step


def test_rule_10_missing_index_file_is_not_done():
    class NoIndex(FakeReader):
        def file_at(self, repo, ref, path):
            raise FileMissing(f"{path}: HTTP 404")
    assert check(reader=NoIndex()).ready


def test_rule_11_spec_first_offered_as_spec_step_then_waits():
    spec = check(spec_issue(), FakeReader(timeline=[*approved(),
                                                    ev("labeled", "spec-first")]))
    assert spec.ready and spec.step == "spec" and spec.done_command is None
    waits = check(spec_issue(), FakeReader(comments=[comment(11)]))
    assert not waits.ready and waits.reason == "spec waits for `spec-approved`"


# --- the edge cases of the review ------------------------------------------------------------

@pytest.mark.parametrize("item, timeline, edited, ready", [
    # added by an approver, removed and added again by a non-approver
    (issue(), [*approved(), ev("unlabeled", "routine", at="2026-10-20T11:00:00Z"),
               ev("labeled", "routine", actor="other-a", at="2026-10-20T11:01:00Z")], None, False),
    # added by a bot
    (issue(), [ev("labeled", "ready-for-factory", actor="dependabot[bot]", kind="Bot"),
               ev("labeled", "routine")], None, False),
    # body edited after the counting event
    (issue(), approved(), "2026-10-20T10:06:00Z", False),
    # title renamed after it
    (issue(), [*approved(), ev("renamed", at="2026-10-20T10:07:00Z",
                               rename={"from": "a", "to": "b"})], None, False),
    # body edited before it
    (issue(), approved(), "2026-10-20T09:00:00Z", True),
    # spec-approved added to a plain issue after a body edit
    (issue(labels=("ready-for-factory", "routine", "risk-low", "spec-approved")),
     [*approved(), ev("labeled", "spec-approved", at="2026-10-21T10:00:00Z")],
     "2026-10-21T09:00:00Z", False),
])
def test_approval_edge_cases(item, timeline, edited, ready):
    assert check(item, FakeReader(timeline=timeline, edited=edited)).ready is ready


@pytest.mark.parametrize("actor, kind", [("other-a", "User"), ("helper[bot]", "Bot"),
                                         ("approver-a[bot]", "Bot")])
def test_rule_2_and_11_approver_only(actor, kind):
    not_rfr = check(reader=FakeReader(timeline=[ev("labeled", "ready-for-factory", actor=actor,
                                                   kind=kind), ev("labeled", "routine")]))
    assert not not_rfr.ready
    not_spec = check(spec_issue(("spec-approved",)),
                     FakeReader(timeline=spec_approved_timeline(actor=actor, kind=kind),
                                comments=[comment(11)]))
    assert not not_spec.ready
    assert not_spec.reason == ("`spec-approved` was not set by an approver: "
                               "an approver sets it again")


def test_rule_2_readded_by_non_approver():
    timeline = [*approved(), ev("unlabeled", "ready-for-factory", at="2026-10-21T10:00:00Z"),
                ev("labeled", "ready-for-factory", actor="other-a", at="2026-10-21T10:01:00Z")]
    verdict = check(reader=FakeReader(timeline=timeline))
    assert not verdict.ready
    assert verdict.reason == ("`ready-for-factory` was not set by an approver: "
                              "an approver sets it again")


def test_rule_2_label_removed_last_has_no_counting_event():
    timeline = [*approved(), ev("unlabeled", "routine", at="2026-10-21T10:00:00Z")]
    assert counting_event(timeline, "routine") is None
    assert counting_event(timeline, "ready-for-factory") == approved()[0]


def test_rule_3_spec_approved_on_plain_issue_ignored():
    item = issue(labels=("ready-for-factory", "routine", "risk-low", "spec-approved"))
    timeline = [*approved(), ev("labeled", "spec-approved", actor="other-a",
                                at="2026-10-22T10:00:00Z")]
    verdict = check(item, FakeReader(timeline=timeline, edited="2026-10-21T10:00:00Z"))
    assert not verdict.ready
    assert verdict.reason == "edited after approval: a person sets `ready-for-factory` again"
    # #347: every issue goes through the spec step
    # spec-approved is no longer ignored on any issue: set by a non-approver, it stops it.
    clean = check(item, FakeReader(timeline=timeline))
    assert not clean.ready
    assert clean.reason == "`spec-approved` was not set by an approver: an approver sets it again"


def test_rule_3_title_renamed_after_label():
    timeline = [*approved(), ev("renamed", actor="approver-a", at="2026-10-20T12:00:00Z",
                                rename={"from": "Old", "to": "New"})]
    verdict = check(reader=FakeReader(timeline=timeline))
    assert not verdict.ready
    assert verdict.reason == "edited after approval: a person sets `ready-for-factory` again"
    before = [ev("renamed", at="2026-10-20T09:00:00Z", rename={"from": "a", "to": "b"}),
              *approved()]
    assert check(reader=FakeReader(timeline=before)).ready


OTHER_SPEC = ("spec comment by an account that may not write specs: "
              "an approver must post or re-post the spec")


def test_rule_11_spec_comment_by_other_account_not_approved():
    comments = [comment(11), comment(12, author="other-a", at="2026-10-21T12:00:00Z")]
    waiting = check(spec_issue(), FakeReader(comments=comments))
    assert not waiting.ready and waiting.reason == OTHER_SPEC
    approved_too = check(spec_issue(("spec-approved",)),
                         FakeReader(timeline=spec_approved_timeline(), comments=comments))
    assert not approved_too.ready and approved_too.reason == OTHER_SPEC


def test_rule_11_spec_comment_by_claimant_not_approver_not_counted():
    timeline = [*spec_approved_timeline()[:3],
                ev("labeled", "in-factory", actor="claimant-a", at="2026-10-21T08:00:00Z"),
                ev("labeled", "spec-approved", at="2026-10-22T10:00:00Z")]
    verdict = check(spec_issue(("spec-approved",)),
                    FakeReader(timeline=timeline, comments=[comment(11, author="claimant-a")]))
    assert not verdict.ready and verdict.reason == OTHER_SPEC


@pytest.mark.parametrize("event, actor, ready", [
    ("labeled", "other-a", False), ("unlabeled", "other-a", False),
    ("labeled", "approver-b", True), ("unlabeled", "approver-b", True),
])
def test_rule_11_in_factory_changed_by_other_account_blocks(event, actor, ready):
    timeline = [*spec_approved_timeline()[:3],
                ev(event, "in-factory", actor=actor, at="2026-10-21T08:00:00Z"),
                ev("labeled", "spec-approved", at="2026-10-22T10:00:00Z")]
    verdict = check(spec_issue(("spec-approved",)),
                    FakeReader(timeline=timeline, comments=[comment(11)]))
    assert verdict.ready is ready
    if not ready:
        assert verdict.reason == ("in-factory changed by an account that may not run specs: "
                                  "an approver checks the spec and sets `spec-approved` again")


def test_rule_11_spec_first_unlabeled_after_approval():
    # #347: every issue goes through the spec step
    # spec-first has no effect any more: removing it by an approver changes nothing.
    timeline = [*spec_approved_timeline(),
                ev("unlabeled", "spec-first", actor="approver-b", at="2026-10-22T11:00:00Z")]
    item = issue(labels=("ready-for-factory", "routine", "risk-low", "spec-approved"),
                 body=SPEC_BODY)
    verdict = check(item, FakeReader(timeline=timeline, comments=[comment(11)]))
    assert verdict.ready and verdict.step == "build" and verdict.spec_comment_id == 11


def test_rule_11_spec_approved_without_comment():
    verdict = check(spec_issue(("spec-approved",)),
                    FakeReader(timeline=spec_approved_timeline()))
    assert not verdict.ready and verdict.reason == "spec-approved but no spec comment"


def test_rule_11_build_needs_body_unchanged_since_ready_label():
    verdict = check(spec_issue(("spec-approved",)),
                    FakeReader(timeline=spec_approved_timeline(), comments=[comment(11)],
                               edited="2026-10-21T00:00:00Z"))
    assert not verdict.ready
    assert verdict.reason == "edited after approval: a person sets `ready-for-factory` again"


def test_rule_7_spec_step_needs_no_done_command():
    verdict = check(spec_issue(), FakeReader(timeline=[*approved(), ev("labeled", "spec-first")]))
    assert verdict.ready and verdict.step == "spec" and verdict.done_command is None


def test_rule_7_build_reads_spec_comment():
    verdict = check(spec_issue(("spec-approved",)),
                    FakeReader(timeline=spec_approved_timeline(), comments=[comment(11)]))
    assert verdict.ready and verdict.step == "build"
    assert verdict.done_command == "make spec-test" and verdict.spec_comment_id == 11
    no_command = comment(11, body=SPEC_TEXT.replace("`make spec-test`", "none"))
    missing = check(spec_issue(("spec-approved",)),
                    FakeReader(timeline=spec_approved_timeline(), comments=[no_command]))
    assert not missing.ready and missing.reason.startswith("no done command")


def test_rule_11_spec_edited_after_approval():
    verdict = check(spec_issue(("spec-approved",)),
                    FakeReader(timeline=spec_approved_timeline(),
                               comments=[comment(11, edited="2026-10-22T10:30:00Z")]))
    assert not verdict.ready
    assert verdict.reason == "spec changed after approval: a person sets `spec-approved` again"
    before = check(spec_issue(("spec-approved",)),
                   FakeReader(timeline=spec_approved_timeline(),
                              comments=[comment(11, edited="2026-10-21T09:30:00Z")]))
    assert before.ready


def test_rule_11_spec_comment_after_label_not_approved():
    verdict = check(spec_issue(("spec-approved",)),
                    FakeReader(timeline=spec_approved_timeline(),
                               comments=[comment(11), comment(12, at="2026-10-22T10:01:00Z")]))
    assert not verdict.ready
    assert verdict.reason == "spec changed after approval: a person sets `spec-approved` again"


def test_rule_11_newest_spec_comment_counts():
    old = comment(11, at="2026-10-21T09:00:00Z")
    new = comment(12, at="2026-10-21T15:00:00Z",
                  body=SPEC_TEXT.replace("make spec-test", "make newer"))
    plain = comment(13, at="2026-10-21T16:00:00Z", body="A note, no marker.")
    verdict = check(spec_issue(("spec-approved",)),
                    FakeReader(timeline=spec_approved_timeline(), comments=[new, old, plain]))
    assert verdict.ready and verdict.spec_comment_id == 12 and verdict.done_command == "make newer"


def test_dependencies_unavailable_falls_back_to_body_line():
    body = BODY + "\nBlocked by #4\n"
    verdict = check(issue(body=body), FakeReader(deps=None, open_issues={4}))
    assert not verdict.ready and verdict.reason == "blocked by #4, still open"
    assert check(issue(body=body), FakeReader(deps=None)).ready


@pytest.mark.parametrize("method", ["timeline", "last_edited_at", "dependencies", "is_open",
                                    "sub_issues_open", "file_at", "comments"])
def test_failed_read_not_offered(method):
    item = issue(body=BODY + "\nBlocked by #4\n") if method == "is_open" else issue()
    if method == "comments":
        item = spec_issue()
    verdict = check(item, FakeReader(fail={method}))
    assert not verdict.ready
    assert verdict.reason.startswith("not offered: a read failed: ")
    assert "HTTP 502" in verdict.reason


def test_a_read_that_does_not_add_up_is_not_offered():
    verdict = check(reader=FakeReader(timeline=[{"event": "labeled"}]))
    assert not verdict.ready
    assert verdict.reason.startswith("not offered: a read did not add up")


def test_empty_approvers_offers_nothing():
    cfg = QueueConfig.from_env_text("QUEUE_APPROVERS=\nQUEUE_RISKS=risk-low\n")
    assert cfg.approvers == frozenset()
    verdict = check(cfg=cfg)
    assert not verdict.ready
    assert verdict.reason == "no approvers: add your login to QUEUE_APPROVERS by pull request"


def test_queue_config_without_approvers_line_is_empty():
    # An older install has no QUEUE_APPROVERS line at all: nothing is offered.
    cfg = QueueConfig.from_env_text("PROGRESS_FILE=progress/step-index.txt\nQUEUE_RISKS=risk-low\n")
    assert cfg.approvers == frozenset()
    verdict = check(cfg=cfg)
    assert not verdict.ready
    assert verdict.reason == "no approvers: add your login to QUEUE_APPROVERS by pull request"


def test_queue_config_reads_the_settings():
    cfg = QueueConfig.from_env_text(
        "# a comment\nQUEUE_APPROVERS=Approver-A approver-b\nQUEUE_RISKS=risk-low\n"
        "PROGRESS_FILE=progress/other.txt\n")
    assert cfg.approvers == frozenset({"approver-a", "approver-b"})
    assert cfg.risks == frozenset({"risk-low"})
    assert cfg.progress_file == "progress/other.txt"
    default = QueueConfig.from_env_text("")
    assert default.risks == frozenset({"risk-low", "risk-medium"})
    assert default.progress_file == "progress/step-index.txt"


def test_order_oldest_approval_first_from_production_first():
    def verdict(number, at, prod=False, ready=True):
        return Verdict(ready=ready, reason="ready" if ready else "no", step="build",
                       approved_by="approver-a", approved_at=at, step_id="P1-S1",
                       done_command="make test", spec_comment_id=None, issue=number,
                       from_production=prod)
    items = [verdict(1, "2026-10-21T00:00:00Z"), verdict(2, "2026-10-20T00:00:00Z"),
             verdict(3, "2026-10-21T00:00:00Z", prod=True), verdict(4, "2026-10-19T00:00:00Z",
                                                                    ready=False)]
    assert [v.issue for v in order(items)] == [2, 3, 1]


def test_from_production_is_marked():
    item = issue(labels=("ready-for-factory", "routine", "risk-low", "from-production"))
    assert check(item).from_production is True


def test_claimed_now_three_signs():
    reader = FakeReader(branches=["8-other-work"], prs=[{"issue": 9, "number": 50}])
    items = [issue(number=n) for n in (7, 8, 9)]
    items[0]["labels"].append({"name": "in-factory"})
    items.append(issue(number=10))
    assert claimed_now(reader, REPO, items) == {7, 8, 9}


def test_claimed_now_counts_a_failed_read_as_claimed():
    reader = FakeReader(fail={"branches_for"})
    assert claimed_now(reader, REPO, [issue(number=10)]) == {10}


def test_readiness_imports_no_cli_and_no_subprocess():
    tree = ast.parse(RULES_FILE.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            names.add((node.module or "").split(".")[0])
    assert not names & {"subprocess", "next_task", "start_work", "os", "urllib", "http"}
    strings = [node.value for node in ast.walk(tree)
               if isinstance(node, ast.Constant) and isinstance(node.value, str)]
    assert not [s for s in strings if s == "gh" or s.startswith("gh ")]
    called = {node.func.attr for node in ast.walk(tree)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
    assert not called & {"run", "Popen", "system", "write_text", "open", "post", "graphql"}


LABEL_CHANGED = "label `{}` changed by a non-approver: an approver sets the labels again"


@pytest.mark.parametrize("event, label, labels", [
    # spec-first removed before spec-approved: would turn a spec issue into a build
    ("unlabeled", "spec-first", ("ready-for-factory", "routine", "risk-low")),
    ("labeled", "spec-first", ("ready-for-factory", "routine", "risk-low", "spec-first")),
    # risk-high swapped for risk-low
    ("unlabeled", "risk-high", ("ready-for-factory", "routine", "risk-low")),
    ("labeled", "risk-low", ("ready-for-factory", "routine", "risk-low")),
    ("unlabeled", "judgment", ("ready-for-factory", "routine", "risk-low")),
    ("unlabeled", "blocked", ("ready-for-factory", "routine", "risk-low")),
    ("unlabeled", "factory-hold", ("ready-for-factory", "routine", "risk-low")),
    ("unlabeled", "needs-person", ("ready-for-factory", "routine", "risk-low")),
])
def test_label_changed_by_non_approver_after_ready_label(event, label, labels):
    timeline = [*approved(), ev(event, label, actor="other-a", at="2026-10-20T12:00:00Z")]
    verdict = check(issue(labels=labels, body=SPEC_BODY if "spec-first" in labels else BODY),
                    FakeReader(timeline=timeline))
    assert not verdict.ready
    assert verdict.reason == LABEL_CHANGED.format(label)


@pytest.mark.parametrize("actor, at, ready", [
    ("approver-b", "2026-10-20T12:00:00Z", True),   # an approver may change them
    ("other-a", "2026-10-20T09:00:00Z", True),      # before the ready-for-factory event
    ("helper[bot]", "2026-10-20T12:00:00Z", False),  # a bot is not an approver
])
def test_label_change_by_approver_or_before_ready_label_is_fine(actor, at, ready):
    kind = "Bot" if actor.endswith("[bot]") else "User"
    timeline = [ev("unlabeled", "risk-high", actor=actor, kind=kind, at=at), *approved()]
    assert check(reader=FakeReader(timeline=timeline)).ready is ready


def test_other_labels_changed_by_non_approver_do_not_matter():
    timeline = [*approved(), ev("labeled", "from-production", actor="github-actions[bot]",
                                kind="Bot", at="2026-10-20T12:00:00Z"),
                ev("labeled", "in-factory", actor="other-a", at="2026-10-20T12:01:00Z"),
                ev("unlabeled", "in-factory", actor="other-a", at="2026-10-20T12:02:00Z")]
    assert check(reader=FakeReader(timeline=timeline)).ready


def test_rule_10_crlf_body_from_the_web_form():
    body = BODY.replace("\n", "\r\n")
    verdict = check(issue(body=body))
    # #347: every issue goes through the spec step
    assert verdict.ready and verdict.step_id == "P1-S1" and verdict.step == "spec"
    assert built(issue(body=body)).done_command == "make spec-test"
    split = BODY.replace("Step: P1-S1", "Step:\r\nP1-S1").replace("\n", "\r\n")
    refused = check(issue(body=split))
    assert not refused.ready and refused.reason == "no Step: line"


# --- one label (issue #332, step P9-S128) ----------------------------------------------------

READY_ONLY = [ev("labeled", "ready-for-factory")]


def test_only_ready_for_factory_is_offered_as_routine_and_risk_low():
    # #347: every issue goes through the spec step
    verdict = check(issue(labels=("ready-for-factory",)), FakeReader(timeline=READY_ONLY))
    assert verdict.ready and verdict.step == "spec"


def test_no_risk_label_is_risk_low_and_checked_against_queue_risks():
    only_medium = QueueConfig.from_env_text("QUEUE_APPROVERS=approver-a\nQUEUE_RISKS=risk-medium\n"
                                            "STEP_RECORD=on\n")
    verdict = check(issue(labels=("ready-for-factory",)), FakeReader(timeline=READY_ONLY),
                    cfg=only_medium)
    assert not verdict.ready and verdict.reason == "`risk-low` is not in QUEUE_RISKS"


def test_a_risk_high_label_is_not_offered_with_the_default_risks():
    verdict = check(issue(labels=("ready-for-factory", "risk-high")),
                    FakeReader(timeline=READY_ONLY))
    assert not verdict.ready and verdict.reason == "`risk-high` is not in QUEUE_RISKS"


@pytest.mark.parametrize("labels", [("ready-for-factory", "judgment"),
                                    ("ready-for-factory", "judgment", "risk-low"),
                                    ("ready-for-factory", "routine", "judgment", "risk-low")])
def test_a_judgment_issue_is_offered_as_a_spec_step(labels):
    # Issue #414: one path for every issue; rule 1 no longer refuses `judgment`.
    verdict = check(issue(labels=labels), FakeReader(timeline=READY_ONLY))
    assert verdict.ready and verdict.step == "spec"


def test_an_approved_judgment_spec_is_offered_as_a_build_step():
    # Issue #414: after `spec-approved` a judgment issue goes on to the build, as a routine one.
    labels = ("ready-for-factory", "judgment", "risk-low", "spec-approved")
    timeline = [*READY_ONLY, ev("labeled", "spec-approved", at="2026-10-21T10:00:00Z")]
    verdict = check(issue(labels=labels),
                    FakeReader(timeline=timeline, comments=[comment(11)]))
    assert verdict.ready and verdict.step == "build" and verdict.spec_comment_id == 11


def test_a_judgment_parent_with_open_sub_issues_is_never_offered():
    # Issue #414: rule 6 is unchanged for a judgment parent.
    verdict = check(issue(labels=("ready-for-factory", "judgment")),
                    FakeReader(timeline=READY_ONLY, subs=2))
    assert not verdict.ready and verdict.reason == "a parent with 2 open sub-issues"


def test_a_kind_label_added_after_approval_by_a_non_approver_stops_it():
    timeline = [*READY_ONLY, ev("labeled", "routine", actor="other-a",
                                at="2026-10-20T10:05:00Z")]
    verdict = check(issue(labels=("ready-for-factory", "routine")), FakeReader(timeline=timeline))
    assert not verdict.ready
    assert verdict.reason == ("label `routine` changed by a non-approver: "
                              "an approver sets the labels again")


def test_a_risk_label_added_after_approval_by_a_non_approver_stops_it():
    timeline = [*READY_ONLY, ev("labeled", "risk-low", actor="other-a",
                                at="2026-10-20T10:05:00Z")]
    verdict = check(issue(labels=("ready-for-factory", "risk-low")),
                    FakeReader(timeline=timeline))
    assert not verdict.ready and "changed by a non-approver" in verdict.reason


def test_kind_and_risk_labels_added_before_approval_by_a_non_approver_are_accepted():
    timeline = [ev("labeled", "routine", actor="other-a", at="2026-10-20T09:00:00Z"),
                ev("labeled", "risk-low", actor="other-a", at="2026-10-20T09:01:00Z"),
                *READY_ONLY]
    verdict = check(issue(), FakeReader(timeline=timeline))
    assert verdict.ready


def test_ready_for_factory_must_be_set_by_an_approver():
    verdict = check(issue(labels=("ready-for-factory",)),
                    FakeReader(timeline=[ev("labeled", "ready-for-factory", actor="other-a")]))
    assert not verdict.ready
    assert verdict.reason == ("`ready-for-factory` was not set by an approver: "
                              "an approver sets it again")


def test_the_cut_off_is_the_ready_event_not_a_later_label():
    # The body was edited after ready-for-factory but before a later routine label: still stops.
    timeline = [*READY_ONLY, ev("labeled", "routine", at="2026-10-20T10:30:00Z")]
    verdict = check(issue(), FakeReader(timeline=timeline, edited="2026-10-20T10:10:00Z"))
    assert not verdict.ready and verdict.reason.startswith("edited after approval")
    # An edit before ready-for-factory but after the routine label does not stop it.
    timeline = [ev("labeled", "routine", at="2026-10-20T09:00:00Z"),
                ev("labeled", "ready-for-factory", at="2026-10-20T10:00:00Z")]
    assert check(issue(), FakeReader(timeline=timeline, edited="2026-10-20T09:30:00Z")).ready


def test_spec_approved_does_not_move_the_cut_off():
    timeline = [*READY_ONLY, ev("labeled", "spec-first", at="2026-10-20T10:01:00Z"),
                ev("labeled", "spec-approved", at="2026-10-22T10:00:00Z")]
    verdict = check(spec_issue(), FakeReader(timeline=timeline, edited="2026-10-21T09:00:00Z",
                                             comments=[comment(11)]))
    assert not verdict.ready and verdict.reason.startswith("edited after approval")


# --- rule 10 on a project (STEP_RECORD off or missing) ---------------------------------------

def test_without_step_record_no_step_line_is_needed_and_step_is_none():
    body = BODY.replace("Step: P1-S1", "")
    verdict = check(issue(body=body), cfg=PROJECT)
    assert verdict.ready and verdict.step_id is None


def test_without_step_record_a_done_step_is_not_looked_up():
    verdict = check(reader=FakeReader(index="P1-S1\n"), cfg=PROJECT)
    assert verdict.ready and verdict.step_id is None


def test_with_step_record_on_no_step_line_is_not_offered_as_before():
    verdict = check(issue(body=BODY.replace("Step: P1-S1", "")))
    assert not verdict.ready and verdict.reason == "no Step: line"


def test_step_record_off_is_read_from_the_settings():
    assert not PROJECT.step_record
    assert QueueConfig.from_env_text("STEP_RECORD=off\n").step_record is False
    assert QueueConfig.from_env_text("STEP_RECORD=on\n").step_record is True


# --- issue #340: the agent's own login never approves (belt and braces) -----------------------

AGENT_CFG = QueueConfig.from_env_text(
    "QUEUE_APPROVERS=approver-a Agent-Bot\nAGENT_LOGIN=agent-bot\nSTEP_RECORD=on\n")


def test_the_agent_login_is_read_and_never_counts_as_an_approver():
    assert AGENT_CFG.agent_login == "agent-bot"
    assert AGENT_CFG.approvers == frozenset({"approver-a"})
    assert QueueConfig.from_env_text("QUEUE_APPROVERS=approver-a\n").agent_login == ""


def test_ready_for_factory_set_by_the_agent_login_is_not_counted_even_if_listed():
    timeline = [ev("labeled", "ready-for-factory", actor="agent-bot"), ev("labeled", "routine")]
    verdict = check(reader=FakeReader(timeline=timeline), cfg=AGENT_CFG)
    assert not verdict.ready
    assert verdict.reason == ("`ready-for-factory` was not set by an approver: "
                              "an approver sets it again")
    assert check(cfg=AGENT_CFG).ready      # the same issue, approved by a person


def test_a_config_built_by_hand_still_refuses_the_agent_login():
    cfg = QueueConfig(approvers=frozenset({"approver-a", "agent-bot"}),
                      risks=frozenset({"risk-low"}), step_record=True, agent_login="agent-bot")
    timeline = [ev("labeled", "ready-for-factory", actor="Agent-Bot"), ev("labeled", "routine")]
    assert not check(reader=FakeReader(timeline=timeline), cfg=cfg).ready


def test_a_guarded_label_changed_by_the_agent_login_after_approval_stops_it():
    timeline = [*approved(), ev("unlabeled", "risk-low", actor="agent-bot",
                                at="2026-10-20T11:00:00Z")]
    verdict = check(reader=FakeReader(timeline=timeline), cfg=AGENT_CFG)
    assert not verdict.ready and "changed by a non-approver" in verdict.reason


def test_a_spec_comment_by_the_agent_login_counts_once_an_approver_approves_it():
    """Review C1: with its own login the spec session posts the spec as AGENT_LOGIN. The
    approval is the approver's later `spec-approved`."""
    reader = FakeReader(timeline=spec_approved_timeline(),
                        comments=[comment(1, author="Agent-Bot")])
    verdict = check(spec_issue(("spec-approved",)), reader, cfg=AGENT_CFG)
    assert verdict.ready and verdict.step == "build" and verdict.spec_comment_id == 1
    assert verdict.done_command == "make spec-test"


def test_an_agent_spec_waits_for_spec_approved_by_an_approver():
    timeline = spec_approved_timeline(actor="agent-bot")
    reader = FakeReader(timeline=timeline, comments=[comment(1, author="agent-bot")])
    verdict = check(spec_issue(("spec-approved",)), reader, cfg=AGENT_CFG)
    assert not verdict.ready and "was not set by an approver" in verdict.reason
    waiting = check(spec_issue(), FakeReader(timeline=approved(),
                                             comments=[comment(1, author="agent-bot")]),
                    cfg=AGENT_CFG)
    assert not waiting.ready and waiting.reason == "spec waits for `spec-approved`"


@pytest.mark.parametrize("comments", [
    [comment(1, author="agent-bot", edited="2026-10-22T10:30:00Z")],     # edited after approval
    [comment(1, author="agent-bot"),
     comment(2, author="agent-bot", at="2026-10-22T11:00:00Z")],         # a newer agent spec
])
def test_an_agent_spec_changed_after_approval_is_not_offered(comments):
    reader = FakeReader(timeline=spec_approved_timeline(), comments=comments)
    verdict = check(spec_issue(("spec-approved",)), reader, cfg=AGENT_CFG)
    assert not verdict.ready
    assert verdict.reason == "spec changed after approval: a person sets `spec-approved` again"


def test_a_spec_comment_by_a_third_login_is_still_refused():
    reader = FakeReader(timeline=spec_approved_timeline(),
                        comments=[comment(1, author="someone-else")])
    verdict = check(spec_issue(("spec-approved",)), reader, cfg=AGENT_CFG)
    assert not verdict.ready and "may not write specs" in verdict.reason


# --- issue #347: every issue goes through the spec step ---------------------------------------

def test_issue_without_spec_first_gets_the_spec_step():
    verdict = check(issue(labels=("ready-for-factory",), body=BODY),
                    FakeReader(timeline=READY_ONLY))
    assert verdict.step == "spec"


def test_spec_first_label_changes_nothing():
    timeline = [*READY_ONLY, ev("labeled", "spec-first", at="2026-10-20T10:01:00Z")]
    a = check(issue(labels=("ready-for-factory", "spec-first")), FakeReader(timeline=timeline))
    b = check(issue(labels=("ready-for-factory",)), FakeReader(timeline=READY_ONLY))
    assert a.step == b.step == "spec"


def test_build_takes_done_command_from_approved_spec():
    body = BODY.replace("`make test`", "`make other`")
    spec = SPEC_TEXT.replace("`make spec-test`", "`make test`")
    v = built(issue(body=body), spec_text=spec)
    assert (v.step, v.done_command) == ("build", "make test")


def test_spec_comment_without_spec_changes_is_refused():
    v = built(spec_text="<!-- factory-spec -->\n## What to build\nx\n")
    assert not v.ready and v.reason == BAD_SPEC
    assert BAD_SPEC == ("the spec comment has no valid ## Spec changes: "
                        "an approver runs the spec step again")


def test_a_spec_changes_heading_with_nothing_under_it_is_refused():
    v = built(spec_text=SPEC_TEXT.replace("No spec change: a test fixture", ""))
    assert not v.ready and v.reason == BAD_SPEC


def test_spec_changes_with_a_file_are_accepted():
    files = "### docs/specs/messages.md\n\n## Acceptance points\n\n- [ ] MSG-1: a point\n"
    v = built(spec_text=SPEC_TEXT.replace("No spec change: a test fixture", files))
    assert v.ready and v.step == "build" and v.done_command == "make spec-test"


def test_done_hint_is_the_body_command_or_none():
    from queue_rules import done_hint
    assert done_hint(BODY) == "make test"
    assert done_hint(BODY.replace("`make test`", "`a` or `b`")) is None
    assert done_hint(BODY.replace("`make test`", "none")) is None
    assert done_hint("") is None


# --- fix round 1: a comment deleted after spec-approved (approval boundary) -------------------

SPEC_DELETED_REASON = ("a comment was deleted after the spec was approved: an approver checks "
                       "the spec and sets `spec-approved` again")


def test_the_approved_newest_spec_deleted_after_approval_is_refused():
    # The approved spec 12 was deleted after the approval; 11, older and never approved as the
    # newest, would be built otherwise.
    timeline = [*spec_approved_timeline(), ev("comment_deleted", at="2026-10-22T11:00:00Z")]
    verdict = check(spec_issue(("spec-approved",)),
                    FakeReader(timeline=timeline, comments=[comment(11)]))
    assert not verdict.ready and verdict.reason == SPEC_DELETED_REASON
    from queue_rules import SPEC_DELETED
    assert SPEC_DELETED == SPEC_DELETED_REASON


def test_a_comment_deleted_before_the_approval_changes_nothing():
    timeline = [*spec_approved_timeline()[:3], ev("comment_deleted", at="2026-10-21T12:00:00Z"),
                spec_approved_timeline()[3]]
    verdict = check(spec_issue(("spec-approved",)),
                    FakeReader(timeline=timeline, comments=[comment(11)]))
    assert verdict.ready and verdict.step == "build" and verdict.spec_comment_id == 11


def test_a_fresh_spec_approved_after_the_deletion_is_ready():
    timeline = [*spec_approved_timeline(), ev("comment_deleted", at="2026-10-22T11:00:00Z"),
                ev("unlabeled", "spec-approved", at="2026-10-22T11:30:00Z"),
                ev("labeled", "spec-approved", actor="approver-b", at="2026-10-22T12:00:00Z")]
    verdict = check(spec_issue(("spec-approved",)),
                    FakeReader(timeline=timeline, comments=[comment(11)]))
    assert verdict.ready and verdict.step == "build" and verdict.spec_comment_id == 11
