"""The card goes to In progress when the work starts: a push of the branch (issue #29, step
P2-S56). The `start` workflow only ends; board.yml runs on its `workflow_run` and moves the card
of the issue that the branch names."""
import copy
import json
from pathlib import Path

import pytest

import board
from fake_gh import FakeGh

EVENT = json.loads((Path(__file__).parent / "events" / "start-completed.json")
                   .read_text(encoding="utf-8"))
SETTINGS = {"project": "3", "token": True}


def start_event(branch="7-add-login", conclusion="success", **run):
    event = copy.deepcopy(EVENT)
    event["workflow_run"].update(head_branch=branch, conclusion=conclusion, **run)
    return event


def status_comments(gh, number):
    return [c for c in gh.comments.get(number, []) if c["body"].startswith("<!-- status -->")]


def handle(gh, event=None):
    return board.handle("workflow_run", event or start_event(), gh, SETTINGS)


@pytest.mark.parametrize("before", ["Backlog", "Ready", None])
def test_a_push_moves_the_card_from_backlog_or_ready_to_in_progress(before):
    gh = FakeGh()
    gh.issue(7, before)
    log = handle(gh)
    assert gh.status[7] == "In progress"
    assert f"board: #7 {before or 'no column'} -> In progress" in log


def test_an_issue_with_no_card_gets_one():
    gh = FakeGh()
    gh.issue(7)                      # open, not on the board
    assert 7 not in gh.status
    handle(gh)
    assert gh.status[7] == "In progress"


@pytest.mark.parametrize("column", ["In progress", "Review", "Done"])
def test_a_push_never_moves_a_card_back_or_writes(column):
    gh = FakeGh()
    gh.issue(7, column)
    log = handle(gh)
    assert gh.status[7] == column
    assert gh.writes() == []
    assert len(log) == 1 and "#7" in log[0] and column in log[0]


def test_the_status_comment_says_the_work_started_and_on_which_branch():
    gh = FakeGh()
    gh.issue(7, "Ready")
    log = handle(gh)
    (comment,) = status_comments(gh, 7)
    body = comment["body"]
    assert "work started" in body and "`7-add-login`" in body
    assert "- column: In progress" in body
    assert "pull request: none yet" in body
    assert any("#7 status added" in line for line in log)
    # the same run again: the card stays, the comment is not doubled
    handle(gh)
    assert len(status_comments(gh, 7)) == 1


@pytest.mark.parametrize("branch", ["add-login", "main", "feature/7-login", "7", "07x-a", ""])
def test_a_branch_without_a_number_does_nothing_in_one_line(branch):
    gh = FakeGh()
    gh.issue(7, "Ready")
    log = handle(gh, start_event(branch=branch))
    assert len(log) == 1 and "no issue number" in log[0]
    assert gh.writes() == []
    assert not [c for c in gh.calls if c[0] == "api"]


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "skipped", None])
def test_a_start_run_that_did_not_succeed_does_nothing(conclusion):
    gh = FakeGh()
    gh.issue(7, "Ready")
    log = handle(gh, start_event(conclusion=conclusion))
    assert gh.status[7] == "Ready" and gh.writes() == []
    assert len(log) == 1 and "did not succeed" in log[0]


def test_a_closed_issue_a_pull_request_or_a_missing_number_is_left_alone():
    gh = FakeGh()
    gh.issue(7, "Ready", state="closed")
    log = handle(gh)
    assert gh.status[7] == "Ready" and gh.writes() == []
    assert "not an open issue" in log[-1]
    gh = FakeGh()
    gh.issues[7] = {"number": 7, "state": "open", "pull_request": {}}
    handle(gh)
    assert gh.writes() == []

    class Missing(FakeGh):
        def _route(self, rest, method, fields, params):
            if rest == "issues/7":
                raise board.GhError("not found", not_found=True)
            return super()._route(rest, method, fields, params)

    gh = Missing()
    handle(gh)
    assert gh.writes() == []


def test_a_run_from_another_repository_or_another_file_is_ignored():
    gh = FakeGh()
    gh.issue(7, "Ready")
    event = start_event()
    event["workflow_run"]["head_repository"] = {"full_name": "stranger/widgets",
                                                "owner": {"login": "stranger"}}
    log = handle(gh, event)
    assert gh.writes() == [] and len(log) == 1
    event = start_event(path=".github/workflows/other.yml")
    log = handle(gh, event)
    assert gh.writes() == [] and len(log) == 1
    assert gh.status[7] == "Ready"


def test_with_an_open_pull_request_the_pull_requests_runs_set_the_card():
    gh = FakeGh()
    gh.issue(7, "Ready")             # a person put it back in Ready during the draft
    gh.pulls[12] = {"number": 12, "state": "open", "draft": True, "head": {"ref": "7-add-login"}}
    log = handle(gh)
    assert gh.status[7] == "Ready" and gh.writes() == []
    assert len(log) == 1 and "#12" in log[0]


def test_the_parent_of_a_sub_issue_follows():
    gh = FakeGh()
    gh.issue(1, "Ready")
    gh.issue(7, "Ready", parent=1)
    gh.issue(8, "Backlog", parent=1)
    log = handle(gh)
    assert gh.status[7] == "In progress" and gh.status[1] == "In progress"
    assert "board: #1 (parent) Ready -> In progress" in log


def test_the_gate_run_is_still_handled_as_before():
    gh = FakeGh()
    event = start_event()
    event["workflow_run"].update(name="factory-check", path=".github/workflows/factory-check.yml")
    log = handle(gh, event)
    assert log == ["board: the gate ran on no pull request; nothing to do"]


def test_not_set_up_prints_one_line():
    gh = FakeGh()
    assert board.handle("workflow_run", start_event(), gh, {"project": "", "token": True}) \
        == [board.NOT_SET_UP]
    assert gh.calls == []


def test_the_status_text_holds_no_mention_or_link_from_the_branch():
    # The branch rule allows only lowercase letters, digits and dashes, so the branch cannot
    # hold a mention or a link; the text still shows it as a code span.
    text = board.start_text("7-add-login", "In progress")
    assert text.startswith("**Status** (kept up to date by CI)")
    assert "`7-add-login`" in text
