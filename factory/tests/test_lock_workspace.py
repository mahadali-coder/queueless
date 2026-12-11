"""Issue #426: every uv.lock of the change is the lock `uv run` installs from for its folder, so
the package audit, which names those files, reads what the gate's steps install."""
import re
import shutil
import subprocess
from pathlib import Path

import check
from install_helpers import git, install, plain_project

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = ('[project]\nname = "top"\nversion = "0"\nrequires-python = ">=3.12"\n'
             'dependencies = []\n[tool.uv.workspace]\nmembers = ["factory"]\n')


def lock_step(root):
    result = check.lock_workspace(root)
    assert result is not None
    return result


def starter_layout(tmp_path):
    work = tmp_path / "work"
    for folder in ("factory", "backend"):
        (work / folder).mkdir(parents=True)
        for file in ("pyproject.toml", "uv.lock"):
            shutil.copyfile(ROOT / folder / file, work / folder / file)
    git(work, "init", "-q", "-b", "main")
    git(work, "add", "-A")
    return work


def add_workspace_root(work):
    """The bypass: a root workspace that takes factory/ in, with its own lock."""
    (work / "pyproject.toml").write_text(WORKSPACE)
    # Its content does not matter here: uv picks the lock by where it is, not by what it holds.
    shutil.copyfile(ROOT / "factory" / "uv.lock", work / "uv.lock")
    git(work, "add", "-A")


def test_the_starter_layout_passes(tmp_path):
    result = lock_step(starter_layout(tmp_path))
    assert result.step == "lock_workspace" and result.result == "pass"


def test_a_workspace_root_with_its_own_lock_fails_in_the_starter(tmp_path):
    work = starter_layout(tmp_path)
    add_workspace_root(work)
    # uv itself, left alone, now installs factory's packages from the root lock:
    done = subprocess.run(["uv", "run", "--frozen", "--offline", "--no-sync", "--project",
                           "factory", "-v", "python", "-c", "pass"], cwd=work,
                          capture_output=True, text=True, check=False)
    assert f"Found workspace root: `{work}`" in done.stderr
    result = lock_step(work)
    assert result.result == "fail"
    assert result.detail == (
        "factory/uv.lock is not the lock uv installs from: for factory uv takes the repository "
        "root as the workspace root and installs from its uv.lock, which the package audit may "
        "not read. Keep factory out of that workspace (exclude it or take the "
        "[tool.uv.workspace] table out) and keep factory/pyproject.toml.")
    assert len(result.detail.splitlines()) == 1


def test_a_project_folder_without_its_pyproject_uses_the_parent_project(tmp_path):
    """Without backend/pyproject.toml, `uv run --project backend` takes the root project."""
    work = starter_layout(tmp_path)
    (work / "backend" / "pyproject.toml").unlink()
    (work / "pyproject.toml").write_text('[project]\nname = "top"\nversion = "0"\n')
    git(work, "add", "-A")
    result = lock_step(work)
    assert result.result == "fail"
    assert result.detail == (
        "backend/uv.lock is not the lock uv installs from: backend has no pyproject.toml, so for "
        "backend uv takes the repository root and installs from its uv.lock, which the package "
        "audit may not read. Add backend/pyproject.toml or take backend/uv.lock out.")


def test_a_lock_fixture_without_a_project_of_its_own_fails(tmp_path):
    """A test fixture `uv.lock` with no pyproject.toml beside it: uv would use another lock for
    that folder, and skipping such files would reopen the bypass above."""
    work = starter_layout(tmp_path)
    fixture = work / "tests" / "fixtures" / "lock"
    fixture.mkdir(parents=True)
    (fixture / "uv.lock").write_text("")
    (work / "pyproject.toml").write_text('[project]\nname = "top"\nversion = "0"\n')
    git(work, "add", "-A")
    result = lock_step(work)
    assert result.result == "fail"
    assert result.detail.startswith("tests/fixtures/lock/uv.lock is not the lock uv installs "
                                    "from: tests/fixtures/lock has no pyproject.toml")


def test_a_tracked_lock_that_gitignore_matches_fails(tmp_path):
    """The review's case: the backend's lock moved to a root workspace and hidden from scanners
    that walk the tree (`osv-scanner scan source -r .` skips it) by `/uv.lock` in .gitignore."""
    work = starter_layout(tmp_path)
    (work / "pyproject.toml").write_text(WORKSPACE.replace('"factory"', '"backend"'))
    git(work, "add", "-A")
    git(work, "mv", "backend/uv.lock", "uv.lock")
    (work / ".gitignore").write_text("/uv.lock\n")
    git(work, "add", ".gitignore", "pyproject.toml")
    git(work, "commit", "-q", "-m", "Workspace")
    assert "uv.lock" in git(work, "ls-files")        # still tracked
    done = subprocess.run(["uv", "run", "--frozen", "--offline", "--no-sync", "--project",
                           "backend", "-v", "python", "-c", "pass"], cwd=work,
                          capture_output=True, text=True, check=False)
    assert f"Found workspace root: `{work}`" in done.stderr
    result = lock_step(work)
    assert result.result == "fail"
    assert result.detail == ("uv.lock is ignored by .gitignore, so a scanner that walks the "
                             "tree skips it. Take it out of .gitignore.")


