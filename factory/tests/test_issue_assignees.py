"""Issue #410: the issue the factory takes is assigned to the person (and the agent's login), and
on give-back only the assignees the factory added are taken off. Every `gh` call is a fake."""
from __future__ import annotations

import subprocess
from pathlib import Path

import issue_assignees

REPO = "owner-a/project"
VIEW = ["gh", "issue", "view", "7", "-R", REPO, "--json", "assignees", "--jq",
        ".assignees[].login"]


def add(login, n="7"):
    return ["gh", "issue", "edit", n, "-R", REPO, "--add-assignee", login]


def remove(login, n="7"):
    return ["gh", "issue", "edit", n, "-R", REPO, "--remove-assignee", login]


class Gh:
    """Answers a call by its exact words; anything else exits 0 with no output."""

    def __init__(self, answers=None):
        self.answers = {tuple(k): v for k, v in (answers or {}).items()}
        self.calls: list[list[str]] = []

    def __call__(self, args):
        self.calls.append(list(args))
        answer = self.answers.get(tuple(args), (0, ""))
        if isinstance(answer, Exception):
            raise answer
        code, out = answer
        return subprocess.CompletedProcess(args, code, out, "" if code == 0 else "no such user\n")

    def edits(self):
        return [c for c in self.calls if c[:3] == ["gh", "issue", "edit"]]


def recorded(root: Path, n=7):
    path = issue_assignees.record_path(root, n)
    return path.read_text().split() if path.exists() else None


def test_assign_on_claim_adds_the_person_and_records_it(tmp_path):
    gh = Gh()
    lines = issue_assignees.assign(gh, tmp_path, REPO, 7, ["approver-a", ""])
    assert gh.calls == [VIEW, add("approver-a")]
    assert recorded(tmp_path) == ["approver-a"]
    assert lines == ["assign: #7 assigned to approver-a"]
    assert issue_assignees.record_path(tmp_path, 7) == tmp_path / ".factory/next/assigned-7.txt"


def test_the_agent_login_is_assigned_too_when_it_can_be(tmp_path):
    gh = Gh()
    issue_assignees.assign(gh, tmp_path, REPO, 7, ["approver-a", "agent-bot"])
    assert gh.edits() == [add("approver-a"), add("agent-bot")]
    assert recorded(tmp_path) == ["approver-a", "agent-bot"]


def test_an_agent_that_cannot_be_assigned_only_prints_one_line(tmp_path):
    gh = Gh({tuple(add("agent-bot")): (1, "")})
    lines = issue_assignees.assign(gh, tmp_path, REPO, 7, ["approver-a", "agent-bot"])
    assert recorded(tmp_path) == ["approver-a"]
    failed = [line for line in lines if "agent-bot" in line]
    assert len(failed) == 1 and "\n" not in failed[0]
    assert failed[0].startswith("assign: #7 not assigned to agent-bot")


def test_a_missing_gh_or_a_failed_read_never_raises(tmp_path):
    lines = issue_assignees.assign(Gh({tuple(VIEW): OSError("gh is not installed")}), tmp_path,
                                   REPO, 7, ["approver-a"])
    assert len(lines) == 1 and lines[0].startswith("assign: ")
    assert recorded(tmp_path) is None
    gh = Gh({tuple(VIEW): (1, "")})
    assert len(issue_assignees.assign(gh, tmp_path, REPO, 7, ["approver-a"])) == 1
    assert gh.edits() == [] and recorded(tmp_path) is None


def test_a_person_already_assigned_is_not_recorded_so_never_removed(tmp_path):
    gh = Gh({tuple(VIEW): (0, "Approver-A\nsomeone\n")})
    lines = issue_assignees.assign(gh, tmp_path, REPO, 7, ["approver-a", "agent-bot"])
    assert gh.edits() == [add("agent-bot")]
    assert recorded(tmp_path) == ["agent-bot"]
    assert lines == ["assign: #7 assigned to agent-bot"]
    gh = Gh()
    issue_assignees.unassign(gh, tmp_path, REPO, 7)
    assert gh.edits() == [remove("agent-bot")]


def test_unassign_removes_only_our_own_and_forgets_them(tmp_path):
    issue_assignees.assign(Gh({tuple(VIEW): (0, "someone\n")}), tmp_path, REPO, 7,
                           ["approver-a"])
    gh = Gh()
    lines = issue_assignees.unassign(gh, tmp_path, REPO, 7)
    assert gh.calls == [remove("approver-a")]
    assert lines == ["assign: approver-a taken off #7"]
    assert not issue_assignees.record_path(tmp_path, 7).exists()
    gh = Gh()
    assert issue_assignees.unassign(gh, tmp_path, REPO, 7) == [] and gh.calls == []


