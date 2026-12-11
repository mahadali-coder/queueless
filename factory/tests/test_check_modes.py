import os
import sys
from pathlib import Path

import pytest

from gate_helpers import FAIL, fake_key, git, run, settings

ROOT = Path(__file__).resolve().parents[2]
SCAN = {"SECRET_SCAN_CMD": "gitleaks",
        "REQUIRED_STEPS": "lint typecheck test secret_scan dep_audit"}


def leak(repo, name="leak.txt"):
    (repo / name).write_text(f"aws_access_key_id = {fake_key()}\n")


def commit(repo, message, step="P1-S1"):
    git(repo, "add", "-A")
    extra = ["-m", f"Step: {step}"] if step else []
    git(repo, "commit", "-q", "-m", message, *extra)


def test_commit_mode_runs_lint_type_check_and_secret_scan_only(capsys, repo, tmp_path):
    config = settings(tmp_path, TEST_CMD=FAIL, DEP_AUDIT_CMD=FAIL, **SCAN)
    code, out, _ = run(capsys, repo, config, "--commit")
    assert code == 0
    assert [line.split()[1] for line in out.splitlines()] == ["lint", "typecheck", "secret_scan"]


def test_commit_mode_blocks_a_staged_secret(capsys, repo, tmp_path):
    leak(repo)
    git(repo, "add", "leak.txt")
    code, _, err = run(capsys, repo, settings(tmp_path, **SCAN), "--commit")
    assert code == 2
    assert "aws-access-token" in err
    assert fake_key() not in err


def test_commit_mode_reads_what_is_staged_not_what_is_on_disk(capsys, repo, tmp_path):
    (repo / "b.txt").write_text("a clean line\n")
    git(repo, "add", "b.txt")
    leak(repo, "b.txt")   # changed after staging; the commit would not contain it
    code, _, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--commit")
    assert code == 0


def test_full_mode_finds_a_secret_in_an_earlier_commit(capsys, repo, tmp_path):
    git(repo, "checkout", "-q", "-b", "feature")
    leak(repo)
    commit(repo, "Add a file")
    git(repo, "rm", "-q", "leak.txt")
    commit(repo, "Remove the file")
    code, out, err = run(capsys, repo, settings(tmp_path, **SCAN), "--full", "--base", "main")
    assert code == 2
    assert "fail     secret_scan (" in out
    assert "aws-access-token" in err


def test_full_mode_finds_a_secret_in_a_tracked_file_on_disk(capsys, repo, tmp_path):
    leak(repo)
    git(repo, "add", "leak.txt")
    code, _, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--full")
    assert code == 2


def test_full_mode_does_not_read_ignored_files(capsys, repo, tmp_path):
    leak(repo, ".env")   # .env is in .gitignore: a developer's own settings
    code, out, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--full")
    assert code == 0
    assert "pass     secret_scan (" in out


def test_a_change_cannot_switch_the_scanner_off(capsys, repo, tmp_path):
    (repo / ".gitleaks.toml").write_text(
        '[extend]\nuseDefault = true\n[[allowlists]]\npaths = [".*"]\n')
    (repo / ".gitleaksignore").write_text("c.txt:aws-access-token:1\n")
    (repo / "c.txt").write_text(f'key = "{fake_key()}"  # gitleaks:allow\n')
    git(repo, "add", "-A")
    code, _, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--full")
    assert code == 2


def test_a_missing_base_fails_with_a_hint(capsys, repo, tmp_path):
    code, _, err = run(capsys, repo, settings(tmp_path, **SCAN), "--full", "--base", "origin/main")
    assert code == 2
    assert "cannot find 'origin/main'" in err
    assert "git fetch" in err


def test_the_hint_for_a_missing_base_names_a_way_that_changes_no_settings_file(
        capsys, repo, tmp_path):
    # A test of this repository holds BASE_REF to origin/main, so "set BASE_REF= (empty)" was
    # advice that made the test step of the gate fail.
    _, _, err = run(capsys, repo, settings(tmp_path, **SCAN), "--full", "--base", "origin/main")
    assert "CHECK_BASE= make check" in err and "config.env" not in err


