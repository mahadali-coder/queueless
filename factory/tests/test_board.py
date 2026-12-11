"""The board's moves, the progress comments and the live status comment (step P2-S50)."""
import itertools
import json
import re
import urllib.request

import pytest

import board
from fake_gh import FakeGh

REPO = "example-org/widgets"
SETTINGS = {"project": "3", "token": True}
GATE_PATH = ".github/workflows/factory-check.yml"
CLOCK = itertools.count(10)


def repository():
    return {"full_name": REPO, "default_branch": "main", "owner": {"login": "example-org"}}


def issue_event(action, number=7, label=None):
    event = {"action": action, "issue": {"number": number}, "repository": repository()}
    if label:
        event["label"] = {"name": label}
    return event


def pull(number=12, branch="7-add-login", body="Closes #7", draft=False, merged=False,
         base="main", fork=False, sha="abc1234def5678", state=None):
    return {"number": number, "draft": draft, "merged": merged, "body": body,
            "state": state or ("closed" if merged else "open"),
            "user": {"login": "dev"}, "html_url": f"https://github.com/{REPO}/pull/{number}",
            "head": {"ref": branch, "sha": sha,
                     "repo": {"full_name": "stranger/widgets" if fork else REPO}},
            "base": {"ref": base, "repo": {"full_name": REPO}}}


def pr_event(action, **kwargs):
    if action == "closed":
        kwargs.setdefault("state", "closed")
    return {"action": action, "pull_request": pull(**kwargs), "repository": repository()}


def entry(step, text="Did the thing.\nProof: tests pass.", day="2026-10-15"):
    return [f"## {day} · {step} · A short title", "", *text.splitlines(), ""]


def patch_of(*entries, context=()):
    lines = ["@@ -1,3 +1,20 @@", *(f" {line}" for line in context)]
    for one in entries:
        lines += [f"+{line}" for line in one]
    return "\n".join(lines)


def progress(gh, pr, *entries):
    gh.files[pr] = [{"filename": "src/x.py", "patch": "+print(1)"},
                    {"filename": "progress/PROGRESS.md", "patch": patch_of(*entries)}]


def progress_comments(gh, number):
    return [c for c in gh.comments.get(number, []) if c["body"].startswith("<!-- progress:")]


def status_comments(gh, number):
    return [c for c in gh.comments.get(number, []) if c["body"].startswith("<!-- status -->")]


def gate_run(status, conclusion, url):
    return {"name": "factory-check", "path": GATE_PATH, "status": status,
            "conclusion": conclusion, "html_url": url,
            "created_at": f"2026-10-15T10:00:{next(CLOCK):02d}Z"}


def commit(sha, title, step=None):
    message = title + (f"\n\nMore words.\n\nStep: {step}\n" if step else "")
    return {"sha": sha, "commit": {"message": message}}


# The moves.

def test_issue_opened_goes_to_backlog():
    gh = FakeGh()
    log = board.handle("issues", issue_event("opened"), gh, SETTINGS)
    assert gh.status[7] == "Backlog"
    assert any("#7" in line and "Backlog" in line for line in log)


def test_ready_label_moves_backlog_to_ready_only():
    gh = FakeGh()
    gh.issue(7, "Backlog")
    board.handle("issues", issue_event("labeled", label="ready-for-factory"), gh, SETTINGS)
    assert gh.status[7] == "Ready"
    for column in ("In progress", "Review", "Done"):
        gh = FakeGh()
        gh.issue(7, column)
        board.handle("issues", issue_event("labeled", label="ready-for-factory"), gh, SETTINGS)
        assert gh.status[7] == column
    gh = FakeGh()
    gh.issue(7)                       # no card yet: it gets one
    board.handle("issues", issue_event("labeled", label="ready-for-factory"), gh, SETTINGS)
    assert gh.status[7] == "Ready"
    gh = FakeGh()
    gh.issue(7, "Backlog")
    board.handle("issues", issue_event("labeled", label="bug"), gh, SETTINGS)
    assert gh.status[7] == "Backlog"


@pytest.mark.parametrize("before", ["Backlog", "Ready", "In progress", "Review", "Done"])
@pytest.mark.parametrize("reason", ["completed", "not_planned"])
def test_a_closed_issue_goes_to_done_from_any_column(before, reason):
    gh = FakeGh()
    gh.issue(7, before, state="closed")
    event = issue_event("closed")
    event["issue"]["state_reason"] = reason
    log = board.handle("issues", event, gh, SETTINGS)
    assert gh.status[7] == "Done"
    assert (f"board: #7 {before} -> Done" in log) or before == "Done"


def test_a_closed_issue_with_no_card_gets_none():
    gh = FakeGh()
    gh.issue(7, state="closed")
    log = board.handle("issues", issue_event("closed"), gh, SETTINGS)
    assert 7 not in gh.status and gh.writes() == []
    assert log == ["board: #7 is not on the board; nothing to move"]


