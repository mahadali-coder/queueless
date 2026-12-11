"""Issue #401: only the tests a change can affect, for fast feedback; the gate still runs all."""
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import affected_tests
from gate_helpers import git

TOP = Path(__file__).resolve().parents[2]
PRODUCT = ('uv run --frozen --project "$FACTORY_GATE/factory" python '
           '"$FACTORY_GATE/factory/scripts/product_check.py" test')
STARTER = {"TEST_CMD": f"uv run --frozen --project factory pytest factory/tests -q && {PRODUCT}",
           "FACTORY_TESTS": "always", "PRODUCT_PARTS": "backend frontend deploy"}
CHANGED = "changed since the factory test map was made (testmon cannot trace it): all of them run"


def write(root, name, text="x\n"):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def starter(repo):
    """`repo` with the files of each part on main; then a branch `work`."""
    for name in ("factory/scripts/a.py", "factory/scripts/b.py", "factory/scripts/tool.py",
                 "factory/tests/conftest.py", "factory/uv.lock", "factory/pyproject.toml",
                 "backend/src/app/x.py", "backend/tests/conftest.py", "backend/uv.lock",
                 "backend/pyproject.toml", "deploy/deploy.py", "deploy/compose.yaml",
                 "frontend/lib/x.ts", "frontend/package.json", "AGENTS.md", "docs/a.md",
                 ".env.example"):
        write(repo, name)
    write(repo, "factory/tests/test_a.py", "import a\n# runs scripts/tool.py as a program\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Parts", "-m", "Step: P1-S1")
    git(repo, "checkout", "-q", "-b", "work")
    return repo


def make_map(root, suite, holds=None):
    """A map file as testmon writes it, holding these files (default: every .py file)."""
    data = root / affected_tests.CACHE / f"{suite.name}.db"
    data.parent.mkdir(exist_ok=True)
    data.unlink(missing_ok=True)
    if holds is None:
        holds = [name[len(suite.folder):] for name in affected_tests._git_names(root)
                 if name.startswith(suite.folder) and name.endswith(".py")]
    with sqlite3.connect(data) as db:
        db.execute("CREATE TABLE file_fp (id INTEGER PRIMARY KEY, filename TEXT)")
        db.executemany("INSERT INTO file_fp (filename) VALUES (?)", [(n,) for n in holds])


def mapped(root, suite, holds=None):
    """Leave a map of `suite` that is current, as a finished run does."""
    make_map(root, suite, holds)
    item = affected_tests.python_run(root, suite, affected_tests._git_names(root))
    item.stamp.write_text(json.dumps(item.hashes))


def by_part(root, config=STARTER, base="main"):
    return {item.part: item for item in affected_tests.plan(root, base, config)}


def test_a_change_to_one_module_selects_by_the_map(starter):
    mapped(starter, affected_tests.FACTORY)
    write(starter, "factory/scripts/a.py", "y = 1\n")
    item = by_part(starter)["factory"]
    assert item.command.endswith("pytest factory/tests -q --testmon")
    assert item.selects
    assert item.line == ("factory: only the tests whose code changed since the last run "
                         "(testmon)")
    assert item.env["TESTMON_DATAFILE"] == str(starter / ".testmon" / "factory.db")


@pytest.mark.parametrize("name", ["factory/tests/conftest.py", "factory/uv.lock",
                                  "factory/pyproject.toml", "AGENTS.md"])
def test_a_change_the_map_cannot_see_runs_everything_and_says_why(starter, name):
    mapped(starter, affected_tests.FACTORY)
    write(starter, name, "changed\n")
    item = by_part(starter)["factory"]
    assert item.command.endswith("--testmon-noselect")
    assert not item.selects
    assert item.line == f"factory: {name} {CHANGED}"


def test_a_new_conftest_runs_everything(starter):
    mapped(starter, affected_tests.FACTORY)
    write(starter, "factory/tests/sub/conftest.py", "y = 1\n")
    assert "sub/conftest.py changed" in by_part(starter)["factory"].line


def test_a_module_the_tests_start_as_a_program_runs_everything(starter):
    """Review I3: code a test runs in a subprocess is not in testmon's map."""
    mapped(starter, affected_tests.FACTORY)
    write(starter, "factory/scripts/tool.py", "raise SystemExit(1)\n")
    assert by_part(starter)["factory"].line == f"factory: factory/scripts/tool.py {CHANGED}"


def test_a_module_the_map_does_not_hold_runs_everything(starter):
    mapped(starter, affected_tests.FACTORY, holds=["scripts/a.py", "tests/test_a.py"])
    write(starter, "factory/scripts/b.py", "y = 2\n")
    assert by_part(starter)["factory"].line == f"factory: factory/scripts/b.py {CHANGED}"
    # Once the map holds it, a change to it is testmon's again.
    mapped(starter, affected_tests.FACTORY)
    write(starter, "factory/scripts/b.py", "y = 3\n")
    assert by_part(starter)["factory"].selects


