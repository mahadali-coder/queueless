import json

import check
import pass_stamp
from gate_helpers import FAIL, run, settings


def test_full_passes_when_every_step_passes(capsys, repo, tmp_path, machine):
    code, out, err = run(capsys, repo, settings(tmp_path), "--full")
    assert code == 0
    assert err == ""
    # #422: on a person's machine, and in what set-up starts, the pass keeps its stamp, quietly;
    # CI keeps none.
    assert pass_stamp.path(repo).is_file() == (machine != "ci")
    for step in ("lint", "typecheck", "test", "dep_audit"):
        assert f"pass     {step} (" in out


def test_a_required_step_with_no_command_fails(capsys, repo, tmp_path):
    code, _, err = run(capsys, repo, settings(tmp_path, TEST_CMD=""), "--full")
    assert code == 2
    assert "TEST_CMD is empty" in err


def test_a_step_that_is_not_required_may_be_empty(capsys, repo, tmp_path):
    config = settings(tmp_path, DEP_AUDIT_CMD="", REQUIRED_STEPS="lint typecheck test")
    code, out, _ = run(capsys, repo, config, "--full")
    assert code == 0
    assert "skipped  dep_audit (" in out


def test_a_failing_command_fails_and_shows_its_output(capsys, repo, tmp_path):
    code, out, err = run(capsys, repo, settings(tmp_path, LINT_CMD=FAIL), "--full")
    assert code == 2
    assert "fail     lint (" in out
    assert "broken-thing" in err


def test_a_missing_tool_fails(capsys, repo, tmp_path):
    config = settings(tmp_path, TEST_CMD="no-such-tool-xyz --run")
    code, _, err = run(capsys, repo, config, "--full")
    assert code == 2
    assert "no-such-tool-xyz" in err


def test_every_step_runs_even_after_a_failure(capsys, repo, tmp_path):
    config = settings(tmp_path, LINT_CMD=FAIL, TEST_CMD=FAIL)
    _, out, _ = run(capsys, repo, config, "--full")
    assert "fail     lint (" in out
    assert "fail     test (" in out
    assert "pass     typecheck (" in out


def test_an_unknown_required_step_is_a_config_error(capsys, repo, tmp_path):
    config = settings(tmp_path, REQUIRED_STEPS="lint tests")
    code, _, err = run(capsys, repo, config, "--full")
    assert code == 2
    assert "unknown step" in err
    assert "tests" in err


def test_all_five_steps_are_required_when_the_setting_is_missing():
    assert check.required_steps({}) == check.STEPS


def test_a_setting_keeps_a_quote_that_ends_a_command(tmp_path):
    path = tmp_path / "config.env"
    path.write_text("A=sh -c 'exit 1'\nB=\"quoted value\"\n")
    assert check.read_config(path) == {"A": "sh -c 'exit 1'", "B": "quoted value"}


def test_the_reason_is_cut_to_50_lines(capsys, repo, tmp_path):
    config = settings(tmp_path, LINT_CMD="sh -c 'seq 1 200; exit 1'")
    _, _, err = run(capsys, repo, config, "--full")
    assert len(err.splitlines()) == 51
    # 203 lines (name, command, 200 numbers, exit); 50 shown: name, command, the cut line and
    # the last 47. So 154 are left out, and the footer counts exactly those.
    assert err.splitlines()[2] == "... 154 line(s) cut here"
    assert err.splitlines()[-1] == ("... 154 line(s) not shown. Run the `$` command of lint "
                                    "to see all.")


# Issue #89: a test tool prints its progress first and the reason last (pytest -q: rows of
# dots, then the failing test). Cutting the end off left only the step name and the command.

def test_a_long_failure_shows_its_command_and_its_end(capsys, repo, tmp_path):
    noisy = "sh -c 'seq 1 200; echo FAILED tests/test_a.py::test_b; exit 1'"
    code, _, err = run(capsys, repo, settings(tmp_path, TEST_CMD=noisy), "--full")
    lines = err.splitlines()
    assert code == 2 and len(lines) <= 51
    assert lines[0] == "== test failed =="
    assert lines[1] == f"$ {noisy}"
    assert "FAILED tests/test_a.py::test_b" in lines
    assert "(exit 1)" in lines
    assert "line(s) not shown" in lines[-1]


def test_each_long_failure_keeps_its_own_end(capsys, repo, tmp_path):
    lint = "sh -c 'seq 1 200; echo lint-reason; exit 1'"
    test = "sh -c 'seq 1 200; echo test-reason; exit 1'"
    _, _, err = run(capsys, repo, settings(tmp_path, LINT_CMD=lint, TEST_CMD=test), "--full")
    lines = err.splitlines()
    assert len(lines) <= 51
    for name in ("lint", "test"):
        assert f"== {name} failed ==" in lines
        assert f"{name}-reason" in lines


