"""Whose line it is: the task, run and session an event carries, and lines that must not be
lost or written twice (step P4-S4b, the fixes of the plan 4a review)."""
import json
import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import cc_hook
import pytest

import check
import cross_check
import events
import hook_core
import logs_archive
import pr_events
import readiness
import validate
from checker_output import CheckerResult
from gate_helpers import git

SOURCE = "local-0a1b2c3d"
needs_scanner = pytest.mark.skipif(shutil.which("gitleaks") is None,
                                   reason="gitleaks is not installed")


def log_of(root):
    return root / ".factory" / "log" / "events.jsonl"


def lines(root, kind=None):
    found, skipped = events.read_events(log_of(root))
    assert skipped == 0
    return [line for line in found if kind is None or line["event"] == kind]


def clean_env(**extra):
    base = {key: value for key, value in os.environ.items()
            if key != hook_core.CONTROL and not key.startswith(("FACTORY_", "CLAUDE_ENV"))}
    base.update(extra)
    return base


# --- I1 part a: a gate or a checker run outside the hooks takes the task from the branch -------

def test_validate_report_on_a_branch_writes_the_branch_as_the_task(repo, capsys):
    git(repo, "checkout", "-q", "-b", "feature-x")
    (repo / "a.txt").write_text("changed\n")
    config = {"BASE_REF": "main", "SPEC_DIR": "docs/specs"}
    validate.prepare(repo, config, "t1", None, "", lambda root: (2, "broken"), {})
    validate.prepare(repo, config, "t1", None, "", lambda root: (0, ""), {})
    validate.report(repo, "t1", {})
    capsys.readouterr()
    found = lines(repo, "validate_result")
    assert [line["task_id"] for line in found] == ["feature-x", "feature-x"]


def test_check_steps_on_a_branch_carry_the_branch_as_the_task(repo):
    git(repo, "checkout", "-q", "-b", "feature-x")
    check.write_events(repo, "full", [check.StepResult("lint", "pass", "", 3)], {})
    (line,) = lines(repo, "check_step")
    assert line["task_id"] == "feature-x"


def test_a_cross_check_line_on_a_branch_carries_the_branch_as_the_task(repo):
    git(repo, "checkout", "-q", "-b", "feature-x")
    result = CheckerResult("spec", "WARN", (), 1, "", True)
    cross_check.write_event(repo, "change", "codex", result, 2, {})
    (line,) = lines(repo, "cross_check_result")
    assert line["task_id"] == "feature-x"


def test_a_given_task_still_wins_over_the_branch(repo):
    git(repo, "checkout", "-q", "-b", "feature-x")
    check.write_events(repo, "full", [check.StepResult("lint", "pass", "", 3)],
                       {"FACTORY_TASK_ID": "42"})
    assert lines(repo, "check_step")[0]["task_id"] == "42"


# --- I1 part b: the start hook gives the run to the agent's later shell commands ---------------

def start(repo, home, extra):
    payload = {"session_id": "s1", "cwd": str(repo)}
    return cc_hook.main(["start"], json.dumps(payload),
                        clean_env(CLAUDE_PROJECT_DIR=str(repo), **extra), home)


def test_the_start_hook_writes_the_run_session_and_actor_to_the_tools_env_file(repo, tmp_path):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    env_file = tmp_path / "env-file"
    assert start(repo, home, {"CLAUDE_ENV_FILE": str(env_file)}) == 0
    run = lines(repo, "run_started")[0]["run_id"]
    assert env_file.read_text().splitlines() == [
        f"export FACTORY_RUN_ID={run}", "export FACTORY_SESSION_ID=s1",
        "export FACTORY_ACTOR=agent"]
    assert "FACTORY_TASK_ID" not in env_file.read_text()


def test_without_the_env_file_the_start_hook_writes_no_such_file(repo, tmp_path):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    before = set(tmp_path.rglob("*"))
    assert start(repo, home, {}) == 0
    made = {path for path in set(tmp_path.rglob("*")) - before
            if ".factory" not in path.parts}
    assert made == set()