def test_a_new_test_file_is_testmons_own(starter):
    mapped(starter, affected_tests.FACTORY)
    write(starter, "factory/tests/test_new.py", "def test_x():\n    pass\n")
    assert by_part(starter)["factory"].selects


def test_a_deleted_data_file_runs_everything(starter):
    write(starter, "factory/data.yaml")
    mapped(starter, affected_tests.FACTORY)
    (starter / "factory/data.yaml").unlink()
    assert by_part(starter)["factory"].line == f"factory: factory/data.yaml {CHANGED}"


def test_with_no_map_every_test_runs_and_makes_it(starter):
    item = by_part(starter)["factory"]
    assert item.command.endswith("--testmon-noselect")
    assert item.line == ("factory: no test map of the factory tests yet: all of them run, "
                         "and make it")


def test_a_map_with_no_hashes_or_no_table_is_not_trusted(starter):
    make_map(starter, affected_tests.FACTORY)
    assert "no test map" in by_part(starter)["factory"].line
    (starter / ".testmon" / "factory.json").write_text("[]")
    assert "unreadable" in by_part(starter)["factory"].line
    (starter / ".testmon" / "factory.db").write_text("not a database")
    assert "no test map" in by_part(starter)["factory"].line


def test_a_part_the_change_does_not_touch_does_not_run(starter):
    write(starter, "docs/a.md", "changed\n")
    parts = by_part(starter)
    assert parts["backend"].command is None
    assert parts["backend"].line == "backend: not run, the change touches no file it reads"
    assert parts["frontend"].command is None


def test_a_file_outside_the_backend_its_tests_read_runs_the_backend(starter):
    """Review I3: .env.example is read by backend tests; it is outside backend/."""
    mapped(starter, affected_tests.SUITES["backend"])
    write(starter, ".env.example", "A=2\n")
    item = by_part(starter)["backend"]
    assert item.line == ("backend: .env.example changed since the backend test map was made "
                         "(testmon cannot trace it): all of them run")


def test_the_backend_lock_reaches_the_kit_too(starter):
    write(starter, "backend/uv.lock", "changed\n")
    parts = by_part(starter)
    assert parts["backend"].command.endswith("pytest backend/tests -q --testmon-noselect")
    assert "--rootdir deploy" in parts["deploy"].command


def test_a_data_file_of_the_kit_runs_its_whole_suite(starter):
    mapped(starter, affected_tests.SUITES["deploy"])
    write(starter, "deploy/compose.yaml", "changed\n")
    assert "deploy/compose.yaml changed" in by_part(starter)["deploy"].line


LITERAL = re.compile(r"""["']([^"'\s]+)["']""")


def _read(path, reads):
    """Is this path (a file, or a folder named without its slash) inside an entry of reads?"""
    return any(path == entry.rstrip("/") or affected_tests._covers(path, entry)
               for entry in reads)


@pytest.mark.parametrize("suite", sorted(affected_tests.SUITES))
def test_every_path_outside_its_part_a_suite_names_is_in_its_reads(suite):
    """Review I3, re-review N2: a test that reads a file outside its part names it; `reads`
    must hold that whole path, so a change there runs the suite. A path built from pieces
    (`TOP / "deploy" / "observe" / "alerts.yaml"`) is read as the pieces on its line, joined:
    it passes when the pieces so far, joined, reach an entry."""
    known = affected_tests.SUITES[suite]
    tracked = subprocess.run(["git", "-C", str(TOP), "ls-files"], capture_output=True,
                             text=True, check=True).stdout.split()
    tops = {name.split("/")[0] for name in tracked} - {known.folder.strip("/")}
    missing = set()
    for path in (TOP / known.tests).rglob("*.py"):
        for line in path.read_text(encoding="utf-8").splitlines():
            pieces = LITERAL.findall(line)
            for at, literal in enumerate(pieces):
                if literal.split("/")[0] not in tops:
                    continue
                joined = [literal]
                for piece in pieces[at + 1:]:
                    joined.append(f"{joined[-1]}/{piece}")
                if not any(_read(name, known.reads) for name in joined):
                    missing.add(f"{path.name}: {literal}")
    assert not missing


def test_the_reads_check_wants_the_whole_path():
    reads = ("deploy/observe/alerts.yaml", "docs/")
    assert _read("deploy/observe/alerts.yaml", reads)
    assert not _read("deploy/compose.yaml", reads)
    assert not _read("deploy", reads)
    assert _read("docs", reads) and _read("docs/guides/a.md", reads)