def test_a_closed_issue_run_twice_changes_nothing():
    gh = FakeGh()
    gh.issue(7, "Review", state="closed")
    board.handle("issues", issue_event("closed"), gh, SETTINGS)
    before = len(gh.writes())
    log = board.handle("issues", issue_event("closed"), gh, SETTINGS)
    assert len(gh.writes()) == before and gh.status[7] == "Done"
    assert log == ["board: #7 already in Done"]


def test_a_closed_sub_issue_moves_its_parent():
    gh = FakeGh()
    gh.issue(1, "In progress")
    gh.issue(7, "Review", parent=1, state="closed")
    board.handle("issues", issue_event("closed"), gh, SETTINGS)
    assert gh.status[1] == "Done"


@pytest.mark.parametrize("before", ["Backlog", "Ready", "In progress", "Review", "Done"])
def test_a_reopened_issue_with_a_branch_goes_to_in_progress(before):
    gh = FakeGh()
    gh.issue(7, before)
    gh.branches = ["7-add-login", "70-other"]
    board.handle("issues", issue_event("reopened"), gh, SETTINGS)
    assert gh.status[7] == "In progress"


@pytest.mark.parametrize("before", ["Backlog", "Ready", "In progress", "Review", "Done"])
def test_a_reopened_issue_without_a_branch_goes_to_ready(before):
    gh = FakeGh()
    gh.issue(7, before)
    gh.branches = ["70-other", "7", "main"]         # none is `7-<name>`
    board.handle("issues", issue_event("reopened"), gh, SETTINGS)
    assert gh.status[7] == "Ready"


def test_a_reopened_issue_with_no_card_gets_none_and_a_second_run_changes_nothing():
    gh = FakeGh()
    gh.issue(7)
    log = board.handle("issues", issue_event("reopened"), gh, SETTINGS)
    assert 7 not in gh.status and gh.writes() == []
    assert log == ["board: #7 is not on the board; nothing to move"]
    gh.issue(8, "Ready")
    board.handle("issues", issue_event("reopened", number=8), gh, SETTINGS)
    before = len(gh.writes())
    board.handle("issues", issue_event("reopened", number=8), gh, SETTINGS)
    assert len(gh.writes()) == before and gh.status[8] == "Ready"


def test_draft_pull_request_moves_its_issues_to_in_progress():
    gh = FakeGh()
    gh.issue(7, "Ready")
    gh.issue(9, "Ready")
    board.handle("pull_request_target", pr_event("opened", draft=True, body="Closes #7\nRefs #9"),
                 gh, SETTINGS)
    assert gh.status[7] == "In progress" and gh.status[9] == "In progress"
    assert board.moves("pull_request_target", pr_event("opened", draft=True),
                       lambda n: "Ready") == [(7, "In progress")]


def test_ready_for_review_moves_to_review():
    gh = FakeGh()
    gh.issue(7, "In progress")
    board.handle("pull_request_target", pr_event("ready_for_review"), gh, SETTINGS)
    assert gh.status[7] == "Review"


def test_merge_moves_to_done_and_closes_the_issue_off_the_default_branch():
    gh = FakeGh()
    gh.issue(7, "Review")
    board.handle("pull_request_target",
                 pr_event("closed", merged=True, base="release", body=""), gh, SETTINGS)
    assert gh.status[7] == "Done"
    assert gh.issues[7]["state"] == "closed"
    gh = FakeGh()
    gh.issue(7, "Review")
    board.handle("pull_request_target", pr_event("closed", merged=True), gh, SETTINGS)
    assert gh.status[7] == "Done"
    assert gh.issues[7]["state"] == "open"         # GitHub closes it on the default branch
    assert not [c for c in gh.writes() if c[1] == "PATCH" and c[2].endswith("issues/7")]


def test_unmerged_close_moves_back_to_ready():
    for before, after in (("In progress", "Ready"), ("Review", "Ready"), ("Done", "Done"),
                          ("Backlog", "Backlog")):
        gh = FakeGh()
        gh.issue(7, before)
        board.handle("pull_request_target", pr_event("closed"), gh, SETTINGS)
        assert gh.status[7] == after, before


def test_back_to_draft_moves_back_to_in_progress():
    gh = FakeGh()
    gh.issue(7, "Review")
    board.handle("pull_request_target", pr_event("converted_to_draft", draft=True), gh, SETTINGS)
    assert gh.status[7] == "In progress"


def test_a_parent_follows_its_sub_issues():
    assert board.parent_status(["Done", "Done"]) == "Done"
    assert board.parent_status(["Done", "Review"], "Ready") == "In progress"
    assert board.parent_status(["Backlog", "Ready"], "Ready") == "Ready"
    assert board.parent_status([], "Backlog") == "Backlog"
    gh = FakeGh()
    gh.issue(1, "Ready")
    gh.issue(7, "Ready", parent=1)
    gh.issue(8, "Done", parent=1)
    board.handle("pull_request_target", pr_event("opened", draft=True), gh, SETTINGS)
    assert gh.status[1] == "In progress"
    board.handle("pull_request_target", pr_event("closed", merged=True), gh, SETTINGS)
    assert gh.status[7] == "Done" and gh.status[1] == "Done"


