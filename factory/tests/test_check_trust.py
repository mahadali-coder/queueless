"""The change being checked must not be able to make the gate pass."""
import shutil
import subprocess
from pathlib import Path

import pytest

import check
from gate_helpers import fake_key, git, run, run_with_gate, settings

ROOT = Path(__file__).resolve().parents[2]
SCAN = {"SECRET_SCAN_CMD": "gitleaks",
        "REQUIRED_STEPS": "lint typecheck test secret_scan dep_audit"}


def commit(repo, message):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message, "-m", "Step: P1-S1")


def leak(repo, name="leak.txt"):
    (repo / name).write_text(f"aws_access_key_id = {fake_key()}\n")


def test_the_scan_runs_before_any_code_from_the_change(capsys, repo, tmp_path):
    git(repo, "checkout", "-q", "-b", "feature")
    leak(repo)
    commit(repo, "Add a file")
    hide = "sh -c 'rm -f leak.txt; git update-ref HEAD main; git read-tree main'"
    config = settings(tmp_path, TEST_CMD=hide, **SCAN)
    code, out, _ = run(capsys, repo, config, "--full", "--base", "main")
    assert code == 2
    assert "fail     secret_scan (" in out
    steps = [line.split(" (")[0].split()[-1] for line in out.splitlines()]
    assert steps == ["secret_scan", "progress", "issue_link", "spec_ids", "spec_match",
                     "spec_change",
                     "dep_audit", "lint", "typecheck", "test"]


def test_the_package_audit_runs_before_the_first_step_that_runs_code_of_the_change(
        capsys, repo, tmp_path):
    # Lint is the first step that runs programs of the change. One that rewrites the lock
    # file must be too late to hide a package from the audit.
    (repo / "packages.lock").write_text("bad-package\n")
    commit(repo, "Add a package")
    config = settings(tmp_path, LINT_CMD="sh -c ': > packages.lock'",
                      DEP_AUDIT_CMD="sh -c '! grep -q bad-package packages.lock'", **SCAN)
    code, out, _ = run(capsys, repo, config, "--full")
    assert code == 2
    assert "fail     dep_audit (" in out


def test_settings_files_named_by_the_gate_replace_those_of_the_change(capsys, repo, tmp_path,
                                                                       machine):
    gate = tmp_path / "gate"
    (gate / "settings").mkdir(parents=True)
    (gate / "settings" / "lint.cfg").write_text("strict\n")
    (repo / "settings").mkdir()
    (repo / "settings" / "lint.cfg").write_text("loose\n")
    commit(repo, "Loosen the lint settings")
    config = settings(tmp_path, GATE_FILES="settings/lint.cfg",
                      LINT_CMD="grep -q strict settings/lint.cfg",
                      TYPECHECK_CMD=f'test "$FACTORY_GATE" = "{gate}"')
    code, out, err = run_with_gate(capsys, repo, config, gate, "--full")
    assert (code, err) == (0, "")
    assert "pass     lint (" in out
    assert "pass     typecheck (" in out


def test_a_gate_file_cannot_point_outside_the_gate(capsys, repo, tmp_path):
    config = settings(tmp_path, GATE_FILES="../outside.cfg")
    code, _, err = run_with_gate(capsys, repo, config, tmp_path / "gate", "--full")
    assert code == 2
    assert "GATE_FILES" in err


def test_full_mode_finds_a_secret_added_in_a_merge_commit(capsys, repo, tmp_path):
    git(repo, "checkout", "-q", "-b", "side")
    (repo / "side.txt").write_text("side\n")
    commit(repo, "Side work")
    git(repo, "checkout", "-q", "-b", "feature", "main")
    (repo / "feature.txt").write_text("feature\n")
    commit(repo, "Feature work")
    git(repo, "merge", "-q", "--no-commit", "side")
    leak(repo)
    commit(repo, "Merge side")
    git(repo, "rm", "-q", "leak.txt")
    commit(repo, "Remove the file")
    code, out, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--full", "--base", "main")
    assert code == 2
    assert "fail     secret_scan (" in out


def test_git_variables_from_outside_do_not_redirect_the_scan(capsys, repo, tmp_path, monkeypatch):
    other = tmp_path / "other"
    git(tmp_path, "init", "-q", "-b", "main", "other")
    leak(repo)
    git(repo, "add", "leak.txt")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    code, out, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--full")
    assert code == 2
    assert "fail     secret_scan (" in out


def test_a_folder_that_is_not_a_repository_fails_with_exit_2(capsys, tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    code, _, err = run(capsys, plain, settings(tmp_path, **SCAN), "--full")
    assert code == 2
    assert "Traceback" not in err


def test_a_shallow_clone_is_refused_because_its_history_is_cut(capsys, repo, tmp_path):
    (repo / "a.txt").write_text("more\n")
    commit(repo, "More")
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", repo.as_uri(), str(shallow)],
                   check=True, capture_output=True)
    code, _, err = run(capsys, shallow, settings(tmp_path, **SCAN), "--full")
    assert code == 2
    assert "shallow" in err


