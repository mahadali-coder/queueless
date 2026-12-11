"""Issue #424: the change's own pyproject.toml and uv.lock agree before main's are brought."""
import re
import shutil
import subprocess
from pathlib import Path

import check
from install_helpers import install, plain_project

ROOT = Path(__file__).resolve().parents[2]
CONFIG = {"GATE_FILES": "factory/pyproject.toml backend/ruff.toml"}


def layout(tmp_path, name="work"):
    work = tmp_path / name
    (work / "factory").mkdir(parents=True)
    for file in ("pyproject.toml", "uv.lock"):
        shutil.copyfile(ROOT / "factory" / file, work / "factory" / file)
    return work


def edit_pyproject(work):
    path = work / "factory" / "pyproject.toml"
    path.write_text(path.read_text().replace("dependencies = [",
                                             'dependencies = [\n  "idna>=3",', 1))


def test_a_matched_pair_passes_in_the_starter_layout(tmp_path):
    result = check.lock_agrees(CONFIG, layout(tmp_path))
    assert result is not None and result.step == "lock_agrees" and result.result == "pass"


def test_a_mismatched_pair_fails_with_one_line_naming_the_pair_and_the_fix(tmp_path):
    work = layout(tmp_path)
    edit_pyproject(work)
    result = check.lock_agrees(CONFIG, work)
    assert result.result == "fail"
    assert len(result.detail.splitlines()) == 1
    assert "factory/pyproject.toml and factory/uv.lock do not agree" in result.detail
    assert result.detail == ("factory/pyproject.toml and factory/uv.lock do not agree. "
                             "Run `uv lock` in factory and commit both files.")


def root_file(work, text):
    (work / "pyproject.toml").write_text(text)


def test_a_workspace_root_above_the_pair_fails_issue_424(tmp_path):
    """The bypass: a root pyproject.toml with a workspace and its own lock make uv check that
    lock, so a disagreeing factory/uv.lock would pass."""
    work = layout(tmp_path)
    edit_pyproject(work)     # factory/ disagrees ...
    root_file(work, '[project]\nname = "top"\nversion = "0"\n'
                    '[tool.uv.workspace]\nmembers = ["factory"]\n')
    # ... and uv, left alone, checks the root's own lock (the real bypass):
    run = subprocess.run(["uv", "lock", "-q"], cwd=work, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    check_run = subprocess.run(["uv", "lock", "--check", "--offline", "--no-build", "-q"],
                               cwd=work / "factory", capture_output=True, text=True)
    assert check_run.returncode == 0
    result = check.lock_agrees(CONFIG, work)
    assert result.result == "fail"
    assert "factory/pyproject.toml and factory/uv.lock cannot be checked: pyproject.toml has a " \
        "[tool.uv.workspace] table" in result.detail
    assert len(result.detail.splitlines()) == 1


def test_a_workspace_table_fails_whatever_its_members_say(tmp_path):
    work = layout(tmp_path)
    root_file(work, '[tool.uv.workspace]\nmembers = ["other"]\nexclude = ["factory"]\n')
    assert check.lock_agrees(CONFIG, work).result == "fail"


def test_a_plain_root_pyproject_passes(tmp_path):
    work = layout(tmp_path)
    root_file(work, '[project]\nname = "top"\nversion = "0"\n'
                    '[tool.uv.sources]\nx = { workspace = true }\n')
    assert check.lock_agrees(CONFIG, work).result == "pass"
    edit_pyproject(work)
    assert "do not agree" in check.lock_agrees(CONFIG, work).detail


def test_an_unparseable_root_pyproject_fails(tmp_path):
    work = layout(tmp_path)
    root_file(work, "[project\n")
    result = check.lock_agrees(CONFIG, work)
    assert result.result == "fail" and "cannot be read as TOML" in result.detail


def test_no_pair_shows_no_step(tmp_path):
    work = layout(tmp_path)
    assert check.lock_agrees({"GATE_FILES": "backend/ruff.toml"}, work) is None
    assert check.lock_agrees({}, work) is None
    (work / "factory" / "uv.lock").unlink()
    assert check.lock_agrees(CONFIG, work) is None


def test_the_step_runs_before_the_gate_brings_its_files(monkeypatch, tmp_path):
    order = []
    monkeypatch.setattr(check, "secret_scan", lambda *a: order.append("secret_scan"))
    monkeypatch.setattr(check, "progress", lambda *a: order.append("progress"))
    monkeypatch.setattr(check, "issue_link", lambda *a: order.append("issue_link"))
    monkeypatch.setattr(check, "lock_agrees", lambda *a: order.append("lock_agrees"))
    monkeypatch.setattr(check, "bring_gate_files", lambda *a: order.append("bring"))
    monkeypatch.setattr(check, "run_configured", lambda step, *a: order.append(step))
    check.run_full({}, (), tmp_path, "", tmp_path)
    assert order.index("lock_agrees") < order.index("bring") < order.index("dep_audit")
    order.clear()
    check.run_fast({}, (), tmp_path, "", tmp_path)
    assert order.index("lock_agrees") < order.index("bring")


def test_full_check_fails_on_a_mismatch_and_shows_the_step(capsys, tmp_path):
    work = layout(tmp_path)
    edit_pyproject(work)
    results = check.run_full(dict(CONFIG, TEST_CMD="true"), (), work, "", tmp_path / "gate")
    lock = [r for r in results if r.step == "lock_agrees"]
    assert [r.result for r in lock] == ["fail"]
    assert check.report(results) == 2
    assert re.search(r"fail +lock_agrees", capsys.readouterr().out)


def test_an_installed_project_with_the_pair_in_gate_files(tmp_path):
    project = plain_project(tmp_path)
    assert install(project)[0] == 0
    config = {"GATE_FILES": "factory/pyproject.toml"}
    assert check.lock_agrees(config, project).result == "pass"
    edit_pyproject(project)
    failed = check.lock_agrees(config, project)
    assert failed.result == "fail"
    assert "factory/pyproject.toml and factory/uv.lock do not agree" in failed.detail
    # The installed template lists no gate file: nothing to check, no step.
    assert check.lock_agrees(check.read_config(project / ".factory" / "config.env"),
                             project) is None
