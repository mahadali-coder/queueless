"""Gate parts: a change runs only the parts it touches (plan 7d, Task 1; spec 07, section 9).

Every repository here is a throwaway one in a temp folder. The gate's tree is the repository
itself, as on a person's machine, unless a test gives another one (as CI does).
"""
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

import events
import gate_parts
from gate_helpers import FAIL, PASS, git, run_with_gate, settings

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

LINE = re.compile(r"^(pass|fail|skipped|not run)\s+(\S+) \(\d+ ms\)$")
EMPTY_GLOBALS = {"LINT_CMD": "", "TYPECHECK_CMD": "", "TEST_CMD": ""}


def two_parts(**more):
    values = {"GATE_PARTS": "a b", "PART_A_PATHS": "a", "PART_B_PATHS": "b/",
              "PART_A_LINT_CMD": PASS, "PART_A_TYPECHECK_CMD": PASS, "PART_A_TEST_CMD": PASS,
              "PART_B_LINT_CMD": PASS, "PART_B_TYPECHECK_CMD": PASS, "PART_B_TEST_CMD": PASS}
    values.update(more)
    return values


def results(out):
    """step -> result, from the gate's status lines."""
    found = {}
    for line in out.splitlines():
        match = LINE.match(line)
        if match:
            found[match.group(2)] = match.group(1).replace(" ", "_")
    return found


def commit(repo, message="Change", step="P1-S1"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message, "-m", f"Step: {step}")


def change(repo, name, text="// more\n"):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(text)
    commit(repo)


def gate_run(capsys, repo, tmp_path, *args, gate=None, **values):
    config = settings(tmp_path, **values)
    return run_with_gate(capsys, repo, config, gate or repo, *args)


def full(capsys, repo, tmp_path, **values):
    return gate_run(capsys, repo, tmp_path, "--full", "--base", "main", **values)


