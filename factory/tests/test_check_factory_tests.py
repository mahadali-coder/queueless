"""FACTORY_TESTS (issue #331): on a project the factory's own tests run only when the change
touches a control file (factory/, .github/, AGENTS.md and the rest). The split is made in the
gate; TEST_CMD stays as it is."""
import sys
from pathlib import Path

import pytest

from gate_helpers import git, run, settings

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def fake(tmp_path):
    """A `pytest` that leaves a mark, so a test sees whether the factory's tests ran."""
    folder = tmp_path / "bin"
    folder.mkdir()
    script = folder / "pytest"
    script.write_text(f'#!/bin/sh\necho ran > "{tmp_path / "factory-ran"}"\n')
    script.chmod(0o755)
    return folder


def command_of(tmp_path, fake, rest=True):
    factory = f"{fake}/pytest factory/tests -q"
    return f"{factory} && touch {tmp_path / 'rest-ran'}" if rest else factory


def feature(repo, path="b.txt"):
    git(repo, "checkout", "-q", "-b", "feature")
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("new\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Change", "-m", "Step: P1-S1")


def check(capsys, repo, tmp_path, fake, *args, rest=True, **values):
    config = settings(tmp_path, TEST_CMD=command_of(tmp_path, fake, rest), **values)
    return run(capsys, repo, config, "--full", *args)


def test_a_change_outside_factory_does_not_run_the_factory_tests(capsys, repo, tmp_path, fake):
    feature(repo)
    code, out, _ = check(capsys, repo, tmp_path, fake, "--base", "main",
                         FACTORY_TESTS="when-changed")
    assert code == 0
    assert not (tmp_path / "factory-ran").exists()
    assert (tmp_path / "rest-ran").exists()            # the rest of TEST_CMD still runs
    line = next(line for line in out.splitlines() if "factory_tests" in line)
    assert line.startswith("not run  factory_tests (")
    assert "control file" in line
    assert "pass     test (" in out


def test_a_missing_setting_means_when_changed(capsys, repo, tmp_path, fake):
    feature(repo)
    code, out, _ = check(capsys, repo, tmp_path, fake, "--base", "main")
    assert code == 0
    assert not (tmp_path / "factory-ran").exists()
    assert "not run  factory_tests (" in out


@pytest.mark.parametrize("path", ["factory/scripts/x.py", "factory/tests/test_x.py"])
def test_a_change_in_factory_runs_them(capsys, repo, tmp_path, fake, path):
    feature(repo, path)
    code, out, _ = check(capsys, repo, tmp_path, fake, "--base", "main",
                         FACTORY_TESTS="when-changed")
    assert code == 0
    assert (tmp_path / "factory-ran").exists() and (tmp_path / "rest-ran").exists()
    assert "factory_tests" not in out


def test_a_new_file_in_factory_that_is_not_added_yet_counts(capsys, repo, tmp_path, fake):
    feature(repo)
    (repo / "factory").mkdir()
    (repo / "factory" / "new.py").write_text("x = 1\n")
    check(capsys, repo, tmp_path, fake, "--base", "main", FACTORY_TESTS="when-changed")
    assert (tmp_path / "factory-ran").exists()


def test_always_runs_them_on_every_change(capsys, repo, tmp_path, fake):
    feature(repo)
    code, out, _ = check(capsys, repo, tmp_path, fake, "--base", "main", FACTORY_TESTS="always")
    assert code == 0
    assert (tmp_path / "factory-ran").exists()
    assert "factory_tests" not in out


def test_with_no_base_the_change_is_unknown_so_they_run(capsys, repo, tmp_path, fake):
    feature(repo)
    check(capsys, repo, tmp_path, fake, "--base", "", FACTORY_TESTS="when-changed")
    assert (tmp_path / "factory-ran").exists()


def test_the_complete_stage_always_runs_them(capsys, repo, tmp_path, fake):
    feature(repo)
    check(capsys, repo, tmp_path, fake, "--base", "main", "--stage", "complete",
          FACTORY_TESTS="when-changed")
    assert (tmp_path / "factory-ran").exists()