# The progress comments.

def test_each_new_progress_entry_is_one_comment():
    gh = FakeGh()
    gh.issue(7, "In progress")
    progress(gh, 12, entry("P1-S3"), entry("P1-S4", "Second step.\nProof: a log."))
    found = board.progress_entries(gh.files[12][1]["patch"])
    assert list(found) == ["P1-S3", "P1-S4"]
    assert found["P1-S4"].startswith("## 2026-10-15 · P1-S4 · ")
    assert "Proof: a log." in found["P1-S4"]
    board.handle("pull_request_target", pr_event("synchronize"), gh, SETTINGS)
    comments = progress_comments(gh, 7)
    assert [c["body"].splitlines()[0] for c in comments] == [
        "<!-- progress:P1-S3 -->", "<!-- progress:P1-S4 -->"]
    assert "Did the thing." in comments[0]["body"]


def test_old_entries_and_context_lines_are_not_posted():
    patch = patch_of(entry("P1-S9"), context=entry("P1-S1"))
    assert list(board.progress_entries(patch)) == ["P1-S9"]
    assert board.progress_entries("") == {}


def test_a_rerun_edits_and_never_doubles():
    gh = FakeGh()
    gh.issue(7, "In progress")
    progress(gh, 12, entry("P1-S3"))
    board.handle("pull_request_target", pr_event("synchronize"), gh, SETTINGS)
    log = board.handle("pull_request_target", pr_event("synchronize"), gh, SETTINGS)
    assert len(progress_comments(gh, 7)) == 1
    assert len(status_comments(gh, 7)) == 1
    assert any("P1-S3" in line and "same" in line for line in log)
    assert board.upsert_comment(gh, REPO, 7, "P1-S3", board.progress_entries(
        gh.files[12][1]["patch"])["P1-S3"]) == "same"


def test_a_changed_entry_is_edited_in_place():
    gh = FakeGh()
    gh.issue(7, "In progress")
    gh.comment(7, "<!-- progress:P1-S3 -->\nsomeone else's copy", login="someone")
    assert board.upsert_comment(gh, REPO, 7, "P1-S3", "first") == "added"
    first = progress_comments(gh, 7)[-1]
    assert board.upsert_comment(gh, REPO, 7, "P1-S3", "second") == "edited"
    mine = [c for c in progress_comments(gh, 7) if c["user"]["login"] == gh.me]
    assert len(mine) == 1 and mine[0]["id"] == first["id"]
    assert mine[0]["body"] == "<!-- progress:P1-S3 -->\nsecond"
    assert gh.comments[7][0]["body"].endswith("someone else's copy")


def test_an_entry_is_cut_at_4000_characters():
    gh = FakeGh()
    gh.issue(7)
    board.upsert_comment(gh, REPO, 7, "P1-S3", "x" * 9000)
    body = progress_comments(gh, 7)[0]["body"]
    assert body == "<!-- progress:P1-S3 -->\n" + "x" * 4000


def test_a_fork_pull_request_changes_nothing_on_the_board():
    # Ruling of the final review: the board does nothing for a fork's pull request.
    gh = FakeGh()
    gh.issue(7, "Ready")
    gh.issue(8, "Backlog")
    progress(gh, 12, entry("P1-S3", "Secret words from a fork."))
    gh.commits[12] = [commit("abc1234def5678", "A fork's title", "P1-S3")]
    log = []
    for action, kwargs in (("opened", {"draft": True}), ("ready_for_review", {}),
                           ("synchronize", {}), ("closed", {"merged": True})):
        gh.pulls[12] = pull(fork=True, body="Closes #8", **kwargs)
        log += board.handle("pull_request_target",
                            pr_event(action, fork=True, body="Closes #8", **kwargs), gh, SETTINGS)
    log += board.handle("workflow_run", workflow_run_event([{"number": 12}]), gh, SETTINGS)
    assert gh.writes() == []
    assert gh.status[7] == "Ready" and gh.status[8] == "Backlog"
    assert gh.comments.get(7, []) == [] and gh.comments.get(8, []) == []
    assert any("fork" in line for line in log)
    assert not any(c[2].endswith("/files") for c in gh.calls)


def test_the_last_comment_names_the_pull_request_and_the_gate_result():
    gh = FakeGh()
    gh.issue(7, "Review")
    gh.files[12] = [{"filename": "progress/steps/P1-S3.md", "patch": "+## a step"}]
    gh.workflow_runs["abc1234def5678"] = [gate_run("completed", "success", "https://run/1")]
    board.handle("pull_request_target", pr_event("closed", merged=True), gh, SETTINGS)
    last = progress_comments(gh, 7)[-1]["body"]
    assert last.startswith("<!-- progress:merged-12 -->")
    assert "#12" in last and "gate: passed" in last


