"""`make readiness`: the score of a repository, with a reason for every lost point.

Each test builds a small repository with real git in `tmp_path`. `gh` and the test run are
replaced by stand-ins, so nothing here reaches the network or runs a product's tests."""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import readiness as rd
from make_helpers import copy_makefiles
from readiness import Check, Tools

ROOT = Path(__file__).resolve().parents[2]
FILLED = "\n".join(f"Line {n} of real text about the project." for n in range(1, 13)) + "\n"
PROTECTION = ("api", "repos/o/r/branches/main/protection")


def write(path: Path, text: str = "x\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                           *args], capture_output=True, text=True, check=True)
    return done.stdout


def make_repo(tmp_path: Path, files: dict[str, str] | None = None, name: str = "repo") -> Path:
    root = tmp_path / name
    root.mkdir()
    git(root, "init", "-q")
    for rel, text in (files or {"README.md": "# x\n"}).items():
        write(root / rel, text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


def fake_gh(**answers):
    """answers: 'repo_view', 'run_list', 'run_view', 'api' -> (code, text) or a function."""
    calls: list[list[str]] = []

    def gh(args: list[str]):
        calls.append(args)
        key = {"repo": "repo_view", "run": f"run_{args[1]}" if len(args) > 1 else "run",
               "api": "api"}.get(args[0], args[0])
        answer = answers.get(key, (1, "no answer"))
        return answer(args) if callable(answer) else answer
    gh.calls = calls  # type: ignore[attr-defined]
    return gh


REPO_VIEW = (0, json.dumps({"nameWithOwner": "o/r", "defaultBranchRef": {"name": "main"}}))


def tools(gh=None, tests=(0, 1.0), allowed=True) -> Tools:
    return Tools(gh=gh or (lambda args: None), run_tests=lambda repo: tests,
                 tests_allowed=allowed)


def one(repo: Path, name: str, tl: Tools | None = None) -> Check:
    found = [c for c in rd.checks(repo, tl or tools()) if c.name == name]
    assert len(found) == 1, name
    return found[0]


# --- score

def c(area: str, result: str) -> Check:
    return Check(area, "n", result, "r")  # type: ignore[arg-type]


A = rd.AREAS


@pytest.mark.parametrize("checks, expected", [
    ([c(a, "pass") for a in A for _ in range(3)], (100, 100)),
    ([c(a, "pass") for a in A[1:] for _ in range(3)] + [c(A[0], "pass"), c(A[0], "pass"),
                                                          c(A[0], "fail")], (93, 100)),
    ([c(a, "pass") for a in A[1:]] + [c(A[0], "unknown")], (80, 80)),
    ([c(A[0], "pass"), c(A[0], "pass"), c(A[0], "unknown")]
     + [c(a, "pass") for a in A[1:]], (100, 100)),
    ([c(a, "unknown") for a in A], (0, 0)),
    ([c(a, "fail") for a in A], (0, 100)),
])
def test_score_gives_points_and_out_of(checks, expected):
    points, total = rd.score(checks)
    assert (rd.shown(points), total) == expected


def test_every_area_has_checks_in_the_table():
    names = {c.area for c in rd.checks(Path(ROOT), tools())}
    assert names == set(rd.AREAS)


def test_the_checks_are_these_in_this_order():
    assert [(c.area, c.name) for c in rd.checks(ROOT, tools())] == [
        (a, n) for a, n in rd.TABLE]
    assert [n for _, n in rd.TABLE] == [
        "CI install check green", ".env.example exists", "Lock files exist", "Tests exist",
        "Tests pass", "Unit tests within the limit", "Changed-line coverage is reported",
        "Coverage has not fallen over ten runs", "The gate has parts at this size",
        "Full gate within its time limit", "AGENTS.md under its target", "Guides exist",
        "Lint and format settings exist", "Map names every top folder",
        "Folder context files are short", "Architecture", "Developer guide", "User guide",
        "Secret scan and package audit required", "Control files have an owner",
        "Branch protection is on"]
    assert len(rd.TABLE) == 21


def test_the_size_checks_sit_in_their_areas():
    table = dict((name, area) for area, name in rd.TABLE)
    assert table["Map names every top folder"] == "Rules are written"
    assert table["Folder context files are short"] == "Rules are written"
    assert table["The gate has parts at this size"] == "Tests can be trusted"
    assert table["Full gate within its time limit"] == "Tests can be trusted"


def test_unknown_leaves_area_points_unchanged(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    found = rd.checks(repo, tools())
    [time] = [c for c in found if c.name == "Full gate within its time limit"]
    assert time.result == "unknown"
    area = [c for c in found if c.area == time.area]
    others = [c for c in area if c is not time]
    assert rd.area_points(area) == rd.area_points(others)


def test_share_reason_printed_on_pass():
    checks = [Check("Tests can be trusted", "The gate has parts at this size", "pass",
                    "share: 40% of 10 lines of source are in a gate part"),
              Check("Tests can be trusted", "Tests exist", "pass", "a reason not shown")]
    text = rd.report(checks)
    assert "  pass    The gate has parts at this size: share: 40% of 10 lines" in text
    assert "a reason not shown" not in text


def test_gate_time_figure_printed_on_pass():
    checks = [Check("Tests can be trusted", "Full gate within its time limit", "pass",
                    "median: 5.5 minutes, over the last 10 full gate runs; the limit is 15")]
    text = rd.report(checks)
    assert ("  pass    Full gate within its time limit: median: 5.5 minutes, "
            "over the last 10") in text


# --- report

def test_report_ends_with_the_score_and_gives_a_reason_for_every_loss(tmp_path):
    repo = make_repo(tmp_path)
    text = rd.report(rd.checks(repo, tools()))
    lines = text.splitlines()
    assert re.fullmatch(r"Readiness: \d+ out of \d+", lines[-1])
    for line in lines:
        if re.match(r"\s+(fail|unknown)\s", line):
            assert ": " in line and len(line.split(": ", 1)[1]) > 10, line
    assert "\x1b" not in text


def test_a_reason_is_one_line():
    text = rd.report([Check("Setup works", "x", "fail", "first\nsecond  third")])
    assert "first second third" in text and len(text.splitlines()) == 3


def test_report_when_nothing_could_be_read():
    only = [Check(a, "n", "unknown", "because") for a in rd.AREAS]
    assert rd.report(only).splitlines()[-1] == "Readiness: unknown (nothing could be read)"


# --- Setup works

WORKFLOW = "name: setup-check\non:\n  push:\n"


def ci_repo(tmp_path, name="setup-check"):
    return make_repo(tmp_path, {"README.md": "x", ".github/workflows/setup-check.yml":
                                f"name: {name}\non:\n  push:\n"})


def ci_gh(conclusion="success", status="completed", jobs=None, runs=True):
    jobs = jobs if jobs is not None else [{"name": "linux", "conclusion": "success"},
                                          {"name": "mac", "conclusion": "skipped"}]
    return fake_gh(
        repo_view=REPO_VIEW,
        run_list=(0, json.dumps([{"databaseId": 7, "status": status, "conclusion": conclusion}]
                                if runs else [])),
        run_view=(0, json.dumps({"jobs": jobs})))


def test_ci_passes_when_every_job_that_ran_succeeded_and_skipped_ones_do_not_count(tmp_path):
    assert one(ci_repo(tmp_path), "CI install check green", tools(ci_gh())).result == "pass"


def test_the_install_workflow_name_is_the_one_in_this_starter():
    text = (ROOT / ".github/workflows/setup-check.yml").read_text(encoding="utf-8")
    assert re.search(rf"^name: {rd.INSTALL_WORKFLOW_NAME}$", text, re.MULTILINE)


def test_ci_fails_with_the_job_that_failed(tmp_path):
    gh = ci_gh(conclusion="failure",
               jobs=[{"name": "linux", "conclusion": "failure"},
                     {"name": "m", "conclusion": "success"}])
    got = one(ci_repo(tmp_path), "CI install check green", tools(gh))
    assert got.result == "fail" and "linux" in got.reason


def test_ci_fails_when_the_run_is_green_but_a_job_is_not(tmp_path):
    gh = ci_gh(jobs=[{"name": "linux", "conclusion": "cancelled"}])
    assert one(ci_repo(tmp_path), "CI install check green", tools(gh)).result == "fail"


RUN_OPEN = '[{"databaseId": 1, "status": "in_progress", "conclusion": ""}]'
RUN_DONE = '[{"databaseId": 1, "status": "completed", "conclusion": "success"}]'


@pytest.mark.parametrize("gh", [
    None,
    fake_gh(repo_view=(1, "gh: not logged in")),
    fake_gh(repo_view=(0, "not json")),
    fake_gh(repo_view=REPO_VIEW, run_list=(1, "HTTP 403")),
    fake_gh(repo_view=REPO_VIEW, run_list=(0, "[]")),
    fake_gh(repo_view=REPO_VIEW, run_list=(0, RUN_OPEN)),
    fake_gh(repo_view=REPO_VIEW, run_list=(0, RUN_DONE), run_view=(1, "boom")),
    fake_gh(repo_view=REPO_VIEW, run_list=(0, '{"oops": 1}')),
], ids=range(8))
def test_ci_is_unknown_when_gh_cannot_answer(tmp_path, gh):
    got = one(ci_repo(tmp_path), "CI install check green", tools(gh))
    assert got.result == "unknown" and got.reason.endswith(".") or got.reason


def test_ci_is_unknown_without_such_a_workflow(tmp_path):
    repo = make_repo(tmp_path, {"README.md": "x", ".github/workflows/other.yml": "name: other\n"})
    got = one(repo, "CI install check green", tools(ci_gh()))
    assert got.result == "unknown" and "no such workflow" in got.reason


def test_ci_is_unknown_without_gh(tmp_path):
    got = one(ci_repo(tmp_path), "CI install check green", tools(None))
    assert got.result == "unknown" and "gh" in got.reason


def test_env_example(tmp_path):
    ok = make_repo(tmp_path, {".env.example": "A=1\n"})
    assert one(ok, ".env.example exists").result == "pass"
    got = one(make_repo(tmp_path, name="b"), ".env.example exists")
    assert got.result == "fail" and ".env.example" in got.reason


GROUPS = '[project]\nname="a"\ndependencies=[]\n[dependency-groups]\ndev=["pytest"]\n'
PYPROJECT = '[project]\nname = "a"\nversion = "1"\ndependencies = ["fastapi"]\n'


@pytest.mark.parametrize("files", [
    {"pyproject.toml": PYPROJECT, "uv.lock": "x"},
    {"a/pyproject.toml": PYPROJECT, "a/poetry.lock": "x"},
    {"pyproject.toml": GROUPS, "uv.lock": "x"},
    {"web/package.json": '{"devDependencies": {"vite": "1"}}', "web/pnpm-lock.yaml": "x"},
    {"package.json": '{"dependencies": {"a": "1"}}', "package-lock.json": "x"},
    {"package.json": '{"dependencies": {"a": "1"}}', "yarn.lock": "x"},
    {"package.json": '{"name": "nothing"}', "pnpm-lock.yaml": "x"},
    {"go.mod": "module a\n", "go.sum": "x"},
    {"svc/go.sum": "x"}, {"pkg/factory/go.sum": "x"},
    {"Cargo.lock": "x"}, {"Gemfile.lock": "x"}, {"composer.lock": "x"}, {"bun.lock": "x"},
    {"npm-shrinkwrap.json": "{}"},
])
def test_lock_files_pass(tmp_path, files):
    assert one(make_repo(tmp_path, files), "Lock files exist").result == "pass"


@pytest.mark.parametrize("files, word", [
    ({"pyproject.toml": PYPROJECT}, "pyproject.toml"),
    ({"web/package.json": '{"dependencies": {"a": "1"}}'}, "web/package.json"),
    ({"a/pyproject.toml": PYPROJECT, "uv.lock": "x"}, "a/pyproject.toml"),
    ({"README.md": "x"}, "no lock file"),
    ({"pyproject.toml": "this is [not toml"}, "pyproject.toml"),
    ({"package.json": "{broken", "pnpm-lock.yaml": "x"}, "package.json"),
])
def test_lock_files_fail_and_name_the_file(tmp_path, files, word):
    got = one(make_repo(tmp_path, files), "Lock files exist")
    assert got.result == "fail" and word in got.reason


def test_lock_files_ignore_the_factorys_own_files(tmp_path):
    repo = make_repo(tmp_path, {"factory/pyproject.toml": PYPROJECT, "factory/uv.lock": "x",
                                "README.md": "x"})
    got = one(repo, "Lock files exist")
    assert got.result == "fail" and "no lock file" in got.reason


def test_lock_files_read_only_tracked_files(tmp_path):
    repo = make_repo(tmp_path, {"README.md": "x", ".gitignore": "node_modules/\n.venv/\n"})
    write(repo / "node_modules/p/package.json", '{"dependencies": {"a": "1"}}')
    write(repo / ".venv/pyproject.toml", PYPROJECT)
    write(repo / "untracked/pyproject.toml", PYPROJECT)
    got = one(repo, "Lock files exist")
    assert "node_modules" not in got.reason and ".venv" not in got.reason
    assert "untracked" not in got.reason and "no lock file" in got.reason


# --- Tests can be trusted

@pytest.mark.parametrize("name", ["test_a.py", "a/b_test.py", "x.test.ts", "x.test.tsx",
                                  "web/y.spec.ts", "y.spec.tsx"])
def test_tests_exist(tmp_path, name):
    assert one(make_repo(tmp_path, {name: "x"}), "Tests exist").result == "pass"


# A project the installer set up may be plain JavaScript or Go (plan 7a, Task 5: the sample's
# tests are test.js and test.node.js).
@pytest.mark.parametrize("name", ["test.js", "test.node.js", "x.test.js", "lib/y.spec.js",
                                  "z.test.mjs", "z.test.cjs", "pkg/a_test.go"])
def test_tests_exist_in_javascript_and_go(tmp_path, name):
    assert one(make_repo(tmp_path, {name: "x"}), "Tests exist").result == "pass"


@pytest.mark.parametrize("name", ["latest.js", "contest.js", "test.json", "src/testing.js"])
def test_a_file_that_only_looks_like_a_test_is_not_one(tmp_path, name):
    assert one(make_repo(tmp_path, {name: "x"}), "Tests exist").result == "fail"


# Review of #85, M1: Jest's __tests__/ folder, mocha's test/ folder, and the .m/.c variants.
@pytest.mark.parametrize("name", ["__tests__/a.js", "src/__tests__/b.tsx", "test/index.js",
                                  "tests/helper.mjs", "x.spec.mjs", "x.spec.cjs", "x.test.mts",
                                  "x.test.cts", "x.spec.mts"])
def test_tests_exist_in_test_folders_and_module_variants(tmp_path, name):
    assert one(make_repo(tmp_path, {name: "x"}), "Tests exist").result == "pass"


# Review of #85, M2 and M3: settings files named like tests, data in a test folder, and
# vendored code are no tests.
@pytest.mark.parametrize("name", ["test.config.js", "test.setup.js", "test/fixture.json",
                                  "vendor/lib/a.test.js", "vendor/x_test.go",
                                  # Review of #91: m1 and m2.
                                  "tests/__init__.py", "tests/conftest.py",
                                  "test/test.config.js", "test/vendor/a.js"])
def test_settings_data_and_vendored_files_are_no_tests(tmp_path, name):
    assert one(make_repo(tmp_path, {name: "x"}), "Tests exist").result == "fail"


def test_tests_do_not_exist_when_only_factory_or_vendor_folders_hold_them(tmp_path):
    repo = make_repo(tmp_path, {"factory/tests/test_a.py": "x", "node_modules/a/b.test.ts": "x",
                                ".venv/lib/test_c.py": "x", "README.md": "x"})
    got = one(repo, "Tests exist")
    assert got.result == "fail" and "no test file" in got.reason


PRODUCT = {"factory/scripts/product_check.py": "x", "Makefile": "test:\n\t@echo hi\n",
           "test_a.py": "x"}


def test_tests_pass_when_the_run_exits_zero(tmp_path):
    repo = make_repo(tmp_path, PRODUCT)
    assert one(repo, "Tests pass", tools(tests=(0, 3.0))).result == "pass"


@pytest.mark.parametrize("code", [124, 126, 127])
def test_a_run_that_timed_out_or_did_not_start_is_unknown(tmp_path, code):
    got = one(make_repo(tmp_path, PRODUCT), "Tests pass", tools(tests=(code, 3.0)))
    assert got.result == "unknown" and str(code) in got.reason


def test_the_real_run_reports_a_missing_make_as_127(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, {"factory/scripts/product_check.py": "x",
                                "Makefile": "test:\n\t@true\n"})
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    assert rd.real_run_tests(repo)[0] == 127  # type: ignore[index]


def test_tests_fail_with_the_exit_code(tmp_path):
    got = one(make_repo(tmp_path, PRODUCT), "Tests pass", tools(tests=(2, 3.0)))
    assert got.result == "fail" and "2" in got.reason


def test_tests_pass_and_limit_fail_when_no_test_exists(tmp_path):
    repo = make_repo(tmp_path)
    for name in ("Tests pass", "Unit tests within the limit"):
        got = one(repo, name, tools(tests=None))
        assert got.result == "fail" and "no test" in got.reason


def test_tests_are_unknown_without_a_known_test_command(tmp_path):
    repo = make_repo(tmp_path, {"test_a.py": "x", ".factory/config.env":
                                "UNIT_TEST_LIMIT_SECONDS=60\n"})
    for name in ("Tests pass", "Unit tests within the limit"):
        got = one(repo, name, tools(tests=None))
        assert got.result == "unknown" and "test command" in got.reason


def test_tests_are_run_once_for_both_checks(tmp_path):
    repo = make_repo(tmp_path, PRODUCT)
    seen: list[Path] = []
    tl = Tools(gh=lambda a: None, run_tests=lambda r: (seen.append(r), (0, 1.0))[1])
    rd.checks(repo, tl)
    assert len(seen) == 1


def test_tests_are_not_run_when_not_allowed(tmp_path):
    repo = make_repo(tmp_path, PRODUCT)
    seen: list[Path] = []
    tl = Tools(gh=lambda a: None, run_tests=lambda r: seen.append(r) or (0, 1.0),
               tests_allowed=False)
    wanted = ("Tests pass", "Unit tests within the limit")
    found = [c for c in rd.checks(repo, tl) if c.name in wanted]
    assert not seen and all(c.result == "unknown" for c in found)
    assert all(c.reason == rd.NOT_RUN for c in found)
    assert rd.NOT_RUN == ("not run: pass --run-tests to run the tests of this repository "
                          "(that runs its code)")


def limit_repo(tmp_path, value=None):
    files = dict(PRODUCT)
    if value is not None:
        files[".factory/config.env"] = f"UNIT_TEST_LIMIT_SECONDS={value}\n"
    return make_repo(tmp_path, files)


@pytest.mark.parametrize("seconds, result", [(60.0, "pass"), (59.9, "pass"), (60.5, "fail")])
def test_unit_tests_within_the_limit(tmp_path, seconds, result):
    got = one(limit_repo(tmp_path, 60), "Unit tests within the limit", tools(tests=(0, seconds)))
    assert got.result == result
    if result == "fail":
        assert "60" in got.reason


@pytest.mark.parametrize("value", [None, "", "fast", "-5", "0"])
def test_the_limit_is_unknown_without_a_usable_number(tmp_path, value):
    got = one(limit_repo(tmp_path, value), "Unit tests within the limit")
    assert got.result == "unknown" and "UNIT_TEST_LIMIT_SECONDS" in got.reason


def test_coverage_is_reported(tmp_path):
    cfg = "PRODUCT_PARTS=backend\nREQUIRED_STEPS=lint test\n"
    assert one(make_repo(tmp_path, {".factory/config.env": cfg}),
               "Changed-line coverage is reported").result == "pass"


@pytest.mark.parametrize("cfg", ["PRODUCT_PARTS=\nREQUIRED_STEPS=test\n",
                                 "PRODUCT_PARTS=backend\nREQUIRED_STEPS=lint\n",
                                 "PRODUCT_PARTS=backend\nREQUIRED_STEPS=\n", None])
def test_coverage_is_not_reported(tmp_path, cfg):
    files = {".factory/config.env": cfg} if cfg else {"README.md": "x"}
    got = one(make_repo(tmp_path, files), "Changed-line coverage is reported")
    assert got.result == "fail" and got.reason


def test_coverage_history_is_always_unknown(tmp_path):
    got = one(make_repo(tmp_path), "Coverage has not fallen over ten runs")
    assert got.result == "unknown" and got.reason == "no stored runs yet (Phase 4)"


# --- Rules are written

def test_agents_file(tmp_path):
    assert one(make_repo(tmp_path, {"AGENTS.md": "rule\n" * 150}),
               "AGENTS.md under its target").result == "pass"
    for name, text, word in (("a", "rule\n" * 151, "151"), ("b", "  \n\n", "empty"),
                             ("c", None, "no AGENTS.md")):
        repo = make_repo(tmp_path, {"AGENTS.md": text} if text else {"README.md": "x"}, name)
        got = one(repo, "AGENTS.md under its target")
        assert got.result == "fail" and word in got.reason


def test_guides(tmp_path):
    assert one(make_repo(tmp_path, {"docs/guides/a.md": "text"}), "Guides exist").result == "pass"
    for name, files in (("a", {"docs/guides/a.md": " \n"}), ("b", {"docs/guides/a.txt": "t"}),
                        ("c", {"README.md": "x"})):
        got = one(make_repo(tmp_path, files, name), "Guides exist")
        assert got.result == "fail" and "docs/guides" in got.reason


@pytest.mark.parametrize("files", [
    {"ruff.toml": "x"}, {"b/ruff.toml": "x"}, {"pyproject.toml": "[tool.ruff]\nline-length=99\n"},
    {"eslint.config.mjs": "x"}, {".eslintrc.json": "{}"}, {"biome.json": "{}"},
    {".prettierrc": "{}"}, {".prettierrc.yaml": "a: 1"},
    {".golangci.yml": "x"}, {".golangci.yaml": "x"}, {".golangci.toml": "x"},
    {"hack/golangci.yaml": "x"}, {".golangci.json": "{}"}, {"golangci.yml": "x"},
    {"golangci.toml": "x"}, {"internal/factory/.golangci.yml": "x"}])
def test_lint_settings_pass(tmp_path, files):
    assert one(make_repo(tmp_path, files), "Lint and format settings exist").result == "pass"


def test_lint_settings_fail(tmp_path):
    repo = make_repo(tmp_path, {"pyproject.toml": '[project]\nname="a"\n'})
    got = one(repo, "Lint and format settings exist")
    assert got.result == "fail" and "ruff" in got.reason


def test_lint_settings_ignore_the_factorys_own_files(tmp_path):
    repo = make_repo(tmp_path, {"factory/pyproject.toml": "[tool.ruff]\nline-length=99\n",
                                "factory/ruff.toml": "x", "README.md": "x"})
    got = one(repo, "Lint and format settings exist")
    assert got.result == "fail" and "ruff" in got.reason


def test_a_go_repository_passes_both_checks(tmp_path):
    repo = make_repo(tmp_path, {"go.mod": "module a\n", "go.sum": "x", ".golangci.yml": "x",
                                "factory/pyproject.toml": PYPROJECT, "factory/uv.lock": "x"})
    assert one(repo, "Lock files exist").result == "pass"
    assert one(repo, "Lint and format settings exist").result == "pass"


# --- Docs exist

DOCS = (("Architecture", "docs/architecture.md"), ("Developer guide", "docs/developer-guide.md"),
        ("User guide", "docs/user-guide.md"))


def test_the_marker_comes_from_the_templates():
    """The templates have no `<fill in`. What they keep until a person writes over it is the
    copy note on top and one instruction line under each heading."""
    for _, rel in DOCS:
        template = (ROOT / "docs/template" / Path(rel).name).read_text(encoding="utf-8")
        marks = rd.unfilled_lines(template)
        assert any(line.startswith(rd.COPY_NOTE) for line in marks) and len(marks) >= 4


@pytest.mark.parametrize("name, rel", DOCS)
def test_docs_pass_when_filled(tmp_path, name, rel):
    assert one(make_repo(tmp_path, {rel: FILLED}), name).result == "pass"


@pytest.mark.parametrize("name, rel", DOCS)
def test_the_copied_template_does_not_pass(tmp_path, name, rel):
    text = (ROOT / "docs/template" / Path(rel).name).read_text(encoding="utf-8")
    got = one(make_repo(tmp_path, {rel: text}), name)
    assert got.result == "fail" and "not filled in" in got.reason


@pytest.mark.parametrize("name, rel", DOCS)
def test_docs_fail_when_missing_or_short(tmp_path, name, rel):
    got = one(make_repo(tmp_path, {"README.md": "x"}), name)
    assert got.result == "fail" and rel in got.reason
    got = one(make_repo(tmp_path, {rel: "a\n\nb\n" * 3}, "b"), name)
    assert got.result == "fail" and "10" in got.reason


def test_a_long_template_line_is_cut_at_a_word_with_a_dots_sign(tmp_path):
    long = "Write two or three sentences: who uses it and what it does for them, and more words."
    template = f"# T\n\n{long}\n"
    repo = make_repo(tmp_path, {"docs/template/architecture.md": template,
                                "docs/architecture.md": FILLED + long + "\n"})
    got = one(repo, "Architecture")
    assert "'Write two or three sentences: who uses it and what…'" in got.reason
    short = make_repo(tmp_path, {"docs/template/architecture.md": "# T\n\nWrite it.\n",
                                 "docs/architecture.md": FILLED + "Write it.\n"}, "s")
    assert "'Write it.'" in one(short, "Architecture").reason


def test_a_half_filled_doc_fails_on_the_line_left_over(tmp_path):
    template = (ROOT / "docs/template/architecture.md").read_text(encoding="utf-8")
    left = [x for x in rd.unfilled_lines(template) if not x.startswith(rd.COPY_NOTE)][0]
    got = one(make_repo(tmp_path, {"docs/architecture.md": FILLED + left + "\n"}), "Architecture")
    assert got.result == "fail"


# --- Safety

def test_secret_scan_and_audit_are_required(tmp_path):
    ok = make_repo(tmp_path, {".factory/config.env": "REQUIRED_STEPS=lint secret_scan dep_audit\n"})
    assert one(ok, "Secret scan and package audit required").result == "pass"
    for n, cfg in enumerate(("REQUIRED_STEPS=lint secret_scan\n", "REQUIRED_STEPS=dep_audit\n")):
        repo = make_repo(tmp_path, {".factory/config.env": cfg}, f"r{n}")
        got = one(repo, "Secret scan and package audit required")
        assert got.result == "fail" and ("dep_audit" in got.reason or "secret_scan" in got.reason)
    got = one(make_repo(tmp_path, name="none"), "Secret scan and package audit required")
    assert got.result == "fail" and ".factory/config.env" in got.reason


OWNERS = "/.github/  @me\n/factory/ @me\n/.factory/config.env @me\n"


@pytest.mark.parametrize("where", ["CODEOWNERS", "docs/CODEOWNERS", ".github/CODEOWNERS"])
def test_control_files_have_an_owner(tmp_path, where):
    repo = make_repo(tmp_path, {where: OWNERS, "factory/a.py": "x",
                                ".factory/config.env": "A=1\n"})
    assert one(repo, "Control files have an owner").result == "pass"


@pytest.mark.parametrize("text, word", [
    ("# nothing\n", ".github"), ("/.github/\n", ".github"), ("/factory/ @me\n", ".github"),
    ("/.github/ @me\n", "/factory/"), ("/.github/ @me\n/factory/ @me\n", "/.factory/config.env"),
    ("# /.github/ @me\n/factory/ @me\n/.factory/config.env @me\n", ".github")])
def test_control_files_without_an_owner_fail(tmp_path, text, word):
    repo = make_repo(tmp_path, {"CODEOWNERS": text, "factory/a.py": "x",
                                ".factory/config.env": "A=1\n"})
    got = one(repo, "Control files have an owner")
    assert got.result == "fail" and word in got.reason


def test_only_the_control_files_that_exist_are_asked_for(tmp_path):
    repo = make_repo(tmp_path, {"CODEOWNERS": ".github/ @me\n"})
    assert one(repo, "Control files have an owner").result == "pass"
    assert one(make_repo(tmp_path, name="x"), "Control files have an owner").result == "fail"


def test_branch_protection_on(tmp_path):
    gh = fake_gh(repo_view=REPO_VIEW, api=(0, "{}"))
    assert one(make_repo(tmp_path), "Branch protection is on", tools(gh)).result == "pass"
    assert ["api", PROTECTION[1]] in gh.calls


def test_branch_protection_off_is_a_fail_only_on_404(tmp_path):
    repo = make_repo(tmp_path)
    got = one(repo, "Branch protection is on",
              tools(fake_gh(repo_view=REPO_VIEW, api=(1, "gh: Not Found (HTTP 404)"))))
    assert got.result == "fail" and "main" in got.reason


@pytest.mark.parametrize("gh", [
    None, fake_gh(repo_view=(1, "no git remote")),
    fake_gh(repo_view=REPO_VIEW, api=(1, "gh: Forbidden (HTTP 403)")),
    fake_gh(repo_view=REPO_VIEW, api=(1, "something odd")),
    fake_gh(repo_view=REPO_VIEW, api=(124, "timed out")),
    fake_gh(repo_view=(0, '{"nameWithOwner": "o/r"}')),
], ids=range(6))
def test_branch_protection_is_unknown_when_gh_cannot_say(tmp_path, gh):
    assert one(make_repo(tmp_path), "Branch protection is on", tools(gh)).result == "unknown"


@pytest.mark.parametrize("text", [
    "Bad credentials (HTTP 401) 140.82.4041",
    'Get "https://api.github.com/x": dial tcp: lookup api.github.com: i/o timeout port 14043',
    "gh: Forbidden (HTTP 403)", "HTTP 4040", "error 404 somewhere"])
def test_only_http_404_as_a_whole_token_is_a_fail(tmp_path, text):
    gh = fake_gh(repo_view=REPO_VIEW, api=(1, text))
    got = one(make_repo(tmp_path), "Branch protection is on", tools(gh))
    assert got.result == "unknown" and "\n" not in got.reason


def test_http_404_is_a_fail_and_other_answers_give_gh_first_line(tmp_path):
    gh = fake_gh(repo_view=REPO_VIEW, api=(1, "gh: Not Found (HTTP 404)\nmore"))
    assert one(make_repo(tmp_path), "Branch protection is on", tools(gh)).result == "fail"
    gh = fake_gh(repo_view=REPO_VIEW, api=(1, "gh: Bad thing (HTTP 401)\nsecond"))
    got = one(make_repo(tmp_path, name="b"), "Branch protection is on", tools(gh))
    assert "Bad thing" in got.reason and "second" not in got.reason


def test_a_404_without_a_readable_remote_is_not_a_fail(tmp_path):
    gh = fake_gh(repo_view=(1, "HTTP 404"), api=(1, "HTTP 404"))
    assert one(make_repo(tmp_path), "Branch protection is on", tools(gh)).result == "unknown"


def test_a_token_is_never_in_the_output(tmp_path):
    gh = fake_gh(repo_view=(1, "bad credentials ghp_SECRETSECRET"))
    text = rd.report(rd.checks(make_repo(tmp_path), tools(gh)))
    assert "ghp_" not in text


# --- the whole thing

def test_a_folder_with_one_python_file_gets_a_score_and_full_sentences(tmp_path):
    repo = make_repo(tmp_path, {"a.py": "def f():\n    return 1\n"})
    found = rd.checks(repo, tools(tests=None))
    text = rd.report(found)
    assert "Traceback" not in text and re.search(r"Readiness: \d+ out of \d+", text)
    for check in found:
        if check.result != "pass":
            assert check.reason[:1].isalnum() or check.reason[:1] in ".`"
            assert len(check.reason.split()) >= 3, check


def test_a_check_that_raises_becomes_unknown_and_the_others_stay(tmp_path, monkeypatch):
    def boom(repo, ctx):
        raise ValueError("secret detail")
    monkeypatch.setitem(rd.CHECKS, ".env.example exists", boom)
    found = rd.checks(make_repo(tmp_path), tools())
    got = [c for c in found if c.name == ".env.example exists"][0]
    assert got.result == "unknown" and got.reason == "the check itself failed: ValueError"
    assert len(found) == len(rd.TABLE) and len({c.name for c in found}) == len(rd.TABLE)


def run_main(args, tl=None):
    return rd.main(args, tl or tools())


def test_main_prints_and_exits_0(tmp_path, capsys):
    repo = make_repo(tmp_path)
    assert run_main(["--repo", str(repo)]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[-1].startswith("Readiness: ")


def test_main_is_the_same_twice(tmp_path, capsys):
    repo = make_repo(tmp_path)
    run_main(["--repo", str(repo)])
    first = capsys.readouterr().out
    run_main(["--repo", str(repo)])
    assert capsys.readouterr().out == first


def test_main_prints_unknown_when_nothing_could_be_read(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(rd, "checks", lambda repo, tl: [Check(a, "n", "unknown", "why")
                                                         for a in rd.AREAS])
    assert run_main(["--repo", str(make_repo(tmp_path))]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "Readiness: unknown (nothing could be read)")


def test_main_stops_with_2_and_one_line(tmp_path, capsys):
    plain = tmp_path / "plain"
    plain.mkdir()
    a_file = write(tmp_path / "file.txt")
    for target in (tmp_path / "missing", a_file, plain):
        assert run_main(["--repo", str(target)]) == 2
        captured = capsys.readouterr()
        assert captured.out == "" and len(captured.err.strip().splitlines()) == 1


def test_another_repository_is_not_run_unless_asked(tmp_path):
    seen = []
    tl = Tools(gh=lambda a: None, run_tests=lambda r: seen.append(r) or (0, 1.0))
    repo = make_repo(tmp_path, PRODUCT)
    resolved = rd.tools_for(repo, run_tests=False, base=tl)
    assert resolved.tests_allowed is False
    assert rd.tools_for(repo, run_tests=True, base=tl).tests_allowed is True
    assert rd.tools_for(rd.DEFAULT_ROOT, run_tests=False, base=tl).tests_allowed is True


def test_the_starter_itself_is_the_folder_of_the_script():
    assert rd.DEFAULT_ROOT == ROOT


def tree_state(repo: Path) -> str:
    return subprocess.run(["git", "-C", str(repo), "status", "--porcelain",
                           "--untracked-files=all", "--ignored"],
                          capture_output=True, text=True, check=True).stdout


def test_the_score_changes_nothing_in_the_tree(tmp_path, capsys):
    files = {**PRODUCT, "docs/guides/a.md": "t", "CODEOWNERS": OWNERS, ".gitignore": "ign/\n",
             ".factory/config.env": "PRODUCT_PARTS=backend\n", "pyproject.toml": PYPROJECT}
    repo = make_repo(tmp_path, files)
    write(repo / "ign/file.txt")
    write(repo / "untracked.txt")
    before = tree_state(repo)
    index = (repo / ".git/index").read_bytes()
    gh = fake_gh(repo_view=REPO_VIEW, api=(0, "{}"))
    assert run_main(["--repo", str(repo)], tools(gh)) == 0
    assert tree_state(repo) == before
    assert (repo / ".git/index").read_bytes() == index
    assert sorted(p.name for p in repo.iterdir()) == sorted(
        n for n in ("ign", "untracked.txt", ".git", "docs", "factory", "Makefile", "test_a.py",
                    "CODEOWNERS", ".gitignore", ".factory", "pyproject.toml"))


# --- the real commands

def show_env(tmp_path):
    out = tmp_path / "env.json"
    return out, [sys.executable, "-c",
                 f"import json, os; open({str(out)!r}, 'w').write(json.dumps(dict(os.environ)))"]


def test_children_run_without_the_variables_of_the_make_that_started_the_script(
        tmp_path, monkeypatch):
    for key in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEOVERRIDES", "VIRTUAL_ENV", "REPO",
                "RUN_TESTS"):
        monkeypatch.setenv(key, "1")
    monkeypatch.setenv("KEEP_ME", "yes")
    out, command = show_env(tmp_path)
    code, _ = rd.run_command(command, tmp_path)
    seen = json.loads(out.read_text())
    assert code == 0 and seen["KEEP_ME"] == "yes"
    assert not {"MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEOVERRIDES", "VIRTUAL_ENV", "REPO",
                "RUN_TESTS"} & set(seen)


def test_the_real_test_run_needs_the_product_check_and_a_test_target(tmp_path):
    assert rd.real_run_tests(make_repo(tmp_path)) is None
    assert rd.real_run_tests(make_repo(tmp_path, {"Makefile": "test:\n\t@true\n"}, "b")) is None
    assert rd.real_run_tests(make_repo(
        tmp_path, {"factory/scripts/product_check.py": "x", "Makefile": "all:\n"}, "c")) is None


def test_the_real_test_run_runs_make_test_in_the_folder(tmp_path):
    repo = make_repo(tmp_path, {"factory/scripts/product_check.py": "x",
                                "Makefile": "test:\n\t@echo ran > ran.txt\n"})
    code, seconds = rd.real_run_tests(repo)  # type: ignore[misc]
    assert code == 0 and seconds >= 0 and (repo / "ran.txt").read_text() == "ran\n"


def test_the_real_test_run_reports_a_failing_make(tmp_path):
    repo = make_repo(tmp_path, {"factory/scripts/product_check.py": "x",
                                "Makefile": "test:\n\t@exit 3\n"})
    code, _ = rd.real_run_tests(repo)  # type: ignore[misc]
    assert code != 0


def test_the_real_gh_has_a_timeout_and_survives_a_missing_program(tmp_path, monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(kwargs, command=command)
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])
    monkeypatch.setattr(subprocess, "run", fake_run)
    got = rd.real_gh(tmp_path)(["repo", "view"])
    assert seen["timeout"] == 10 and seen["cwd"] == tmp_path and seen["command"][0] == "gh"
    assert seen["stdin"] == subprocess.DEVNULL and "shell" not in seen
    assert got is not None and got[0] != 0

    def missing(command, **kwargs):
        raise FileNotFoundError("gh")
    monkeypatch.setattr(subprocess, "run", missing)
    assert rd.real_gh(tmp_path)(["repo", "view"]) is None


def test_gh_failures_never_become_a_fail_or_a_traceback(tmp_path):
    def broken(args):
        raise OSError("disk")
    tl = Tools(gh=broken, run_tests=lambda r: None)
    found = rd.checks(make_repo(tmp_path), tl)
    by = {c.name: c for c in found}
    assert by["Branch protection is on"].result == "unknown"
    assert by["CI install check green"].result == "unknown"


def test_a_git_directory_in_the_environment_does_not_change_the_scored_repository(
        tmp_path, monkeypatch, capsys):
    other = make_repo(tmp_path, {"other.txt": "x"}, "other")
    mine = make_repo(tmp_path, {".env.example": "A=1\n"}, "mine")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    assert run_main(["--repo", str(mine)]) == 0
    assert "pass    .env.example exists" in capsys.readouterr().out
    assert "Lock files exist: no lock file" in rd.report(rd.checks(mine, tools()))
    out, command = show_env(tmp_path)
    rd.run_command(command, tmp_path)
    assert not [k for k in json.loads(out.read_text()) if k.startswith("GIT_")]


def test_the_real_gh_runs_without_git_variables(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setenv("GIT_DIR", "/elsewhere")
    monkeypatch.setattr(subprocess, "run", lambda c, **kw: seen.update(kw) or (_ for _ in ()).throw(
        FileNotFoundError()))
    rd.real_gh(tmp_path)(["repo", "view"])
    assert not [k for k in seen["env"] if k.startswith("GIT_")]


def test_the_script_runs_as_a_program(tmp_path):
    repo = make_repo(tmp_path, {"a.py": "def f():\n    return 1\n"})
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "git").symlink_to(shutil.which("git") or "git")  # a PATH with git and no gh
    done = subprocess.run([sys.executable, str(ROOT / "factory/scripts/readiness.py"),
                           "--repo", str(repo)], capture_output=True, text=True, check=False,
                          env={**os.environ, "PATH": str(bin_dir)}, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[-1].startswith("Readiness: ")


# --- make

def clean_env(**extra: str) -> dict[str, str]:
    drop = ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEOVERRIDES", "REPO", "RUN_TESTS")
    return {**{k: v for k, v in os.environ.items() if k not in drop}, **extra}


def this_python(script: Path) -> str:
    """The words that run a script with the python that runs the tests. An empty machine has
    no `python3` of its own on the search path, only the one uv brings."""
    return f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}"


def test_the_makefile_passes_the_repo_through_the_environment(tmp_path):
    copy_makefiles(tmp_path)
    (tmp_path / "show.py").write_text("import json, sys; print(json.dumps(sys.argv[1:]))")
    shown = this_python(tmp_path / "show.py")
    for value in ("x; touch planted", "`touch planted`", "$$(touch planted)", "a b"):
        done = subprocess.run(["make", "-s", "readiness", f"FACTORY_RUN={shown}",
                               f"REPO={value}"], cwd=tmp_path, capture_output=True, text=True,
                              check=False, env=clean_env())
        assert done.returncode == 0, done.stderr
        assert not (tmp_path / "planted").exists()
        words = json.loads(done.stdout.splitlines()[-1])
        assert words[-2:] == ["--repo", value.replace("$$", "$")]
        assert "--run-tests" not in words


def test_the_makefile_without_repo_scores_the_starter_and_passes_run_tests(tmp_path):
    copy_makefiles(tmp_path)
    (tmp_path / "show.py").write_text("import json, sys; print(json.dumps(sys.argv[1:]))")
    shown = this_python(tmp_path / "show.py")
    done = subprocess.run(["make", "-s", "readiness", f"FACTORY_RUN={shown}"], cwd=tmp_path,
                          capture_output=True, text=True, check=False,
                          env=clean_env(REPO="from-the-environment"))
    words = json.loads(done.stdout.splitlines()[-1])
    assert "--repo" not in words and "from-the-environment" not in done.stdout
    done = subprocess.run(["make", "-s", "readiness", f"FACTORY_RUN={shown}", "REPO=x",
                           "RUN_TESTS=1"], cwd=tmp_path, capture_output=True, text=True,
                          check=False, env=clean_env())
    assert "--run-tests" in json.loads(done.stdout.splitlines()[-1])


# --- the guide

GUIDE = ROOT / "docs/guides/readiness.md"


def test_the_guide_names_every_check_and_no_other():
    guide = GUIDE.read_text(encoding="utf-8")
    rows = re.findall(r"^\| `?([^|`]+?)`? \|", guide.split("## The checks", 1)[1]
                      .split("\n## ", 1)[0], re.MULTILINE)
    rows = [r for r in rows if r not in ("Check",) and not set(r) <= set("- ")]
    assert rows == [name for _, name in rd.TABLE]


def test_the_guide_says_what_it_must():
    guide = GUIDE.read_text(encoding="utf-8")
    for words in ("advice", "--run-tests", "runs its code", "UNIT_TEST_LIMIT_SECONDS",
                  "out of", "CODEOWNERS", "make readiness REPO="):
        assert words in guide, words


def test_the_limit_is_set_in_the_settings_file():
    from check import read_config
    value = read_config(ROOT / ".factory/config.env")["UNIT_TEST_LIMIT_SECONDS"]
    assert value.isdigit() and int(value) % 10 == 0


# final fix wave, M1: the limit check reads the exit code of the run, as "Tests pass" does

@pytest.mark.parametrize("code", [124, 126, 127])
def test_a_run_that_did_not_finish_is_unknown_for_the_limit_too(tmp_path, code):
    for seconds in (1.0, 1800.0):       # not a pass for a fast one, not a fail for a slow one
        folder = tmp_path / f"run-{int(seconds)}"
        folder.mkdir()
        found = {c.name: c for c in rd.checks(limit_repo(folder, 60),
                                              tools(tests=(code, seconds)))}
        got = found["Unit tests within the limit"]
        assert got.result == "unknown", got
        assert "did not finish" in got.reason and str(code) in got.reason
        assert found["Tests pass"].reason == got.reason


@pytest.mark.parametrize("seconds", [1.0, 500.0])
def test_a_run_whose_tests_failed_is_not_timed(tmp_path, seconds):
    got = one(limit_repo(tmp_path, 60), "Unit tests within the limit",
              tools(tests=(1, seconds)))
    assert got.result == "unknown", got
    assert "failed" in got.reason and "exit code 1" in got.reason


def test_the_guide_says_what_the_limit_check_does_with_a_run_that_did_not_pass():
    text = GUIDE.read_text(encoding="utf-8")
    (line,) = [row for row in text.splitlines() if "124, 126 or 127" in row]
    assert "both checks" in line
    (line,) = [row for row in text.splitlines() if "is not timed" in row]
    assert "Unit tests within the limit" in line and "`unknown`" in line
