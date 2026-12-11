"""Which issue a pull request names, and the gate step issue_link (step P2-S49)."""
import json
import os
from pathlib import Path

import pytest

import board
import check
from gate_helpers import git

ROOT = Path(__file__).resolve().parents[2]
REPO = "acme/widgets"


class FakeGh:
    """Answers from a table of issues. Never touches the network."""

    def __init__(self, issues):
        self.issues = issues
        self.asked = []

    def api(self, path, method="GET", fields=None):
        self.asked.append(path)
        number = int(path.rsplit("/", 1)[1])
        if number not in self.issues:
            raise board.GhError(f"not found: {path}", not_found=True)
        return self.issues[number]

    def graphql(self, query, variables):
        raise AssertionError("not used here")


def event(branch="7-add-thing", body="", author="sam", number=40):
    return {"pull_request": {"number": number, "body": body, "user": {"login": author},
                             "head": {"ref": branch}},
            "repository": {"full_name": REPO}}


def test_the_template_placeholder_alone_names_nothing():
    body = "## What\n\nCloses #\n\nRefs #\n"
    assert board.named_issues("no-number-here", body, REPO) == []


def test_closes_refs_fixes_and_the_branch_number_all_count():
    body = "Closes #3\nrefs #5 and FIXES #8\nResolved #9, Closed #3"
    assert board.named_issues("12-short-name", body, REPO) == [12, 3, 5, 8, 9]


def test_another_repositorys_issue_does_not_count():
    body = "Closes other/repo#5\nCloses ACME/Widgets#6"
    assert board.named_issues("main-fix", body, REPO) == [6]


def test_a_pull_request_number_is_not_an_issue():
    gh = FakeGh({4: {"state": "open", "pull_request": {"url": "x"}},
                 7: {"state": "open"}})
    found = board.facts(event(body="Refs #4"), gh)
    assert found == {"pr": 40, "branch": "7-add-thing", "author": "sam", "named": [7, 4],
                     "left_out": 0, "open": [7], "not_issue": [4], "closed": []}


def facts_file(tmp_path, **values):
    data = {"pr": 40, "branch": "7-x", "author": "sam", "named": [7], "open": [7],
            "not_issue": [], "closed": []}
    data.update(values)
    path = tmp_path / "facts.json"
    path.write_text(json.dumps(data))
    return str(path)


def test_a_closed_issue_fails_with_its_number(tmp_path):
    path = facts_file(tmp_path, open=[], closed=[7])
    result = check.issue_link(path, tmp_path, True)
    assert result.result == "fail" and "#7" in result.detail and "closed" in result.detail


def test_an_open_issue_passes_in_ci(tmp_path):
    assert check.issue_link(facts_file(tmp_path), tmp_path, True).result == "pass"


def test_no_issue_named_fails_and_says_how_to_name_one(tmp_path):
    path = facts_file(tmp_path, named=[], open=[])
    result = check.issue_link(path, tmp_path, True)
    assert result.result == "fail" and "Closes #" in result.detail


