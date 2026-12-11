"""The quick check (issue #331): what the stop hook runs. Lint, type check and the secret scan,
on what changed since a base (the session's start) and in the working tree."""
import json
from pathlib import Path

import cc_hook

import hook_core
import stop_loop
from gate_helpers import FAIL, fake_key, git, run, settings

ROOT = Path(__file__).resolve().parents[2]
SCAN = {"SECRET_SCAN_CMD": "gitleaks",
        "REQUIRED_STEPS": "lint typecheck test secret_scan dep_audit"}


def leak(path):
    path.write_text(f"aws_access_key_id = {fake_key()}\n")


def head(repo):
    return git(repo, "rev-parse", "HEAD").strip()


def test_quick_runs_lint_type_check_and_the_secret_scan_only(capsys, repo, tmp_path):
    config = settings(tmp_path, TEST_CMD=FAIL, DEP_AUDIT_CMD=FAIL, **SCAN)
    code, out, _ = run(capsys, repo, config, "--quick", "--base", head(repo))
    assert code == 0
    assert [line.split()[1] for line in out.splitlines()] == ["lint", "typecheck", "secret_scan"]


def test_quick_fails_on_a_failing_lint(capsys, repo, tmp_path):
    code, out, _ = run(capsys, repo, settings(tmp_path, LINT_CMD=FAIL), "--quick", "--base", "")
    assert code == 2
    assert "fail     lint (" in out


def test_quick_finds_a_secret_in_a_file_that_is_not_added_yet(capsys, repo, tmp_path):
    start = head(repo)
    leak(repo / "new.txt")
    code, _, err = run(capsys, repo, settings(tmp_path, **SCAN), "--quick", "--base", start)
    assert code == 2
    assert "aws-access-token" in err and fake_key() not in err


def test_quick_finds_a_secret_in_a_tracked_file_changed_on_disk(capsys, repo, tmp_path):
    start = head(repo)
    leak(repo / "a.txt")
    code, _, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--quick", "--base", start)
    assert code == 2


def test_quick_finds_a_secret_committed_since_the_base(capsys, repo, tmp_path):
    start = head(repo)
    leak(repo / "c.txt")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "c", "-m", "Step: P1-S1")
    code, _, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--quick", "--base", start)
    assert code == 2


def test_quick_does_not_read_a_file_that_did_not_change_since_the_base(capsys, repo, tmp_path):
    leak(repo / "old.txt")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "old", "-m", "Step: P1-S1")
    start = head(repo)
    (repo / "a.txt").write_text("changed\n")
    code, out, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--quick", "--base", start)
    assert code == 0
    assert "pass     secret_scan (" in out


def test_quick_with_no_base_reads_every_file(capsys, repo, tmp_path):
    leak(repo / "old.txt")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "old", "-m", "Step: P1-S1")
    code, _, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--quick", "--base", "")
    assert code == 2


def test_quick_never_reads_ignored_files_or_a_gitleaksignore(capsys, repo, tmp_path):
    start = head(repo)
    leak(repo / ".env")
    code, _, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--quick", "--base", start)
    assert code == 0
    leak(repo / "d.txt")
    (repo / ".gitleaksignore").write_text("d.txt:aws-access-token:1\n")
    code, _, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--quick", "--base", start)
    assert code == 2


def test_quick_logs_its_own_mode(capsys, repo, tmp_path):
    run(capsys, repo, settings(tmp_path), "--quick", "--base", "")
    found = [json.loads(line) for line in
             (repo / ".factory" / "log" / "events.jsonl").read_text().splitlines()]
    assert {line["data"]["mode"] for line in found if line["event"] == "check_step"} == {"quick"}


def fake_check(tmp_path, code=0):
    folder = tmp_path / "scripts"
    folder.mkdir()
    script = folder / "check.sh"
    script.write_text(f'#!/bin/sh\nfor a; do printf "[%s]" "$a"; done >&2\nexit {code}\n')
    script.chmod(0o755)
    return folder


def test_the_stop_gate_runs_the_quick_check_from_the_session_start(repo, tmp_path):
    stop_loop.record_start(repo, "s1")
    start = head(repo)
    env = hook_core.agent_env({"session_id": "s1"}, repo, {"PATH": "/usr/bin:/bin"})
    code, reason = hook_core.run_gate(repo, env, fake_check(tmp_path, 2))
    assert code == 2
    assert reason == f"[--quick][--base][{start}]"


def test_with_no_start_record_the_stop_gate_checks_every_file(repo, tmp_path):
    env = hook_core.agent_env({"session_id": "s9"}, repo, {"PATH": "/usr/bin:/bin"})
    _, reason = hook_core.run_gate(repo, env, fake_check(tmp_path, 2))
    assert reason == "[--quick][--base][]"


def test_a_session_that_started_with_no_commit_checks_every_file(tmp_path):
    root = tmp_path / "empty"
    git(tmp_path, "init", "-q", "-b", "main", "empty")
    stop_loop.record_start(root, "s1")           # records "none": there was no HEAD
    env = hook_core.agent_env({"session_id": "s1"}, root, {"PATH": "/usr/bin:/bin"})
    _, reason = hook_core.run_gate(root, env, fake_check(tmp_path, 2))
    assert reason == "[--quick][--base][]"


def test_claude_codes_stop_hook_uses_the_quick_check(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(cc_hook, "SCRIPTS", fake_check(tmp_path, 2))
    stop_loop.record_start(repo, "s1")
    (repo / "new.py").write_text("x = 1\n")
    code, _, err = cc_hook.stop({"session_id": "s1", "stop_hook_active": False}, repo,
                                {"PATH": "/usr/bin:/bin"})
    assert code == 2
    assert "--quick" in err and "--full" not in err


def test_no_ai_tool_runs_the_full_check_when_it_stops():
    for path in sorted((ROOT / "factory" / "ai-tools").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert '"--full"' not in text, path
    assert '"--full"' not in (ROOT / "factory" / "scripts" / "hook_core.py").read_text()