def test_the_factory_tests_follow_factory_tests_as_in_the_gate(starter):
    project = {**STARTER, "FACTORY_TESTS": "when-changed"}
    write(starter, "backend/src/app/x.py", "y = 1\n")
    item = by_part(starter, project)["factory"]
    assert item.command is None
    assert "touches no control file" in item.line
    write(starter, "AGENTS.md", "changed\n")
    assert by_part(starter, project)["factory"].command is not None


def test_the_factory_part_keeps_its_own_options(starter):
    config = {**STARTER, "TEST_CMD": "uv run --frozen --project factory pytest factory/tests -x"}
    assert by_part(starter, config)["factory"].command.startswith(
        "uv run --frozen --project factory pytest factory/tests -x --testmon")


WHOLE = "the parts may lean on each other: the whole TEST_CMD runs as one command"


def test_an_installed_repository_runs_its_test_cmd_whole(starter):
    """Review I2: a TEST_CMD the plan does not know is never dropped."""
    plan = affected_tests.plan(starter, "main", {"TEST_CMD": "npm run test:node"})
    assert [(item.command, item.line) for item in plan] == [
        ("npm run test:node", f"tests: `npm run test:node` has no test map, or {WHOLE}")]


@pytest.mark.parametrize("command", [
    STARTER["TEST_CMD"] + " && make more-tests",
    "sh -c 'a && b'",
    "cd backend && " + STARTER["TEST_CMD"],
    "uv run --frozen --project factory pytest factory/tests -q; true",
    "X=1 uv run --frozen --project factory pytest factory/tests -q",
])
def test_a_test_cmd_with_any_part_it_cannot_map_runs_whole_and_unchanged(starter, command):
    """Re-review N1: the parts are run apart only when each is a mapped, plain command."""
    plan = affected_tests.plan(starter, "main", {**STARTER, "TEST_CMD": command})
    assert [item.command for item in plan] == [command]
    assert plan[0].line.endswith(WHOLE)


def test_the_product_call_is_known_only_in_the_starters_own_form(starter):
    """Re-review 2: the gate's folder is matched as a whole name; any other product call form
    runs whole."""
    assert affected_tests.mapped_part(PRODUCT)
    assert affected_tests.mapped_part(PRODUCT.replace("$FACTORY_GATE", "${FACTORY_GATE}"))
    for other in (PRODUCT.replace("$FACTORY_GATE", "$FACTORY_GATE_X"),
                  PRODUCT.replace("$FACTORY_GATE", "${FACTORY_GATE_X}"),
                  PRODUCT + " --all", PRODUCT.replace("python", "python -X dev"),
                  "uv run python other/product_check.py test"):
        assert not affected_tests.mapped_part(other), other
        command = f"{STARTER['TEST_CMD'].split(' && ')[0]} && {other}"
        plan = affected_tests.plan(starter, "main", {**STARTER, "TEST_CMD": command})
        assert [item.command for item in plan] == [command]


@pytest.mark.parametrize("command", [
    "cd sub && test ! -f ok",                   # the reviewer's case: fails as one command
    "export X=1 && test -z \"$X\"",
    "X=1 && test -z \"$X\"",
    ". ./env.sh && test -z \"$X\"",
])
def test_parts_that_lean_on_each_other_fail_as_they_would_in_the_gate(starter, command):
    write(starter, "sub/ok")
    write(starter, "env.sh", "X=1\n")
    write(starter, "frontend/lib/x.ts", "changed\n")
    said = []
    assert affected_tests.run(starter, "main", {"TEST_CMD": command}, affected_tests.shell,
                              said.append) == 2
    assert said[-1] == "affected tests: fail (tests). The full check: make check"


def test_the_test_command_of_a_touched_gate_part_runs_whole(starter):
    config = {"TEST_CMD": "", "GATE_PARTS": "web api", "PART_WEB_PATHS": "frontend",
              "PART_WEB_TEST_CMD": "run-web-tests", "PART_API_PATHS": "backend",
              "PART_API_TEST_CMD": "run-api-tests"}
    write(starter, "frontend/lib/x.ts", "changed\n")
    parts = by_part(starter, config)
    assert parts["web"].command == "run-web-tests"
    assert "has no test map: it runs whole" in parts["web"].line
    assert parts["api"].command is None


def test_gate_parts_it_cannot_read_fail_the_run(starter):
    config = {"TEST_CMD": "", "GATE_PARTS": "Bad-Name"}
    said = []
    assert affected_tests.run(starter, "main", config, lambda *_: 0, said.append) == 2
    assert said[-2].startswith("gate parts: cannot read them:")


def test_the_frontend_follows_its_imports_from_the_base(starter):
    write(starter, "frontend/lib/x.ts", "export const y = 1\n")
    item = by_part(starter)["frontend"]
    assert item.command.endswith("vitest run --changed main --passWithNoTests")
    for name in ("frontend/package.json", "frontend/next.config.ts",
                 "frontend/vitest.config.mts", "frontend/tsconfig.check.json"):
        write(starter, name, "{}\n")
        item = by_part(starter)["frontend"]
        assert item.command.endswith("vitest run")
        assert item.line.endswith("changed: every frontend test runs")


