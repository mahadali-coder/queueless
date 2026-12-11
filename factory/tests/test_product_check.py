import fnmatch
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import product_check as pc
import product_paths
from gate_helpers import git

GATE = Path("/gate")
BACKEND_FILES = ["backend/pyproject.toml", "backend/uv.lock", "backend/ruff.toml",
                 "backend/pyrightconfig.json"]
FRONTEND_FILES = ["frontend/package.json", "frontend/pnpm-lock.yaml", "frontend/tsconfig.json",
                  "frontend/tsconfig.check.json", "frontend/eslint.config.mjs"]


@pytest.fixture
def product_repo(tmp_path):
    (tmp_path / "backend").mkdir()
    (tmp_path / "frontend").mkdir()
    for name in BACKEND_FILES + FRONTEND_FILES:
        (tmp_path / name).write_text("")
    git(tmp_path, "init", "-q")
    return tmp_path


def fail_if_called(command, cwd):
    raise AssertionError(f"nothing should run, but this did: {command}")


def test_parts_come_from_the_setting_in_order():
    assert pc.parts({"PRODUCT_PARTS": "backend frontend"}) == ("backend", "frontend")
    assert pc.parts({}) == ()


def test_an_unknown_part_is_an_error_that_names_it():
    with pytest.raises(pc.ProductError, match="mobile"):
        pc.parts({"PRODUCT_PARTS": "backend mobile"})


def test_backend_lint_uses_the_ruff_of_the_gate_and_the_settings_of_the_backend():
    (command,) = pc.commands("backend", "lint", GATE, None)
    assert '--project "/gate/factory"' in command
    assert "ruff check --no-cache --config backend/ruff.toml backend" in command


def test_backend_type_check_reads_the_packages_of_the_backend():
    sync, pyright = pc.commands("backend", "typecheck", GATE, None)
    assert sync == "uv sync --frozen --project backend"
    assert "--pythonpath backend/.venv/bin/python" in pyright


def test_backend_tests_run_with_the_locked_packages():
    (command,) = pc.commands("backend", "test", GATE, "")
    assert command == ("uv run --frozen --project backend pytest backend/tests -q "
                       "--cov=app --cov-report=xml:backend/coverage.xml")


PNPM = "pnpm --config.ignore-pnpmfile=true --dir frontend"
INSTALL = (f"{PNPM} install --frozen-lockfile --ignore-scripts --ignore-pnpmfile "
           "--config.confirm-modules-purge=false")


def test_the_frontend_install_runs_no_package_script_and_no_pnpmfile_of_the_change():
    assert pc.FRONTEND_INSTALL == INSTALL


def test_every_pnpm_command_of_the_gate_ignores_the_pnpmfile_of_the_change():
    # `pnpm exec` loads .pnpmfile.cjs too, and takes no --ignore-pnpmfile of its own.
    for step in pc.STEPS:
        for command in pc.commands("frontend", step, GATE, "origin/main"):
            assert command.startswith(PNPM + " "), command
            assert command.count("pnpm ") == 1, command


def test_frontend_lint_installs_first_and_allows_no_warning():
    install, lint = pc.commands("frontend", "lint", GATE, None)
    assert install == INSTALL
    assert lint == f"{PNPM} exec eslint . --config eslint.config.mjs --max-warnings 0"


def test_frontend_lint_names_its_settings_file():
    # ESLint takes eslint.config.js before eslint.config.mjs when it looks by itself. The
    # gate brings only the .mjs file, so the command names it.
    lint = pc.commands("frontend", "lint", GATE, None)[-1]
    assert " --config eslint.config.mjs " in lint


def test_frontend_type_check_installs_first_and_checks_without_emitting_code():
    install, tsc = pc.commands("frontend", "typecheck", GATE, None)
    assert install == INSTALL
    assert tsc == f"{PNPM} exec tsc --noEmit -p tsconfig.check.json"


def test_the_type_check_has_its_own_settings_file_that_leaves_build_leftovers_out():
    # Next.js writes types of the pages into .next/ and names them in next-env.d.ts. After a
    # page is deleted the old files stay, and a type check that reads them fails.
    frontend = Path(pc.__file__).parents[2] / "frontend"
    own = json.loads((frontend / "tsconfig.check.json").read_text())
    assert own["extends"] == "./tsconfig.json"
    assert own["compilerOptions"]["incremental"] is False
    assert own["include"] == ["**/*.ts", "**/*.tsx"]
    assert own["exclude"] == ["node_modules", ".next", "next-env.d.ts"]
    # The two type packages that next-env.d.ts names, and nothing that loosens a rule.
    assert own["compilerOptions"] == {"incremental": False,
                                      "types": ["next", "next/image-types/global"]}
    project = json.loads((frontend / "tsconfig.json").read_text())
    assert project["compilerOptions"]["strict"] is True
    assert ".next/types/**/*.ts" in project["include"]         # Next.js's own lines stay
    assert "frontend/tsconfig.check.json" in pc.MARKERS["frontend"]


def test_frontend_tests_install_first():
    install, tests, *_ = pc.commands("frontend", "test", GATE, "")
    assert install == INSTALL
    assert tests == f"{PNPM} exec vitest run --coverage"


def test_the_backend_runs_before_the_frontend(product_repo):
    seen: list[str] = []

    def run(command, cwd):
        seen.append(command)
        return 0, ""

    config = {"PRODUCT_PARTS": "backend frontend"}
    assert pc.run_step("lint", product_repo, config, GATE, None, run) == (0, "")
    assert "ruff" in seen[0]
    assert seen[-1].endswith("eslint . --config eslint.config.mjs --max-warnings 0")
    assert seen.index(INSTALL) > 0


def test_every_part_runs_and_the_first_failure_stops_the_step(product_repo):
    seen: list[str] = []

    def run(command, cwd):
        seen.append(command)
        return (1, "boom") if "pytest" in command else (0, "")

    code, text = pc.run_step("test", product_repo, {"PRODUCT_PARTS": "backend"}, GATE, "", run)
    assert code == 2
    assert "backend" in text and "boom" in text and "pytest" in text
    assert len(seen) == 1


