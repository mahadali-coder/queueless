"""Issue #382: a new project's first push skips the factory tests the starter release ran already.

The release records its control files in factory/RELEASE_TREE (`<version> <hash>`). On a
project's first push (no base, or the starter's main as base), when the project's control files
equal that release and nothing is left uncommitted, the gate narrows the factory's tests to
`-m project_values`; anything unsure runs every test and says why in one line."""
import subprocess
import sys
from pathlib import Path

import pytest

import check
import factory_tests
import release_tree
from gate_helpers import git, run_with_gate, settings

ROOT = Path(__file__).resolve().parents[2]
NARROWED = "note: factory/ and the other control files equal the starter release"
EVERY = "note: every factory test runs on this first push: "


def write(repo, name, text):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def commit(repo, message):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message, "-m", "Step: P1-S1")


@pytest.fixture
def release(repo):
    """`repo` as a starter release 1.0.9: its control files, and the record written for them."""
    write(repo, "backend/pyproject.toml", '[project]\nname = "backend"\n')
    write(repo, "factory/VERSION", "1.0.9\n")
    write(repo, "factory/scripts/a.py", "x = 1\n")
    write(repo, ".github/workflows/check.yml", "name: check\n")
    write(repo, "Makefile", "check:\n\ttrue\n")
    write(repo, "AGENTS.md", "# Agents\n")
    write(repo, "CODEOWNERS", "* @starter-owner\n")
    write(repo, ".factory/config.env", "QUEUE_APPROVERS=\n")
    write(repo, "README.md", "# The starter\n")
    commit(repo, "Release")
    code, line = release_tree.write(repo)
    assert code == 0, line
    commit(repo, "Record the release tree")
    return repo


def make_project(repo, *, branch=True):
    """What set-up does before the first push: the project's name and values, one commit."""
    if branch:
        git(repo, "checkout", "-q", "-b", "project")
    write(repo, "backend/pyproject.toml", '[project]\nname = "shop-backend"\n')
    write(repo, "CODEOWNERS", "* @someone\n")
    write(repo, ".factory/config.env", "QUEUE_APPROVERS=someone\n")
    write(repo, "README.md", "# shop\n")
    commit(repo, "Start shop")


@pytest.fixture
def fake(tmp_path):
    """A `pytest` that writes its words, so a test sees how the factory's tests were run."""
    folder = tmp_path / "bin"
    folder.mkdir()
    script = folder / "pytest"
    script.write_text(f'#!/bin/sh\necho "$@" > "{tmp_path / "factory-args"}"\n')
    script.chmod(0o755)
    return folder


def gate(capsys, repo, tmp_path, fake, *args, setting="when-changed", mode="--full", **values):
    command = f"{fake}/pytest factory/tests -q && touch {tmp_path / 'rest-ran'}"
    config = settings(tmp_path, TEST_CMD=command, FACTORY_TESTS=setting, STEP_RECORD="off",
                      **values)
    return run_with_gate(capsys, repo, config, repo, mode, *args)


def factory_args(tmp_path):
    path = tmp_path / "factory-args"
    return path.read_text().split() if path.exists() else None


def lines(err, start):
    return [line for line in err.splitlines() if line.startswith(start)]


# --- the record ---------------------------------------------------------------------------------

def test_the_record_is_one_line_of_the_version_and_the_hash(release):
    text = (release / release_tree.RECORD).read_text()
    version, digest = release_tree.read_record(text)
    assert text == f"{version} {digest}\n" and version == "1.0.9" and len(digest) == 64


def test_the_record_does_not_hash_itself(release):
    before = release_tree.tree_hash(release)
    write(release, release_tree.RECORD, "1.0.9 " + "0" * 64 + "\n")
    commit(release, "Another record")
    assert release_tree.tree_hash(release) == before


@pytest.mark.parametrize("name, counts", [
    ("factory/scripts/a.py", True), (".github/workflows/check.yml", True), ("Makefile", True),
    ("AGENTS.md", True), ("CODEOWNERS", False), (".factory/config.env", False),
    ("README.md", False), ("backend/pyproject.toml", False), (release_tree.RECORD, False)])
def test_what_the_hash_covers(release, name, counts):
    before = release_tree.tree_hash(release)
    write(release, name, (release / name).read_text() + "one byte more\n")
    commit(release, "Change")
    assert (release_tree.tree_hash(release) != before) is counts


