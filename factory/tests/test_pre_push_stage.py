"""The pre-push hook runs a fast stage; the full check runs in CI (issue #400).

PRE_PUSH_STAGE=fast (also when empty or missing): secret scan, progress, issue link, lint, type
check and the tests the change affects. PRE_PUSH_STAGE=full: the full check, as before. `make
check` (--full) never reads the setting."""
import io
import re

import pytest

import check
from gate_helpers import FAIL, PASS, git, run_with_gate, settings

ZERO = "0" * 40
LINE = re.compile(r"^(pass|fail|skipped|not run)\s+(\S+)")


@pytest.fixture
def work(tree):
    (tree / "a" / "x.go").write_text("// changed\n")
    git(tree, "add", "-A")
    git(tree, "commit", "-q", "-m", "Change", "-m", "Step: P1-S1")
    return tree


def steps(out):
    found = {}
    for line in out.splitlines():
        match = LINE.match(line)
        if match:
            found[match.group(2)] = match.group(1)
    return found


def push(capsys, monkeypatch, repo, tmp_path, local=None, **values):
    sha = git(repo, "rev-parse", "HEAD").strip()
    monkeypatch.setattr("sys.stdin", io.StringIO(
        f"refs/heads/feature {sha} refs/heads/feature {ZERO}\n"))
    values.setdefault("TEST_CMD", f"touch {tmp_path / 'tests-ran'}")
    config = settings(tmp_path, **values)
    if local is not None:
        (tmp_path / "local.env").write_text(local)
    code, out, err = run_with_gate(capsys, repo, config, repo, "--pre-push", "--base", "main")
    return code, out, err


@pytest.mark.parametrize("value", [None, "", "fast"])
def test_the_fast_stage_is_the_default(capsys, monkeypatch, work, tmp_path, value):
    code, out, err = push(capsys, monkeypatch, work, tmp_path, PRE_PUSH_STAGE=value)
    assert code == 0
    found = steps(out)
    assert {"secret_scan", "progress", "issue_link", "lint", "typecheck"} <= set(found)
    assert found["lint"] == "pass" and found["typecheck"] == "pass"
    assert found["test"] == "not run"
    assert "dep_audit" not in found and "spec_ids" not in found
    assert not (tmp_path / "tests-ran").exists()
    last = (out + err).strip().splitlines()[-1]
    assert "the full check runs in CI" in last and "`make check`" in last


def test_the_full_stage_runs_the_full_check(capsys, monkeypatch, work, tmp_path):
    code, out, err = push(capsys, monkeypatch, work, tmp_path, PRE_PUSH_STAGE="full")
    assert code == 0
    found = steps(out)
    assert found["test"] == "pass" and found["dep_audit"] == "pass"
    assert (tmp_path / "tests-ran").exists()
    assert "runs in CI" not in out + err


def test_an_unknown_value_stops_the_gate(capsys, monkeypatch, work, tmp_path):
    code, out, err = push(capsys, monkeypatch, work, tmp_path, PRE_PUSH_STAGE="quick")
    assert code == 2
    assert "PRE_PUSH_STAGE is 'quick'; it must be fast or full" in err
    assert not (tmp_path / "tests-ran").exists()


def test_the_local_file_wins(capsys, monkeypatch, work, tmp_path):
    code, out, _ = push(capsys, monkeypatch, work, tmp_path, local="PRE_PUSH_STAGE=full\n",
                        PRE_PUSH_STAGE="fast")
    assert code == 0 and (tmp_path / "tests-ran").exists()


def test_make_check_never_reads_the_setting(capsys, work, tmp_path):
    config = settings(tmp_path, PRE_PUSH_STAGE="fast", TEST_CMD=f"touch {tmp_path / 'ran'}")
    code, out, _ = run_with_gate(capsys, work, config, work, "--full", "--base", "main")
    assert code == 0 and (tmp_path / "ran").exists()
    assert steps(out)["dep_audit"] == "pass"


def test_the_fast_stage_fails_on_a_lint_error(capsys, monkeypatch, work, tmp_path):
    code, out, err = push(capsys, monkeypatch, work, tmp_path, LINT_CMD=FAIL)
    assert code == 2
    assert steps(out)["lint"] == "fail"
    assert "broken-thing" in err
    assert "the full check runs in CI" in (out + err).strip().splitlines()[-1]


def parts(**more):
    values = {"GATE_PARTS": "a b", "PART_A_PATHS": "a", "PART_B_PATHS": "b/",
              "PART_A_LINT_CMD": PASS, "PART_A_TYPECHECK_CMD": PASS, "PART_A_TEST_CMD": PASS,
              "PART_B_LINT_CMD": PASS, "PART_B_TYPECHECK_CMD": PASS, "PART_B_TEST_CMD": PASS,
              "LINT_CMD": "", "TYPECHECK_CMD": "", "TEST_CMD": ""}
    values.update(more)
    return values


def test_the_fast_stage_fails_on_a_failing_affected_test(capsys, monkeypatch, work, tmp_path):
    code, out, err = push(capsys, monkeypatch, work, tmp_path, **parts(PART_A_TEST_CMD=FAIL))
    assert code == 2
    assert steps(out)["test:a"] == "fail"
    assert steps(out)["test:b"] == "not run"


def test_the_fast_stage_leaves_out_the_tests_of_parts_not_touched(capsys, monkeypatch, work,
                                                                  tmp_path):
    code, out, _ = push(capsys, monkeypatch, work, tmp_path, **parts(PART_B_TEST_CMD=FAIL))
    assert code == 0
    assert steps(out)["test:a"] == "pass" and steps(out)["test:b"] == "not run"


def test_the_fast_stage_writes_its_own_mode_in_the_log(capsys, monkeypatch, work, tmp_path):
    import json
    push(capsys, monkeypatch, work, tmp_path)
    log = work / ".factory" / "log" / "events.jsonl"
    modes = {json.loads(line)["data"]["mode"] for line in log.read_text().splitlines()
             if json.loads(line).get("event") == "check_step"}
    assert modes == {"fast"}


def test_the_hook_file_says_what_it_runs():
    text = (check.GATE / ".githooks" / "pre-push").read_text(encoding="utf-8")
    assert "PRE_PUSH_STAGE" in text and 'check.sh --pre-push --url "$2"' in text


def test_the_fast_stage_fails_on_a_type_error(capsys, monkeypatch, work, tmp_path):
    code, out, err = push(capsys, monkeypatch, work, tmp_path, TYPECHECK_CMD=FAIL)
    assert code == 2 and steps(out)["typecheck"] == "fail"
    assert "the full check runs in CI" in (out + err).strip().splitlines()[-1]


def test_the_fast_stage_fails_on_a_secret(capsys, monkeypatch, tree, tmp_path):
    from gate_helpers import fake_key
    (tree / "a" / "leak.txt").write_text(f"aws_access_key_id = {fake_key()}\n")
    git(tree, "add", "-A")
    git(tree, "commit", "-q", "-m", "Leak", "-m", "Step: P1-S1")
    code, out, err = push(capsys, monkeypatch, tree, tmp_path, SECRET_SCAN_CMD="gitleaks",
                          REQUIRED_STEPS="lint typecheck test secret_scan dep_audit")
    assert code == 2 and steps(out)["secret_scan"] == "fail"
    assert fake_key() not in out + err