def test_with_no_base_every_part_runs(starter):
    parts = by_part(starter, base="")
    assert all(item.command for item in parts.values())
    assert parts["frontend"].line == "frontend: no base to compare to: every frontend test runs"


def test_the_hashes_are_kept_only_when_the_run_leaves_the_map_current(starter):
    item = by_part(starter)["factory"]
    affected_tests.execute(item, starter, lambda *_: 2)       # stopped: the map is unsure
    assert not item.stamp.exists()
    affected_tests.execute(item, starter, lambda *_: 1)       # a test failed: testmon reruns it
    assert json.loads(item.stamp.read_text())["factory/uv.lock"]


def test_run_says_each_part_and_fails_when_one_fails(starter):
    write(starter, "backend/src/app/x.py", "y = 1\n")
    said, ran = [], []

    def runner(command, cwd, env):
        ran.append(command)
        return 1 if "backend/tests" in command else 0

    assert affected_tests.run(starter, "main", STARTER, runner, said.append) == 2
    assert said[-1] == "affected tests: fail (backend). The full check: make check"
    assert said[0].startswith("factory: ")
    assert any("backend/tests" in command for command in ran)
    assert not any("vitest" in command for command in ran)


def test_no_test_ran_passes_only_where_testmon_chose_it(starter):
    """Review I3: exit 5 of a whole run is a fail; of a testmon selection, a stated pass."""
    said = []
    assert affected_tests.run(starter, "main", STARTER, lambda *_: 5, said.append) == 2
    mapped(starter, affected_tests.FACTORY)
    write(starter, "factory/scripts/a.py", "y = 1\n")
    said = []
    config = {**STARTER, "TEST_CMD": "uv run --frozen --project factory pytest factory/tests -q"}
    assert affected_tests.run(starter, "main", config, lambda *_: 5, said.append) == 0
    assert said == ["factory: only the tests whose code changed since the last run (testmon)",
                    "factory: no test runs the code that changed (testmon)",
                    "affected tests: pass. CI and make check still run every test"]


def test_the_commands_get_the_gate_folder(starter, monkeypatch):
    monkeypatch.delenv("FACTORY_GATE", raising=False)
    assert affected_tests.shell('test "$FACTORY_GATE" = "$PWD"', starter, {}) == 0


def test_testmon_itself_selects_the_tests_of_the_changed_module(repo):
    """The real tool, on a small suite: one module changed runs its test only; a conftest
    change runs them all."""
    write(repo, "pkg/a.py", "def a():\n    return 1\n")
    write(repo, "pkg/b.py", "def b():\n    return 2\n")
    write(repo, "pkg/conftest.py", "")
    write(repo, "pkg/test_a.py", "from a import a\n\ndef test_a():\n    assert a() == 1\n")
    write(repo, "pkg/test_b.py", "from b import b\n\ndef test_b():\n    assert b() == 2\n")
    suite = affected_tests.Suite(
        "pkg", "pkg/", "pkg", f"{sys.executable} -m pytest pkg -q -p no:cacheprovider "
        "-p no:xdist --rootdir pkg -o pythonpath=.", ())
    outputs = []

    def runner(command, cwd, env):
        done = subprocess.run(command, shell=True, cwd=cwd, env={**os.environ, **env},
                              capture_output=True, text=True, check=False)
        outputs.append(done.stdout)
        return done.returncode

    def once():
        item = affected_tests.python_run(repo, suite, affected_tests._git_names(repo))
        code = affected_tests.execute(item, repo, runner)
        return item, code, outputs[-1]

    item, code, out = once()
    assert (code, "no test map" in item.line, "2 passed" in out) == (0, True, True)
    item, code, out = once()
    assert item.command.endswith("--testmon") and code in (0, 5) and "passed" not in out
    write(repo, "pkg/a.py", "def a():\n    return 1 + 0\n")
    item, code, out = once()
    assert "1 passed in" in out          # test_b is not run: b.py did not change
    write(repo, "pkg/conftest.py", "# changed\n")
    item, code, out = once()
    assert "conftest.py changed" in item.line and "2 passed" in out


def test_make_check_changed_runs_lint_type_check_then_the_affected_tests():
    text = (TOP / "factory" / "factory.mk").read_text(encoding="utf-8")
    recipe = text.split("\ncheck-changed:\n", 1)[1].split("\n\n", 1)[0]
    assert "factory/scripts/check.sh --quick" in recipe
    assert "affected_tests.py" in recipe
    assert ".testmon/" in (TOP / ".gitignore").read_text(encoding="utf-8").splitlines()