@pytest.mark.parametrize("text", ["", "1.0.9", "1.0.9 abc", "v1.0.9 " + "a" * 64,
                                  "1.0.9 " + "a" * 64 + " extra", "1.0.9 " + "A" * 64])
def test_a_malformed_record_is_not_read(text):
    assert release_tree.read_record(text) is None


def test_the_release_job_check_passes_on_the_release_and_fails_after_a_control_change(release):
    assert release_tree.check_rev(release, "HEAD")[0] == 0
    write(release, "factory/scripts/a.py", "x = 2\n")
    commit(release, "A later change")
    code, line = release_tree.check_rev(release, "HEAD")
    assert code == 2 and "does not fit" in line
    assert release_tree.check_rev(release, "HEAD~1")[0] == 0


def test_the_release_job_check_fails_without_a_record_or_with_another_version(repo):
    write(repo, "factory/VERSION", "1.0.9\n")
    commit(repo, "No record")
    code, line = release_tree.check_rev(repo, "HEAD")
    assert code == 2 and "missing" in line
    write(repo, release_tree.RECORD, f"1.0.8 {release_tree.tree_hash(repo)}\n")
    commit(repo, "Old version")
    code, line = release_tree.check_rev(repo, "HEAD")
    assert code == 2 and "names 1.0.8" in line


def test_writing_the_record_refuses_a_change_not_committed(release):
    write(release, "factory/scripts/a.py", "x = 3\n")
    code, line = release_tree.write(release)
    assert code == 2 and "factory/scripts/a.py" in line