def test_no_parts_changes_nothing(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    before = full(capsys, tree, tmp_path)
    # Stray keys that would stop the gate if they were read: with GATE_PARTS empty, none is.
    after = full(capsys, tree, tmp_path, GATE_PARTS="", PART_A_PATHS="nowhere",
                 GATE_ALL_PATHS="../x")
    assert before[0] == after[0] == 0
    assert results(before[1]) == results(after[1])
    assert list(results(before[1])) == list(results(after[1]))
    assert "stage:" not in after[2]


def test_change_in_one_part_runs_only_it(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    code, out, err = full(capsys, tree, tmp_path, **two_parts())
    found = results(out)
    assert code == 0, err
    for step in ("lint", "typecheck", "test"):
        assert found[f"{step}:a"] == "pass"
        assert found[f"{step}:b"] == "not_run"
    assert err.splitlines()[0] == "stage: changed; parts run: a; not run: b; outside every part: 0"
    assert "not run  lint:b (0 ms)" in out


def test_dependents_run(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    values = two_parts(GATE_PARTS="a b c", PART_B_NEEDS="a", PART_C_NEEDS="b",
                       PART_C_PATHS="c", PART_C_LINT_CMD=PASS, PART_C_TYPECHECK_CMD=PASS,
                       PART_C_TEST_CMD=PASS)
    code, out, _ = full(capsys, tree, tmp_path, **values)
    assert code == 0
    assert {results(out)[f"test:{name}"] for name in "abc"} == {"pass"}


def test_a_change_in_a_dependant_runs_only_it(capsys, tree, tmp_path):
    change(tree, "c/w.go")
    values = two_parts(GATE_PARTS="a b c", PART_B_NEEDS="a", PART_C_NEEDS="b",
                       PART_C_PATHS="c", PART_C_LINT_CMD=PASS, PART_C_TYPECHECK_CMD=PASS,
                       PART_C_TEST_CMD=PASS)
    code, out, _ = full(capsys, tree, tmp_path, **values)
    assert code == 0
    found = results(out)
    assert found["test:c"] == "pass"
    assert found["test:a"] == found["test:b"] == "not_run"


def test_a_needs_cycle_runs_both_and_ends(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    code, out, _ = full(capsys, tree, tmp_path, **two_parts(PART_A_NEEDS="b", PART_B_NEEDS="a"))
    assert code == 0
    assert results(out)["test:a"] == results(out)["test:b"] == "pass"


def test_deleted_and_renamed_files_run_their_parts(capsys, tree, tmp_path):
    git(tree, "rm", "-q", "a/x.go")
    commit(tree)
    _, out, _ = full(capsys, tree, tmp_path, **two_parts())
    assert results(out)["test:a"] == "pass"
    assert results(out)["test:b"] == "not_run"
    git(tree, "checkout", "-q", "main")
    git(tree, "checkout", "-q", "-b", "moved")
    git(tree, "mv", "a/y.go", "b/y.go")
    commit(tree)
    _, out, _ = full(capsys, tree, tmp_path, **two_parts())
    assert results(out)["test:a"] == results(out)["test:b"] == "pass"


def test_a_new_untracked_file_runs_its_part(capsys, tree, tmp_path):
    # Issue #140: an agent that only adds a file, with no `git add`, still gets its part run.
    with (tree / ".gitignore").open("a") as ignore:
        ignore.write("ignored/\n")
    commit(tree)
    (tree / "b" / "new file\n.go").write_text("// new, not added; a space and a newline\n")
    (tree / "a" / "ignored").mkdir()
    (tree / "a" / "ignored" / "junk.go").write_text("// ignored\n")
    for base in ("main", "HEAD"):
        code, out, err = gate_run(capsys, tree, tmp_path, "--full", "--base", base,
                                  **two_parts())
        found = results(out)
        assert code == 0, err
        assert found["lint:b"] == found["typecheck:b"] == found["test:b"] == "pass"
        assert found["test:a"] == "not_run", err
    assert err.splitlines()[0] == "stage: changed; parts run: b; not run: a; outside every part: 0"


def test_a_new_untracked_file_in_no_part_is_named(capsys, tree, tmp_path):
    (tree / "notes.txt").write_text("new\n")
    code, _, err = gate_run(capsys, tree, tmp_path, "--full", "--base", "HEAD",
                            **two_parts(**EMPTY_GLOBALS))
    assert code == 0, err
    assert "1 file(s) in no part are checked by nothing: notes.txt" in err


def test_commit_mode_leaves_out_untracked_files(capsys, tree, tmp_path):
    (tree / "b" / "new.go").write_text("// new, not added\n")
    code, out, err = gate_run(capsys, tree, tmp_path, "--commit", **two_parts())
    found = results(out)
    assert code == 0, err
    assert found["lint:a"] == found["lint:b"] == "not_run"


def test_file_in_two_parts_runs_both(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    _, out, _ = full(capsys, tree, tmp_path, **two_parts(PART_B_PATHS="b a/x.go"))
    assert results(out)["test:a"] == results(out)["test:b"] == "pass"


def test_file_in_no_part_is_not_run_not_skipped(capsys, tree, tmp_path):
    change(tree, "docs/x.md")
    code, out, err = full(capsys, tree, tmp_path, **two_parts(**EMPTY_GLOBALS))
    found = results(out)
    assert code == 0, err
    for step in ("lint", "typecheck", "test"):
        assert found[step] == "not_run"
        assert found[f"{step}:a"] == found[f"{step}:b"] == "not_run"
    assert "1 file(s) in no part are checked by nothing: docs/x.md" in err
    assert "covered by the gate parts" not in err
    assert err.splitlines()[0].endswith("outside every part: 1")


def test_globals_empty_and_every_file_in_a_part_are_skipped(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    _, out, _ = full(capsys, tree, tmp_path, **two_parts(**EMPTY_GLOBALS))
    assert results(out)["lint"] == "skipped"


def test_global_command_runs_with_parts(capsys, tree, tmp_path):
    marker = tmp_path / "marker"
    change(tree, "a/x.go")
    code, _, _ = full(capsys, tree, tmp_path,
                      **two_parts(LINT_CMD=f"printf ran > {marker}", TYPECHECK_CMD="",
                                  TEST_CMD=""))
    assert code == 0
    assert marker.read_text() == "ran"


@pytest.mark.parametrize("path", [".factory/config.env", "factory/scripts/check.py",
                                  ".github/workflows/x.yml", "Makefile", "go.mod"])
def test_control_paths_run_every_part(capsys, tree, tmp_path, path):
    change(tree, path)
    code, out, err = full(capsys, tree, tmp_path, **two_parts(GATE_ALL_PATHS="go.mod go.work"))
    assert code == 0, err
    assert results(out)["test:a"] == results(out)["test:b"] == "pass"
    assert f"{path} changed, and every part depends on it" in err


def test_no_base_runs_every_part(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    code, out, err = gate_run(capsys, tree, tmp_path, "--full", "--base", "", **two_parts())
    assert code == 0, err
    assert results(out)["test:b"] == "pass"
    assert "no base to compare to" in err


def test_git_failure_gives_its_own_reason(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    git(tree, "checkout", "-q", "--orphan", "lonely")
    commit(tree, "No shared history")
    _, out, err = gate_run(capsys, tree, tmp_path, "--full", "--base", "main", **two_parts())
    assert results(out)["test:b"] == "pass"
    assert "cannot compare with 'main'" in err
    assert "no base to compare to" not in err


def test_commit_mode_reads_what_is_staged(capsys, tree, tmp_path):
    (tree / "b" / "z.go").write_text("// staged\n")
    git(tree, "add", "b/z.go")
    (tree / "a" / "x.go").write_text("// not staged\n")
    code, out, err = gate_run(capsys, tree, tmp_path, "--commit", **two_parts())
    found = results(out)
    assert code == 0, err
    assert found["lint:b"] == found["typecheck:b"] == "pass"
    assert found["lint:a"] == found["typecheck:a"] == "not_run"
    assert not [step for step in found if step.startswith("test")]


@pytest.mark.parametrize("values, setting", [
    ({"GATE_PARTS": "Core a b"}, "GATE_PARTS"),
    ({"GATE_PARTS": "a b a"}, "GATE_PARTS"),
    ({"PART_A_PATHS": ""}, "PART_A_PATHS"),
    ({"PART_A_PATHS": "."}, "PART_A_PATHS"),
    ({"PART_A_PATHS": "../x"}, "PART_A_PATHS"),
    ({"PART_A_PATHS": "/a"}, "PART_A_PATHS"),
    ({"PART_A_PATHS": "a/*.go"}, "PART_A_PATHS"),
    ({"PART_A_PATHS": "nowhere"}, "PART_A_PATHS"),
    ({"PART_Z_PATHS": "a"}, "PART_Z_PATHS"),
    ({"PART_A_NEEDS": "nope"}, "PART_A_NEEDS"),
    ({"PART_A_TEST_CMD": ""}, "PART_A_TEST_CMD"),
    ({"GATE_ALL_PATHS": "../go.mod"}, "GATE_ALL_PATHS"),
    ({"PART_A_PATHS": "a//x.go"}, "PART_A_PATHS"),
    ({"PART_A_PATHS": "a/./x.go"}, "PART_A_PATHS"),
    ({"PART_A_PATHS": "./a"}, "PART_A_PATHS"),
])
def test_bad_settings_stop_the_gate(capsys, tree, tmp_path, values, setting, machine):
    change(tree, "a/x.go")
    secret = "echo hidden-command-text"
    code, out, err = full(capsys, tree, tmp_path,
                          **two_parts(PART_B_LINT_CMD=secret, **values))
    assert code == 2
    assert out == ""
    assert len(err.strip().splitlines()) == 1
    assert setting in err
    assert "hidden-command-text" not in err


@pytest.mark.parametrize("entry, words", [
    (".", "names the whole repository"),
    ("./", "names the whole repository"),
    ("./a", "use the plain path from the top"),
    ("a//x.go", "use the plain path from the top"),
    ("a/./x.go", "use the plain path from the top"),
])
def test_a_path_with_an_empty_or_dot_part_is_named(entry, words):
    with pytest.raises(gate_parts.PartsError, match=re.escape(words)):
        gate_parts.all_paths({"GATE_ALL_PATHS": entry})


def test_git_failing_while_choosing_parts_stops_the_gate(capsys, tmp_path, machine):
    folder = tmp_path / "not-a-repository"
    (folder / "a").mkdir(parents=True)
    (folder / "b").mkdir()
    config = settings(tmp_path, SECRET_SCAN_CMD="", **two_parts())
    code, out, err = run_with_gate(capsys, folder, config, folder, "--commit")
    assert code == 2
    assert out == ""
    assert f"the gate could not read the repository at {folder}" in err


def test_missing_path_in_the_gate_stops(capsys, tree, tmp_path):
    gate = tmp_path / "gate"
    (gate / "b").mkdir(parents=True)          # main in CI: it has no folder a
    change(tree, "a/x.go")
    code, _, err = gate_run(capsys, tree, tmp_path, "--full", "--base", "main",
                            gate=gate, **two_parts())
    assert code == 2
    assert "PART_A_PATHS" in err
    assert "'a' does not exist in the gate's tree" in err


def test_part_folder_renamed_in_the_change_runs_every_part(capsys, tree, tmp_path):
    gate = tmp_path / "gate"
    shutil.copytree(tree / "a", gate / "a")
    shutil.copytree(tree / "b", gate / "b")
    git(tree, "mv", "a", "a2")
    commit(tree)
    code, out, err = gate_run(capsys, tree, tmp_path, "--full", "--base", "main",
                              gate=gate, **two_parts())
    assert code == 0, err
    assert results(out)["test:a"] == results(out)["test:b"] == "pass"
    warnings = [line for line in err.splitlines() if line.startswith("warning:")]
    assert len(warnings) == 1
    assert "PART_A_PATHS" in warnings[0] and "'a'" in warnings[0]


def test_failing_part_fails_the_gate(capsys, tree, tmp_path):
    change(tree, "b/z.go")
    code, out, err = full(capsys, tree, tmp_path, **two_parts(PART_B_TEST_CMD=FAIL))
    assert code == 2
    assert results(out)["test:b"] == "fail"
    assert "== test:b failed ==" in err
    assert FAIL in err and "broken-thing" in err


def test_not_run_is_logged_as_not_run(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    full(capsys, tree, tmp_path, **two_parts())
    lines = [json.loads(line) for line in
             (tree / ".factory" / "log" / "events.jsonl").read_text().splitlines()]
    steps = {line["data"]["step"]: line["data"]["result"] for line in lines
             if line["event"] == "check_step"}
    assert steps["test:b"] == "not_run"
    assert steps["test:a"] == "pass"
    assert [found for line in lines for found in events.problems(line)] == []


RULES = ("coverage of changed lines", "file length rule", "changelog rule")


def test_parts_name_each_product_rule_not_run(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    _, _, err = full(capsys, tree, tmp_path, **two_parts(PRODUCT_PARTS=""))
    notes = [line for line in err.splitlines() if line.startswith("note:")]
    for rule in RULES:
        assert (f"note: {rule}: not run: it judges only backend/ and frontend/ "
                "(PRODUCT_PARTS)") in notes


# The global lint command as product_check.py lint runs it, with only its tool commands
# (ruff, uv) replaced: the file length rule and the changelog rule run as they do for real.
PRODUCT_LINT = """\
import sys
from pathlib import Path
sys.path.insert(0, {scripts!r})
import product_check
code, text = product_check.run_step("lint", Path("."),
                                    {{"PRODUCT_PARTS": "backend", "CHANGELOG_RECORD": "on"}},
                                    Path({scripts!r}), "main", lambda command, root: (0, ""))
print(text, file=sys.stderr)
sys.exit(code)
"""


def test_parts_keep_product_rules_when_product_parts_run(capsys, tree, tmp_path):
    """The rules run where they run today: in the global lint command, product_check.py lint.
    Parts change nothing there."""
    (tree / "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased\n")
    for name in ("pyproject.toml", "uv.lock", "ruff.toml", "pyrightconfig.json"):
        change(tree, f"backend/{name}", "\n")
    git(tree, "branch", "-q", "-f", "main", "HEAD")
    lint = tmp_path / "product_lint.py"
    lint.write_text(PRODUCT_LINT.format(scripts=str(SCRIPTS)))
    values = two_parts(PRODUCT_PARTS="backend", LINT_CMD=f"{sys.executable} {lint}")
    change(tree, "backend/app.py", "x = 1\n" * 601)
    code, out, err = full(capsys, tree, tmp_path, **values)
    assert code == 2
    assert results(out)["lint"] == "fail"
    assert "backend/app.py has 601 lines" in err
    assert not [rule for rule in RULES if f"note: {rule}: not run" in err]
    git(tree, "rm", "-q", "backend/app.py")
    change(tree, "backend/src/app.py", "x = 1\n")   # product code: needs a changelog line
    code, _, err = full(capsys, tree, tmp_path, **values)
    assert code == 2
    assert "CHANGELOG.md" in err and "Unreleased" in err


def test_covers_is_the_path_or_below_it():
    assert gate_parts.covers("a", "a")
    assert gate_parts.covers("a/b/c.go", "a/b")
    assert not gate_parts.covers("ab/c.go", "a")


def test_choose_without_a_change_list_runs_every_part():
    part = gate_parts.Part("a", ("a",), (), {})
    choice = gate_parts.choose([part], None, (), "git said no")
    assert choice.run == ("a",) and choice.reason == "git said no"


def test_everything_lists_the_tracked_files_in_no_part():
    parts = [gate_parts.Part("a", ("a",), (), {}), gate_parts.Part("b", ("b",), (), {})]
    choice = gate_parts.everything(parts, ["a/x", "b/y", "docs/z"])
    assert choice.run == ("a", "b") and choice.not_run == ()
    assert choice.reason == "complete stage" and choice.outside == ("docs/z",)


def test_rule_note_when_the_global_lint_command_is_empty(capsys, tree, tmp_path):
    change(tree, "a/x.go")
    _, _, err = full(capsys, tree, tmp_path,
                     **two_parts(PRODUCT_PARTS="backend", LINT_CMD="", TEST_CMD=PASS))
    assert "note: file length rule: not run" in err
    assert "note: changelog rule: not run" in err
    assert "note: coverage of changed lines: not run" not in err
