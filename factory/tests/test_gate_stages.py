"""Two stages: the changed stage and the complete stage (plan 7d, Task 2; spec 07, section 9).

`check.sh --full` runs the changed stage: the parts a change touches. `--stage complete` runs
every part plus every global command that is set. COMPLETE_STAGE says when CI runs it.
"""
import json
import os
import re
import sys

import pytest

import check
import events
from gate_helpers import PASS, git, run_with_gate, settings
from test_gate_parts import EMPTY_GLOBALS, change, results, two_parts

NIGHTLY_LINE = ("stage: complete: not run on a pull request: COMPLETE_STAGE is nightly; "
                "factory-nightly runs it on main")
NO_PARTS_LINE = ("stage: complete: not run again: there are no GATE_PARTS, so the changed "
                 "stage ran every check")


def gate_run(capsys, repo, tmp_path, *args, **values):
    return run_with_gate(capsys, repo, settings(tmp_path, **values), repo, *args)


def complete(capsys, repo, tmp_path, **values):
    return gate_run(capsys, repo, tmp_path, "--full", "--stage", "complete", "--base", "main",
                    **values)


def check_lines(repo):
    log = repo / ".factory" / "log" / "events.jsonl"
    lines = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return [line["data"] for line in lines if line["event"] == "check_step"]