def test_a_passing_step_gives_0_and_nothing_to_say(product_repo):
    config = {"PRODUCT_PARTS": "backend"}
    assert pc.run_step("lint", product_repo, config, GATE, None, lambda c, d: (0, "")) == (0, "")


def test_no_parts_is_a_pass_and_runs_nothing(product_repo):
    assert pc.run_step("lint", product_repo, {}, GATE, None, run=fail_if_called) == (0, "")


@pytest.mark.parametrize("gone", BACKEND_FILES)
def test_a_missing_file_of_a_part_fails_and_runs_nothing(product_repo, gone):
    (product_repo / gone).unlink()
    code, text = pc.run_step("lint", product_repo, {"PRODUCT_PARTS": "backend"}, GATE, None,
                             run=fail_if_called)
    assert code == 2 and gone in text


@pytest.mark.parametrize("gone", FRONTEND_FILES)
def test_a_missing_file_of_the_frontend_fails_and_runs_nothing(product_repo, gone):
    (product_repo / gone).unlink()
    code, text = pc.run_step("lint", product_repo, {"PRODUCT_PARTS": "frontend"}, GATE, None,
                             run=fail_if_called)
    assert code == 2 and gone in text


def test_an_unknown_step_exits_2(capsys):
    assert pc.main(["deploy"]) == 2


# The contract: the description and the generated client, made again and compared.
SCHEMA = "frontend/lib/api/schema.d.ts"
DESCRIPTION = "backend/openapi.json"


def contract_repo(tmp_path):
    (tmp_path / "backend").mkdir()
    (tmp_path / "frontend" / "lib" / "api").mkdir(parents=True)
    (tmp_path / DESCRIPTION).write_text("{}\n")
    (tmp_path / SCHEMA).write_text("export {};\n")
    return tmp_path


def generator(description="{}\n", schema="export {};\n", seen=None):
    """A stand-in for the shell: writes the two files into the folder named in the command."""
    def run(command, cwd):
        if seen is not None:
            seen.append((command, cwd))
        out = Path(command.split('"')[-2])
        (out / "backend").mkdir(parents=True)
        (out / "frontend" / "lib" / "api").mkdir(parents=True)
        (out / DESCRIPTION).write_text(description)
        (out / SCHEMA).write_text(schema)
        return 0, ""
    return run


def test_the_contract_passes_when_both_files_are_as_generated(tmp_path):
    root = contract_repo(tmp_path)
    assert pc.contract(root, GATE, generator()) == (0, "")


def test_a_stale_description_fails_and_says_what_to_run(tmp_path):
    root = contract_repo(tmp_path)
    code, text = pc.contract(root, GATE, generator(description='{"new": 1}\n'))
    assert code == 2 and "backend/openapi.json" in text and "make api-client" in text


def test_a_stale_client_fails_and_says_what_to_run(tmp_path):
    root = contract_repo(tmp_path)
    code, text = pc.contract(root, GATE, generator(schema="export type A = 1;\n"))
    assert code == 2 and "frontend/lib/api/schema.d.ts" in text and "make api-client" in text


def test_a_missing_committed_file_counts_as_out_of_date(tmp_path):
    root = contract_repo(tmp_path)
    (root / SCHEMA).unlink()
    code, text = pc.contract(root, GATE, generator())
    assert code == 2 and SCHEMA in text and "make api-client" in text


def test_a_generator_that_fails_gives_its_output(tmp_path):
    root = contract_repo(tmp_path)
    code, text = pc.contract(root, GATE, lambda command, cwd: (1, "no pnpm"))
    assert code == 2 and "no pnpm" in text and "(exit 1)" in text


def test_the_contract_check_writes_nothing_into_the_repository(tmp_path):
    root = contract_repo(tmp_path)
    seen: list = []
    before = {p: p.stat().st_mtime_ns for p in root.rglob("*")}  # the paths and their times
    pc.contract(root, GATE, generator(description="changed\n", seen=seen))
    assert {p: p.stat().st_mtime_ns for p in root.rglob("*")} == before
    out = Path(seen[0][0].split('"')[-2])
    assert root not in out.parents and not out.exists()


def test_the_contract_uses_the_same_script_as_make_api_client(tmp_path):
    root = contract_repo(tmp_path)
    seen: list = []
    pc.contract(root, GATE, generator(seen=seen))
    assert pc.API_CLIENT_SCRIPT in seen[0][0] and seen[0][1] == root
    assert pc.API_CLIENT_SCRIPT in (Path(pc.__file__).parents[2] / "Makefile").read_text()


def test_the_contract_runs_the_script_of_the_gate_not_the_one_of_the_change(tmp_path):
    change = tmp_path / "change"
    change.mkdir()
    root = contract_repo(change)
    gate = tmp_path / "main"
    seen: list = []
    pc.contract(root, gate, generator(seen=seen))
    command, cwd = seen[0]
    assert f'sh "{gate}/{pc.API_CLIENT_SCRIPT}"' in command
    assert str(root) not in command
    assert cwd == root


def test_the_contract_runs_only_in_a_full_check_with_both_parts(product_repo):
    def commands_run(config, base):
        seen: list[str] = []

        def run(command, cwd):
            seen.append(command)
            coverage_repo(cwd)
            return 0, ""
        # The stand-in cannot make the files, so a run of the contract ends in a failure.
        code, _ = pc.run_step("test", product_repo, config, GATE, base, run)
        return code, [c for c in seen if pc.API_CLIENT_SCRIPT in c]

    both = {"PRODUCT_PARTS": "backend frontend"}
    assert commands_run(both, None) == (0, [])
    assert commands_run({"PRODUCT_PARTS": "backend"}, "")[1] == []
    assert commands_run({"PRODUCT_PARTS": "frontend"}, "")[1] == []
    code, ran = commands_run(both, "")
    assert code == 2 and len(ran) == 1
    code, ran = commands_run(both, "abc123")
    assert len(ran) == 1
    assert commands_run(both, "")[1][0].startswith("sh ")
    other_step = [c for c in pc.commands("frontend", "lint", GATE, "")]
    assert not any(pc.API_CLIENT_SCRIPT in c for c in other_step)