def test_a_required_test_step_of_only_the_factory_tests_fails_when_they_are_left_out(
        capsys, repo, tmp_path, fake):
    # The gate's rule: a required step that checks nothing fails. With only the factory's
    # tests in TEST_CMD and those left out, the test step checks nothing.
    feature(repo)
    code, out, err = check(capsys, repo, tmp_path, fake, "--base", "main", rest=False,
                           FACTORY_TESTS="when-changed")
    assert code == 2
    assert not (tmp_path / "factory-ran").exists()
    assert "fail     test (" in out
    assert "only the factory's own tests" in err and "REQUIRED_STEPS" in err


def test_a_test_step_that_is_not_required_says_plainly_why_it_did_not_run(capsys, repo,
                                                                         tmp_path, fake):
    feature(repo)
    code, out, _ = check(capsys, repo, tmp_path, fake, "--base", "main", rest=False,
                         FACTORY_TESTS="when-changed", REQUIRED_STEPS="lint typecheck")
    assert code == 0
    line = next(line for line in out.splitlines() if " test (" in line)
    assert line.startswith("not run  test (") and "only the factory's own tests" in line
    assert "pass     test" not in out


@pytest.mark.parametrize("path", [".github/workflows/x.yml", ".githooks/pre-push", "AGENTS.md",
                                  "Makefile", ".factory/config.env", "CODEOWNERS",
                                  ".claude/settings.json", "install.sh"])
def test_a_change_to_a_control_file_runs_them(capsys, repo, tmp_path, fake, path):
    # The factory's tests read the control files too, not only factory/.
    feature(repo, path)
    check(capsys, repo, tmp_path, fake, "--base", "main", FACTORY_TESTS="when-changed")
    assert (tmp_path / "factory-ran").exists()


def test_the_control_files_come_from_the_guard_s_own_list():
    import factory_tests
    import guard
    for folder in guard.CONTROL_DIRS:
        assert factory_tests.needed({}, [f"{folder}/x"], "changed"), folder
    for name in guard.CONTROL_FILES:
        assert factory_tests.needed({}, [name], "changed"), name
    assert not factory_tests.needed({}, ["docs/guides/x.md", "backend/src/a.py"], "changed")


def test_in_ci_with_no_parts_the_nightly_complete_stage_runs_them():
    import check
    config = {"FACTORY_TESTS": "when-changed",
              "TEST_CMD": "uv run --project factory pytest factory/tests -q && make test"}
    assert check.complete_due(config, {"CI": "1", "EVENT": "schedule"}) is None
    line = check.complete_due(config, {"CI": "1", "EVENT": "pull_request"})
    assert line and "factory-nightly" in line and "every check" not in line
    # Nothing can be left out: the changed stage ran every check, as before.
    for kept in ({**config, "FACTORY_TESTS": "always"}, {**config, "TEST_CMD": "make test"}):
        assert "ran every check" in check.complete_due(kept, {"CI": "1", "EVENT": "schedule"})


@pytest.mark.parametrize("workflow", [ROOT / ".github" / "workflows" / "factory-nightly.yml",
                                      ROOT / "factory" / "install-templates" /
                                      "factory-nightly.yml"])
@pytest.mark.parametrize("lines, due", [
    ("GATE_PARTS=\nTEST_CMD=uv run pytest factory/tests -q && make test\n", True),
    ("GATE_PARTS=\nFACTORY_TESTS=when-changed\nTEST_CMD=pytest factory/tests -q\n", True),
    ("GATE_PARTS=\nFACTORY_TESTS=always\nTEST_CMD=pytest factory/tests -q\n", False),
    ("GATE_PARTS=\nTEST_CMD=make test\n", False),
    ("COMPLETE_STAGE=nightly\nGATE_PARTS=a\nTEST_CMD=make test\n", True),
    ("COMPLETE_STAGE=before-merge\nGATE_PARTS=a\nTEST_CMD=pytest factory/tests\n", False),
    # Read as the gate reads them (issue #331, review M1): spaces, quotes, the last line wins.
    ("GATE_PARTS=\n  TEST_CMD = pytest factory/tests -q && make test\n", True),
    ("GATE_PARTS=\nFACTORY_TESTS=always\nFACTORY_TESTS=when-changed\n"
     "TEST_CMD=pytest factory/tests -q\n", True),
    ("GATE_PARTS=\nTEST_CMD=\"pytest factory/tests -q && make test\"\n", True),
    ("GATE_PARTS=\nTEST_CMD=pytest factory/tests backend/tests -q\n", False),
])
def test_the_nightly_is_due_when_the_factory_tests_can_be_left_out(tmp_path, workflow, lines,
                                                                   due):
    import subprocess

    import yaml
    (job,) = yaml.safe_load(workflow.read_text())["jobs"].values()
    step = next(step for step in job["steps"] if step.get("id") == "due")
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text(lines)
    (tmp_path / "factory").symlink_to(ROOT / "factory")      # the gate's own code
    output = tmp_path / "output"
    # The nightly job installs python3 itself; CI's test container has only uv's python.
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "python3").symlink_to(sys.executable)
    subprocess.run(["bash", "-e", "-c", step["run"]], cwd=tmp_path, check=True,
                   env={"PATH": f"{tools}:/usr/bin:/bin", "GITHUB_OUTPUT": str(output)})
    assert (output.exists() and "run=yes" in output.read_text()) == due