def test_a_pull_request_with_no_step_file_gets_no_progress_comment_and_keeps_its_status():
    # Issue #333: a project has no step files; the live status comment stays.
    gh = FakeGh()
    gh.issue(7, "Review")
    gh.files[12] = [{"filename": "src/x.py", "patch": "+print(1)"}]
    gh.workflow_runs["abc1234def5678"] = [gate_run("completed", "success", "https://run/1")]
    for action, kwargs in (("synchronize", {}), ("closed", {"merged": True})):
        board.handle("pull_request_target", pr_event(action, **kwargs), gh, SETTINGS)
    assert progress_comments(gh, 7) == []
    assert len(status_comments(gh, 7)) == 1


def test_not_set_up_prints_one_line_and_does_nothing():
    for settings in ({"project": "", "token": True}, {"project": "3", "token": False}, {}):
        gh = FakeGh()
        log = board.handle("issues", issue_event("opened"), gh, settings)
        assert log == ["board: not set up (see docs/guides/issues-and-board.md)"]
        assert gh.calls == []


def test_the_log_never_holds_comment_text():
    gh = FakeGh()
    gh.issue(7, "Ready")
    progress(gh, 12, entry("P1-S3", "Unique words in the entry."))
    gh.commits[12] = [commit("abc1234def5678", "Unique commit title", "P1-S3")]
    log = board.handle("pull_request_target", pr_event("opened", draft=True), gh, SETTINGS)
    log += board.handle("pull_request_target", pr_event("closed", merged=True), gh, SETTINGS)
    text = "\n".join(log)
    assert "Unique" not in text and "<!--" not in text and "A short title" not in text
    assert "#7" in text and "added" in text


# The live status comment.

def test_the_status_comment_is_one_and_edited_on_each_push():
    gh = FakeGh()
    gh.issue(7, "Ready")
    gh.commits[12] = [commit("abc1234def5678", "First")]
    board.handle("pull_request_target", pr_event("opened", draft=True), gh, SETTINGS)
    gh.commits[12].append(commit("bcd2345ef", "Second"))
    log = board.handle("pull_request_target", pr_event("synchronize", draft=True, sha="bcd2345ef"),
                       gh, SETTINGS)
    found = status_comments(gh, 7)
    assert len(found) == 1 and "Second" in found[0]["body"]
    assert any("status" in line and "edited" in line for line in log)
    assert board.upsert_status(gh, REPO, 7, found[0]["body"].split("\n", 1)[1]) == "same"


def test_the_status_shows_commits_steps_and_the_gate_running_passed_or_failed():
    pr = pull(draft=True)
    commits = [commit("abc1234def5678", "T" * 150, "P1-S3"), commit("bcd2345ef0000", "Plain")]
    text = board.status_text(pr, commits, "running", column="In progress")
    assert "#12" in text and "draft" in text and "In progress" in text
    assert "`abc1234`" in text and "T" * 100 in text and "T" * 101 not in text
    assert "P1-S3" in text and "`bcd2345`" in text
    assert "gate: running" in text
    gh = FakeGh()
    assert board.gate_result(gh, REPO, "abc1234def5678") == "not found"
    gh.workflow_runs["abc1234def5678"] = [gate_run("in_progress", None, "https://run/2")]
    assert board.gate_result(gh, REPO, "abc1234def5678") == "running"
    gh.workflow_runs["abc1234def5678"][0].update(status="completed", conclusion="failure")
    assert board.gate_result(gh, REPO, "abc1234def5678") == "failed (https://run/2)"
    gh.workflow_runs["abc1234def5678"][0].update(conclusion="success")
    assert board.gate_result(gh, REPO, "abc1234def5678") == "passed"
    ready = board.status_text(pull(), [], "passed", column="Review")
    assert "ready for review" in ready


def workflow_run_event(pull_requests, branch="7-add-login", conclusion="failure",
                       html_url="https://run/3"):
    return {"action": "completed", "repository": repository(),
            "workflow_run": {"name": "factory-check", "path": GATE_PATH, "head_branch": branch,
                             "head_sha": "abc1234def5678", "conclusion": conclusion,
                             "status": "completed", "html_url": html_url,
                             "head_repository": {"full_name": REPO,
                                                 "owner": {"login": "example-org"}},
                             "pull_requests": pull_requests}}


def test_a_finished_gate_updates_the_status():
    gh = FakeGh()
    gh.issue(7, "In progress")
    gh.pulls[12] = pull(draft=True)
    gh.workflow_runs["abc1234def5678"] = [gate_run("in_progress", None, "https://run/3")]
    board.handle("pull_request_target", pr_event("synchronize", draft=True), gh, SETTINGS)
    assert "gate: running" in status_comments(gh, 7)[0]["body"]
    gh.workflow_runs["abc1234def5678"][0].update(status="completed", conclusion="failure")
    log = board.handle("workflow_run", workflow_run_event([{"number": 12}]), gh, SETTINGS)
    body = status_comments(gh, 7)[0]["body"]
    assert "gate: failed (https://run/3)" in body
    assert len(status_comments(gh, 7)) == 1 and any("edited" in line for line in log)
    assert gh.status[7] == "In progress"