def test_a_full_check_ends_the_frontend_tests_with_the_browser_test_and_the_proxy_check():
    commands = pc.commands("frontend", "test", GATE, "origin/main")
    assert commands[-3].endswith("playwright install chromium")
    assert commands[-2].endswith("playwright test")
    assert commands[-1].endswith("node tests/proxy-check.mjs")


def test_the_proxy_check_gets_the_ports_of_the_gate(product_repo, tmp_path):
    seen = []

    def run(command, cwd):
        seen.append(command)
        return 0, ""

    pc.run_step("test", product_repo, {"PRODUCT_PARTS": "frontend"}, GATE, "", run, environ={},
                lock_dir=tmp_path / "locks")
    (proxy,) = [c for c in seen if c.endswith("proxy-check.mjs")]
    (browser,) = [c for c in seen if c.endswith("playwright test")]
    assert proxy.split()[:2] == browser.split()[:2]
    assert all(word.split("=")[0] in ("API_PORT", "WEB_PORT") for word in proxy.split()[:2])


def test_without_a_base_setting_no_browser_is_started():
    assert not any("playwright" in c for c in pc.commands("frontend", "test", GATE, None))
    assert not any("proxy-check" in c for c in pc.commands("frontend", "test", GATE, None))


def test_the_other_frontend_steps_never_start_a_browser():
    for step in ("lint", "typecheck"):
        commands = pc.commands("frontend", step, GATE, "origin/main")
        assert not any("playwright" in c or "proxy-check" in c for c in commands)


# The rule: at least 80% of the changed product lines are covered by tests.
def coverage_repo(root, *, backend=True, frontend=True):
    """Both reports (empty stand-ins), in a repository whose one commit is also the base:
    `origin/main`, `abc123` and `abc` all name it. So nothing is changed against the base."""
    for name, wanted in ((pc.BACKEND_REPORT, backend), (pc.FRONTEND_REPORT, frontend)):
        if wanted:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("")
    if not (root / ".git" / "refs" / "remotes" / "origin" / "main").exists():
        if not (root / ".git").exists():
            git(root, "init", "-q")
        (root / ".gitignore").write_text("coverage/\ncoverage.xml\n")
        git(root, "config", "user.email", "dev@example.org")
        git(root, "config", "user.name", "Dev")
        git(root, "add", "-A")
        git(root, "commit", "-q", "--allow-empty", "-m", "Start")
        git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(root, "tag", "abc123")
        git(root, "tag", "abc")
    return root


def test_the_coverage_rule_asks_for_80_percent_of_the_changed_product_lines(tmp_path):
    seen = []
    root = coverage_repo(tmp_path)
    code, _ = pc.coverage_rule(root, GATE, "origin/main",
                               lambda c, d: (seen.append((c, d)), (0, ""))[1])
    assert code == 0
    ((command, cwd),) = seen
    assert "--fail-under 80" in command and "--compare-branch origin/main" in command
    assert pc.BACKEND_REPORT in command and pc.FRONTEND_REPORT in command
    assert "--project \"/gate/factory\" diff-cover" in command
    assert "frontend/lib/api/schema.d.ts" in command and cwd == root


def test_the_coverage_rule_reads_every_source_ending(tmp_path):
    seen = []
    pc.coverage_rule(coverage_repo(tmp_path), GATE, "origin/main",
                     lambda c, d: (seen.append(c), (0, ""))[1])
    include = shlex.split(seen[0].partition(" --include ")[2].partition(" --exclude ")[0])
    assert "backend/src/**" in include
    for kind in product_paths.SOURCE_KINDS:
        assert f"frontend/*{kind}" in include and f"frontend/**/*{kind}" in include
    assert len(product_paths.SOURCE_KINDS) == 9


def test_with_no_base_the_coverage_rule_is_not_run_and_says_so(tmp_path):
    code, text = pc.coverage_rule(tmp_path, GATE, "", fail_if_called)
    assert code == 0
    assert text == "coverage of changed lines: not run, there is no base to compare to"


def test_in_a_commit_check_the_coverage_rule_runs_nothing(tmp_path):
    assert pc.coverage_rule(tmp_path, GATE, None, fail_if_called) == (0, "")


@pytest.mark.parametrize("gone", [pc.BACKEND_REPORT, pc.FRONTEND_REPORT])
def test_a_missing_report_fails_the_rule_and_names_the_file(tmp_path, gone):
    root = coverage_repo(tmp_path)
    (root / gone).unlink()
    code, text = pc.coverage_rule(root, GATE, "origin/main", fail_if_called)
    assert code == 2 and gone in text


def test_a_failing_diff_cover_gives_its_report(tmp_path):
    root = coverage_repo(tmp_path)
    code, text = pc.coverage_rule(root, GATE, "abc123", lambda c, d: (1, "greet.py (0%)"))
    assert code == 2 and "greet.py (0%)" in text and "(exit 1)" in text


def test_a_passing_diff_cover_gives_its_last_lines(tmp_path):
    root = coverage_repo(tmp_path)
    report = "Diff Coverage\nTotal: 4 lines\nCoverage: 100%\n"
    code, text = pc.coverage_rule(root, GATE, "abc123", lambda c, d: (0, report))
    assert code == 0 and "Coverage: 100%" in text


def test_only_the_reports_of_the_named_parts_are_read(tmp_path):
    seen = []
    root = coverage_repo(tmp_path, frontend=False)
    pc.coverage_rule(root, GATE, "abc", lambda c, d: (seen.append(c), (0, ""))[1],
                     reports=(pc.BACKEND_REPORT,))
    assert pc.BACKEND_REPORT in seen[0] and pc.FRONTEND_REPORT not in seen[0]