def test_an_unknown_value_stops_the_gate(capsys, repo, tmp_path, fake):
    code, _, err = check(capsys, repo, tmp_path, fake, FACTORY_TESTS="sometimes")
    assert code == 2
    assert "FACTORY_TESTS" in err and "always" in err and "when-changed" in err


@pytest.mark.parametrize("command", [
    "pytest factory/tests backend/tests -q",            # product tests in the same call
    "env A=1 pytest factory/tests/test_a.py backend/tests",
    "pytest factory/tests backend/tests && touch rest",
    "pytest -p no:randomly factory/tests",              # an option with a value: not sure
    "sh -c 'pytest factory/tests -q && true'",          # inside quotes: not split
    "pytest factory/tests -q; echo x",                  # another shell form: not split
    "pytest factory/tests -q | tee out",
    "pytest backend/tests -q",                          # not the factory's tests
])
def test_a_test_cmd_the_gate_cannot_split_runs_whole(capsys, repo, tmp_path, fake, command):
    feature(repo)
    config = settings(tmp_path, TEST_CMD=command.replace("pytest", f"{fake}/pytest"),
                      FACTORY_TESTS="when-changed")
    run(capsys, repo, config, "--full", "--base", "main")
    assert (tmp_path / "factory-ran").exists()


def test_the_real_test_cmd_of_the_starter_splits():
    import factory_tests
    command = ('uv run --frozen --project factory pytest factory/tests -q && uv run --frozen '
               '--project "$FACTORY_GATE/factory" python "$FACTORY_GATE/factory/scripts/'
               'product_check.py" test')
    assert factory_tests.without_factory_tests(command) == (
        'uv run --frozen --project "$FACTORY_GATE/factory" python "$FACTORY_GATE/factory/'
        'scripts/product_check.py" test')


@pytest.mark.starter_only
def test_the_starter_itself_always_runs_them():
    import check
    assert check.read_config(ROOT / ".factory" / "config.env")["FACTORY_TESTS"] == "always"


def test_the_installer_template_gives_a_project_when_changed():
    import check
    template = check.read_config(ROOT / "factory" / "install-templates" / "config.env")
    assert template["FACTORY_TESTS"] == "when-changed"


@pytest.mark.parametrize("command", [
    "pytest factory/tests backend/tests -q",
    "env A=1 pytest factory/tests/test_a.py backend/tests",
    "pytest factory/tests backend/tests && make lint-extra",
    "pytest factory/tests -k slow",
    "uv run pytest factory/tests/../../backend/tests -q",     # climbs out of factory/tests
    "pytest factory/tests/.. -q",
    "pytest factory/tests/./../tests2",
])
def test_a_part_with_anything_but_the_factory_tests_is_never_left_out(command):
    import factory_tests
    assert factory_tests.without_factory_tests(command) is None


@pytest.mark.parametrize("command, rest", [
    ("uv run --frozen --project factory pytest factory/tests -q && make test", "make test"),
    ("pytest -q -x factory/tests/test_a.py factory/tests/test_b.py && make test", "make test"),
    ("python -m pytest factory/tests -q", ""),
])
def test_a_part_of_only_the_factory_tests_is_left_out(command, rest):
    import factory_tests
    assert factory_tests.without_factory_tests(command) == rest