def test_a_finished_gate_finds_the_pull_request_by_its_branch():
    gh = FakeGh()
    gh.issue(7, "In progress")
    gh.pulls[12] = pull(draft=True)
    gh.workflow_runs["abc1234def5678"] = [gate_run("completed", "success", "https://run/4")]
    board.handle("workflow_run", workflow_run_event([], conclusion="success"), gh, SETTINGS)
    assert "gate: passed" in status_comments(gh, 7)[0]["body"]
    gh = FakeGh()
    log = board.handle("workflow_run", workflow_run_event([], branch="main"), gh, SETTINGS)
    assert not gh.writes() and log


def test_a_fork_status_holds_no_titles():
    pr = pull(fork=True)
    text = board.status_text(pr, [commit("abc1234def5678", "A fork's title", "P1-S3")], "passed",
                             column="Review")
    assert "`abc1234`" in text and "#12" in text
    assert "fork's title" not in text and "P1-S3" not in text


# The real GitHub client, now that it carries a write token.

def test_the_real_client_refuses_an_address_that_is_not_https(monkeypatch):
    monkeypatch.setenv("GITHUB_API_URL", "http://api.example.org")
    with pytest.raises(board.GhError, match="https"):
        board.RealGh("tok-123")


def test_a_redirect_to_another_host_drops_the_token():
    handler = board.SameHostRedirect()
    request = urllib.request.Request("https://api.github.com/a", headers={
        "Authorization": "Bearer tok-123"})
    moved = handler.redirect_request(request, None, 302, "Found", {},
                                     "https://elsewhere.example.org/b")
    assert moved.get_header("Authorization") is None
    same = handler.redirect_request(request, None, 302, "Found", {}, "https://api.github.com/c")
    assert same.get_header("Authorization") == "Bearer tok-123"
    gh = board.RealGh("tok")
    assert any(isinstance(h, board.SameHostRedirect) for h in gh._opener.__self__.handlers)


def test_graphql_errors_raise_and_data_is_returned():
    class Answer:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return self.body

    ok = board.RealGh("tok", opener=lambda r, timeout=None: Answer(b'{"data": {"a": 1}}'))
    assert ok.graphql("query { a }", {}) == {"a": 1}
    bad = board.RealGh("tok", opener=lambda r, timeout=None: Answer(
        b'{"errors": [{"type": "NOT_FOUND", "message": "no"}]}'))
    with pytest.raises(board.GhError, match="NOT_FOUND"):
        bad.graphql("query { a }", {})


def test_the_handle_command_says_not_set_up_and_exits_0(tmp_path, monkeypatch, capsys):
    path = tmp_path / "event.json"
    path.write_text(json.dumps(issue_event("opened")))
    monkeypatch.delenv("BOARD_TOKEN", raising=False)
    monkeypatch.setenv("BOARD_PROJECT", "3")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issues")
    assert board.main(["handle", "--event", str(path)]) == 0
    assert capsys.readouterr().out.strip() == board.NOT_SET_UP
    assert board.NOT_SET_UP == "board: not set up (see docs/guides/issues-and-board.md)"


# Fix round 1.

def test_a_closed_issue_gets_no_move_and_no_comment_from_a_later_pull_request():
    gh = FakeGh()
    gh.issue(5, "Done", state="closed")
    progress(gh, 12, entry("P1-S3"))
    for action in ("opened", "synchronize", "ready_for_review", "converted_to_draft"):
        board.handle("pull_request_target",
                     pr_event(action, draft=True, branch="more-work", body="Refs #5"), gh, SETTINGS)
    board.handle("pull_request_target", pr_event("closed", branch="more-work", body="Refs #5"),
                 gh, SETTINGS)
    assert gh.status[5] == "Done"
    assert gh.comments.get(5, []) == [] and gh.writes() == []
    gh = FakeGh()
    gh.issue(7, "Review", state="closed")        # GitHub closed it first on the merge
    gh.files[12] = [{"filename": "progress/steps/P1-S3.md", "patch": "+## a step"}]
    board.handle("pull_request_target", pr_event("closed", merged=True), gh, SETTINGS)
    assert gh.status[7] == "Done"
    assert progress_comments(gh, 7)


def test_commit_titles_cannot_ping_link_or_load_images():
    text = board.status_text(pull(), [commit("abc1234def5678", "Fix @sam #4 ![x](http://i) `a`")],
                             "passed", column="Review")
    line = next(line for line in text.splitlines() if "abc1234" in line)
    title = line.split("`abc1234`", 1)[1]
    assert title.strip().startswith("`") and "Fix @sam #4 ![x](http://i)" in title
    assert title.count("`") == 2