def test_a_short_failure_gives_its_unused_room_to_a_long_one(capsys, repo, tmp_path):
    test = "sh -c 'seq 1 200; exit 1'"
    _, _, err = run(capsys, repo, settings(tmp_path, LINT_CMD=FAIL, TEST_CMD=test), "--full")
    lines = err.splitlines()
    # lint needs its 4 lines (name, command, broken-thing, exit); test gets the other 46:
    # name, command, the cut line and its last 43 of 203, so 158 are left out.
    assert lines[:4] == ["== lint failed ==", f"$ {FAIL}", "broken-thing", "(exit 1)"]
    assert len(lines) == 51 and "... 158 line(s) cut here" in lines
    assert lines[-1] == "... 158 line(s) not shown. Run the `$` command of test to see all."


def fake_scanner(tmp_path, findings):
    """A stand-in for gitleaks -v: each finding is a group of lines, then the count."""
    script = tmp_path / "scanner.sh"
    groups = "".join(f"echo 'Finding: key{i} = REDACTED'\necho 'Secret: REDACTED'\n"
                     f"echo 'RuleID: aws-access-token'\necho 'Entropy: 4.1'\n"
                     f"echo 'File: a.py'\necho 'Line: {i}'\necho 'Fingerprint: a.py:x:{i}'\n"
                     "echo\n" for i in range(1, findings + 1))
    script.write_text(f"#!/bin/sh\n{groups}echo 'WRN leaks found: {findings}'\nexit 1\n")
    script.chmod(0o755)
    return str(script)


def test_a_long_secret_scan_keeps_where_each_finding_is(capsys, repo, tmp_path):
    config = settings(tmp_path, SECRET_SCAN_CMD=fake_scanner(tmp_path, 12))
    code, _, err = run(capsys, repo, config, "--full")
    lines = err.splitlines()
    assert code == 2 and len(lines) <= 51
    assert lines[0] == "== secret_scan failed =="
    # The scan runs twice (the files, then the history): each finding of both runs is kept.
    for number in range(1, 13):
        assert lines.count(f"a.py:{number} aws-access-token") == 2
    assert lines.count("WRN leaks found: 12") == 2
    assert lines[-1].startswith("... ") and "Run the `$` command" not in lines[-1]
    assert "secret_scan: no command of its own" in lines[-1] and "`make check`" in lines[-1]


def test_a_very_long_line_is_cut_to_its_width(capsys, repo, tmp_path):
    config = settings(tmp_path, LINT_CMD="sh -c 'printf \"%01000d\\n\" 0; exit 1'")
    _, _, err = run(capsys, repo, config, "--full")
    long = [line for line in err.splitlines() if line.startswith("0000")]
    assert long == ["0" * check.LINE_WIDTH + " … (700 chars cut)"]


def test_every_failed_step_shows_at_least_its_fewest_lines():
    blocks = [check.Block(f"s{n}", [f"== s{n} failed ==", *map(str, range(20))])
              for n in range(12)]
    shown = check.shown_lines(blocks, ["note"])
    assert len(shown.lines) == 12 * check.FEWEST_LINES
    for n in range(12):
        assert f"== s{n} failed ==" in shown.lines
    # Each block keeps its name, the cut line and its last 4: 16 of its 21 lines are left
    # out, and the note of a passing step does not fit.
    assert shown.left_out == 12 * 16 + 1 and shown.notes_left_out == 1
    assert "1 note(s) of passing steps did not fit." in check.footer(shown, artifact=False)


def test_notes_of_passing_steps_that_do_not_fit_are_counted():
    blocks = [check.Block("test", ["== test failed ==", "$ t", *map(str, range(100))])]
    shown = check.shown_lines(blocks, ["warning: a"])
    assert len(shown.lines) == check.MAX_LINES and shown.lines[-1] == "99"
    assert shown.left_out == 100 - 47 + 1 and shown.notes_left_out == 1


def test_one_event_per_step_and_no_command_output_in_the_log(capsys, repo, tmp_path):
    run(capsys, repo, settings(tmp_path, LINT_CMD=FAIL), "--full")
    log = repo / ".factory" / "log" / "events.jsonl"
    events = [json.loads(line) for line in log.read_text().splitlines()]
    by_step = {event["data"]["step"]: event for event in events}
    assert by_step["lint"]["data"]["result"] == "fail"
    assert by_step["test"]["data"]["result"] == "pass"
    for event in events:
        assert event["event"] == "check_step"
        assert set(event["data"]) == {"mode", "step", "result", "duration_ms", "gate_id",
                                      "cpu_ms", "stage"}
        assert event["task_id"] is None
        assert "task_id" in event["reason"]
        assert event["ts"].endswith("Z")
    assert "broken-thing" not in log.read_text()