def test_the_command_line_writes_and_checks(release):
    script = ROOT / "factory/scripts/release_tree.py"
    done = subprocess.run([sys.executable, str(script), "--check", "--root", str(release)],
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0 and "fits HEAD: 1.0.9" in done.stdout


# --- the split of TEST_CMD ----------------------------------------------------------------------

@pytest.mark.parametrize("command, narrowed", [
    ("uv run --frozen --project factory pytest factory/tests -q && make product",
     "uv run --frozen --project factory pytest factory/tests -q -m project_values && "
     "make product"),
    ("python -m pytest factory/tests", "python -m pytest factory/tests -m project_values"),
    ("make product && pytest factory/tests/test_a.py -q",
     "make product && pytest factory/tests/test_a.py -q -m project_values")])
def test_only_the_factory_part_of_test_cmd_is_narrowed(command, narrowed):
    assert factory_tests.only_project_values(command) == narrowed


@pytest.mark.parametrize("command", ["make test", "pytest factory/tests -k slow",
                                     "pytest factory/tests | tee x", "pytest 'factory/tests"])
def test_a_test_cmd_the_gate_cannot_narrow_for_sure_runs_whole(command):
    assert factory_tests.only_project_values(command) is None


def test_the_starters_own_test_cmd_narrows():
    from config_file import read_config
    command = read_config(ROOT / ".factory/config.env")["TEST_CMD"]
    narrowed = factory_tests.only_project_values(command)
    assert narrowed is not None and narrowed.count("-m project_values") == 1


def test_a_mark_that_selects_no_test_fails_the_step(tmp_path):
    # pytest exits 5 when the mark selects nothing: the step fails, never passes on nothing.
    write(tmp_path, "factory/tests/test_a.py", "def test_a():\n    pass\n")
    command = factory_tests.only_project_values(
        f"{sys.executable} -m pytest factory/tests -q")
    result = check.run_step("test", command, tmp_path)
    assert result.result == "fail" and "(exit 5)" in result.detail


# --- the gate on a first push (Review Focus 1 and 2) --------------------------------------------

def test_a_first_push_with_no_base_narrows_the_factory_tests_and_says_so(capsys, release,
                                                                         tmp_path, fake):
    make_project(release)
    code, out, err = gate(capsys, release, tmp_path, fake, "--base", "")
    assert code == 0
    assert factory_args(tmp_path) == ["factory/tests", "-q", "-m", "project_values"]
    assert (tmp_path / "rest-ran").exists()             # the product's own tests still run
    assert lines(err, NARROWED) == [check.RELEASE_LINE.format(version="1.0.9")]
    assert not lines(err, EVERY)


def test_a_first_push_onto_the_starters_main_narrows_too(capsys, release, tmp_path, fake):
    make_project(release)
    code, _, err = gate(capsys, release, tmp_path, fake, "--base", "main")
    assert code == 0 and factory_args(tmp_path)[-2:] == ["-m", "project_values"]
    assert len(lines(err, NARROWED)) == 1


@pytest.mark.parametrize("name", ["factory/scripts/a.py", "factory/VERSION", "Makefile",
                                  ".github/workflows/check.yml", "AGENTS.md"])
def test_one_byte_of_a_control_file_more_runs_every_factory_test(capsys, release, tmp_path,
                                                                 fake, name):
    git(release, "checkout", "-q", "-b", "project")
    write(release, name, (release / name).read_text() + " ")
    make_project(release, branch=False)
    code, _, err = gate(capsys, release, tmp_path, fake, "--base", "")
    assert code == 0 and factory_args(tmp_path) == ["factory/tests", "-q"]
    assert not lines(err, NARROWED)
    assert lines(err, EVERY) == [f"{EVERY}the control files differ from those of the "
                                 "starter release 1.0.9"]


def test_a_control_file_changed_on_disk_but_not_committed_runs_every_test(capsys, release,
                                                                          tmp_path, fake):
    make_project(release)
    write(release, "factory/scripts/a.py", "x = 'edited, not committed'\n")
    code, _, err = gate(capsys, release, tmp_path, fake, "--base", "")
    assert factory_args(tmp_path) == ["factory/tests", "-q"]
    assert lines(err, EVERY) == [f"{EVERY}a control file differs from the last commit: "
                                 "factory/scripts/a.py"]


@pytest.mark.parametrize("name", ["factory/tests/test_new.py", ".github/workflows/new.yml"])
def test_a_new_control_file_not_added_runs_every_test(capsys, release, tmp_path, fake, name):
    make_project(release)
    write(release, name, "new\n")
    gate(capsys, release, tmp_path, fake, "--base", "")
    assert factory_args(tmp_path) == ["factory/tests", "-q"]


def test_a_staged_control_file_runs_every_test(capsys, release, tmp_path, fake):
    make_project(release)
    write(release, "Makefile", "check:\n\tfalse\n")
    git(release, "add", "Makefile")
    gate(capsys, release, tmp_path, fake, "--base", "")
    assert factory_args(tmp_path) == ["factory/tests", "-q"]


@pytest.mark.parametrize("record, why", [
    (None, f"{release_tree.RECORD} is missing"),
    ("garbage\n", f"{release_tree.RECORD} is not one line '<version> <hash>'"),
    ("1.0.8 " + "a" * 64 + "\n", f"{release_tree.RECORD} names 1.0.8, but factory/VERSION is "
                                 "1.0.9")])
def test_no_usable_record_runs_every_test_and_says_why(capsys, release, tmp_path, fake, record,
                                                       why):
    git(release, "checkout", "-q", "-b", "project")
    if record is None:
        git(release, "rm", "-q", release_tree.RECORD)
    else:
        write(release, release_tree.RECORD, record)
    make_project(release, branch=False)
    code, _, err = gate(capsys, release, tmp_path, fake, "--base", "")
    assert code == 0 and factory_args(tmp_path) == ["factory/tests", "-q"]
    assert lines(err, EVERY) == [EVERY + why]


def test_the_starter_itself_never_narrows(capsys, release, tmp_path, fake):
    make_project(release)
    code, _, err = gate(capsys, release, tmp_path, fake, "--base", "", setting="always")
    assert code == 0 and factory_args(tmp_path) == ["factory/tests", "-q"]
    assert not lines(err, NARROWED) and not lines(err, EVERY)


def test_the_complete_stage_never_narrows(capsys, release, tmp_path, fake):
    make_project(release)
    gate(capsys, release, tmp_path, fake, "--base", "", "--stage", "complete")
    assert factory_args(tmp_path) == ["factory/tests", "-q"]


def test_a_later_change_to_github_with_factory_equal_runs_every_test(capsys, release, tmp_path,
                                                                     fake):
    # Review change 2: after the first push the base is the project's own main; a change to a
    # control file runs the whole suite as today, even when factory/ equals the release.
    make_project(release)
    git(release, "branch", "-f", "main", "project")      # the project's main, pushed
    git(release, "checkout", "-q", "-b", "later")
    write(release, ".github/workflows/check.yml", "name: check\non: push\n")
    commit(release, "Later change")
    code, _, err = gate(capsys, release, tmp_path, fake, "--base", "main")
    assert code == 0 and factory_args(tmp_path) == ["factory/tests", "-q"]
    assert not lines(err, NARROWED) and not lines(err, EVERY)


def test_a_later_change_to_a_set_up_file_runs_every_test(capsys, release, tmp_path, fake):
    make_project(release)
    git(release, "branch", "-f", "main", "project")
    git(release, "checkout", "-q", "-b", "later")
    write(release, "CODEOWNERS", "* @someone-else\n")
    commit(release, "New owner")
    gate(capsys, release, tmp_path, fake, "--base", "main")
    assert factory_args(tmp_path) == ["factory/tests", "-q"]


def test_the_record_is_read_from_the_gate_not_from_the_change(capsys, release, tmp_path, fake):
    # In CI the gate comes from main: a change cannot write a record that fits itself.
    make_project(release)
    other = tmp_path / "gate"
    (other / "factory").mkdir(parents=True)
    command = f"{fake}/pytest factory/tests -q"
    config = settings(tmp_path, TEST_CMD=command, FACTORY_TESTS="when-changed",
                      STEP_RECORD="off")
    code, _, err = run_with_gate(capsys, release, config, other, "--full", "--base", "")
    assert factory_args(tmp_path) == ["factory/tests", "-q"]
    assert lines(err, EVERY) == [f"{EVERY}{release_tree.RECORD} is missing"]


@pytest.mark.parametrize("change", ["fitting", "deleted"])
def test_a_record_not_committed_never_turns_the_skip_on(capsys, release, tmp_path, fake, change):
    # Review fix 1: a committed factory change, then a record that fits it written on disk and
    # not committed (or the record deleted): the record that counts is the committed one.
    make_project(release)
    write(release, "factory/scripts/a.py", "x = 'a change of the factory'\n")
    commit(release, "Change the factory")
    if change == "fitting":
        code, line = release_tree.write(release)
        assert code == 0, line
    else:
        (release / release_tree.RECORD).unlink()
    code, _, err = gate(capsys, release, tmp_path, fake, "--base", "")
    assert factory_args(tmp_path) == ["factory/tests", "-q"]
    assert not lines(err, NARROWED)
    assert lines(err, EVERY) == [f"{EVERY}{release_tree.RECORD} differs from the last commit"]


def test_in_the_project_the_record_is_read_from_the_last_commit(release, monkeypatch):
    # The local gate is the project's own folder: the record comes from HEAD, not the disk.
    make_project(release)
    seen = []
    real = release_tree._git

    def spy(root, env, *args):
        seen.append(args)
        return real(root, env, *args)

    monkeypatch.setattr(release_tree, "_git", spy)
    assert release_tree.matches(release, release) == (True, "1.0.9")
    assert ("show", f"HEAD:{release_tree.RECORD}") in seen


# --- the pre-push hook: the checked commit must be the pushed one -------------------------------

def pre_push(capsys, monkeypatch, repo, tmp_path, fake, sha):
    import io
    zero = "0" * 40
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"refs/heads/main {sha} refs/heads/main "
                                                  f"{zero}\n"))
    return gate(capsys, repo, tmp_path, fake, "--base", "", mode="--pre-push",
                PRE_PUSH_STAGE="full")