# --- issue #338: when the base is the starter's main, the check says why the tests run --------

def on_main(repo, name, version):
    """The tree of main: backend/pyproject.toml names `name`, factory/VERSION is `version`."""
    write_tree(repo, name, version)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Main", "-m", "Step: P1-S1")


def write_tree(repo, name, version):
    (repo / "backend").mkdir(exist_ok=True)
    (repo / "backend" / "pyproject.toml").write_text(f'[project]\nname = "{name}"\n')
    (repo / "factory").mkdir(exist_ok=True)
    (repo / "factory" / "VERSION").write_text(f"{version}\n")


def branch_with(repo, name, version):
    git(repo, "checkout", "-q", "-b", "feature")
    write_tree(repo, name, version)
    (repo / ".factory").mkdir(exist_ok=True)
    (repo / ".factory" / "config.env").write_text("QUEUE_APPROVERS=someone\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Change", "-m", "Step: P1-S1")


FIRST_PUSH_NOTE = ("note: the factory's tests run: the base main is the starter's main (before "
                   "the project's first push), so every file that setup changed counts as "
                   "changed")


def why_lines(err):
    return [line for line in err.splitlines() if line.startswith("note: the factory's tests run")]


def test_before_the_first_push_the_check_says_the_base_is_the_starter(capsys, repo, tmp_path,
                                                                      fake):
    on_main(repo, "backend", "1.0.5")                 # origin/main is still the starter's
    branch_with(repo, "shop-backend", "1.0.5")        # the project, made by make new-project
    code, _, err = check(capsys, repo, tmp_path, fake, "--base", "main",
                         FACTORY_TESTS="when-changed")
    assert code == 0 and (tmp_path / "factory-ran").exists()
    assert why_lines(err) == [FIRST_PUSH_NOTE]


def test_on_an_upgrade_branch_the_check_says_the_starter_brings_a_version(capsys, repo,
                                                                          tmp_path, fake):
    on_main(repo, "shop-backend", "1.0.3")
    branch_with(repo, "shop-backend", "1.0.5")        # git merge v1.0.5
    code, _, err = check(capsys, repo, tmp_path, fake, "--base", "main",
                         FACTORY_TESTS="when-changed")
    assert code == 0 and (tmp_path / "factory-ran").exists()
    assert why_lines(err) == [
        "note: the factory's tests run: the change brings the starter's factory 1.0.3 -> "
        "1.0.5 (an upgrade), which changes control files"]


@pytest.mark.parametrize("main, branch, setting", [
    (("shop-backend", "1.0.5"), ("shop-backend", "1.0.5"), "when-changed"),  # a plain change
    (("backend", "1.0.5"), ("backend", "1.0.6"), "when-changed"),            # the starter
    (("backend", "1.0.5"), ("shop-backend", "1.0.5"), "always")])
def test_otherwise_no_such_line(capsys, repo, tmp_path, fake, main, branch, setting):
    on_main(repo, *main)
    branch_with(repo, *branch)
    code, _, err = check(capsys, repo, tmp_path, fake, "--base", "main", FACTORY_TESTS=setting)
    assert code == 0 and (tmp_path / "factory-ran").exists()
    assert why_lines(err) == []


def test_during_make_new_project_s_own_gate_the_note_reads_the_working_tree(capsys, repo,
                                                                            tmp_path, fake):
    # Step 6 of make new-project runs the gate before anything is committed: HEAD is still the
    # starter's commit, and only the working tree names the project (review of #338).
    on_main(repo, "backend", "1.0.5")
    git(repo, "checkout", "-q", "-b", "feature")
    write_tree(repo, "shop-backend", "1.0.5")
    (repo / ".factory").mkdir(exist_ok=True)
    (repo / ".factory" / "config.env").write_text("QUEUE_APPROVERS=someone\n")
    code, _, err = check(capsys, repo, tmp_path, fake, "--base", "main",
                         FACTORY_TESTS="when-changed")
    assert code == 0 and (tmp_path / "factory-ran").exists()
    assert why_lines(err) == [FIRST_PUSH_NOTE]