def test_an_env_file_that_is_a_link_is_not_written_through(repo, tmp_path):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    target = tmp_path / "target"
    target.write_text("")
    link = tmp_path / "env-file"
    link.symlink_to(target)
    assert start(repo, home, {"CLAUDE_ENV_FILE": str(link)}) == 0
    assert target.read_text() == ""
    assert lines(repo, "run_started")


def test_with_agent_login_and_a_token_the_env_file_reads_the_token_but_never_holds_it(repo,
                                                                                      tmp_path):
    """Issue #340: the agent's later shell commands get its own GitHub login."""
    import agent_identity
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    agent_identity.save_token(home, "github_pat_FAKE000")
    config = repo / ".factory" / "config.env"
    config.parent.mkdir(exist_ok=True)
    with config.open("a") as out:
        out.write("\nAGENT_LOGIN=agent-bot\n")
    env_file = tmp_path / "env-file"
    assert start(repo, home, {"CLAUDE_ENV_FILE": str(env_file), "HOME": str(home)}) == 0
    text = env_file.read_text()
    assert "github_pat_FAKE000" not in text
    assert agent_identity.session_lines(repo, home) in text
    assert text.startswith("export FACTORY_RUN_ID=")


def test_with_agent_login_the_start_hook_tells_the_agent_where_to_point_the_person(
        repo, tmp_path, capsys):
    """Review I3: Claude Code shows a SessionStart hook's output to the agent."""
    import agent_identity
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    agent_identity.save_token(home, "github_pat_FAKE000")
    config = repo / ".factory" / "config.env"
    config.parent.mkdir(exist_ok=True)
    with config.open("a") as out:
        out.write("\nAGENT_LOGIN=agent-bot\n")
    capsys.readouterr()
    assert start(repo, home, {"CLAUDE_ENV_FILE": str(tmp_path / "env-file"),
                              "HOME": str(home)}) == 0
    out = capsys.readouterr().out
    assert "agent-bot" in out and "make doctor" in out and "github_pat_FAKE000" not in out


def test_without_agent_login_the_env_file_gets_no_token_lines(repo, tmp_path):
    import agent_identity
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    agent_identity.save_token(home, "github_pat_FAKE000")
    env_file = tmp_path / "env-file"
    assert start(repo, home, {"CLAUDE_ENV_FILE": str(env_file), "HOME": str(home)}) == 0
    assert "GH_TOKEN" not in env_file.read_text()


def test_an_env_file_without_a_last_newline_gets_its_lines_on_their_own(repo, tmp_path):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    env_file = tmp_path / "env-file"
    env_file.write_text("export OTHER=1")
    assert start(repo, home, {"CLAUDE_ENV_FILE": str(env_file)}) == 0
    assert env_file.read_text().splitlines()[:2] == [
        "export OTHER=1", f"export FACTORY_RUN_ID={lines(repo, 'run_started')[0]['run_id']}"]


def test_status_row_17_says_what_is_measured_and_what_is_not_yet():
    row = next(line for line in (Path(__file__).resolve().parents[2] / "docs" / "STATUS.md")
               .read_text().splitlines()
               if line.startswith("| 17 |"))
    assert "| Beta |" in row
    assert "archived" in row and "`make report`" in row
    assert "Not measured" in row and "Not yet" in row and "no data yet" in row


# --- I2 and M2: the task of a pull request is its own, never the caller's -----------------------

def no_gh(args):
    return None


def add(root, *words, environ=None, gh=no_gh):
    return events.main(["add", *words], root=root, environ=environ or {}, gh=gh)


def opened(pr, task):
    return {"ts": "2026-10-01T10:00:00Z", "event": "pr_opened", "task_id": task,
            "run_id": None, "session_id": None, "actor": "person",
            "data": {"pr": pr, "at": "2026-10-01T10:00:00Z", "by_agent": False},
            "reason": "not set by the caller: run_id, session_id"}