def test_too_little_coverage_fails_the_test_step(product_repo):
    def run(command, cwd):
        if "diff-cover" in command:
            return 1, "backend/src/app/services/greet.py (0%): Missing lines 4-7"
        for name in (pc.BACKEND_REPORT, pc.FRONTEND_REPORT):
            (cwd / name).parent.mkdir(parents=True, exist_ok=True)
            (cwd / name).write_text("")
        return 0, ""

    config = {"PRODUCT_PARTS": "backend frontend"}
    code, text = pc.run_step("test", product_repo, config, GATE, "origin/main", run)
    assert code == 2 and "greet.py (0%)" in text


def test_the_coverage_rule_runs_after_the_tests_of_all_parts_and_before_the_contract(
        product_repo):
    seen = []

    def run(command, cwd):
        seen.append(command)
        for name in (pc.BACKEND_REPORT, pc.FRONTEND_REPORT):
            (cwd / name).parent.mkdir(parents=True, exist_ok=True)
            (cwd / name).write_text("")
        return 0, ""

    coverage_repo(product_repo)      # a base, so the rule can list what changed
    config = {"PRODUCT_PARTS": "backend frontend"}
    pc.run_step("test", product_repo, config, GATE, "origin/main", run)
    where = {key: next(i for i, c in enumerate(seen) if key in c)
             for key in ("pytest", "vitest", "playwright test", "diff-cover", "api_client")}
    assert where["vitest"] < where["playwright test"] < where["diff-cover"] < where["api_client"]
    assert where["pytest"] < where["vitest"]


def test_a_commit_check_of_the_tests_does_not_look_for_reports(product_repo):
    config = {"PRODUCT_PARTS": "backend frontend"}
    assert pc.run_step("test", product_repo, config, GATE, None, lambda c, d: (0, "")) == (0, "")


def test_with_no_base_the_test_step_passes_and_says_the_rule_was_not_run(product_repo):
    config = {"PRODUCT_PARTS": "backend"}
    code, text = pc.run_step("test", product_repo, config, GATE, "", lambda c, d: (0, ""))
    assert code == 0 and "not run" in text


def test_the_lint_step_ends_with_the_file_length_rule(product_repo):
    (product_repo / "backend" / "src").mkdir()
    (product_repo / "backend" / "src" / "big.py").write_text("x = 1\n" * 601)
    git(product_repo, "add", "-A")
    config = {"PRODUCT_PARTS": "backend"}
    seen = []
    code, text = pc.run_step("lint", product_repo, config, GATE, None,
                             lambda c, d: (seen.append(c), (0, ""))[1])
    assert code == 2 and "backend/src/big.py has 601 lines (more than 600)" in text
    assert any("ruff" in c for c in seen)


def test_a_long_file_with_only_a_warning_passes_the_lint_step_with_the_warning(product_repo):
    (product_repo / "backend" / "a.py").write_text("x = 1\n" * 301)
    git(product_repo, "add", "-A")
    code, text = pc.run_step("lint", product_repo, {"PRODUCT_PARTS": "backend"}, GATE, None,
                             lambda c, d: (0, ""))
    assert code == 0 and "warning: backend/a.py has 301 lines" in text


def test_the_other_steps_do_not_read_file_lengths(product_repo):
    (product_repo / "backend" / "a.py").write_text("x = 1\n" * 900)
    config = {"PRODUCT_PARTS": "backend"}
    assert pc.run_step("typecheck", product_repo, config, GATE, None,
                       lambda c, d: (0, "")) == (0, "")


def test_no_named_part_means_no_file_length_rule(product_repo):
    assert pc.run_step("lint", product_repo, {}, GATE, None, run=fail_if_called) == (0, "")


CHANGELOG = "# Changelog\n\n## Unreleased\n\n- Old line.\n"
# The starter's own case: a changelog entry per change (CHANGELOG_RECORD=on, issue #333).
RECORD = {"PRODUCT_PARTS": "backend", "CHANGELOG_RECORD": "on"}


def changed_repo(product_repo, with_line):
    git(product_repo, "config", "user.email", "dev@example.org")
    git(product_repo, "config", "user.name", "Dev")
    (product_repo / "CHANGELOG.md").write_text(CHANGELOG)
    git(product_repo, "add", "-A")
    git(product_repo, "commit", "-q", "-m", "Start")
    (product_repo / "backend" / "src").mkdir()
    (product_repo / "backend" / "src" / "a.py").write_text("a = 1\n")
    if with_line:
        (product_repo / "CHANGELOG.md").write_text(CHANGELOG + "- New line.\n")
    git(product_repo, "add", "-A")
    git(product_repo, "commit", "-q", "-m", "Change")
    return product_repo


def test_the_lint_step_with_a_base_ends_with_the_changelog_rule(product_repo):
    changed_repo(product_repo, with_line=False)
    code, text = pc.run_step("lint", product_repo, RECORD, GATE, "HEAD~1",
                             lambda c, d: (0, ""))
    assert code == 2 and "Unreleased" in text and "backend/src/a.py" in text


def test_the_lint_step_with_a_base_and_a_line_passes(product_repo):
    changed_repo(product_repo, with_line=True)
    assert pc.run_step("lint", product_repo, RECORD, GATE, "HEAD~1",
                       lambda c, d: (0, "")) == (0, "")


def test_the_file_length_rule_comes_before_the_changelog_rule(product_repo):
    changed_repo(product_repo, with_line=False)
    (product_repo / "backend" / "src" / "big.py").write_text("x = 1\n" * 601)
    git(product_repo, "add", "-A")
    git(product_repo, "commit", "-q", "-m", "Big")
    code, text = pc.run_step("lint", product_repo, RECORD, GATE, "HEAD~2",
                             lambda c, d: (0, ""))
    assert code == 2 and "601 lines" in text and "Unreleased" not in text


def test_a_commit_check_does_not_read_the_changelog_and_says_nothing(product_repo):
    changed_repo(product_repo, with_line=False)
    assert pc.run_step("lint", product_repo, RECORD, GATE, None,
                       lambda c, d: (0, "")) == (0, "")


NO_BASE = "the changelog rule: not run, there is no base to compare to"