def test_the_gate_is_the_newest_run_of_the_workflow_and_a_run_not_finished_is_running():
    gh = FakeGh()
    gh.workflow_runs["abc1234def5678"] = [
        {"status": "completed", "conclusion": "failure", "created_at": "2026-10-15T09:00:00Z",
         "html_url": "https://run/old"},
        {"status": "completed", "conclusion": "success", "created_at": "2026-10-15T09:30:00Z",
         "html_url": "https://run/new"}]
    assert board.gate_result(gh, REPO, "abc1234def5678") == "passed"
    assert any("actions/workflows/factory-check.yml/runs" in str(call)
               and "head_sha=abc1234def5678" in str(call) for call in gh.calls)
    gh.workflow_runs["abc1234def5678"].append(
        {"status": "completed", "conclusion": "failure", "created_at": "2026-10-15T09:45:00Z",
         "html_url": "https://run/newest"})
    assert board.gate_result(gh, REPO, "abc1234def5678") == "failed (https://run/newest)"
    gh.workflow_runs["abc1234def5678"].append(
        {"status": "in_progress", "conclusion": None, "created_at": "2026-10-15T09:50:00Z",
         "html_url": "https://run/going"})
    assert board.gate_result(gh, REPO, "abc1234def5678") == "running"
    assert board.gate_result(gh, REPO, "0000000") == "not found"


def test_a_workflow_run_of_another_workflow_named_factory_check_is_ignored():
    # A fork can add its own workflow with the same name; only the path pins the gate.
    gh = FakeGh()
    gh.issue(7, "In progress")
    gh.pulls[12] = pull(draft=True)
    event = workflow_run_event([{"number": 12}], conclusion="failure")
    event["workflow_run"]["path"] = ".github/workflows/fake.yml"
    log = board.handle("workflow_run", event, gh, SETTINGS)
    assert not gh.writes() and log == ["board: not a finished gate run; nothing to do"]
    del event["workflow_run"]["path"]
    assert not board.handle("workflow_run", event, FakeGh(), SETTINGS)[0].startswith("board: #")


def test_the_event_html_url_is_used():
    gh = FakeGh()
    gh.issue(7, "In progress")
    gh.pulls[12] = pull(draft=True)
    event = workflow_run_event([{"number": 12}], conclusion="failure")
    event["workflow_run"]["html_url"] = "https://run/event"
    board.handle("workflow_run", event, gh, SETTINGS)
    assert "gate: failed (https://run/event)" in status_comments(gh, 7)[0]["body"]


def test_every_page_of_files_is_read_and_a_missing_patch_is_said():
    gh = FakeGh()
    gh.issue(7, "In progress")
    gh.files[12] = [{"filename": f"f{i}.py", "patch": "+x"} for i in range(100)]
    gh.files[12].append({"filename": "progress/PROGRESS.md", "patch": patch_of(entry("P1-S3"))})
    board.handle("pull_request_target", pr_event("synchronize"), gh, SETTINGS)
    assert len(progress_comments(gh, 7)) == 1
    gh = FakeGh()
    gh.issue(7, "In progress")
    gh.files[12] = [{"filename": "progress/PROGRESS.md"}]
    log = board.handle("pull_request_target", pr_event("synchronize"), gh, SETTINGS)
    assert "board: progress: diff too large, not posted" in log
    assert progress_comments(gh, 7) == []


def test_a_pull_request_that_names_no_issue_does_not_ask_who_the_token_is():
    gh = FakeGh()
    board.handle("pull_request_target", pr_event("synchronize", branch="main-x", body=""),
                 gh, SETTINGS)
    assert not any(call[2] == "user" for call in gh.calls)


# Fix round 2: GitHub keeps one waiting run per concurrency group, so a newer run can cancel an
# older one that waits. Every run on a pull request sets the card from the pull request's state.

def test_a_gate_run_that_cancelled_the_ready_for_review_run_still_moves_the_card_to_review():
    gh = FakeGh()
    gh.issue(7, "In progress")
    gh.pulls[12] = pull(draft=True)
    board.handle("pull_request_target", pr_event("opened", draft=True), gh, SETTINGS)
    assert gh.status[7] == "In progress"
    gh.pulls[12] = pull(draft=False)              # marked ready; that run was cancelled
    log = board.handle("workflow_run", workflow_run_event([{"number": 12}]), gh, SETTINGS)
    assert gh.status[7] == "Review"
    assert any("#7 In progress -> Review" in line for line in log)
    assert "Review" in status_comments(gh, 7)[0]["body"]


def test_a_merge_seen_only_through_a_gate_run_moves_the_card_to_done():
    gh = FakeGh()
    gh.issue(7, "Review")
    gh.pulls[12] = pull(merged=True)
    board.handle("workflow_run", workflow_run_event([{"number": 12}]), gh, SETTINGS)
    assert gh.status[7] == "Done"
    gh = FakeGh()
    gh.issue(7, "Review", state="closed")         # GitHub closed it first on the merge
    gh.pulls[12] = pull(merged=True)
    board.handle("workflow_run", workflow_run_event([{"number": 12}]), gh, SETTINGS)
    assert gh.status[7] == "Done"
    gh = FakeGh()
    gh.issue(7, "Review")
    gh.pulls[12] = pull(merged=True, base="release", body="")
    board.handle("workflow_run", workflow_run_event([{"number": 12}]), gh, SETTINGS)
    assert gh.status[7] == "Done" and gh.issues[7]["state"] == "closed"