def test_a_passing_step_shows_its_warnings_and_nothing_else(capsys, repo, tmp_path):
    noisy = "echo 'some output'; echo 'warning: backend/a.py is long' >&2"
    code, out, err = run(capsys, repo, settings(tmp_path, LINT_CMD=noisy), "--full")
    assert code == 0 and "pass     lint (" in out
    assert err == "warning: backend/a.py is long\n"


# Issue #33: in CI nobody can run a failed step's own command, so its whole output goes to a
# file that the workflow keeps as the artifact `gate-output`. Locally nothing changes.

def test_in_ci_a_failed_gate_writes_its_whole_output_and_names_the_artifact(
        capsys, repo, tmp_path, monkeypatch):
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("FACTORY_GATE_OUTPUT", "yes")
    monkeypatch.setenv("RUNNER_TEMP", str(temp))
    config = settings(tmp_path, LINT_CMD="sh -c 'seq 1 200; exit 1'")
    code, _, err = run(capsys, repo, config, "--full")
    assert code == 2
    assert len(err.splitlines()) == 51
    assert "artifact `gate-output`" in err.splitlines()[-1]
    whole = (temp / check.GATE_OUTPUT_FILE).read_text().splitlines()
    assert whole[0] == "== lint failed ==" and "200" in whole and len(whole) >= 201


def test_in_ci_a_short_failure_is_kept_too(capsys, repo, tmp_path, monkeypatch):
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("FACTORY_GATE_OUTPUT", "yes")
    monkeypatch.setenv("RUNNER_TEMP", str(temp))
    code, _, err = run(capsys, repo, settings(tmp_path, LINT_CMD=FAIL), "--full")
    assert code == 2 and "not shown" not in err
    assert "broken-thing" in (temp / check.GATE_OUTPUT_FILE).read_text()


def test_in_ci_a_passing_gate_writes_no_output_file(capsys, repo, tmp_path, monkeypatch):
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("FACTORY_GATE_OUTPUT", "yes")
    monkeypatch.setenv("RUNNER_TEMP", str(temp))
    code, _, _ = run(capsys, repo, settings(tmp_path), "--full")
    assert code == 0 and not (temp / check.GATE_OUTPUT_FILE).exists()


def test_locally_a_failed_gate_writes_no_file_and_says_what_it_said(capsys, repo, tmp_path,
                                                                    monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))      # alone it does not count
    _, _, err = run(capsys, repo, settings(tmp_path, LINT_CMD="sh -c 'seq 1 200; exit 1'"),
                    "--full")
    assert err.splitlines()[-1].endswith("Run the `$` command of lint to see all.")
    assert not (tmp_path / check.GATE_OUTPUT_FILE).exists()


def test_in_ci_without_the_workflows_opt_in_nothing_is_written_or_named(
        capsys, repo, tmp_path, monkeypatch):
    # Only a workflow that uploads the file sets FACTORY_GATE_OUTPUT (nightly, setup-check and
    # installed projects do not): a run that keeps no artifact must not name one.
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.delenv("FACTORY_GATE_OUTPUT", raising=False)
    monkeypatch.setenv("RUNNER_TEMP", str(temp))
    _, _, err = run(capsys, repo, settings(tmp_path, LINT_CMD="sh -c 'seq 1 200; exit 1'"),
                    "--full")
    assert err.splitlines()[-1].endswith("Run the `$` command of lint to see all.")
    assert not (temp / check.GATE_OUTPUT_FILE).exists()


def test_in_ci_a_file_that_cannot_be_written_does_not_end_the_gate_with_a_traceback(
        capsys, repo, tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("FACTORY_GATE_OUTPUT", "yes")
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path / "missing"))
    code, _, err = run(capsys, repo, settings(tmp_path, LINT_CMD="sh -c 'seq 1 200; exit 1'"),
                       "--full")
    assert code == 2 and len(err.splitlines()) == 51
    assert err.splitlines()[0] == "== lint failed =="
    assert err.splitlines()[-1].endswith("Run the `$` command of lint to see all.")


def test_in_ci_a_link_planted_at_the_file_is_not_followed(capsys, repo, tmp_path, monkeypatch):
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    target = tmp_path / "secret.txt"
    target.write_text("keep")
    (temp / check.GATE_OUTPUT_FILE).symlink_to(target)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("FACTORY_GATE_OUTPUT", "yes")
    monkeypatch.setenv("RUNNER_TEMP", str(temp))
    code, _, _ = run(capsys, repo, settings(tmp_path, LINT_CMD=FAIL), "--full")
    written = temp / check.GATE_OUTPUT_FILE
    assert code == 2 and not written.is_symlink()
    assert "broken-thing" in written.read_text() and target.read_text() == "keep"
