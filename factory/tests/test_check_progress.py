"""`make check` says which step it starts, so a long run is not silent (issue #258). It does so
on a terminal, or when FACTORY_PROGRESS=1 (the installer sets it). The steps' own commands never
see FACTORY_PROGRESS, so the gate's tests inside the gate stay quiet."""
from gate_helpers import run, settings


def test_full_says_each_step_before_it_runs(capsys, monkeypatch, repo, tmp_path):
    monkeypatch.setenv("FACTORY_PROGRESS", "1")
    code, out, err = run(capsys, repo, settings(tmp_path), "--full")
    assert code == 0
    for step in ("progress", "dep_audit", "lint", "typecheck", "test"):
        assert f"start    {step}\n" in err
    assert "start" not in out
    assert "secret_scan" not in err         # empty, so skipped: nothing starts


def test_without_the_setting_and_no_terminal_nothing_more_is_said(capsys, monkeypatch, repo,
                                                                  tmp_path, machine):
    monkeypatch.delenv("FACTORY_PROGRESS", raising=False)
    code, _, err = run(capsys, repo, settings(tmp_path), "--full")
    assert code == 0 and err == ""


def test_the_commit_check_stays_quiet(capsys, monkeypatch, repo, tmp_path):
    monkeypatch.setenv("FACTORY_PROGRESS", "1")
    _, _, err = run(capsys, repo, settings(tmp_path), "--commit")
    assert "start" not in err


def test_the_steps_do_not_see_the_setting(capsys, monkeypatch, repo, tmp_path):
    monkeypatch.setenv("FACTORY_PROGRESS", "1")
    config = settings(tmp_path, TEST_CMD='sh -c \'test -z "$FACTORY_PROGRESS"\'')
    code, out, _ = run(capsys, repo, config, "--full")
    assert code == 0 and "pass     test (" in out