def test_no_facts_file_in_ci_fails_with_how_to_fix(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENT", "pull_request")
    result = check.issue_link(str(tmp_path / "missing.json"), tmp_path, True)
    assert result.result == "fail"
    assert "facts" in result.detail and "re-run" in result.detail.lower()
    assert check.issue_link(None, tmp_path, True).result == "fail"


def test_a_push_is_not_a_pull_request(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENT", "push")
    result = check.issue_link(None, tmp_path, True)
    assert result.result == "pass" and "not a pull request" in result.detail


def test_ci_outside_the_pull_request_gate_does_not_ask_for_the_issue(tmp_path, monkeypatch):
    # The set-up job runs make check (inside install.sh) in CI with no EVENT and no facts file:
    # the gate job of the pull request checks the link, not every job that runs make check.
    monkeypatch.delenv("EVENT", raising=False)
    result = check.issue_link(None, tmp_path, True)
    assert result.result == "pass" and "gate" in result.detail


def test_the_gate_job_tells_issue_link_it_is_a_pull_request():
    text = (ROOT / ".github" / "workflows" / "factory-check.yml").read_text(encoding="utf-8")
    gate = text.split("name: Run the gate on the change", 1)[1].split("- name:", 1)[0]
    assert "EVENT: ${{ github.event_name }}" in gate


def local_repo(repo, branch, message):
    git(repo, "checkout", "-q", "-b", branch)
    (repo / "b.txt").write_text("x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message, "-m", "Step: P1-S1")
    return repo


def test_locally_a_missing_issue_is_only_a_warning(repo):
    local_repo(repo, "feature", "Add a thing")
    result = check.issue_link(None, repo, False)
    assert result.result == "pass"
    assert result.detail.startswith("warning:")


def test_locally_an_issue_in_the_branch_or_the_commit_is_enough(repo):
    local_repo(repo, "12-add-thing", "Add a thing")
    assert check.issue_link(None, repo, False).detail == ""
    git(repo, "checkout", "-q", "main")
    local_repo(repo, "other", "Add a thing\n\nRefs #4")
    assert check.issue_link(None, repo, False).detail == ""


def test_dependabot_passes_with_a_note(tmp_path):
    path = facts_file(tmp_path, author="dependabot[bot]", named=[], open=[])
    result = check.issue_link(path, tmp_path, True)
    assert result.result == "pass" and "dependabot[bot]" in result.detail
    path = facts_file(tmp_path, author="github-actions[bot]", named=[], open=[])
    assert check.issue_link(path, tmp_path, True).result == "pass"


def test_issue_link_runs_before_the_changes_programs(monkeypatch, tmp_path):
    order = []
    monkeypatch.setattr(check, "secret_scan", lambda *a: order.append("secret_scan"))
    monkeypatch.setattr(check, "progress", lambda *a: order.append("progress"))
    monkeypatch.setattr(check, "issue_link", lambda *a: order.append("issue_link"))
    monkeypatch.setattr(check, "bring_gate_files", lambda *a: order.append("bring"))
    monkeypatch.setattr(check, "run_configured", lambda step, *a: order.append(step))
    check.run_full({"ISSUE_LINK": "required"}, (), tmp_path, "", tmp_path)
    assert order[:3] == ["secret_scan", "progress", "issue_link"]
    assert order.index("issue_link") < order.index("bring") < order.index("lint")


def test_a_setting_other_than_required_skips_the_step(tmp_path, monkeypatch):
    monkeypatch.setenv("CI", "1")
    monkeypatch.setenv("EVENT", "pull_request")
    monkeypatch.delenv("ISSUE_FACTS", raising=False)
    off = check.run_full({}, (), tmp_path, "", tmp_path)
    assert off[2].step == "issue_link" and off[2].result == "skipped"
    on = check.run_full({"ISSUE_LINK": "required"}, (), tmp_path, "", tmp_path)
    assert on[2].result == "fail"


def test_the_gate_settings_ask_for_the_link():
    assert check.read_config(check.GATE / ".factory" / "config.env")["ISSUE_LINK"] == "required"


class FakeResponse:
    def __init__(self, body=b"{}"):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def recording_opener(seen, answer=b"{}"):
    def opener(request, timeout=None):
        seen.append((request, timeout))
        return FakeResponse(answer)
    return opener


def test_the_real_runner_needs_no_gh_program_and_sends_the_token_in_a_header(monkeypatch):
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("GITHUB_API_URL", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    seen = []
    gh = board.RealGh("tok-123", opener=recording_opener(seen, b'{"state": "open"}'))
    assert gh.api("repos/a/b/issues/1") == {"state": "open"}
    request, timeout = seen[0]
    assert request.full_url == "https://api.github.com/repos/a/b/issues/1"
    assert request.get_header("Authorization") == "Bearer tok-123"
    assert request.get_header("Accept") == "application/vnd.github+json"
    assert request.get_header("X-github-api-version") == "2022-11-28"
    assert timeout
    assert "tok-123" not in repr(gh) and "tok-123" not in str(gh)
    import os
    assert "GH_TOKEN" not in os.environ


def test_graphql_posts_to_the_graphql_address_and_the_base_url_can_be_set(monkeypatch):
    monkeypatch.setenv("GITHUB_API_URL", "https://ghe.example.org/api/v3/")
    seen = []
    gh = board.RealGh("tok", opener=recording_opener(seen))
    gh.graphql("query { x }", {"a": 1})
    request, _ = seen[0]
    assert request.full_url == "https://ghe.example.org/api/v3/graphql"
    assert request.get_method() == "POST"
    assert json.loads(request.data) == {"query": "query { x }", "variables": {"a": 1}}


def http_error(code):
    import urllib.error
    return urllib.error.HTTPError("https://x", code, "bad tok-123", {}, None)


def test_a_404_is_known_from_the_status_and_no_error_text_holds_the_token():
    def opener(request, timeout=None):
        raise http_error(404)
    with pytest.raises(board.GhError) as caught:
        board.RealGh("tok-123", opener=opener).api("repos/a/b/issues/1")
    assert caught.value.not_found and "tok-123" not in str(caught.value)

    def other(request, timeout=None):
        raise http_error(500)
    with pytest.raises(board.GhError) as caught:
        board.RealGh("tok-123", opener=other).api("repos/a/b/issues/1")
    assert not caught.value.not_found and "500" in str(caught.value)
    assert "tok-123" not in str(caught.value)


def test_a_long_run_of_spaces_after_a_keyword_is_read_at_once():
    import time
    start = time.monotonic()
    assert board.named_issues("main", "Closes" + " " * 50000 + "x", REPO) == []
    assert time.monotonic() - start < 1


def test_the_facts_file_defaults_to_the_shells_runner_temp(tmp_path, monkeypatch):
    path = tmp_path / "issue-facts.json"
    path.write_text(json.dumps({"pr": 1, "branch": "7-x", "author": "sam", "named": [7],
                                "open": [7], "not_issue": [], "closed": []}))
    monkeypatch.setenv("CI", "1")
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.delenv("ISSUE_FACTS", raising=False)
    results = check.run_full({"ISSUE_LINK": "required"}, (), tmp_path, "", tmp_path)
    assert results[2].step == "issue_link" and results[2].result == "pass"
    assert results[2].detail == ""


def test_the_workflow_does_not_use_the_hosts_temp_path_for_the_facts():
    text = (check.GATE / ".github" / "workflows" / "factory-check.yml").read_text()
    for line in text.splitlines():
        if "issue-facts" in line or "ISSUE_FACTS" in line:
            assert "runner.temp" not in line, line


def test_an_off_setting_runs_no_git_command(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("git was run")
    monkeypatch.setattr(check, "issue_link", refuse)
    results = check.run_full({}, (), tmp_path, "", tmp_path)
    assert [r.step for r in results][:3] == ["secret_scan", "progress", "issue_link"]
    assert results[2].result == "skipped"


@pytest.mark.parametrize("text", ["", "no number", "Closes #"])
def test_no_number_no_issue(text):
    assert board.named_issues("main", text, REPO) == []


def test_the_ci_job_s_own_facts_never_reach_a_test():
    # In CI the gate job sets RUNNER_TEMP and writes the real event's facts there; a test that
    # reads them sees the real pull request instead of none (found by the real run, P2-S54).
    assert "RUNNER_TEMP" not in os.environ and "ISSUE_FACTS" not in os.environ


@pytest.mark.parametrize(("value", "in_ci"), [("1", True), ("true", True), ("TRUE", True),
                                               ("0", False), ("false", False), ("", False)])
def test_ci_is_read_strictly_as_tools_reads_it(tmp_path, monkeypatch, value, in_ci):
    monkeypatch.setenv("CI", value)
    monkeypatch.setenv("EVENT", "pull_request")
    monkeypatch.delenv("ISSUE_FACTS", raising=False)
    seen = []
    monkeypatch.setattr(check, "issue_link", lambda path, root, ci: seen.append(ci) or
                        check.StepResult("issue_link", "pass", "", 0))
    check.run_full({"ISSUE_LINK": "required"}, (), tmp_path, "", tmp_path)
    assert seen == [in_ci]


def test_a_failure_says_how_many_named_issues_were_not_looked_at(tmp_path):
    path = facts_file(tmp_path, named=[1, 2, 3, 4, 5], open=[], closed=[1, 2, 3, 4, 5],
                      left_out=3)
    result = check.issue_link(path, tmp_path, True)
    assert result.result == "fail"
    assert "3 more named issues were not looked at; name at most 5" in result.detail
    old = facts_file(tmp_path, open=[], closed=[7])          # a file without the count
    assert "not looked at" not in check.issue_link(old, tmp_path, True).detail