@pytest.mark.parametrize("value", ["off", None])
def test_with_the_changelog_record_off_the_rule_is_not_run_and_lint_says_nothing(product_repo,
                                                                                  value):
    # Issue #338: the gate says it in its own `not run  changelog` line (test_check_modes.py).
    changed_repo(product_repo, with_line=False)
    config = {"PRODUCT_PARTS": "backend", **({"CHANGELOG_RECORD": value} if value else {})}
    for base in ("HEAD~1", ""):
        assert pc.run_step("lint", product_repo, config, GATE, base,
                           lambda c, d: (0, "")) == (0, "")


def test_with_the_changelog_record_off_a_commit_check_still_says_nothing(product_repo):
    changed_repo(product_repo, with_line=False)
    assert pc.run_step("lint", product_repo, {"PRODUCT_PARTS": "backend"}, GATE, None,
                       lambda c, d: (0, "")) == (0, "")


def test_with_no_base_the_changelog_rule_is_not_run_and_says_so(product_repo):
    changed_repo(product_repo, with_line=False)
    assert pc.run_step("lint", product_repo, RECORD, GATE, "",
                       lambda c, d: (0, "")) == (0, NO_BASE)


def test_the_not_run_line_comes_after_the_warnings_of_the_file_length_rule(product_repo):
    (product_repo / "backend" / "a.py").write_text("x = 1\n" * 301)
    git(product_repo, "add", "-A")
    code, text = pc.run_step("lint", product_repo, RECORD, GATE, "",
                             lambda c, d: (0, ""))
    assert code == 0
    assert text.splitlines() == ["warning: backend/a.py has 301 lines (more than 300)", NO_BASE]


@pytest.mark.parametrize("step, line", [
    ("lint", NO_BASE),
    ("test", "coverage of changed lines: not run, there is no base to compare to")])
def test_both_not_run_lines_reach_the_gate_as_warnings(product_repo, monkeypatch, capsys,
                                                       step, line):
    # The gate shows only the lines of a passing step that start with "warning:".
    monkeypatch.setenv("FACTORY_BASE", "")        # the whole history: the gate set no base
    monkeypatch.setattr(pc, "run_step", lambda *args, **kwargs: (0, f"warning: a.py\n{line}"))
    assert pc.main([step, "--root", str(product_repo)]) == 0
    assert capsys.readouterr().err.splitlines() == ["warning: a.py", f"warning: {line}"]


def test_a_failing_step_keeps_its_lines_as_they_are(product_repo, monkeypatch, capsys):
    monkeypatch.setattr(pc, "run_step", lambda *args, **kwargs: (2, NO_BASE))
    assert pc.main(["lint", "--root", str(product_repo)]) == 2
    assert capsys.readouterr().err.splitlines() == [NO_BASE]


def test_the_other_steps_do_not_run_the_changelog_rule(product_repo):
    changed_repo(product_repo, with_line=False)
    assert pc.run_step("typecheck", product_repo, {"PRODUCT_PARTS": "backend"}, GATE, "HEAD~1",
                       lambda c, d: (0, "")) == (0, "")


# A changed product file that no report knows: the rule must not pass by silence.
def report_xml(*names, lines=1):
    """A Cobertura report that knows these files, each with `lines` covered lines."""
    classes = "".join(
        f'<class name="x" filename="{name}"><methods/><lines>'
        + "".join(f'<line number="{n + 1}" hits="1"/>' for n in range(lines))
        + "</lines></class>" for name in names)
    return ('<?xml version="1.0" ?><coverage><sources><source>/somewhere</source></sources>'
            f'<packages><package name="p"><classes>{classes}</classes></package></packages>'
            "</coverage>")


def changed_coverage_repo(tmp_path, files, *, backend=(), frontend=(), commit=True):
    """A repository with a base, then `files` (path to text) added on top of it."""
    root = coverage_repo(tmp_path)
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    git(root, "add", "-A")
    if commit:
        git(root, "commit", "-q", "-m", "Change")
    (root / pc.BACKEND_REPORT).write_text(report_xml(*backend))
    (root / pc.FRONTEND_REPORT).write_text(report_xml(*frontend))
    return root


def diff_cover_passes(command, cwd):
    return 0, "No lines with coverage information in this diff."


def test_a_changed_file_that_no_report_knows_fails_the_rule_and_is_named(tmp_path):
    root = changed_coverage_repo(tmp_path, {"backend/src/app/new.py": "x = 1\n"},
                                 backend=["backend/src/app/main.py"])
    code, text = pc.coverage_rule(root, GATE, "origin/main", diff_cover_passes)
    assert code == 2
    assert text == ("coverage of changed lines: backend/src/app/new.py is changed, and no "
                    "coverage report knows it. A new file must be reached by the coverage "
                    "settings.")


def test_a_changed_file_that_a_report_knows_passes(tmp_path):
    root = changed_coverage_repo(
        tmp_path, {"backend/src/app/new.py": "x = 1\n", "frontend/lib/new.ts": "export {};\n"},
        backend=["backend/src/app/new.py"], frontend=["frontend/lib/new.ts"])
    code, text = pc.coverage_rule(root, GATE, "origin/main", diff_cover_passes)
    assert code == 0 and text.startswith("No lines")


@pytest.mark.parametrize("name", [
    "backend/src/other/x.py",           # a product file outside the package the tests measure
    "frontend/lib/new.ts", "frontend/app/new/page.tsx", "frontend/components/New.jsx",
    "frontend/lib/new.js", "frontend/lib/new.mjs"])
def test_every_kind_of_changed_source_file_must_be_in_a_report(tmp_path, name):
    root = changed_coverage_repo(tmp_path, {name: "x = 1\n"},
                                 backend=["backend/src/app/main.py"],
                                 frontend=["frontend/lib/health.ts"])
    code, text = pc.coverage_rule(root, GATE, "origin/main", diff_cover_passes)
    assert code == 2 and f"{name} is changed, and no coverage report knows it" in text


@pytest.mark.parametrize("name", [
    "frontend/lib/x.mts", "frontend/hooks/useX.ts", "frontend/proxy.ts", "frontend/lib/x.cjs"])