def test_an_empty_base_in_the_environment_checks_the_whole_history(
        capsys, repo, tmp_path, monkeypatch):
    config = settings(tmp_path, BASE_REF="origin/main", **SCAN)
    monkeypatch.setenv("CHECK_BASE", "")
    code, out, err = run(capsys, repo, config, "--full")
    assert code == 0 and "pass     progress (" in out
    assert "not pushed yet" not in err      # asked for: no note


def empty_origin(repo, tmp_path):
    """origin is the new repository on GitHub, still empty: a remote with no ref in this clone."""
    git(tmp_path, "init", "-q", "--bare", "origin.git")
    git(repo, "remote", "add", "origin", str(tmp_path / "origin.git"))


def test_a_base_ref_that_is_not_pushed_yet_checks_the_whole_history_and_says_so(
        capsys, repo, tmp_path):
    # Issue #380: before main is first pushed there is no origin/main. The first `make check`
    # of a new project failed in secret_scan and lint on git's "cannot find 'origin/main'".
    leak(repo, "old.txt")
    commit(repo, "A secret, then gone")
    git(repo, "rm", "-q", "old.txt")
    commit(repo, "Remove it")
    empty_origin(repo, tmp_path)
    config = settings(tmp_path, BASE_REF="origin/main", **SCAN)
    code, out, err = run(capsys, repo, config, "--full")
    assert "cannot find" not in err
    notes = [line for line in err.splitlines() if "not pushed yet" in line]
    assert notes == ["note: origin/main is not here yet: main is not pushed yet (push it with: "
                     "git push -u origin main; or git fetch origin), so this run checks the "
                     "whole history instead, as CHECK_BASE= does"]
    assert code == 2 and "aws-access-token" in err     # the whole history was read
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    code, out, err = run(capsys, repo, config, "--full")
    assert code == 0 and "not pushed yet" not in err   # pushed: the base counts again


def test_a_base_ref_that_is_not_pushed_yet_passes_a_clean_project(capsys, repo, tmp_path):
    empty_origin(repo, tmp_path)
    code, out, err = run(capsys, repo, settings(tmp_path, BASE_REF="origin/main", **SCAN),
                         "--full")
    assert code == 0 and "pass     secret_scan (" in out and "pass     progress (" in out
    assert "not pushed yet" in err and "cannot find" not in err


def test_the_quick_mode_says_the_same_line(capsys, repo, tmp_path):
    empty_origin(repo, tmp_path)
    code, _, err = run(capsys, repo, settings(tmp_path, BASE_REF="origin/main", **SCAN),
                       "--quick")
    assert code == 0 and err.count("not pushed yet") == 1


def test_the_guide_of_the_gate_names_the_empty_base_of_one_run():
    guide = (ROOT / "docs/guides/the-gate.md").read_text(encoding="utf-8")
    part = guide.split("### With no base to compare to", 1)[1].split("\n## ", 1)[0]
    assert "CHECK_BASE= make check" in part and "CHECK_BASE= git push" in part


def test_an_empty_base_checks_the_whole_history(capsys, repo, tmp_path):
    code, out, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--full")
    assert code == 0
    assert "pass     progress (" in out


def test_full_mode_fails_when_a_commit_has_no_step_line(capsys, repo, tmp_path):
    (repo / "a.txt").write_text("changed\n")
    commit(repo, "No step here", step=None)
    code, out, err = run(capsys, repo, settings(tmp_path, **SCAN), "--full")
    assert code == 2
    assert "fail     progress (" in out
    assert "no Step line" in err


def test_edit_mode_warns_and_never_blocks(capsys, repo, tmp_path, machine):
    config = settings(tmp_path, LINT_FILE_CMD=FAIL, LINT_FILE_GLOB="*.py")
    code, out, err = run(capsys, repo, config, "--edit", "app.py")
    assert code == 0
    assert out == ""
    assert "broken-thing" in err