def write_log(root, *items):
    path = log_of(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as out:
        for item in items:
            out.write(json.dumps(item) + "\n")


def test_reverted_takes_the_task_of_the_pull_requests_own_pr_opened_line(repo):
    git(repo, "checkout", "-q", "-b", "feature-x")
    write_log(repo, opened(20, "fix-a"), opened(21, "other"))
    assert add(repo, "reverted", "--pr", "20") == 0
    line = lines(repo, "reverted")[0]
    assert (line["task_id"], line["run_id"]) == ("fix-a", None)


def test_the_callers_run_session_and_task_are_never_used(repo):
    git(repo, "checkout", "-q", "-b", "feature-x")
    write_log(repo, opened(20, "fix-a"))
    caller = {"FACTORY_RUN_ID": "abcdefabcdef", "FACTORY_SESSION_ID": "s9",
              "FACTORY_TASK_ID": "mine", "FACTORY_ACTOR": "agent"}
    assert add(repo, "reverted", "--pr", "20", environ=caller) == 0
    line = lines(repo, "reverted")[0]
    assert (line["task_id"], line["run_id"], line["session_id"]) == ("fix-a", None, None)
    assert line["actor"] == "agent"


def test_with_no_line_the_code_host_gives_the_branch_of_the_pull_request(repo):
    git(repo, "checkout", "-q", "-b", "feature-x")
    asked = []

    def gh(args):
        asked.append(args)
        return 0, json.dumps({"headRefName": "feat/fix b"})
    assert add(repo, "incident_linked", "--pr", "20", "--cause", "9", gh=gh) == 0
    assert asked == [["pr", "view", "20", "--json", "headRefName"]]
    assert lines(repo, "incident_linked")[0]["task_id"] == "feat-fix-b"


@pytest.mark.parametrize("answer", [None, (1, "no such pull request"), (0, "not json"),
                                    (0, '{"headRefName": ""}'), (0, '{"headRefName": "main"}'),
                                    (0, '{"headRefName": null}')])
def test_with_no_line_and_no_answer_the_task_is_null_with_the_reason(repo, answer):
    git(repo, "checkout", "-q", "-b", "feature-x")
    assert add(repo, "reverted", "--pr", "20", gh=lambda args: answer) == 0
    line = lines(repo, "reverted")[0]
    assert line["task_id"] is None
    assert "The task of pull request 20 is not known" in line["reason"]
    assert events.problems(line) == []


def test_a_pull_request_with_no_branch_has_no_task_and_says_why(repo):
    git(repo, "checkout", "-q", "-b", "feature-x")
    pull = {"number": 7, "headRefName": None, "createdAt": "2026-10-01T10:00:00Z",
            "author": {"login": "ann"}, "reviews": [], "commits": []}
    kind, task, data, reason = pr_events.missing([pull], [], repo)[0]
    assert task is None and "branch of pull request 7" in reason
    pull["headRefName"] = "main"
    assert pr_events.missing([pull], [], repo)[0][1] is None


def test_pr_events_writes_the_reason_of_a_null_task(repo):
    pull = {"number": 7, "createdAt": "2026-10-01T10:00:00Z", "author": {"login": "ann"},
            "reviews": []}

    def gh(args):
        if args[:2] == ["pr", "list"]:
            return 0, json.dumps([pull])
        return 0, json.dumps({"commits": []})
    pr_events.main(["--root", str(repo)], readiness.Tools(gh=gh, run_tests=lambda r: None), {})
    (line,) = lines(repo, "pr_opened")
    assert line["task_id"] is None and "branch of pull request 7" in line["reason"]


# --- I3: a pull request whose lines left the local log for the archive is not added again ------

def gh_for(pulls):
    def gh(args):
        if args[:2] == ["pr", "list"]:
            return 0, json.dumps(pulls)
        return 0, json.dumps({"commits": []})
    return readiness.Tools(gh=gh, run_tests=lambda r: None)


PULL = {"number": 5, "headRefName": "add-thing", "createdAt": "2026-08-01T10:00:00Z",
        "mergedAt": None, "author": {"login": "ann"}, "reviews": []}


def test_a_pr_line_only_in_an_archive_week_is_not_added_again(repo, tmp_path, monkeypatch,
                                                              capsys):
    folder = tmp_path / "archive"
    (folder / "2026-W31").mkdir(parents=True)
    (folder / "2026-W31" / f"{SOURCE}.jsonl").write_text(json.dumps(opened(5, "add-thing")) + "\n")
    monkeypatch.setenv("LOG_ARCHIVE_DIR", str(folder))
    assert pr_events.main(["--root", str(repo)], gh_for([PULL]), {}) == 0
    assert "added 0 pr_opened" in capsys.readouterr().out
    assert lines(repo) == []


def test_an_archive_folder_that_cannot_be_read_falls_back_to_the_local_log(
        repo, tmp_path, monkeypatch, capsys):
    folder = tmp_path / "archive"
    folder.mkdir()
    monkeypatch.setenv("LOG_ARCHIVE_DIR", str(folder))
    real = type(folder).iterdir

    def refused(self):
        if self == folder:
            raise PermissionError(13, "Permission denied")
        return real(self)
    monkeypatch.setattr(type(folder), "iterdir", refused)
    assert pr_events.main(["--root", str(repo)], gh_for([PULL]), {}) == 0
    assert "added 1 pr_opened" in capsys.readouterr().out


def test_the_archive_folder_may_come_from_the_config_file(repo, tmp_path, monkeypatch, capsys):
    folder = repo / "kept"
    (folder / "2026-W31").mkdir(parents=True)
    (folder / "2026-W31" / "ci-12.jsonl").write_text(json.dumps(opened(5, "add-thing")) + "\n")
    monkeypatch.delenv("LOG_ARCHIVE_DIR", raising=False)
    (repo / ".factory").mkdir(exist_ok=True)
    (repo / ".factory" / "config.env").write_text("LOG_ARCHIVE_DIR=kept\n")
    assert pr_events.main(["--root", str(repo)], gh_for([PULL]), {}) == 0
    assert "added 0 pr_opened" in capsys.readouterr().out


@needs_scanner
def test_a_pull_request_trimmed_then_archived_is_not_added_twice(repo, tmp_path, monkeypatch,
                                                                 capsys):
    now = datetime(2026, 10, 14, 12, 0, 0, tzinfo=UTC)
    old = (now - timedelta(days=40)).strftime("%Y-%m-%dT%H:%M:%SZ")
    write_log(repo, {**opened(5, "add-thing"), "ts": old})
    folder = tmp_path / "archive"
    folder.mkdir()
    report = logs_archive.archive(repo, folder, SOURCE, now, 30, "gitleaks")
    assert report.trimmed == 1 and lines(repo) == []
    monkeypatch.setenv("LOG_ARCHIVE_DIR", str(folder))
    assert pr_events.main(["--root", str(repo)], gh_for([PULL]), {}) == 0
    assert "added 0 pr_opened" in capsys.readouterr().out
    assert lines(repo) == []


# --- minors -------------------------------------------------------------------------------------

def test_any_error_in_the_writer_is_swallowed(tmp_path, monkeypatch):
    def broken(*args):
        raise RuntimeError("boom")
    monkeypatch.setattr(events, "_write", broken)
    events.write_event(tmp_path, "check_step", {}, {})


def test_a_run_finished_reason_of_two_parts_survives_the_archive(repo, tmp_path):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    payload = {"session_id": "s1", "cwd": str(repo), "reason": "not a label; at all"}
    cc_hook.main(["end"], json.dumps(payload), clean_env(CLAUDE_PROJECT_DIR=str(repo)), home)
    (line,) = lines(repo, "run_finished")
    cleaned = logs_archive.clean(line)
    assert cleaned is not None
    assert cleaned["reason"] == line["reason"]
    assert "end reason" in cleaned["reason"] and "No full gate" in cleaned["reason"]


def test_a_line_added_while_the_log_is_renamed_is_kept(tmp_path, monkeypatch):
    log = log_of(tmp_path)
    log.parent.mkdir(parents=True)
    raw = b'{"old": 1}\n{"young": 2}\n'
    log.write_bytes(raw)
    real = os.replace

    def late_writer(source, target):
        # A hook opened the log just before the rename and writes just after it.
        fd = os.open(target, os.O_WRONLY | os.O_APPEND)
        real(source, target)
        os.write(fd, b'{"late": 3}\n')
        os.close(fd)
    monkeypatch.setattr(logs_archive.os, "replace", late_writer)
    logs_archive._trim(log, raw, [b'{"young": 2}\n'])
    assert log.read_bytes() == b'{"young": 2}\n{"late": 3}\n'