def test_the_new_endings_and_folders_of_the_frontend_are_judged_too(tmp_path, name):
    root = changed_coverage_repo(tmp_path, {name: "export {};\n"},
                                 backend=["backend/src/app/main.py"],
                                 frontend=["frontend/lib/health.ts"])
    code, text = pc.coverage_rule(root, GATE, "origin/main", diff_cover_passes)
    assert code == 2 and f"{name} is changed, and no coverage report knows it" in text


def command_of(root, files, **kinds):
    """The diff-cover command that coverage_rule builds for a repository with these files."""
    repo = changed_coverage_repo(root, files, **kinds)
    seen = []

    def run(command, folder):
        seen.append(command)
        return diff_cover_passes(command, folder)

    return repo, seen, run


def handed_excludes(command):
    return shlex.split(command.partition(" --exclude ")[2])


def diff_cover_excludes(command, root, name):
    """How diff-cover decides: fnmatch on the base name, then on the absolute path."""
    patterns = handed_excludes(command)
    absolute = os.path.abspath(root / name)
    return (any(fnmatch.fnmatch(os.path.basename(name), pattern) for pattern in patterns)
            or any(fnmatch.fnmatch(absolute, pattern) for pattern in patterns))


def test_diff_cover_is_given_the_patterns_of_the_product_paths(tmp_path):
    root, seen, run = command_of(tmp_path, {"backend/src/app/new.py": "x = 1\n"},
                                 backend=["backend/src/app/new.py"])
    pc.coverage_rule(root, GATE, "origin/main", run)
    include, _, _ = seen[0].partition(" --include ")[2].partition(" --exclude ")
    assert include.split() == [f"'{p}'" for p in product_paths.COVER_INCLUDE]
    assert handed_excludes(seen[0]) == list(product_paths.cover_exclude(str(root.resolve())))


@pytest.mark.parametrize("name", [
    "backend/src/app/frontend/tests/x.py", "frontend/lib/frontend/tests/x.ts",
    "frontend/app/frontend/node_modules/z.tsx", "backend/src/app/frontend/lib/api/schema.d.ts",
    "backend/src/app/frontend/next.config.ts", "frontend/lib/frontend/vitest.setup.ts"])
def test_an_exclusion_cannot_hide_a_product_file_from_diff_cover(tmp_path, name):
    root, seen, run = command_of(tmp_path, {name: "x = 1\n"})
    pc.coverage_rule(root, GATE, "origin/main", run)
    assert product_paths.is_product(name)
    assert not diff_cover_excludes(seen[0], root, name)


def test_a_root_that_holds_a_tests_folder_does_not_exclude_the_change(tmp_path):
    folder = tmp_path / "frontend" / "tests" / "repo"
    folder.mkdir(parents=True)
    root, seen, run = command_of(folder, {"backend/src/app/x.py": "x = 1\n",
                                          "frontend/lib/y.ts": "export {};\n"})
    pc.coverage_rule(root, GATE, "origin/main", run)
    for name in ("backend/src/app/x.py", "frontend/lib/y.ts"):
        assert not diff_cover_excludes(seen[0], root, name)
    # And what is not product is still excluded.
    assert diff_cover_excludes(seen[0], root, "frontend/tests/z.test.ts")
    assert diff_cover_excludes(seen[0], root, "frontend/lib/api/schema.d.ts")


def test_a_product_file_that_an_exclusion_matches_fails_the_rule_and_is_named(
        tmp_path, monkeypatch):
    root = changed_coverage_repo(tmp_path, {"backend/src/app/new.py": "x = 1\n"},
                                 backend=["backend/src/app/new.py"])
    monkeypatch.setattr(product_paths, "cover_exclude",
                        lambda top: (f"{top}/backend/src/app/*",))
    code, text = pc.coverage_rule(root, GATE, "origin/main", diff_cover_passes)
    assert code == 2 and "backend/src/app/new.py" in text and "leave it out" in text


def test_every_unknown_file_is_named_one_per_line(tmp_path):
    root = changed_coverage_repo(tmp_path, {"backend/src/app/a.py": "a = 1\n",
                                            "frontend/lib/b.ts": "export {};\n"})
    code, text = pc.coverage_rule(root, GATE, "origin/main", diff_cover_passes)
    assert code == 2 and len(text.splitlines()) == 2
    assert "backend/src/app/a.py is changed" in text and "frontend/lib/b.ts is changed" in text


def test_a_file_with_no_code_line_passes_when_the_report_lists_it(tmp_path):
    # The real reports list an empty __init__.py, a .d.ts and a file of types only, each
    # with no line. (Seen in the skeleton: see the report of step P3-S7a.)
    root = changed_coverage_repo(
        tmp_path, {"backend/src/app/new/__init__.py": "", "frontend/lib/kinds.ts": "export {};\n"})
    (root / pc.BACKEND_REPORT).write_text(report_xml("backend/src/app/new/__init__.py", lines=0))
    (root / pc.FRONTEND_REPORT).write_text(report_xml("frontend/lib/kinds.ts", lines=0))
    assert pc.coverage_rule(root, GATE, "origin/main", diff_cover_passes)[0] == 0


def test_files_that_are_not_product_source_need_no_report(tmp_path):
    root = changed_coverage_repo(tmp_path, {
        "frontend/app/new.css": "a{}\n", "backend/src/app/notes.md": "x\n",
        "frontend/lib/api/schema.d.ts": "export {};\n", "backend/tests/test_new.py": "x = 1\n",
        "frontend/tests/new.test.ts": "export {};\n", "factory/scripts/new.py": "x = 1\n",
        "frontend/next.config.ts": "export {};\n"})
    assert pc.coverage_rule(root, GATE, "origin/main", diff_cover_passes)[0] == 0


def test_a_deleted_file_needs_no_report(tmp_path):
    root = changed_coverage_repo(tmp_path, {"backend/src/app/old.py": "x = 1\n"})
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(root, "rm", "-q", "backend/src/app/old.py")
    git(root, "commit", "-q", "-m", "Remove")
    assert pc.coverage_rule(root, GATE, "origin/main", diff_cover_passes)[0] == 0