def test_pre_push_of_head_narrows(capsys, monkeypatch, release, tmp_path, fake):
    make_project(release)
    head = git(release, "rev-parse", "HEAD").strip()
    code, _, err = pre_push(capsys, monkeypatch, release, tmp_path, fake, head)
    assert code == 0 and factory_args(tmp_path)[-2:] == ["-m", "project_values"]


def test_pre_push_of_another_commit_runs_every_test(capsys, monkeypatch, release, tmp_path,
                                                    fake):
    make_project(release)
    other = git(release, "rev-parse", "HEAD~1").strip()
    code, _, err = pre_push(capsys, monkeypatch, release, tmp_path, fake, other)
    assert factory_args(tmp_path) == ["factory/tests", "-q"]
    assert lines(err, EVERY) == [EVERY + check.NOT_HEAD]


def test_pushes_head_reads_every_ref(repo):
    head = git(repo, "rev-parse", "HEAD").strip()
    zero = "0" * 40
    assert check.pushes_head(repo, f"refs/heads/main {head} refs/heads/main {zero}\n")
    assert not check.pushes_head(repo, f"refs/heads/main {head} refs/heads/main {zero}\n"
                                       f"refs/heads/x {'1' * 40} refs/heads/x {zero}\n")
    assert not check.pushes_head(repo, "")
