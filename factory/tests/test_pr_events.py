"""`make pr-events` and `make event`: events from the code host and from a person.

`gh` is a stand-in function. Nothing here reaches the network."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

import events
import pr_events
import readiness
from make_helpers import makefile_text
from test_makefile_values import ODD, expected, run

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def pull(number=7, branch="add-thing", created="2026-10-01T10:00:00Z", merged=None,
         author="ann", reviews=(), commits=None):
    return {"number": number, "headRefName": branch, "createdAt": created, "mergedAt": merged,
            "author": {"login": author},
            "reviews": [{"author": {"login": who}, "submittedAt": at} for who, at in reviews],
            "commits": commits}


def kinds(found):
    return [item[0] for item in found]


def test_an_open_pull_request_gives_pr_opened(tmp_path):
    found = pr_events.missing([pull()], [], tmp_path)
    assert kinds(found) == ["pr_opened"]
    kind, task, data, reason = found[0]
    assert task == "add-thing"
    assert data == {"pr": 7, "at": "2026-10-01T10:00:00Z", "by_agent": None}
    assert reason


def test_a_reviewed_pull_request_gives_two_and_a_merged_one_three(tmp_path):
    reviewed = pull(reviews=[("bob", "2026-10-02T10:00:00Z")])
    assert kinds(pr_events.missing([reviewed], [], tmp_path)) == ["pr_opened", "pr_first_review"]
    merged = pull(reviews=[("bob", "2026-10-02T10:00:00Z")], merged="2026-10-03T10:00:00Z")
    found = pr_events.missing([merged], [], tmp_path)
    assert kinds(found) == ["pr_opened", "pr_first_review", "pr_merged"]
    assert [item[2]["at"] for item in found] == [
        "2026-10-01T10:00:00Z", "2026-10-02T10:00:00Z", "2026-10-03T10:00:00Z"]


def test_the_first_review_is_the_earliest_one_that_is_not_by_the_author(tmp_path):
    reviews = [("ann", "2026-10-01T11:00:00Z"), ("bob", "2026-10-03T10:00:00Z"),
               ("cat", "2026-10-02T10:00:00Z")]
    found = pr_events.missing([pull(reviews=reviews)], [], tmp_path)
    assert found[1][2]["at"] == "2026-10-02T10:00:00Z"


def test_a_review_by_the_author_is_not_a_first_review(tmp_path):
    found = pr_events.missing([pull(reviews=[("ann", "2026-10-02T10:00:00Z")])], [], tmp_path)
    assert kinds(found) == ["pr_opened"]


def test_a_pull_request_merged_with_no_review_has_no_first_review(tmp_path):
    found = pr_events.missing([pull(merged="2026-10-03T10:00:00Z")], [], tmp_path)
    assert kinds(found) == ["pr_opened", "pr_merged"]


def test_what_is_in_the_log_is_not_added_again(tmp_path):
    seen = [{"event": "pr_opened", "data": {"pr": 7}}]
    merged = pull(merged="2026-10-03T10:00:00Z")
    assert kinds(pr_events.missing([merged], seen, tmp_path)) == ["pr_merged"]
    seen.append({"event": "pr_merged", "data": {"pr": 7}})
    assert pr_events.missing([merged], seen, tmp_path) == []
    # the same number with another kind, or another number, does not count
    assert kinds(pr_events.missing([pull(number=8)], seen, tmp_path)) == ["pr_opened"]


def test_the_task_is_the_branch_name_by_the_rule_of_validate(tmp_path):
    found = pr_events.missing([pull(branch="feat/add thing")], [], tmp_path)
    assert found[0][1] == "feat-add-thing"


# --- the real flow with a stand-in gh -------------------------------------------------------

def gh_for(pulls, commits=None):
    calls = []

    def gh(args):
        calls.append(args)
        if args[:2] == ["pr", "list"]:
            return 0, json.dumps([{k: v for k, v in p.items() if k != "commits"}
                                  for p in pulls])
        if args[:2] == ["pr", "view"]:
            if commits is None:
                return 1, "no answer"
            return 0, json.dumps({"commits": commits})
        return 1, "no answer"
    gh.calls = calls
    return gh


def tools(gh):
    return readiness.Tools(gh=gh, run_tests=lambda repo: None)


def commit(body):
    return {"messageHeadline": "x", "messageBody": body, "authors": [{"login": "ann"}]}


def run_main(root, gh, *extra):
    return pr_events.main(["--root", str(root), *extra], tools(gh))


def log_lines(root):
    found, _ = events.read_events(root / ".factory" / "log" / "events.jsonl")
    return found


@pytest.mark.parametrize("body, flag", [
    ("Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>", True),
    ("co-authored-by: codex <x@y.z>", True),
    ("Co-authored-by: Ann Lee <ann@example.org>", False),
    ("Thanks to Claude for the idea", False)])
def test_by_agent_is_true_with_an_ai_co_author_and_false_without(tmp_path, body, flag):
    code = run_main(tmp_path, gh_for([pull()], [commit("a"), commit(body)]))
    assert code == 0
    [line] = log_lines(tmp_path)
    assert line["data"]["by_agent"] is flag
    assert "reason" not in line or "by_agent" not in line["reason"]


def test_by_agent_is_null_with_a_reason_when_the_commits_cannot_be_read(tmp_path):
    assert run_main(tmp_path, gh_for([pull()], None)) == 0
    [line] = log_lines(tmp_path)
    assert line["data"]["by_agent"] is None
    assert "commits" in line["reason"]
    assert events.problems(line) == []


def test_it_runs_twice_and_the_second_adds_nothing(tmp_path, capsys):
    merged = pull(reviews=[("bob", "2026-10-02T10:00:00Z")], merged="2026-10-03T10:00:00Z")
    gh = gh_for([merged], [commit("x")])
    assert run_main(tmp_path, gh) == 0
    assert "added 1 pr_opened, 1 pr_first_review, 1 pr_merged" in capsys.readouterr().out
    before = (tmp_path / ".factory/log/events.jsonl").read_bytes()
    assert run_main(tmp_path, gh) == 0
    assert "added 0 pr_opened, 0 pr_first_review, 0 pr_merged" in capsys.readouterr().out
    assert (tmp_path / ".factory/log/events.jsonl").read_bytes() == before
    assert all(events.problems(line) == [] for line in log_lines(tmp_path))


def test_the_events_hold_no_text_of_the_pull_request(tmp_path):
    odd = pull(branch="secret title words", author="a-person")
    run_main(tmp_path, gh_for([odd], [commit("body text here")]))
    text = (tmp_path / ".factory/log/events.jsonl").read_text()
    assert "body text here" not in text and "a-person" not in text


@pytest.mark.parametrize("answer", [None, (1, "not logged in"), (0, "this is not json"),
                                    (0, '{"a": 1}')])
def test_without_an_answer_it_prints_one_line_and_adds_nothing(tmp_path, capsys, answer):
    assert run_main(tmp_path, lambda args: answer) == 0
    out = capsys.readouterr()
    assert len((out.out + out.err).strip().splitlines()) == 1
    assert log_lines(tmp_path) == []


def test_since_is_given_to_the_code_host_and_a_bad_date_is_refused(tmp_path, capsys):
    gh = gh_for([])
    assert run_main(tmp_path, gh, "--since", "2026-09-01") == 0
    assert any("created:>=2026-09-01" in " ".join(call) for call in gh.calls)
    assert run_main(tmp_path, gh, "--since", "yesterday; rm") == 2
    assert len(capsys.readouterr().err.strip().splitlines()) == 1


# --- events.py add ---------------------------------------------------------------------------

def add(root, *words, env=None):
    return events.main(["add", *words], root=root, environ=env or {"FACTORY_ACTOR": "person"},
                       gh=lambda args: None)


def test_a_late_event_is_a_new_last_line_and_the_old_lines_stay_the_same(tmp_path):
    log = tmp_path / ".factory/log/events.jsonl"
    log.parent.mkdir(parents=True)
    old = b"".join(json.dumps({"ts": f"2026-10-0{i}T10:00:00Z", "event": "run_finished",
                              "task_id": "t", "run_id": "r", "session_id": "s", "actor": "x",
                              "data": {"end_reason": "other", "gate": "pass", "prompts": 1}}
                              ).encode() + b"\n" for i in range(1, 4))
    log.write_bytes(old)
    assert add(tmp_path, "incident_linked", "--pr", "12", "--cause", "9") == 0
    now = log.read_bytes()
    assert now.startswith(old)
    [last] = now[len(old):].decode().splitlines()
    line = json.loads(last)
    assert line["event"] == "incident_linked" and line["actor"] == "person"
    assert line["data"] == {"pr": 12, "cause_pr": 9}
    assert events.problems(line) == []


def test_an_unknown_cause_is_null_with_the_reason(tmp_path):
    assert add(tmp_path, "incident_linked", "--pr", "12", "--cause", "unknown") == 0
    [line] = log_lines(tmp_path)
    assert line["data"] == {"pr": 12, "cause_pr": None}
    assert "unknown" in line["reason"]
    assert events.problems(line) == []


def test_reverted_has_only_the_pr(tmp_path):
    assert add(tmp_path, "reverted", "--pr", "5") == 0
    [line] = log_lines(tmp_path)
    assert line["data"] == {"pr": 5}


def test_the_actor_of_a_person_is_person_and_never_the_git_name(repo):
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Tung Thai"], check=True)
    assert events.main(["add", "reverted", "--pr", "5"], root=repo, environ={},
                       gh=lambda args: None) == 0
    [line] = log_lines(repo)
    assert line["actor"] == "person"
    assert "tung" not in (repo / ".factory/log/events.jsonl").read_text().lower()


@pytest.mark.parametrize("words", [
    ["pr_opened", "--pr", "5"],                   # another writer's kind
    ["nonsense", "--pr", "5"],
    ["reverted", "--pr", "five"],
    ["reverted", "--pr", "0"],
    ["reverted"],
    ["incident_linked", "--pr", "5"],             # no cause
    ["incident_linked", "--pr", "5", "--cause", "x"],
    ["reverted", "--pr", "5", "--cause", "3"]])
def test_a_wrong_call_prints_one_line_and_exits_2(tmp_path, capsys, words):
    assert add(tmp_path, *words) == 2
    out = capsys.readouterr()
    assert len((out.out + out.err).strip().splitlines()) == 1
    assert log_lines(tmp_path) == []


def test_it_runs_as_a_script(tmp_path):
    done = subprocess.run([sys.executable, str(SCRIPTS / "events.py"), "add", "reverted",
                           "--pr", "x"], capture_output=True, text=True, check=False,
                          cwd=tmp_path)
    assert done.returncode == 2


# --- the Makefile ----------------------------------------------------------------------------

@pytest.mark.parametrize("value", ODD)
def test_event_values_reach_the_script_as_they_are(tmp_path, value):
    words = run(tmp_path, "event", KIND=value, PR=value, CAUSE=value)
    assert words[words.index("--pr") + 1] == expected(value)
    assert words[words.index("--cause") + 1] == expected(value)
    assert words[-1] == expected(value)


@pytest.mark.parametrize("value", ODD)
def test_since_reaches_pr_events_as_it_is(tmp_path, value):
    words = run(tmp_path, "pr-events", SINCE=value)
    assert words[words.index("--since") + 1] == expected(value)


def test_no_values_no_options(tmp_path):
    assert "--since" not in run(tmp_path, "pr-events")
    assert "--cause" not in run(tmp_path, "event", KIND="reverted", PR="3")


def test_the_targets_are_phony():
    phony = next(line for line in makefile_text().splitlines()
                 if line.startswith(".PHONY"))
    assert "pr-events" in phony.split() and "event" in phony.split()