def test_a_file_changed_but_not_yet_committed_is_judged_too(tmp_path):
    root = changed_coverage_repo(tmp_path, {"backend/src/app/new.py": "x = 1\n"}, commit=False)
    code, text = pc.coverage_rule(root, GATE, "origin/main", diff_cover_passes)
    assert code == 2 and "backend/src/app/new.py" in text


def test_only_the_files_of_the_named_parts_are_judged(tmp_path):
    root = changed_coverage_repo(tmp_path, {"frontend/lib/new.ts": "export {};\n"})
    code, _ = pc.coverage_rule(root, GATE, "origin/main", diff_cover_passes,
                               reports=(pc.BACKEND_REPORT,))
    assert code == 0
    code, text = pc.coverage_rule(root, GATE, "origin/main", diff_cover_passes,
                                  reports=(pc.FRONTEND_REPORT,))
    assert code == 2 and "frontend/lib/new.ts" in text


def test_a_report_that_cannot_be_read_fails_the_rule(tmp_path):
    root = changed_coverage_repo(tmp_path, {"backend/src/app/new.py": "x = 1\n"})
    (root / pc.BACKEND_REPORT).write_text("not xml")
    code, text = pc.coverage_rule(root, GATE, "origin/main", diff_cover_passes)
    assert code == 2 and pc.BACKEND_REPORT in text and "cannot be read" in text


def test_a_base_that_git_cannot_find_fails_the_rule(tmp_path):
    root = changed_coverage_repo(tmp_path, {"backend/src/app/new.py": "x = 1\n"},
                                 backend=["backend/src/app/new.py"])
    code, text = pc.coverage_rule(root, GATE, "no-such-branch", diff_cover_passes)
    assert code == 2 and "no-such-branch" in text


def test_a_failing_diff_cover_is_reported_before_the_unknown_files(tmp_path):
    root = changed_coverage_repo(tmp_path, {"backend/src/app/new.py": "x = 1\n"})
    code, text = pc.coverage_rule(root, GATE, "origin/main", lambda c, d: (1, "new.py (0%)"))
    assert code == 2 and "new.py (0%)" in text


# final fix wave: the top folder's path is part of the command line, so it is quoted for a shell

ODD_FOLDERS = ["it's a root", "x';touch planted;'", 'a "b" $(touch planted) `touch planted`']


@pytest.mark.parametrize("folder", ODD_FOLDERS)
def test_a_root_with_quotes_in_its_path_is_read_back_as_the_same_patterns(tmp_path, folder):
    (tmp_path / folder).mkdir()
    root, seen, run = command_of(tmp_path / folder, {"backend/src/app/x.py": "x = 1\n"})
    pc.coverage_rule(root, GATE, "origin/main", run)
    assert handed_excludes(seen[0]) == list(product_paths.cover_exclude(str(root.resolve())))
    include = shlex.split(seen[0].partition(" --include ")[2].partition(" --exclude ")[0])
    assert include == list(product_paths.COVER_INCLUDE)


@pytest.mark.parametrize("folder", ODD_FOLDERS)
def test_a_root_with_quotes_in_its_path_plants_nothing_when_a_shell_runs_the_command(
        tmp_path, folder):
    (tmp_path / folder).mkdir()
    root = changed_coverage_repo(tmp_path / folder, {"backend/src/app/x.py": "x = 1\n"},
                                 backend=["backend/src/app/x.py"])
    seen = tmp_path / "arguments.json"
    uv = tmp_path / "bin" / "uv"
    uv.parent.mkdir()
    # The stand-in for uv writes down the arguments the shell handed it, with the real python.
    uv.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -c '
                  f'"import json, sys; open(sys.argv[1], \'w\').write(json.dumps(sys.argv[2:]))"'
                  f' {shlex.quote(str(seen))} "$@"\n')
    uv.chmod(0o755)

    def run(command, cwd):
        done = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True,
                              check=False, env={"PATH": f"{uv.parent}:/usr/bin:/bin"})
        return done.returncode, done.stdout + done.stderr

    code, text = pc.coverage_rule(root, GATE, "origin/main", run)
    assert code == 0, text
    assert not list(tmp_path.rglob("planted"))
    handed = json.loads(seen.read_text())
    assert handed[handed.index("--exclude") + 1:] == list(
        product_paths.cover_exclude(str(root.resolve())))


# Issue #41: `make test` runs without FACTORY_BASE, so the floor on changed lines is skipped.
# One line must say so, or a builder learns of the floor only when `make check` fails.
NO_FLOOR = pc.NO_FLOOR


def test_the_test_step_without_a_base_says_the_floor_was_skipped(product_repo, monkeypatch,
                                                                   capsys):
    monkeypatch.delenv("FACTORY_BASE", raising=False)
    monkeypatch.setattr(pc, "run_step", lambda *args, **kwargs: (0, ""))
    assert pc.main(["test", "--root", str(product_repo)]) == 0
    assert capsys.readouterr().err.splitlines() == [NO_FLOOR]
    assert f"{pc.COVERAGE_MINIMUM} %" in NO_FLOOR and "make check" in NO_FLOOR
    assert "FACTORY_BASE=origin/main make test" in NO_FLOOR


def test_a_failing_test_step_without_a_base_also_says_it(product_repo, monkeypatch, capsys):
    monkeypatch.delenv("FACTORY_BASE", raising=False)
    monkeypatch.setattr(pc, "run_step", lambda *args, **kwargs: (2, "1 failed"))
    assert pc.main(["test", "--root", str(product_repo)]) == 2
    assert capsys.readouterr().err.splitlines() == ["1 failed", NO_FLOOR]


@pytest.mark.parametrize("step, base", [("test", "origin/main"), ("test", ""), ("lint", None)])
def test_the_skipped_floor_line_is_only_for_the_test_step_with_no_base(
        product_repo, monkeypatch, capsys, step, base):
    if base is None:
        monkeypatch.delenv("FACTORY_BASE", raising=False)
    else:
        monkeypatch.setenv("FACTORY_BASE", base)
    monkeypatch.setattr(pc, "run_step", lambda *args, **kwargs: (0, ""))
    assert pc.main([step, "--root", str(product_repo)]) == 0
    assert capsys.readouterr().err == ""