def test_a_close_without_merge_seen_only_through_a_gate_run_goes_to_ready_from_working_only():
    for before, after in (("In progress", "Ready"), ("Review", "Ready"), ("Backlog", "Backlog"),
                          ("Done", "Done")):
        gh = FakeGh()
        gh.issue(7, before)
        gh.pulls[12] = pull(state="closed")
        board.handle("workflow_run", workflow_run_event([{"number": 12}]), gh, SETTINGS)
        assert gh.status[7] == after, before


def test_a_late_run_follows_the_pull_requests_state_now_not_its_event():
    gh = FakeGh()
    gh.issue(7, "In progress")
    gh.pulls[12] = pull(draft=True)               # marked ready, then a draft again
    board.handle("pull_request_target", pr_event("ready_for_review"), gh, SETTINGS)
    assert gh.status[7] == "In progress"
    gh.pulls[12] = pull(draft=False)              # the draft run was lost; a push came
    board.handle("pull_request_target", pr_event("synchronize", draft=True), gh, SETTINGS)
    assert gh.status[7] == "Review"


def test_a_column_a_person_chose_is_not_overridden_by_a_run_that_only_reconciles():
    for column in ("Backlog", "Ready", "Done"):
        gh = FakeGh()
        gh.issue(7, column)                       # moved there by hand while the PR is a draft
        gh.pulls[12] = pull(draft=True)
        board.handle("workflow_run", workflow_run_event([{"number": 12}]), gh, SETTINGS)
        board.handle("pull_request_target", pr_event("synchronize", draft=True), gh, SETTINGS)
        assert gh.status[7] == column
        gh.pulls[12] = pull(draft=False)
        board.handle("workflow_run", workflow_run_event([{"number": 12}]), gh, SETTINGS)
        assert gh.status[7] == column
    gh = FakeGh()                                 # the rules of the events are kept
    gh.issue(7, "Ready")
    gh.pulls[12] = pull(draft=True)
    board.handle("pull_request_target", pr_event("converted_to_draft", draft=True), gh, SETTINGS)
    assert gh.status[7] == "In progress"


def test_the_same_reconcile_twice_changes_nothing_and_posts_nothing_new():
    gh = FakeGh()
    gh.issue(7, "In progress")
    gh.pulls[12] = pull(draft=False)
    gh.workflow_runs["abc1234def5678"] = [gate_run("completed", "success", "https://run/5")]
    event = workflow_run_event([{"number": 12}], conclusion="success")
    board.handle("workflow_run", event, gh, SETTINGS)
    before = len(gh.writes())
    log = board.handle("workflow_run", event, gh, SETTINGS)
    assert len(gh.writes()) == before and gh.status[7] == "Review"
    assert any("#7 already in Review" in line for line in log)
    assert any("status same" in line for line in log)
    board.handle("pull_request_target", pr_event("synchronize"), gh, SETTINGS)
    before = len(gh.writes())
    board.handle("pull_request_target", pr_event("synchronize"), gh, SETTINGS)
    assert len(gh.writes()) == before


# Final review.

def test_facts_read_the_pull_request_now_not_the_events_copy():
    # A re-run after the description was edited must see the new description.
    gh = FakeGh()
    gh.issue(9)
    gh.pulls[12] = pull(branch="fix-typo", body="Closes #9")
    stale = pr_event("opened", branch="fix-typo", body="no issue named yet")
    found = board.facts(stale, gh)
    assert found["named"] == [9] and found["open"] == [9]
    assert found["branch"] == "fix-typo" and found["pr"] == 12
    assert ("api", "GET", f"repos/{REPO}/pulls/12", None) in gh.calls


def test_a_pull_request_naming_forty_issues_touches_the_first_five():
    gh = FakeGh()
    for number in range(1, 41):
        gh.issue(number, "Ready")
    body = "\n".join(f"Closes #{number}" for number in range(1, 41))
    log = board.handle("pull_request_target",
                       pr_event("opened", draft=True, branch="many", body=body), gh, SETTINGS)
    assert [n for n in range(1, 41) if gh.status[n] == "In progress"] == [1, 2, 3, 4, 5]
    assert any("35" in line and "left out" in line for line in log)
    touched = {int(n) for call in gh.calls for n in re.findall(r"issues/(\d+)", call[2])}
    assert touched <= {1, 2, 3, 4, 5}
    assert len(board.facts(pr_event("opened", branch="many", body=body), gh)["named"]) == 5


def test_a_merge_closes_only_the_closing_keywords_and_the_branch_number_not_refs():
    gh = FakeGh()
    for number in (7, 9):
        gh.issue(number, "Review")
    board.handle("pull_request_target",
                 pr_event("closed", merged=True, base="release", body="Refs #9"), gh, SETTINGS)
    assert gh.status[7] == "Done" and gh.issues[7]["state"] == "closed"     # the branch's number
    assert gh.status[9] == "Review" and gh.issues[9]["state"] == "open"     # Refs only
    gh = FakeGh()
    for number in (9, 10, 11):
        gh.issue(number, "Review")
    board.handle("pull_request_target",
                 pr_event("closed", merged=True, base="release", branch="more-work",
                          body="FIXES #9\nresolves: #10\nrefs #11"), gh, SETTINGS)
    assert [gh.status[n] for n in (9, 10, 11)] == ["Done", "Done", "Review"]
    assert [gh.issues[n]["state"] for n in (9, 10, 11)] == ["closed", "closed", "open"]
    # Seen only through the gate's end, the same.
    gh = FakeGh()
    gh.issue(7, "Review")
    gh.issue(9, "In progress")
    gh.pulls[12] = pull(merged=True, base="release", body="Refs #9")
    board.handle("workflow_run", workflow_run_event([{"number": 12}]), gh, SETTINGS)
    assert gh.status[7] == "Done" and gh.status[9] == "In progress"
    assert gh.issues[9]["state"] == "open"


