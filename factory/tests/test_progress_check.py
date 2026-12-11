import subprocess

import pytest

import progress_check


def git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.org",
         "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True,
    )


def commit(repo, subject, trailer=None):
    with (repo / "file.txt").open("a") as handle:
        handle.write(subject + "\n")
    git(repo, "add", "-A")
    message = ["-m", subject]
    if trailer:
        message += ["-m", trailer]
    git(repo, "commit", "-q", *message)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.delenv("PROGRESS_FILE", raising=False)
    monkeypatch.delenv("PROGRESS_RANGE", raising=False)
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "progress").mkdir()
    (tmp_path / "progress" / "step-index.txt").write_text("P1-S1\n")
    commit(tmp_path, "first", "Step: P1-S1")
    return tmp_path


def run(repo, rev_range="HEAD"):
    # The starter's own case: the step record is on (STEP_RECORD=on, issue #333).
    return progress_check.main(["--repo", str(repo), "--range", rev_range, "--step-record", "on"])


# STEP_RECORD (issue #333): on, the check runs as before; off or missing, it is not run.

def write_config(repo, text):
    (repo / ".factory").mkdir(exist_ok=True)
    (repo / ".factory" / "config.env").write_text(text)


def test_with_no_setting_the_check_is_not_run_and_says_why(repo, capsys):
    commit(repo, "no step here")
    assert progress_check.main(["--repo", str(repo), "--range", "HEAD"]) == 0
    out = capsys.readouterr().out
    assert "not run" in out and "no step record on this project" in out
    assert "no Step line" not in out


def test_with_the_setting_off_a_step_line_that_is_there_is_fine(repo, capsys):
    write_config(repo, "STEP_RECORD=off\n")
    commit(repo, "with a step", "Step: P1-S7")
    commit(repo, "without one")
    assert progress_check.main(["--repo", str(repo), "--range", "HEAD"]) == 0
    assert "no step record on this project" in capsys.readouterr().out


def test_with_the_setting_on_in_the_file_it_runs_as_before(repo, capsys):
    write_config(repo, "# settings\nSTEP_RECORD=on\n")
    commit(repo, "no step here")
    assert progress_check.main(["--repo", str(repo), "--range", "HEAD"]) == 2
    assert "no Step line" in capsys.readouterr().out


def test_the_environment_does_not_turn_the_step_record_off(repo, monkeypatch):
    write_config(repo, "STEP_RECORD=on\n")
    monkeypatch.setenv("STEP_RECORD", "off")
    commit(repo, "no step here")
    assert progress_check.main(["--repo", str(repo), "--range", "HEAD"]) == 2


def test_the_option_wins_over_the_file(repo):
    # The gate passes the value of its own settings (in CI: the main branch's).
    write_config(repo, "STEP_RECORD=off\n")
    commit(repo, "no step here")
    assert run(repo) == 2


def test_passes_when_every_step_has_an_entry(repo):
    assert run(repo) == 0


def test_fails_when_a_step_has_no_entry(repo, capsys):
    commit(repo, "second", "Step: P1-S2")
    assert run(repo) == 2
    assert "P1-S2" in capsys.readouterr().out


def test_passes_after_the_entry_is_added(repo):
    commit(repo, "second", "Step: P1-S2")
    (repo / "progress" / "step-index.txt").write_text("P1-S1\nP1-S2\n")
    assert run(repo) == 0


def test_fails_when_a_commit_has_no_step_line(repo, capsys):
    commit(repo, "no step here")
    assert run(repo) == 2
    assert "no Step line" in capsys.readouterr().out


def test_accepts_a_step_id_with_a_letter(repo):
    (repo / "progress" / "step-index.txt").write_text("P1-S1\nP1-S6a\n")
    commit(repo, "doctor", "Step: P1-S6a")
    assert run(repo) == 0


def test_reads_headings_of_a_progress_record(repo, tmp_path, monkeypatch):
    record = tmp_path / "RECORD.md"
    record.write_text("# Progress\n\n## 2026-01-15 · P1-S1 · First\n\n"
                      "## 2026-01-16 · P1-S2 · Second\n")
    monkeypatch.setenv("PROGRESS_FILE", str(record))
    commit(repo, "second", "Step: P1-S2")
    assert run(repo) == 0


def test_an_id_inside_a_sentence_is_not_an_entry(repo, tmp_path, monkeypatch):
    record = tmp_path / "RECORD.md"
    record.write_text("## 2026-01-15 · P1-S1 · First\n\nNext we plan to do P1-S2 and others.\n")
    monkeypatch.setenv("PROGRESS_FILE", str(record))
    commit(repo, "second", "Step: P1-S2")
    assert run(repo) == 2


def test_setting_in_config_file_is_used(repo):
    (repo / ".factory").mkdir()
    (repo / ".factory" / "config.env").write_text("# settings\nPROGRESS_FILE=progress/other.txt\n")
    (repo / "progress" / "other.txt").write_text("P1-S1\nP1-S9\n")
    commit(repo, "ninth", "Step: P1-S9")
    assert run(repo) == 0


def test_a_range_git_cannot_read_gives_a_clear_message(repo, capsys):
    assert run(repo, "no-such-branch..HEAD") == 2
    assert "cannot read commits" in capsys.readouterr().out


def test_missing_progress_file_gives_a_clear_message(repo, capsys):
    (repo / "progress" / "step-index.txt").unlink()
    assert run(repo) == 2
    assert "no folder progress/steps/" in capsys.readouterr().out


def test_an_empty_range_passes(repo):
    assert run(repo, "HEAD..HEAD") == 0


# The empty commit of `make start` (step P2-S56) has no Step line: it records nothing.

def empty_commit(repo, *message):
    git(repo, "commit", "-q", "--allow-empty", *(part for m in message for part in ("-m", m)))


def test_the_empty_start_commit_needs_no_step_line(repo, capsys):
    empty_commit(repo, "Start #29")
    commit(repo, "the work", "Step: P1-S1")
    assert run(repo) == 0
    assert "no Step line" not in capsys.readouterr().out


def test_the_start_commit_with_a_step_line_and_a_trailer_still_needs_no_entry(repo, capsys):
    empty_commit(repo, "Start #29", "Step: P9-S99", "Co-Authored-By: A B <a@b.c>")
    assert run(repo) == 0
    assert "P9-S99" not in capsys.readouterr().out


@pytest.mark.parametrize("message", [("Start #29 and more",), ("start #29",), ("Start 29",),
                                     ("Start #29", "Some body"), ("Begin #29",),
                                     ("Start #29", "Step: P9-S99", "Step: P9-S98"),
                                     ("Start #29", "Co-Authored-By: A B <a@b.c>"),
                                     ("Start #29", "Co-Authored-By: A B <a@b.c>", "Step: P9-S99"),
                                     ("Start #29", "Step: P9-S99", "Co-Authored-By: A <a@b.c>",
                                      "Co-Authored-By: B <b@b.c>")])
def test_another_empty_commit_without_a_step_line_still_fails(repo, message):
    empty_commit(repo, *message)
    assert run(repo) == 2


def test_a_start_commit_that_changes_a_file_needs_a_step_line(repo, capsys):
    commit(repo, "Start #29")
    assert run(repo) == 2
    assert "no Step line" in capsys.readouterr().out


def test_a_first_commit_named_start_is_not_taken_for_the_start_commit(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "progress").mkdir()
    (tmp_path / "progress" / "step-index.txt").write_text("P1-S1\n")
    empty_commit(tmp_path, "Start #1")
    assert run(tmp_path) == 2