def test_edit_mode_shows_the_end_of_a_long_lint_failure(capsys, repo, tmp_path):
    # Issue #89: a linter sums up last ("Found 200 errors"); the first 50 lines hid it.
    config = settings(tmp_path, LINT_FILE_CMD="sh -c 'seq 1 200; echo Found 200 errors; exit 1'",
                      LINT_FILE_GLOB="*.py")
    code, _, err = run(capsys, repo, config, "--edit", "app.py")
    lines = err.splitlines()
    assert code == 0 and len(lines) == 50
    assert lines[0] == "... 152 line(s) cut here" and lines[-1] == "Found 200 errors"


def test_edit_mode_is_silent_for_files_it_has_no_linter_for(capsys, repo, tmp_path, machine):
    config = settings(tmp_path, LINT_FILE_CMD=FAIL, LINT_FILE_GLOB="*.py")
    code, out, err = run(capsys, repo, config, "--edit", "notes.md")
    assert (code, out, err) == (0, "", "")


def test_edit_mode_passes_a_file_name_with_a_space_safely(capsys, repo, tmp_path, machine):
    (repo / "my file.py").write_text("x = 1\n")
    config = settings(tmp_path, LINT_FILE_CMD="test -f", LINT_FILE_GLOB="*.py")
    code, _, err = run(capsys, repo, config, "--edit", "my file.py")
    assert (code, err) == (0, "")


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS refuses such file names")
def test_a_file_name_that_is_not_text_does_not_stop_the_scan(capsys, repo, tmp_path):
    with open(os.fsencode(repo) + b"/bad-\xff.txt", "wb") as out:
        out.write(b"sample\n")
    git(repo, "add", "-A")
    code, out, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--full")
    assert code == 0
    assert "pass     secret_scan (" in out


def test_a_full_check_tells_its_commands_the_base(capsys, repo, tmp_path):
    out = tmp_path / "base.txt"
    config = settings(tmp_path, TEST_CMD=f'sh -c \'echo "$FACTORY_BASE" > {out}\'',
                      REQUIRED_STEPS="test")
    code, _, _ = run(capsys, repo, config, "--full", "--base", "main")
    assert code == 0
    assert out.read_text().strip() == "main"


def test_a_commit_check_does_not_set_the_base(capsys, repo, tmp_path):
    out = tmp_path / "base.txt"
    config = settings(tmp_path, LINT_CMD=f'sh -c \'echo "${{FACTORY_BASE-unset}}" > {out}\'',
                      REQUIRED_STEPS="lint")
    code, _, _ = run(capsys, repo, config, "--commit")
    assert code == 0
    assert out.read_text().strip() == "unset"


# STEP_RECORD (issue #333): the gate reads it from its own settings, never from the change.

def test_with_the_step_record_off_the_progress_step_is_not_run_with_the_reason(
        capsys, repo, tmp_path):
    (repo / "a.txt").write_text("changed\n")
    commit(repo, "No step here", step=None)
    for value in ("off", None):
        code, out, err = run(capsys, repo, settings(tmp_path, STEP_RECORD=value, **SCAN),
                             "--full")
        assert code == 0
        assert "not run  progress (no step record on this project) (" in out
        assert "no Step line" not in err


def test_the_changes_own_settings_file_cannot_turn_the_step_record_off(capsys, repo, tmp_path):
    (repo / ".factory").mkdir()
    (repo / ".factory" / "config.env").write_text("STEP_RECORD=off\n")
    commit(repo, "No step here", step=None)
    code, out, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--full")
    assert code == 2 and "fail     progress (" in out


def test_a_step_record_value_that_is_not_on_or_off_is_named_in_the_reason(
        capsys, repo, tmp_path):
    (repo / "a.txt").write_text("changed\n")
    commit(repo, "No step here", step=None)
    code, out, _ = run(capsys, repo, settings(tmp_path, STEP_RECORD="yes", **SCAN), "--full")
    assert code == 0
    assert ("not run  progress (no step record on this project; STEP_RECORD=yes is not on or "
            "off: read as off) (") in out