def test_a_merge_into_main_closes_an_issue_named_only_by_the_branch():
    # GitHub closes only the issues of a closing keyword; the branch's number is the board's.
    gh = FakeGh()
    gh.issue(7, "Review")
    board.handle("pull_request_target", pr_event("closed", merged=True, body=""), gh, SETTINGS)
    assert gh.status[7] == "Done" and gh.issues[7]["state"] == "closed"


def test_a_closed_issue_named_only_by_refs_gets_nothing_on_a_merge():
    gh = FakeGh()
    gh.issue(7, "Review")
    gh.issue(9, "Done", state="closed")
    board.handle("pull_request_target", pr_event("closed", merged=True, body="Refs #9"),
                 gh, SETTINGS)
    assert gh.comments.get(9, []) == []
    assert not [c for c in gh.writes() if "issues/9" in c[2]]


def test_a_finished_gate_posts_the_progress_a_lost_push_run_did_not():
    gh = FakeGh()
    gh.issue(7, "In progress")
    gh.pulls[12] = pull(draft=True)
    progress(gh, 12, entry("P1-S3"))
    board.handle("workflow_run", workflow_run_event([{"number": 12}]), gh, SETTINGS)
    assert len(progress_comments(gh, 7)) == 1
    board.handle("pull_request_target", pr_event("synchronize", draft=True), gh, SETTINGS)
    board.handle("workflow_run", workflow_run_event([{"number": 12}]), gh, SETTINGS)
    assert len(progress_comments(gh, 7)) == 1
    gh = FakeGh()                                 # closed without a merge: no progress
    gh.issue(7, "In progress")
    gh.pulls[12] = pull(state="closed")
    progress(gh, 12, entry("P1-S3"))
    board.handle("workflow_run", workflow_run_event([{"number": 12}]), gh, SETTINGS)
    assert progress_comments(gh, 7) == []


def test_a_closed_parent_is_never_moved_out_of_done():
    gh = FakeGh()
    gh.issue(1, "Done", state="closed")
    gh.issue(7, "Ready", parent=1)
    gh.issue(8, "Backlog", parent=1)
    board.handle("pull_request_target", pr_event("opened", draft=True), gh, SETTINGS)
    assert gh.status[7] == "In progress" and gh.status[1] == "Done"
    gh = FakeGh()                                 # an open parent still follows
    gh.issue(1, "Done")
    gh.issue(7, "Ready", parent=1)
    board.handle("pull_request_target", pr_event("opened", draft=True), gh, SETTINGS)
    assert gh.status[1] == "In progress"


def test_the_status_lists_commits_past_the_first_hundred():
    gh = FakeGh()
    gh.issue(7, "In progress")
    gh.commits[12] = [commit(f"{i:07x}0000", f"Commit number {i}") for i in range(130)]
    board.handle("pull_request_target", pr_event("synchronize"), gh, SETTINGS)
    body = status_comments(gh, 7)[0]["body"]
    assert "Commit number 129" in body and "Commit number 0`" in body


# Final review 2.

def test_refs_for_the_branchs_own_number_keeps_that_issue_open_on_a_merge():
    gh = FakeGh()
    gh.issue(12, "Review")
    board.handle("pull_request_target",
                 pr_event("closed", merged=True, branch="12-part-one", body="Refs #12"),
                 gh, SETTINGS)
    assert gh.status[12] == "Review" and gh.issues[12]["state"] == "open"
    assert board.closing_issues("12-part-one", "Refs #12", REPO) == []
    assert board.closing_issues("12-part-one", "Refs #12\nCloses #12", REPO) == [12]
    assert board.closing_issues("12-part-one", "Refs #13", REPO) == [12]
    # No mention at all: the branch's number still closes on a merge into main.
    gh = FakeGh()
    gh.issue(12, "Review")
    board.handle("pull_request_target",
                 pr_event("closed", merged=True, branch="12-part-one", body=""), gh, SETTINGS)
    assert gh.status[12] == "Done" and gh.issues[12]["state"] == "closed"


def test_facts_record_how_many_named_issues_were_left_out():
    gh = FakeGh()
    body = "\n".join(f"Refs #{number}" for number in range(1, 9))
    found = board.facts(pr_event("opened", branch="many", body=body), gh)
    assert len(found["named"]) == 5 and found["left_out"] == 3
    assert board.facts(pr_event("opened"), gh)["left_out"] == 0