def test_complete_stage_runs_every_part(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    code, out, err = complete(capsys, tree, tmp_path, **two_parts())
    assert code == 0, err
    assert results(out)["test:a"] == results(out)["test:b"] == "pass"
    assert err.splitlines()[0].startswith("stage: complete; parts run: a, b; not run: none; ")


def test_complete_stage_counts_tracked_files_in_no_part(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    code, out, err = complete(capsys, tree, tmp_path, **two_parts(**EMPTY_GLOBALS))
    assert code == 0, err
    assert results(out)["lint"] == "not_run"
    tracked = git(tree, "ls-files").split()
    outside = [name for name in tracked if not name.startswith(("a/", "b/"))]
    assert {"c/w.go", "docs/x.md", "go.mod"} <= set(outside)
    assert err.splitlines()[0].endswith(f"outside every part: {len(outside)}")
    assert "docs/x.md" in err


def test_complete_stage_runs_set_global_commands(capsys, tree, tmp_path):
    marker = tmp_path / "marker"
    change(tree, "a/x.go")
    code, _, _ = complete(capsys, tree, tmp_path,
                          **two_parts(TEST_CMD=f"printf ran > {marker}"))
    assert code == 0
    assert marker.read_text() == "ran"


def test_default_full_is_the_changed_stage(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    _, out, err = gate_run(capsys, tree, tmp_path, "--full", "--base", "main", **two_parts())
    assert err.splitlines()[0].startswith("stage: changed; parts run: a; not run: b")
    assert results(out)["test:b"] == "not_run"


def test_changed_stage_can_be_named(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    _, out, _ = gate_run(capsys, tree, tmp_path, "--full", "--stage", "changed", "--base", "main",
                         **two_parts())
    assert results(out)["test:b"] == "not_run"


@pytest.mark.parametrize("mode", [["--commit"], ["--edit", "a.txt"]])
def test_stage_needs_full(capsys, repo, tmp_path, mode, machine):
    code, out, err = gate_run(capsys, repo, tmp_path, *mode, "--stage", "complete")
    assert code == 2
    assert out == ""
    assert "--stage" in err and "--full" in err


def test_nightly_on_a_pull_request_is_not_run(capsys, tree, tmp_path, monkeypatch):
    marker = tmp_path / "marker"
    monkeypatch.setenv("CI", "1")
    monkeypatch.setenv("EVENT", "pull_request")
    change(tree, "a/x.go")
    code, out, err = complete(capsys, tree, tmp_path, COMPLETE_STAGE="nightly",
                              **two_parts(PART_A_TEST_CMD=f"printf ran > {marker}"))
    assert code == 0
    assert not marker.exists()
    assert NIGHTLY_LINE in out + err
    assert check_lines(tree) == [{"mode": "full", "step": "complete_stage", "result": "not_run",
                                  "duration_ms": 0, "gate_id": check_lines(tree)[0]["gate_id"],
                                  "cpu_ms": 0, "stage": "complete"}]


def test_nightly_on_main_runs(capsys, tree, tmp_path, monkeypatch):
    monkeypatch.setenv("CI", "1")
    monkeypatch.setenv("EVENT", "schedule")
    change(tree, "a/x.go")
    code, out, err = complete(capsys, tree, tmp_path, COMPLETE_STAGE="nightly", **two_parts())
    assert code == 0, err
    assert results(out)["test:b"] == "pass"


def test_no_parts_in_ci_is_not_run_again(capsys, tree, tmp_path, monkeypatch):
    marker = tmp_path / "marker"
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("EVENT", "pull_request")
    code, out, err = complete(capsys, tree, tmp_path, TEST_CMD=f"printf ran > {marker}")
    assert code == 0
    assert not marker.exists()
    assert NO_PARTS_LINE in out + err
    assert [line["result"] for line in check_lines(tree)] == ["not_run"]


def test_outside_ci_complete_always_runs(capsys, tree, tmp_path):
    marker = tmp_path / "marker"
    code, _, _ = complete(capsys, tree, tmp_path, COMPLETE_STAGE="nightly",
                          TEST_CMD=f"printf ran > {marker}")
    assert code == 0
    assert marker.read_text() == "ran"


@pytest.mark.parametrize("value", ["weekly", "Nightly"])
def test_bad_complete_stage_stops(capsys, repo, tmp_path, value, machine):
    code, out, err = gate_run(capsys, repo, tmp_path, "--full", COMPLETE_STAGE=value)
    assert code == 2
    assert out == ""
    assert "COMPLETE_STAGE" in err and len(err.strip().splitlines()) == 1


def test_empty_complete_stage_is_before_merge():
    assert check.complete_due({"GATE_PARTS": "a", "COMPLETE_STAGE": ""},
                              {"CI": "1", "EVENT": "pull_request"}) is None


def test_a_scheduled_run_needs_no_issue(capsys, repo, tmp_path, monkeypatch):
    monkeypatch.setenv("CI", "1")
    monkeypatch.setenv("EVENT", "schedule")
    code, out, err = gate_run(capsys, repo, tmp_path, "--full", "--base", "",
                              ISSUE_LINK="required")
    assert code == 0, err
    assert results(out)["issue_link"] == "pass"


def test_step_summary_rows(capsys, tree, tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    change(tree, "a/x.go")
    gate_run(capsys, tree, tmp_path, "--full", "--base", "main", **two_parts())
    complete(capsys, tree, tmp_path, **two_parts(PART_B_TEST_CMD="false"))
    monkeypatch.setenv("CI", "1")
    monkeypatch.setenv("EVENT", "pull_request")
    complete(capsys, tree, tmp_path, COMPLETE_STAGE="nightly", **two_parts())
    lines = summary.read_text().splitlines()
    assert lines.count(check.SUMMARY_HEADER[0]) == 1
    rows = [line for line in lines if line.startswith("| ") and "---" not in line][1:]
    assert rows == ["| changed | pass | a | b |", "| complete | fail | a, b | none |",
                    "| complete | not run | none | a, b |"]


def test_step_summary_without_parts(tmp_path):
    summary = tmp_path / "summary.md"
    check.write_summary(summary, "changed", None, 0)
    assert summary.read_text().splitlines()[-1] == \
        "| changed | pass | every step (no GATE_PARTS) | none |"


def test_the_jobs_summary_and_event_never_reach_a_test():
    """The tests run inside CI's gate step, where both are set: a test that ran the gate
    would add made-up rows to the job's real summary."""
    assert "GITHUB_STEP_SUMMARY" not in os.environ
    assert "EVENT" not in os.environ


def test_no_summary_without_the_variable(capsys, repo, tmp_path, monkeypatch):
    summary = tmp_path / "job-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY")
    code, _, _ = gate_run(capsys, repo, tmp_path, "--full", "--base", "")
    assert code == 0
    assert not summary.exists()
    assert not list(tmp_path.glob("*.md"))


def test_commit_mode_has_no_stage_option_by_default(capsys, repo, tmp_path):
    (repo / "a.txt").write_text("staged\n")
    git(repo, "add", "a.txt")
    code, out, err = gate_run(capsys, repo, tmp_path, "--commit", LINT_CMD=PASS)
    assert code == 0
    assert "stage:" not in out + err
    code, _, err = gate_run(capsys, repo, tmp_path, "--commit", "--stage", "complete")
    assert code == 2 and "--stage goes with --full only" in err


# Busy for 0.3 s of CPU time, on one line (a setting holds one line).
BUSY = (f'{sys.executable} -c "import time; end = time.process_time() + 0.3; '
        'any(iter(lambda: time.process_time() >= end, True))"')


def test_cpu_time_is_recorded(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    code, _, err = gate_run(capsys, tree, tmp_path, "--full", "--base", "main",
                            **two_parts(PART_A_TEST_CMD=BUSY))
    assert code == 0, err
    lines = check_lines(tree)
    busy = [line for line in lines if line["step"] == "test:a"]
    assert busy and busy[0]["cpu_ms"] >= 150
    assert all(line["stage"] == "changed" and isinstance(line["cpu_ms"], int) for line in lines)
    log = tree / ".factory" / "log" / "events.jsonl"
    assert [found for line in log.read_text().splitlines()
            for found in events.problems(json.loads(line))] == []


@pytest.mark.parametrize("value, shared", [
    ("39345218402-1", True), ("a" * 40, True),
    ("", False), ("a" * 41, False), ("12 3", False), ("x;y", False), ("ä", False),
])
def test_gate_run_id_from_the_environment(value, shared):
    first = check.gate_run_id({"FACTORY_GATE_RUN": value})
    second = check.gate_run_id({"FACTORY_GATE_RUN": value})
    if shared:
        assert first == second == value
    else:
        assert re.fullmatch(r"[0-9a-f]{12}", first) and first != second


def test_both_stages_of_one_job_share_the_gate_id(capsys, tree, tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_GATE_RUN", "777-1")
    change(tree, "a/x.go")
    gate_run(capsys, tree, tmp_path, "--full", "--stage", "changed", "--base", "main",
             **two_parts())
    complete(capsys, tree, tmp_path, **two_parts())
    lines = check_lines(tree)
    assert {line["gate_id"] for line in lines} == {"777-1"}
    assert {line["stage"] for line in lines} == {"changed", "complete"}


def test_lint_of_one_file_records_cpu_time(capsys, tree, tmp_path):
    (tree / "busy.py").write_text("x = 1\n")
    code, _, _ = gate_run(capsys, tree, tmp_path, "--edit", "busy.py",
                          LINT_FILE_CMD=BUSY + " #", LINT_FILE_GLOB="*.py")
    assert code == 0
    [line] = [line for line in check_lines(tree) if line["mode"] == "edit"]
    assert line["cpu_ms"] >= 150