# Issue #44: with no terminal, pnpm refused to replace a node_modules that another store made
# (a scratch home has its own store), and the commit hook failed. The gate's install says
# yes to that itself.
PNPM_PATH = os.pathsep.join([str(Path.home() / ".local" / "share" / "pnpm"),
                             str(Path.home() / ".local" / "share" / "pnpm" / "bin"),
                             os.environ.get("PATH", "")])


@pytest.mark.skipif(shutil.which("pnpm", path=PNPM_PATH) is None, reason="pnpm is not installed")
def test_the_install_replaces_node_modules_of_another_store_with_no_terminal(tmp_path):
    dep, front = tmp_path / "dep", tmp_path / "frontend"
    dep.mkdir()
    front.mkdir()
    (dep / "package.json").write_text('{"name": "dep", "version": "1.0.0"}')
    (front / "package.json").write_text(
        '{"name": "x", "version": "1.0.0", "private": true, '
        '"dependencies": {"dep": "file:../dep"}}')
    env = {k: v for k, v in os.environ.items() if k != "CI"}
    env["PATH"] = PNPM_PATH

    def install(store, command):
        return subprocess.run(f"{command} --offline --store-dir {shlex.quote(str(store))}",
                              shell=True, cwd=tmp_path, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, check=False)

    first = install(tmp_path / "store-a", "pnpm --dir frontend install")
    assert first.returncode == 0, first.stdout + first.stderr
    done = install(tmp_path / "store-b", pc.FRONTEND_INSTALL)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (front / "node_modules" / "dep" / "package.json").is_file()


# --- the production kit, the part `deploy` (plan 8d, Ruling 12)

DEPLOY_FILES = ["deploy/deploy.py", "deploy/tests/conftest.py"]


@pytest.fixture
def deploy_repo(tmp_path):
    for name in DEPLOY_FILES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    git(tmp_path, "init", "-q")
    return tmp_path


def test_deploy_part_runs_its_tests(deploy_repo):
    assert "deploy" in pc.KNOWN_PARTS
    assert pc.parts({"PRODUCT_PARTS": "backend frontend deploy"})[-1] == "deploy"
    seen: list[str] = []

    def run(command, cwd):
        seen.append(command)
        return 0, ""

    config = {"PRODUCT_PARTS": "deploy"}
    for step in pc.STEPS:
        assert pc.run_step(step, deploy_repo, config, GATE, None, run)[0] == 0
    assert any("pytest deploy/tests" in c for c in seen)
    assert any("ruff check" in c and c.endswith(" deploy") for c in seen)
    assert any("pyright" in c and c.endswith(" deploy") for c in seen)


@pytest.mark.parametrize("gone", DEPLOY_FILES)
def test_deploy_part_missing_marker_fails(deploy_repo, gone):
    (deploy_repo / gone).unlink()
    for step in pc.STEPS:
        code, text = pc.run_step(step, deploy_repo, {"PRODUCT_PARTS": "deploy"}, GATE, None,
                                 run=fail_if_called)
        assert code == 2 and gone in text and text.startswith("deploy:")


def test_deploy_files_are_product_paths():
    assert product_paths.is_product("deploy/deploy.py")
    assert product_paths.needs_changelog("deploy/deploy.py")
    assert product_paths.needs_changelog("deploy/compose.yaml")
    assert not product_paths.is_product("deploy/tests/x.py")
    assert not product_paths.needs_changelog("deploy/tests/x.py")
    assert pc.REPORTS["deploy"] == "deploy/coverage.xml"


def test_deploy_part_command_is_pinned():
    tool = 'uv run --frozen --project "/gate/factory"'
    assert pc.commands("deploy", "lint", GATE, None) == [
        f'{tool} ruff check --no-cache --config "/gate/factory/pyproject.toml" deploy']
    assert pc.commands("deploy", "typecheck", GATE, None) == [
        f'{tool} pyright -p "/gate/factory/pyproject.toml" deploy']
    assert pc.commands("deploy", "test", GATE, "") == [
        "uv run --frozen --project backend pytest deploy/tests -q -p no:cacheprovider "
        "--cov --cov-config=deploy/.coveragerc --cov-report=xml:deploy/coverage.xml"]


def test_the_contract_still_needs_backend_and_frontend(product_repo):
    seen: list[str] = []

    def run(command, cwd):
        seen.append(command)
        coverage_repo(cwd)
        return 0, ""
    for name in DEPLOY_FILES:
        (product_repo / name).parent.mkdir(parents=True, exist_ok=True)
        (product_repo / name).write_text("")
    pc.run_step("test", product_repo, {"PRODUCT_PARTS": "backend deploy"}, GATE, "", run)
    assert not any(pc.API_CLIENT_SCRIPT in c for c in seen)


def test_deploy_coverage_names_repository_paths(tmp_path):
    root = Path(__file__).resolve().parents[2]
    report = tmp_path / "coverage.xml"
    done = subprocess.run(
        ["uv", "run", "--frozen", "--project", "backend", "pytest",
         "deploy/tests", "-q", "-p", "no:cacheprovider", "--cov",
         "--cov-config=deploy/.coveragerc", f"--cov-report=xml:{report}"],
        cwd=root, capture_output=True, text=True, timeout=300, check=False,
        env={k: v for k, v in os.environ.items() if not k.startswith(("VIRTUAL_ENV", "UV_"))})
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    names = {found.get("filename") for found in
             __import__("xml.etree.ElementTree").etree.ElementTree.parse(report).iter("class")}
    assert "deploy/deploy.py" in names, names
    assert not any(name.startswith("deploy/tests/") for name in names), names


def test_a_changelog_record_value_that_is_not_on_or_off_lets_lint_say_nothing(product_repo):
    # The gate names the bad value in its `not run  changelog` line (test_check_modes.py).
    changed_repo(product_repo, with_line=False)
    config = {"PRODUCT_PARTS": "backend", "CHANGELOG_RECORD": "yes"}
    assert pc.run_step("lint", product_repo, config, GATE, "HEAD~1",
                       lambda c, d: (0, "")) == (0, "")