def test_a_workspace_that_leaves_the_folder_out_passes(tmp_path):
    work = starter_layout(tmp_path)
    for text in ('[tool.uv.workspace]\nmembers = ["packages/*"]\n',
                 '[tool.uv.workspace]\nmembers = ["*"]\nexclude = ["factory", "backend"]\n'):
        (work / "pyproject.toml").write_text(text)
        assert lock_step(work).result == "pass", text


def test_a_legitimate_workspace_whose_members_have_no_lock_passes(tmp_path):
    """A customer's own uv workspace: the lock sits at its root, members carry none."""
    work = starter_layout(tmp_path)
    member = work / "packages" / "app"
    member.mkdir(parents=True)
    (member / "pyproject.toml").write_text('[project]\nname = "app"\nversion = "0"\n'
                                           'requires-python = ">=3.12"\ndependencies = []\n')
    (work / "pyproject.toml").write_text(WORKSPACE.replace('"factory"', '"packages/*"'))
    (work / "uv.lock").write_text("")
    git(work, "add", "-A")
    assert lock_step(work).result == "pass"


def test_a_member_with_a_stray_lock_of_its_own_fails(tmp_path):
    work = starter_layout(tmp_path)
    add_workspace_root(work)
    (work / "factory" / "uv.lock").unlink()
    git(work, "add", "-A")
    assert lock_step(work).result == "pass"     # only the root lock: a workspace
    shutil.copyfile(ROOT / "factory" / "uv.lock", work / "factory" / "uv.lock")
    assert lock_step(work).result == "fail"     # new, not yet added: seen too


def test_an_unreadable_workspace_file_fails(tmp_path):
    work = starter_layout(tmp_path)
    (work / "pyproject.toml").write_text("[tool.uv.workspace\n")
    result = lock_step(work)
    assert result.result == "fail"
    assert result.detail.splitlines() == [
        f"{lock}: uv cannot tell which lock it installs from (error: Failed to parse: "
        "`pyproject.toml`)" for lock in ("backend/uv.lock", "factory/uv.lock")]


def test_no_lock_shows_no_step(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "0"\n')
    assert check.lock_workspace(tmp_path) is None


def test_outside_git_the_folders_are_walked(tmp_path):
    work = tmp_path / "work"
    (work / "factory").mkdir(parents=True)
    for file in ("pyproject.toml", "uv.lock"):
        shutil.copyfile(ROOT / "factory" / file, work / "factory" / file)
    (work / ".venv" / "x").mkdir(parents=True)
    (work / ".venv" / "x" / "uv.lock").write_text("")
    assert check.uv_locks(work) == ["factory/uv.lock"]
    (work / "pyproject.toml").write_text(WORKSPACE)
    assert lock_step(work).result == "fail"


def test_the_step_runs_before_the_gate_brings_its_files(monkeypatch, tmp_path):
    order = []
    for name in ("secret_scan", "progress", "issue_link", "lock_agrees", "lock_workspace"):
        monkeypatch.setattr(check, name, lambda *a, name=name: order.append(name))
    monkeypatch.setattr(check, "bring_gate_files", lambda *a: order.append("bring"))
    monkeypatch.setattr(check, "run_configured", lambda step, *a: order.append(step))
    check.run_full({}, (), tmp_path, "", tmp_path)
    assert order.index("lock_workspace") < order.index("bring") < order.index("dep_audit")
    order.clear()
    check.run_fast({}, (), tmp_path, "", tmp_path)
    assert order.index("lock_workspace") < order.index("bring")


def test_the_fast_stage_fails_and_shows_the_step(monkeypatch, capsys, tmp_path):
    work = starter_layout(tmp_path)
    add_workspace_root(work)
    monkeypatch.setattr(check, "checked_steps", lambda *a: [])
    results = check.run_fast({}, (), work, "", tmp_path / "gate")
    assert [r.result for r in results if r.step == "lock_workspace"] == ["fail"]
    assert check.report(results) == 2
    assert re.search(r"fail +lock_workspace", capsys.readouterr().out)


def test_full_check_fails_and_shows_the_step(capsys, tmp_path):
    work = starter_layout(tmp_path)
    add_workspace_root(work)
    results = check.run_full({"TEST_CMD": "true"}, (), work, "", tmp_path / "gate")
    assert [r.result for r in results if r.step == "lock_workspace"] == ["fail"]
    assert check.report(results) == 2
    assert re.search(r"fail +lock_workspace", capsys.readouterr().out)


def test_an_installed_project(tmp_path):
    """An installed project's defaults (GATE_FILES and DEP_AUDIT_CMD empty) are covered too."""
    project = plain_project(tmp_path)
    assert install(project)[0] == 0
    git(project, "add", "-A")
    assert "factory/uv.lock" in check.uv_locks(project)
    assert lock_step(project).result == "pass"
    add_workspace_root(project)
    result = lock_step(project)
    assert result.result == "fail"
    assert result.detail.startswith("factory/uv.lock is not the lock uv installs from")