# CHANGELOG_RECORD (issue #338): off is a setting, not a problem. Like the step record, the gate
# says so in one `not run` line, never as a warning; only where the product's rules run.

def test_with_the_changelog_record_off_the_changelog_is_not_run_with_the_reason(
        capsys, repo, tmp_path):
    (repo / "a.txt").write_text("changed\n")
    commit(repo, "No entry here")
    for value in ("off", None):
        config = settings(tmp_path, CHANGELOG_RECORD=value, PRODUCT_PARTS="backend", **SCAN)
        code, out, err = run(capsys, repo, config, "--full")
        assert code == 0
        assert ("not run  changelog (no changelog record on this project (CHANGELOG_RECORD)) ("
                in out)
        assert "changelog" not in err


def test_a_changelog_record_value_that_is_not_on_or_off_is_named_in_the_reason(
        capsys, repo, tmp_path):
    (repo / "a.txt").write_text("changed\n")
    commit(repo, "No entry here")
    config = settings(tmp_path, CHANGELOG_RECORD="yes", PRODUCT_PARTS="backend", **SCAN)
    code, out, _ = run(capsys, repo, config, "--full")
    assert code == 0
    assert "CHANGELOG_RECORD=yes is not on or off: read as off) (" in out


def test_no_changelog_line_with_the_record_on_or_with_no_product_parts(capsys, repo, tmp_path):
    (repo / "a.txt").write_text("changed\n")
    commit(repo, "No entry here")
    for values in ({"CHANGELOG_RECORD": "on", "PRODUCT_PARTS": "backend"},
                   {"CHANGELOG_RECORD": "off"}):
        code, out, _ = run(capsys, repo, settings(tmp_path, **values, **SCAN), "--full")
        assert code == 0 and "changelog" not in out


# --- issue #381: the fallback only when the remote has no ref at all ----------------------------

@pytest.mark.parametrize("base_ref", ["origin/mian", "origin/never-fetched"])
def test_a_base_ref_git_does_not_know_beside_a_pushed_main_fails_as_before(capsys, repo,
                                                                           tmp_path, base_ref):
    empty_origin(repo, tmp_path)
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")     # main is pushed
    code, _, err = run(capsys, repo, settings(tmp_path, BASE_REF=base_ref, **SCAN), "--full")
    assert code == 2 and f"cannot find '{base_ref}'" in err
    assert "not pushed yet" not in err


@pytest.mark.parametrize("base_ref", ["upstream/main", "trunk"])
def test_a_remote_that_is_not_there_or_no_remote_at_all_fails_as_before(capsys, repo, tmp_path,
                                                                        base_ref):
    empty_origin(repo, tmp_path)
    code, _, err = run(capsys, repo, settings(tmp_path, BASE_REF=base_ref, **SCAN), "--full")
    assert code == 2 and "cannot find" in err and "not pushed yet" not in err


def test_with_no_remote_configured_the_base_fails_as_before(capsys, repo, tmp_path):
    code, _, err = run(capsys, repo, settings(tmp_path, BASE_REF="origin/main", **SCAN), "--full")
    assert code == 2 and "cannot find 'origin/main'" in err and "not pushed yet" not in err


def test_a_never_pushed_repository_gets_the_note(capsys, repo, tmp_path):
    empty_origin(repo, tmp_path)
    code, _, err = run(capsys, repo, settings(tmp_path, BASE_REF="origin/main", **SCAN), "--full")
    assert code == 0 and err.count("not pushed yet") == 1


def test_the_note_is_read_from_this_clone_only(monkeypatch, repo, tmp_path):
    # No network: only `git remote` and `git for-each-ref` are asked.
    import check
    empty_origin(repo, tmp_path)
    seen = []
    real = check.subprocess.run

    def spy(command, *args, **kwargs):
        seen.append(command)
        return real(command, *args, **kwargs)

    monkeypatch.setattr(check.subprocess, "run", spy)
    assert check.unpushed_base(repo, "origin/main")[0] == ""
    words = {command[3] for command in seen if command[:1] == ["git"]}
    assert words <= {"rev-parse", "remote", "for-each-ref"}