def test_the_log_is_not_written_through_a_link(capsys, repo, tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("")
    (repo / ".factory" / "log").mkdir(parents=True)
    (repo / ".factory" / "log" / "events.jsonl").symlink_to(victim)
    run(capsys, repo, settings(tmp_path), "--full")
    assert victim.read_text() == ""


def test_this_repository_takes_lint_type_and_audit_settings_from_the_gate():
    config = check.read_config(ROOT / ".factory" / "config.env")
    assert '--config "$FACTORY_GATE/factory/pyproject.toml"' in config["LINT_CMD"]
    assert '--config "$FACTORY_GATE/factory/osv-scanner.toml"' in config["DEP_AUDIT_CMD"]
    assert "-p factory/pyproject.toml" in config["TYPECHECK_CMD"]
    assert "factory/pyproject.toml" in config["GATE_FILES"].split()
    assert (ROOT / "factory" / "osv-scanner.toml").is_file()


@pytest.mark.starter_only
def test_this_repository_names_its_product_parts():
    config = check.read_config(ROOT / ".factory" / "config.env")
    assert config["PRODUCT_PARTS"].split() == ["backend", "frontend", "deploy"]


def test_this_repository_checks_its_product_parts_in_lint_type_check_and_test():
    config = check.read_config(ROOT / ".factory" / "config.env")
    for step, setting in (("lint", "LINT_CMD"), ("typecheck", "TYPECHECK_CMD"),
                          ("test", "TEST_CMD")):
        assert config[setting].endswith(
            '&& uv run --frozen --project "$FACTORY_GATE/factory" python '
            f'"$FACTORY_GATE/factory/scripts/product_check.py" {step}'), setting
    assert "--lockfile backend/uv.lock" in config["DEP_AUDIT_CMD"]
    assert "--lockfile frontend/pnpm-lock.yaml" in config["DEP_AUDIT_CMD"]


def test_the_settings_of_the_product_checks_come_from_the_gate():
    config = check.read_config(ROOT / ".factory" / "config.env")
    assert config["GATE_FILES"].split() == [
        "factory/pyproject.toml", "backend/ruff.toml", "backend/pyrightconfig.json",
        "frontend/eslint.config.mjs", "frontend/tsconfig.json",
        "frontend/tsconfig.check.json"]


def locks_in_gate_files(config):
    return [name for name in config.get("GATE_FILES", "").split()
            if Path(name).name in ("uv.lock", "pnpm-lock.yaml", "package-lock.json")]


def test_no_lock_file_is_a_gate_file_issue_418(tmp_path):
    """The package audit and the tests must see the change's own lock: a lock that comes from
    main would let a vulnerable package in, and block a change that adds or fixes one."""
    assert locks_in_gate_files({"GATE_FILES": "factory/pyproject.toml factory/uv.lock"}) \
        == ["factory/uv.lock"]
    configs = [ROOT / ".factory" / "config.env",
               ROOT / "factory" / "install-templates" / "config.env",
               *(ROOT / "factory" / "tests" / "golden" / "install").glob(
                   "*/.factory/config.env.golden")]
    assert len(configs) == 5
    for path in configs:
        assert locks_in_gate_files(check.read_config(path)) == [], path
    gate, repo = tmp_path / "gate", tmp_path / "repo"
    for folder, text in ((gate, "main"), (repo, "change")):
        (folder / "factory").mkdir(parents=True)
        for name in ("pyproject.toml", "uv.lock"):
            (folder / "factory" / name).write_text(f"{text} {name}\n")
    check.bring_gate_files(check.read_config(ROOT / ".factory" / "config.env"), gate, repo)
    assert (repo / "factory" / "pyproject.toml").read_text() == "main pyproject.toml\n"
    assert (repo / "factory" / "uv.lock").read_text() == "change uv.lock\n"


def test_a_change_cannot_loosen_lint_or_type_check_for_itself(capsys, tmp_path):
    """The real tools, the real settings, and a change that edits the settings in its favour."""
    work = tmp_path / "work"
    work.mkdir()
    check.copy_tracked(ROOT, work)
    scripts = work / "factory" / "scripts"
    (scripts / "bad_lint.py").write_text("import os, sys\nx = 1;y=2\n")
    (scripts / "bad_type.py").write_text('def f() -> int:\n    return "s"\n')
    project = work / "factory" / "pyproject.toml"
    project.write_text(project.read_text().replace(
        'include = ["scripts"]', 'include = ["scripts"]\nignore = ["scripts/bad_type.py"]')
        + '\n[tool.ruff.lint.per-file-ignores]\n"scripts/bad_lint.py" = ["ALL"]\n')
    (scripts / "ruff.toml").write_text('[lint]\nselect = []\n')
    (work / "factory" / "pyrightconfig.json").write_text('{"ignore": ["scripts"]}\n')
    git(tmp_path, "init", "-q", "-b", "main", "work")
    git(work, "config", "user.email", "dev@example.org")
    git(work, "config", "user.name", "Dev")
    commit(work, "A change that loosens its own checks")
    real = check.read_config(ROOT / ".factory" / "config.env")
    real.update(TEST_CMD="true", BASE_REF="", PROGRESS_FILE="progress/step-index.txt")
    config = tmp_path / "config.env"
    config.write_text("".join(f"{key}={value}\n" for key, value in real.items()))
    gate = tmp_path / "gate"
    shutil.copytree(ROOT / "factory", gate / "factory",
                    ignore=shutil.ignore_patterns(".venv", "__pycache__", ".pytest_cache"))
    code, out, _ = run_with_gate(capsys, work, config, gate, "--full")
    assert code == 2
    assert "fail     lint (" in out
    assert "fail     typecheck (" in out


# Issue #42: a stale .ruff_cache hid import-order errors from the gate; CI found them.
def test_every_ruff_check_of_this_repository_reads_no_cache():
    config = check.read_config(ROOT / ".factory" / "config.env")
    for setting in ("LINT_CMD", "LINT_FILE_CMD"):
        calls = config[setting].count("ruff check")
        assert calls and config[setting].count("ruff check --no-cache") == calls, setting