def test_a_failed_unassign_keeps_the_record_and_prints_one_line(tmp_path):
    issue_assignees.assign(Gh(), tmp_path, REPO, 7, ["approver-a", "agent-bot"])
    gh = Gh({tuple(remove("agent-bot")): (1, "")})
    lines = issue_assignees.unassign(gh, tmp_path, REPO, 7)
    assert lines[0] == "assign: approver-a taken off #7"
    assert lines[1].startswith("assign: agent-bot left on #7") and len(lines) == 2
    assert recorded(tmp_path) == ["agent-bot"]


def test_a_second_claim_drops_the_old_record(tmp_path):
    issue_assignees.assign(Gh(), tmp_path, REPO, 7, ["approver-a"])
    issue_assignees.assign(Gh({tuple(VIEW): (0, "approver-a\n")}), tmp_path, REPO, 7,
                           ["approver-a"])
    assert recorded(tmp_path) is None


def test_a_stale_record_from_an_earlier_run_never_takes_off_a_persons_assignee(tmp_path):
    # A build left approver-a in the record; later the issue is reopened and approver-a assigns
    # themselves. The next claim adds nobody, so its give-back takes nobody off.
    path = issue_assignees.record_path(tmp_path, 7)
    path.parent.mkdir(parents=True)
    path.write_text("approver-a\nold-bot\n")
    issue_assignees.assign(Gh({tuple(VIEW): (0, "approver-a\n")}), tmp_path, REPO, 7,
                           ["approver-a"])
    gh = Gh()
    assert issue_assignees.unassign(gh, tmp_path, REPO, 7) == [] and gh.calls == []
    path.write_text("old-bot\n")
    issue_assignees.assign(Gh({tuple(VIEW): (1, "")}), tmp_path, REPO, 7, ["approver-a"])
    assert recorded(tmp_path) is None             # a failed read drops it too


def test_a_failing_record_write_is_one_line_and_never_raises(tmp_path, monkeypatch):
    def refused(*args, **kwargs):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(Path, "write_text", refused)
    gh = Gh()
    lines = issue_assignees.assign(gh, tmp_path, REPO, 7, ["approver-a"])
    assert gh.edits() == [add("approver-a")]
    assert lines == ["assign: #7 assigned to approver-a",
                     "assign: record not kept (Permission denied); an assignee added for #7 "
                     "stays on"]
    monkeypatch.setattr(Path, "unlink", refused)
    assert issue_assignees.unassign(Gh(), tmp_path, REPO, 7) == [
        "assign: record not kept (Permission denied); an assignee added for #7 stays on"]


def test_a_person_who_assigns_themselves_after_the_claim_is_taken_off(tmp_path):
    # The docs say so: the factory added the login, so it takes it off on give-back.
    issue_assignees.assign(Gh(), tmp_path, REPO, 7, ["approver-a"])
    gh = Gh({tuple(VIEW): (0, "approver-a\n")})       # assigned again by hand: no change
    assert issue_assignees.unassign(gh, tmp_path, REPO, 7) == ["assign: approver-a taken off #7"]
    assert gh.calls == [remove("approver-a")]


def test_main_for_make_start_assigns_with_the_persons_login_and_exits_0(tmp_path, monkeypatch):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text("AGENT_LOGIN=Agent-Bot\n")
    monkeypatch.setattr(issue_assignees.agent_identity, "origin_repo", lambda root: REPO)
    gh = Gh({("gh", "api", "user", "--jq", ".login"): (0, "approver-a\n")})
    assert issue_assignees.main(["assign", "--issue=7", "--repo", str(tmp_path)], call=gh) == 0
    assert gh.edits() == [add("approver-a"), add("agent-bot")]
    gh = Gh({("gh", "api", "user", "--jq", ".login"): (1, "")})
    assert issue_assignees.main(["assign", "--issue=7", "--repo", str(tmp_path)], call=gh) == 0
    assert gh.edits() == []


def test_the_record_is_kept_in_the_main_checkout(tmp_path):
    main = tmp_path / "main"
    subprocess.run(["git", "init", "-q", str(main)], check=True)
    assert issue_assignees.main_checkout(main) == main.resolve()
    assert issue_assignees.main_checkout(tmp_path / "not-git") == tmp_path / "not-git"
