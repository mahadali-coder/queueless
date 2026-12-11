"""#150 review, I1: `collect` and `report` run with no person in Claude Code, so they must never
write through a symbolic link. A link at the report, at the task folder or at a checker's
result could point at a control file (a git hook, the gate), and the text written there would
be the agent's. Every write of validate.py is refused when a link is on its way or its real
place is not under <root>/.factory/reports; the target stays as it was."""
import json
import os

import pytest

import validate
from test_validate import CONFIG, FINDING, branch, folder, passing, prepare, save

HOOK = "#!/bin/sh\nexit 0\n"


@pytest.fixture
def hook(repo):
    """A control file an agent would like to overwrite: a git hook."""
    path = repo / ".githooks" / "pre-push"
    path.parent.mkdir()
    path.write_text(HOOK)
    return path


def ready(repo, capsys):
    branch(repo)
    assert prepare(repo, capsys)[0] == 0
    for checker in validate.NAMES:
        save(repo, checker, "FAIL", [FINDING])


def test_report_refuses_a_report_file_that_is_a_link(repo, capsys, hook):
    """The reviewer's case, end to end: link the report to a git hook, put shell code in the
    spec line, run `report`. It is refused, and the hook is unchanged."""
    ready(repo, capsys)
    info = json.loads((folder(repo) / "input.json").read_text())
    info["spec"] = "$(touch PWNED)"
    (folder(repo) / "input.json").write_text(json.dumps(info))
    (repo / ".factory" / "reports" / "t1-validate.md").symlink_to("../../.githooks/pre-push")
    assert validate.report(repo, "t1", {}) == 2
    assert "link" in capsys.readouterr().err
    assert hook.read_text() == HOOK


def test_report_refuses_a_reports_folder_that_is_a_link(repo, capsys, hook):
    ready(repo, capsys)
    reports = repo / ".factory" / "reports"
    moved = repo / "moved-reports"
    reports.rename(moved)
    reports.symlink_to(moved)
    assert validate.report(repo, "t1", {}) == 2
    assert not (moved / "t1-validate.md").exists()


def test_collect_refuses_a_checker_result_that_is_a_link(repo, capsys, hook):
    ready(repo, capsys)
    (folder(repo) / "security.raw.txt").write_text('{"validator": "security", "verdict": "PASS",'
                                                   ' "findings": []}')
    result = folder(repo) / "security.json"
    result.unlink()
    result.symlink_to(hook)
    assert validate.collect(repo, "t1", "security", None) == 2
    assert "link" in capsys.readouterr().err
    assert hook.read_text() == HOOK


def test_collect_and_report_refuse_a_task_folder_that_is_a_link(repo, capsys, hook):
    """The task folder links to .githooks: `collect` would write security.json there."""
    ready(repo, capsys)
    real = repo / "real-folder"
    folder(repo).rename(real)
    folder(repo).symlink_to(hook.parent)
    (hook.parent / "change.diff").write_text((real / "change.diff").read_text())
    (hook.parent / "input.json").write_text((real / "input.json").read_text())
    (hook.parent / "security.raw.txt").write_text("not json")
    assert validate.collect(repo, "t1", "security", None) == 2
    assert not (hook.parent / "security.json").exists()
    assert hook.read_text() == HOOK


def test_prepare_refuses_a_task_folder_that_is_a_link_and_removes_nothing(repo, capsys, hook):
    branch(repo)
    folder(repo).parent.mkdir(parents=True)
    folder(repo).symlink_to(hook.parent)
    code, _, err = prepare(repo, capsys)
    assert code == 2 and "link" in err
    assert hook.read_text() == HOOK and folder(repo).is_symlink()


def test_prepare_refuses_a_report_link_when_the_gate_fails(repo, capsys, hook):
    branch(repo)
    folder(repo).parent.mkdir(parents=True)
    (repo / ".factory" / "reports" / "t1-validate.md").symlink_to(hook)

    def failing(root):
        return 2, "broken"

    assert validate.prepare(repo, CONFIG, "t1", None, "", failing, {}) == 2
    assert hook.read_text() == HOOK


def test_ordinary_writes_still_work(repo, capsys):
    ready(repo, capsys)
    assert validate.report(repo, "t1", {}) == 0
    assert (repo / ".factory" / "reports" / "t1-validate.md").is_file()


def test_main_turns_a_refused_write_into_exit_2(repo, capsys, hook, monkeypatch):
    ready(repo, capsys)
    (repo / ".factory" / "reports" / "t1-validate.md").symlink_to(hook)
    monkeypatch.chdir(repo)
    assert validate.main(["--root", str(repo), "--task", "t1", "report"]) == 2
    assert hook.read_text() == HOOK


def test_the_write_check_on_its_own(repo):
    reports = repo / ".factory" / "reports"
    reports.mkdir(parents=True)
    validate.safe_write(repo, reports / "a.md", "x")
    assert (reports / "a.md").read_text() == "x"
    with pytest.raises(validate.ValidateError):
        validate.safe_write(repo, repo / "a.txt", "x")         # not under .factory/reports
    with pytest.raises(validate.ValidateError):
        validate.safe_write(repo, reports / ".." / ".." / "a.txt", "x")
    assert passing(repo) == (0, "")


def test_the_cross_check_report_is_not_written_through_a_link(repo, capsys, hook, monkeypatch):
    import second_report
    ready(repo, capsys)
    (repo / ".factory" / "reports" / "t1-validate.md").symlink_to(hook)
    monkeypatch.setattr(second_report, "load", lambda folder: None)    # no second review yet
    assert second_report.write(repo, "t1", {}) == 2
    assert hook.read_text() == HOOK


def test_report_never_writes_into_a_hard_link_to_a_control_file(repo, capsys, hook):
    """#150 re-review, R-I1: a second name for the hook's file (a hard link). The report is
    written as a new file and put in place, so the hook keeps its text."""
    ready(repo, capsys)
    report = repo / ".factory" / "reports" / "t1-validate.md"
    os.link(hook, report)
    assert validate.report(repo, "t1", {}) == 0
    assert hook.read_text() == HOOK
    assert "does not block" in report.read_text()


def test_collect_never_writes_into_a_hard_link_to_a_control_file(repo, capsys, hook):
    ready(repo, capsys)
    result = folder(repo) / "security.json"
    result.unlink()
    os.link(hook, result)
    (folder(repo) / "security.raw.txt").write_text("not json")
    assert validate.collect(repo, "t1", "security", None) == 0
    assert hook.read_text() == HOOK
    assert json.loads(result.read_text())["validator"] == "security"


def test_a_write_leaves_no_temporary_file(repo):
    reports = repo / ".factory" / "reports"
    reports.mkdir(parents=True)
    validate.safe_write(repo, reports / "a.md", "x")
    validate.safe_write(repo, reports / "a.md", "y")
    assert [path.name for path in reports.iterdir()] == ["a.md"]
    assert (reports / "a.md").read_text() == "y"
