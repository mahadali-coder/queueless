"""`make new-project`: the reset that removes every example module and renames the project.

The tests build a small repository with real git in `tmp_path`, with a made-up module `sample`.
The commands the script hands to the shell (`make`, `uv`, `pnpm`) are replaced by a stand-in."""
import ast
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import manifest as mf
import new_project as np
import progress_check
from make_helpers import copy_makefiles
from setup_fakes import (
    CHANGELOG,
    MANIFEST,
    PACKAGE,
    PLACES,
    PYPROJECT,
    REGISTRY,
    Calls,
    git,
    make_project,
    write,
)

ROOT = Path(__file__).resolve().parents[2]
UNDO = "Stopped. To undo: git reset --hard && git clean -fd"


def snapshot(root: Path) -> dict[str, str]:
    found = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if ".git" in relative.parts:
            continue
        key = str(relative) + ("@link" if path.is_symlink() else "")
        found[key] = (hashlib.sha256(path.read_bytes()).hexdigest()
                      if path.is_file() and not path.is_symlink() else "")
    return found


def tracked(root: Path) -> list[str]:
    return git(root, "ls-files").splitlines()


# --- plan: what stops the reset before anything changes

@pytest.mark.parametrize("name", ["A", "a", "-a", "a_b", "a b", "x" * 41, "a/../b", "ab-",
                                  "Bad_Name", "a\n", "1ab", ""])
def test_a_bad_name_is_a_problem_and_nothing_changes(tmp_path, name, capsys):
    root = make_project(tmp_path)
    before = snapshot(root)
    found = np.plan(root, name)
    assert any("name" in line for line in found), found
    calls = Calls()
    assert np.run(root, name, check=False, call=calls) == 2
    assert snapshot(root) == before and calls.seen == []
    assert "Nothing was changed" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["abc", "demo", "my-project", "a1-b2", "x" * 40])
def test_a_good_name_is_not_a_problem(tmp_path, name):
    assert np.plan(make_project(tmp_path), name) == []


def refused(root: Path, cause: str, capsys) -> None:
    before = snapshot(root)
    calls = Calls()
    assert any(cause in line for line in np.plan(root, "demo")), np.plan(root, "demo")
    assert np.run(root, "demo", check=False, call=calls) == 2
    assert snapshot(root) == before and calls.seen == []
    out = capsys.readouterr().out
    assert cause in out and "Nothing was changed" in out


def test_a_changed_file_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    (root / "README.md").write_text("# other\n")
    refused(root, "not clean", capsys)


def test_a_staged_file_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    write(root / "new.txt", "x")
    git(root, "add", "new.txt")
    refused(root, "not clean", capsys)


def test_an_untracked_file_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    write(root / PLACES[0] / "extra.py", "x")
    refused(root, "not clean", capsys)


def test_a_folder_that_is_no_repository_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    shutil.rmtree(root / ".git")
    refused(root, "not a git", capsys)


def test_a_root_that_is_not_the_top_of_the_work_tree_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    refused(root / "examples", "top of", capsys)


def test_a_manifest_that_does_not_load_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    write(root / "examples/sample/manifest.yaml", "name: [\n")
    git(root, "commit", "-qam", "bad")
    refused(root, "manifest.yaml", capsys)


def test_a_manifest_with_a_problem_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    write(root / "examples/sample/manifest.yaml",
          MANIFEST.replace("  - frontend/components/sample", "  - frontend/components"))
    git(root, "commit", "-qam", "bad")
    refused(root, "is not a place of module sample", capsys)


def test_a_path_that_git_does_not_track_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    write(root / ".gitignore", "node_modules/\n*.spec.ts\n")
    git(root, "rm", "-q", "--cached", PLACES[5])
    git(root, "commit", "-qam", "untrack")
    refused(root, "not tracked", capsys)


def test_a_folder_with_an_untracked_file_inside_is_found_by_plan_checks(tmp_path):
    root = make_project(tmp_path)
    write(root / PLACES[3] / "later.ts", "x")
    (found,) = mf.load_all(root)
    assert any("untracked" in line for line in np.tracked_problems(root, found))


def test_a_module_folder_that_is_a_link_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    shutil.move(root / "examples/sample", tmp_path / "elsewhere")
    (root / "examples/sample").symlink_to(tmp_path / "elsewhere")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "link")
    refused(root, "link", capsys)


def test_two_manifests_that_list_one_path_stop_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    write(root / "examples/other/manifest.yaml",
          "name: other\npaths: []\nregistry: null\nbackend_dependency_group: null\n"
          "frontend_packages: []\nsettings: []\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "other")
    assert np.plan(root, "demo") == []          # a second, empty manifest is no problem
    mine = (mf.load_all(root))[1]
    twice = [mine, mine]
    assert any("two manifests" in line for line in np.duplicate_problems(twice))


# --- a good run

def good_run(tmp_path, **kwargs):
    root = make_project(tmp_path)
    calls = Calls()
    code = np.run(root, "demo", check=False, call=calls, **kwargs)
    return root, calls, code


def test_a_good_run_removes_the_module_and_renames_the_project(tmp_path, capsys):
    root, calls, code = good_run(tmp_path)
    out = capsys.readouterr().out
    assert code == 0, out
    for place in PLACES:
        assert not (root / place).exists(), place
    assert not (root / "examples/sample").exists()
    assert (root / "examples/README.md").is_file()
    registry = (root / REGISTRY).read_text()
    assert "sample" not in registry
    ast.parse(registry)
    assert "# A module is one import line here" in registry
    pyproject = (root / "backend/pyproject.toml").read_text()
    assert tomllib.loads(pyproject)["project"]["name"] == "demo-backend"
    assert "sample" not in tomllib.loads(pyproject)["dependency-groups"]
    assert 'dev = ["pytest"]' in pyproject and "[tool.uv]" in pyproject
    package = (root / "frontend/package.json").read_text()
    assert json.loads(package) == {"name": "demo-frontend", "private": True,
                                   "dependencies": {"next": "1"}}
    assert '"next": "1"\n' in package               # the comma of the line before is gone
    assert (root / ".env.example").read_text() == "# a note\nAPP_ENV=\nLOG_LEVEL=\n"
    assert (root / "README.md").read_text() == "# demo\n\nA starter.\n"
    assert (root / "CHANGELOG.md").read_text() == (
        "# Changelog\n\nOne line per change under `Unreleased`.\n\n## Unreleased\n\n"
        "- The project demo was started from the factory starter.\n")
    # Issue #48: the starter's step IDs stay, below the marker, so that a merge of starter
    # updates into the project passes the progress check.
    assert (root / "progress/step-index.txt").read_text() == (
        f"# a note\n{np.STARTER_STEPS_MARK}\nP1-S1\nP3-S9\nP10-S2a\n")
    assert (root / "progress/PROGRESS.md").read_text() == "# Progress record\n"
    assert calls.words() == [
        "make api-client",
        "uv lock --project backend",
        "pnpm --config.ignore-pnpmfile=true --dir frontend install --lockfile-only"]
    git(root, "add", "-A")
    leftover = subprocess.run(["git", "-C", str(root), "grep", "-il", "sample"],
                              capture_output=True, text=True, check=False)
    assert leftover.stdout == "", leftover.stdout


def test_no_pnpm_lock_run_when_no_frontend_package_was_removed(tmp_path):
    root = make_project(tmp_path)
    write(root / "examples/sample/manifest.yaml", MANIFEST.replace("[lib-for-it]", "[]"))
    git(root, "commit", "-qam", "no package")
    calls = Calls()
    assert np.run(root, "demo", check=False, call=calls) == 0
    assert not any(word.startswith("pnpm") for word in calls.words())
    assert '"lib-for-it"' in (root / "frontend/package.json").read_text()


def test_the_gate_runs_last_unless_it_is_switched_off(tmp_path):
    root = make_project(tmp_path)
    calls = Calls()
    assert np.run(root, "demo", check=True, call=calls) == 0
    assert calls.words()[-1] == "make check"
    assert calls.words().count("make check") == 1


def test_every_path_and_line_is_printed_before_it_is_removed(tmp_path, capsys):
    root = make_project(tmp_path)
    seen = []

    real = np._remove

    def watch(top, relative):
        seen.append((relative, capsys.readouterr().out))
        return real(top, relative)

    np._remove = watch
    try:
        assert np.run(root, "demo", check=False, call=Calls()) == 0
    finally:
        np._remove = real
    first, rest = seen[0][1], "".join(text for _, text in seen)
    assert first.splitlines()[0].startswith("About to")
    assert str(root.resolve()) in first.splitlines()[0]
    assert "delete" in first.splitlines()[0]
    for relative, text in seen:
        assert relative in text, relative       # printed before the call to remove it
    assert "from app.modules.sample import routes as sample" in first + rest
    assert "SAMPLE_SETTING" in first + rest
    assert "lib-for-it" in first + rest
    assert "examples/sample" in first + rest


def test_the_end_of_a_good_run_says_what_was_removed_and_how_to_undo(tmp_path, capsys):
    root, _, code = good_run(tmp_path)
    out = capsys.readouterr().out
    assert code == 0
    last = out.strip().splitlines()
    assert "To undo: git reset --hard && git clean -fd" in last
    assert "demo-backend" in out and "demo-frontend" in out and "Removed" in out
    assert "sample" in out


def test_a_failed_api_client_stops_everything(tmp_path, capsys):
    root = make_project(tmp_path)
    calls = Calls(fail="make api-client")
    code = np.run(root, "demo", check=True, call=calls)
    out = capsys.readouterr().out
    assert code == 2
    assert "make api-client" in out and UNDO in out
    assert 'name = "backend"' in (root / "backend/pyproject.toml").read_text()
    assert (root / "README.md").read_text().startswith("# factory-starter")
    assert calls.words() == ["make api-client"]
    assert "make check" not in calls.words()


def test_a_failed_gate_ends_with_the_undo_line(tmp_path, capsys):
    root = make_project(tmp_path)
    code = np.run(root, "demo", check=True, call=Calls(fail="make check"))
    out = capsys.readouterr().out
    assert code == 2 and out.strip().splitlines()[-1] == UNDO


@pytest.mark.parametrize("file, old, new", [
    ("backend/pyproject.toml", 'name = "backend"', "# gone"),
    ("backend/pyproject.toml", 'name = "backend"', 'name = "backend"\n\n[tool.x]\nname = "b"'),
    ("frontend/package.json", '  "name": "frontend",\n', ""),
    ("README.md", "# factory-starter", "factory-starter"),
    ("CHANGELOG.md", "## Unreleased", "## Next"),
])
def test_a_line_that_is_not_found_exactly_once_stops_the_step(tmp_path, capsys, file, old, new):
    root = make_project(tmp_path)
    write(root / file, (root / file).read_text().replace(old, new))
    git(root, "commit", "-qam", "odd")
    calls = Calls()
    assert np.run(root, "demo", check=True, call=calls) == 2
    out = capsys.readouterr().out
    assert UNDO in out and "make check" not in calls.words()


def test_a_second_run_on_the_result_of_the_first(tmp_path, capsys):
    root, _, code = good_run(tmp_path)
    assert code == 0
    git(root, "add", "-A")
    git(root, "commit", "-qm", "reset")
    capsys.readouterr()
    calls = Calls()
    assert np.run(root, "other-name", check=False, call=calls) == 0
    out = capsys.readouterr().out
    assert "No example module to remove." in out
    assert "name = \"other-name-backend\"" in (root / "backend/pyproject.toml").read_text()
    assert (root / "README.md").read_text().startswith("# other-name\n")
    assert "- The project other-name was started" in (root / "CHANGELOG.md").read_text()
    assert "pnpm" not in " ".join(calls.words())


def test_released_versions_of_the_changelog_are_kept(tmp_path):
    root = make_project(tmp_path)
    released = "\n## 1.0.0 - 2026-01-01\n\n- Shipped.\n"
    write(root / "CHANGELOG.md", CHANGELOG + released)
    git(root, "commit", "-qam", "released")
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    text = (root / "CHANGELOG.md").read_text()
    assert text.endswith("factory starter.\n" + released)
    assert "- The first line." not in text


def test_the_registry_with_no_module_left_is_valid_python(tmp_path):
    root, _, _ = good_run(tmp_path)
    tree = ast.parse((root / REGISTRY).read_text())
    assert [n.name for n in tree.body if isinstance(n, ast.FunctionDef)] == ["routers"]


# --- deleting is careful

def test_a_link_is_never_deleted_and_never_followed(tmp_path):
    root = make_project(tmp_path)
    outside = tmp_path / "outside"
    write(outside / "keep.txt", "keep")
    (root / "linked").symlink_to(outside)
    with pytest.raises(np.StepError, match="link"):
        np._remove(root, "linked")
    assert (root / "linked").is_symlink() and (outside / "keep.txt").is_file()
    (root / "folder").mkdir()
    (root / "folder" / "inner").symlink_to(outside)
    with pytest.raises(np.StepError, match="link"):
        np._remove(root, "folder/inner/keep.txt")
    assert (outside / "keep.txt").is_file()


def test_a_folder_with_a_link_inside_loses_the_link_not_its_target(tmp_path):
    root = make_project(tmp_path)
    outside = tmp_path / "outside"
    write(outside / "keep.txt", "keep")
    (root / "folder").mkdir()
    (root / "folder" / "inner").symlink_to(outside)
    np._remove(root, "folder")
    assert not (root / "folder").exists() and (outside / "keep.txt").is_file()


@pytest.mark.parametrize("path", ["../x", "a/../../x", "/etc/hostname", "", "."])
def test_a_path_outside_the_tree_is_refused(tmp_path, path):
    root = make_project(tmp_path)
    with pytest.raises(np.StepError):
        np._remove(root, path)


def test_a_path_that_is_gone_stops_the_step(tmp_path):
    with pytest.raises(np.StepError, match="does not exist"):
        np._remove(make_project(tmp_path), "nothing/here")


def test_the_script_never_runs_git_changes_or_a_shell():
    tree = ast.parse((ROOT / "factory/scripts/new_project.py").read_text(encoding="utf-8"))
    words = {node.value for node in ast.walk(tree)
             if isinstance(node, ast.Constant) and isinstance(node.value, str)}
    for word in ("reset", "clean", "add", "commit", "checkout", "stash", "rm", "mv", "restore",
                 "--force", "-f"):
        assert word not in words, word
    keywords = {kw.arg for node in ast.walk(tree) if isinstance(node, ast.Call)
                for kw in node.keywords}
    assert "shell" not in keywords
    assert not any(isinstance(node, ast.Attribute) and node.attr in ("system", "popen")
                   for node in ast.walk(tree))


def test_a_good_run_hands_no_git_command_to_the_stand_in(tmp_path):
    root = make_project(tmp_path)
    calls = Calls()
    assert np.run(root, "demo", check=True, call=calls) == 0
    assert not any(command[0] == "git" for command in calls.seen)


# --- the command line

def test_help_says_that_it_deletes_files(capsys):
    with pytest.raises(SystemExit) as stop:
        np.main(["--help"])
    assert stop.value.code == 0
    out = capsys.readouterr().out
    assert "deletes files" in out.lower() and "--no-check" in out and "--root" in out


@pytest.mark.parametrize("option", ["--force", "-f", "--skip-plan", "--yes"])
def test_there_is_no_option_to_skip_a_check(option, capsys):
    with pytest.raises(SystemExit) as stop:
        np.main(["--name", "demo", option])
    assert stop.value.code == 2


def test_the_default_root_is_the_repository_the_script_is_in():
    assert np.DEFAULT_ROOT == ROOT


def test_main_stops_for_a_bad_name_with_exit_2(tmp_path, capsys):
    root = make_project(tmp_path)
    assert np.main(["--name", "Bad_Name", "--root", str(root), "--no-check"]) == 2
    assert git(root, "status", "--porcelain") == ""


def test_the_commands_do_not_inherit_the_flags_of_the_make_that_started_the_script(
        tmp_path, monkeypatch):
    for key, value in (("MAKEFLAGS", " -- NAME=x"), ("MAKELEVEL", "1"), ("NAME", "x"),
                       ("KEEP_ME", "yes")):
        monkeypatch.setenv(key, value)
    out = tmp_path / "env.json"
    code = np.subprocess_call(
        [sys.executable, "-c",
         f"import json, os; open({str(out)!r}, 'w').write(json.dumps(dict(os.environ)))"],
        tmp_path)
    seen = json.loads(out.read_text())
    assert code == 0 and seen["KEEP_ME"] == "yes"
    assert not {"MAKEFLAGS", "MAKELEVEL", "NAME", "MFLAGS"} & set(seen)


# --- make

def clean_env(**extra: str) -> dict[str, str]:
    """The environment of a person's shell: no flags of a `make` that runs the tests."""
    drop = ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEOVERRIDES", "NAME")
    return {**{k: v for k, v in os.environ.items() if k not in drop}, **extra}


def this_python(script: Path) -> str:
    """The words that run a script with the python that runs the tests. An empty machine has
    no `python3` of its own on the search path, only the one uv brings."""
    return f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}"


def test_the_makefile_passes_the_name_through_the_environment(tmp_path):
    copy_makefiles(tmp_path)
    (tmp_path / "show.py").write_text("import json, sys; print(json.dumps(sys.argv[1:]))")
    shown = this_python(tmp_path / "show.py")
    for value in ("x; touch planted", "`touch planted`", "$$(touch planted)", "a b"):
        done = subprocess.run(["make", "-s", "new-project", f"FACTORY_RUN={shown}",
                               f"NAME={value}"], cwd=tmp_path, capture_output=True, text=True,
                              check=False, env=clean_env())
        assert done.returncode == 0, done.stderr
        assert not (tmp_path / "planted").exists()
        words = json.loads(done.stdout.splitlines()[-1])
        assert words[-2:] == ["--name", value.replace("$$", "$")]
        assert not any(word == "--no-check" for word in words)


def test_the_makefile_wants_a_name_given_on_the_command_line(tmp_path):
    copy_makefiles(tmp_path)
    (tmp_path / "show.py").write_text("print('RAN')")
    shown = this_python(tmp_path / "show.py")
    for env in ({}, {"NAME": "from-the-environment"}):
        done = subprocess.run(["make", "-s", "new-project", f"FACTORY_RUN={shown}"],
                              cwd=tmp_path, capture_output=True, text=True, check=False,
                              env=clean_env(**env))
        assert done.returncode == 2 and "RAN" not in done.stdout
        assert "NAME=" in done.stderr


# --- the guide

def test_the_guide_lists_the_steps_in_the_order_of_the_script():
    guide = (ROOT / "docs/guides/code-skeleton.md").read_text(encoding="utf-8")
    part = guide.split("## Start a real project", 1)[1].split("\n## ", 1)[0]
    listed = re.findall(r"^\d+\. \*\*(.+?)\*\*", part, re.MULTILINE)
    assert tuple(listed) == np.STEPS
    for words in ("git reset --hard && git clean -fd", "make new-project NAME=", "CODEOWNERS",
                  "clean", "docs/template"):
        assert words in part, words


# --- fix round 1

def test_the_first_line_shows_the_name_with_quotes(tmp_path, capsys):
    root = make_project(tmp_path)
    np.run(root, "a\nb", check=False, call=Calls())
    first = capsys.readouterr().out.splitlines()[0]
    assert "'a\\nb'" in first


def test_the_manifests_are_loaded_once(tmp_path, monkeypatch):
    root = make_project(tmp_path)
    count = []
    real = mf.load_all
    monkeypatch.setattr(mf, "load_all", lambda top: count.append(1) or real(top))
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    assert len(count) == 1


def test_the_good_run_changes_exactly_what_it_should(tmp_path):
    root = make_project(tmp_path)
    for sibling in ("backend/src/app/modules/sample_two/a.py", "backend/src/app/modules/other.py",
                    "backend/tests/modules/sample_two/a.py", "frontend/app/(sample_two)/a.tsx",
                    "frontend/components/sample_two/a.ts", "frontend/components/other/a.ts",
                    "frontend/tests/modules/sample_two/a.ts", "frontend/tests/e2e/other.spec.ts",
                    "frontend/tests/e2e/sample.spec.tsx", "examples/sample_two.md"):
        write(root / sibling, "keep\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "siblings")
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    deleted = [
        "backend/src/app/modules/sample/__init__.py", "backend/src/app/modules/sample/routes.py",
        "backend/tests/modules/sample/test_one.py", "examples/sample/README.md",
        "examples/sample/manifest.yaml", "frontend/app/(sample)/sample/page.tsx",
        "frontend/components/sample/a.ts", "frontend/tests/e2e/sample.spec.ts",
        "frontend/tests/modules/sample/a.test.ts"]
    changed = [".env.example", "CHANGELOG.md", "README.md", "backend/pyproject.toml",
               "backend/src/app/modules/registry.py", "frontend/package.json",
               "progress/step-index.txt"]
    expected = sorted([f" D {name}" for name in deleted] + [f" M {name}" for name in changed],
                      key=lambda line: line[3:])
    got = git(root, "status", "--porcelain").splitlines()
    assert sorted(got, key=lambda line: line[3:]) == expected


def test_a_failed_uv_lock_stops_everything(tmp_path, capsys):
    root = make_project(tmp_path)
    calls = Calls(fail="uv lock")
    assert np.run(root, "demo", check=True, call=calls) == 2
    assert UNDO in capsys.readouterr().out
    assert calls.words() == ["make api-client", "uv lock --project backend"]


def test_a_failed_pnpm_lock_stops_everything(tmp_path, capsys):
    root = make_project(tmp_path)
    calls = Calls(fail="pnpm")
    assert np.run(root, "demo", check=True, call=calls) == 2
    assert UNDO in capsys.readouterr().out
    assert calls.words()[-1].startswith("pnpm") and "make check" not in calls.words()


# I1: any error or interrupt in a step ends with the step name, a reason, the undo line, exit 2

def stopped(root: Path, capsys, call=None) -> str:
    code = np.run(root, "demo", check=True, call=call or Calls())
    out = capsys.readouterr().out
    assert code == 2 and "Traceback" not in out
    assert out.strip().splitlines()[-1] == UNDO
    assert out.strip().splitlines()[-2].startswith("Step failed: ")
    return out


def test_a_folder_that_cannot_be_deleted_ends_with_the_undo_line(tmp_path, capsys, monkeypatch):
    root = make_project(tmp_path)

    def refuse(path, *args, **kwargs):
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(np.shutil, "rmtree", refuse)     # no file mode: root is not stopped
    out = stopped(root, capsys)
    assert "Remove the example modules" in out and "PermissionError" in out


def test_a_file_that_cannot_be_written_ends_with_the_undo_line(tmp_path, capsys, monkeypatch):
    root = make_project(tmp_path)

    def refuse(top, relative, text):
        raise PermissionError(13, "Permission denied", relative)

    monkeypatch.setattr(np, "_write", refuse)
    out = stopped(root, capsys)
    assert "Remove the example modules" in out and "PermissionError" in out


class Interrupt(Calls):
    def __call__(self, command, cwd):
        self.seen.append(command)
        raise KeyboardInterrupt


def test_ctrl_c_during_a_command_ends_with_the_undo_line(tmp_path, capsys):
    out = stopped(make_project(tmp_path), capsys, Interrupt())
    assert "Ctrl-C" in out and "Make the API description again" in out


def test_a_manifest_error_or_a_git_failure_before_any_change_is_no_traceback(
        tmp_path, capsys, monkeypatch):
    root = make_project(tmp_path)
    before = snapshot(root)
    monkeypatch.setattr(mf, "load_all", lambda top: (_ for _ in ()).throw(
        mf.ManifestError("boom")))
    assert np.run(root, "demo", check=False, call=Calls()) == 2
    assert "boom" in capsys.readouterr().out
    monkeypatch.setattr(np, "_git", lambda *a: (_ for _ in ()).throw(OSError("no git")))
    assert np.run(root, "demo", check=False, call=Calls()) == 2
    out = capsys.readouterr().out
    assert "Nothing was changed" in out and "Traceback" not in out
    assert snapshot(root) == before


# I2: the clean-tree check does not depend on the settings of git

def test_an_untracked_file_is_found_even_when_git_is_set_to_hide_it(tmp_path, capsys):
    root = make_project(tmp_path)
    git(root, "config", "status.showUntrackedFiles", "no")
    write(root / "stray.txt", "x")
    assert git(root, "status", "--porcelain") == ""     # the setting does hide it
    refused(root, "not clean", capsys)


# I3: an ignored file that is not a cache is not deleted

def ignore(root: Path, line: str) -> None:
    write(root / ".gitignore", (root / ".gitignore").read_text() + line + "\n")
    git(root, "commit", "-qam", "ignore")


def test_an_ignored_env_file_in_a_module_folder_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    ignore(root, ".env")
    write(root / PLACES[0] / ".env", "SECRET=1")
    refused(root, f"{PLACES[0]}/.env", capsys)


def test_a_file_ignored_through_info_exclude_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    (root / ".git/info/exclude").write_text("notes.md\n")
    write(root / PLACES[3] / "notes.md", "mine")
    refused(root, "notes.md", capsys)


def test_an_ignored_file_in_the_example_folder_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    ignore(root, "*.data")
    write(root / "examples/sample/big.data", "x")
    refused(root, "examples/sample/big.data", capsys)


def test_cache_files_go_with_the_folder_and_the_run_says_so(tmp_path, capsys):
    root = make_project(tmp_path)
    ignore(root, "__pycache__/")
    write(root / PLACES[0] / "__pycache__" / "x.pyc", "x")
    write(root / PLACES[0] / "__pycache__" / "y.pyc", "y")
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    out = capsys.readouterr().out
    assert not (root / PLACES[0]).exists()
    assert "2 ignored cache files" in out


# I4: the edit of a text file removes that one thing and nothing else

def test_a_hash_inside_a_string_is_not_a_comment(tmp_path):
    text = PYPROJECT.replace('sample = [\n    "one",\n    "two[extra]",\n]\n',
                             'sample = ["pkg @ https://h/p.whl#sha256=abc"]\n'
                             'other = ["a"]\nkeep = ["b"]\n')
    new = tomllib.loads(np.remove_group(text, "sample"))
    assert new["dependency-groups"] == {"dev": ["pytest"], "other": ["a"], "keep": ["b"]}


def test_a_hash_in_the_last_line_of_a_long_group_is_not_a_comment():
    text = PYPROJECT.replace('    "two[extra]",\n]\n',
                             '    "git+https://h/p#egg=pkg"]\nkeep = ["b"]\n')
    new = tomllib.loads(np.remove_group(text, "sample"))
    assert new["dependency-groups"] == {"dev": ["pytest"], "keep": ["b"]}


@pytest.mark.parametrize("function, text, arg", [
    (np.remove_group, PYPROJECT, "sample"),
    (np.remove_package, PACKAGE, "lib-for-it"),
    (np.remove_setting, "# a note\nAPP_ENV=\nSAMPLE_SETTING=\nLOG_LEVEL=\n", "SAMPLE_SETTING"),
])
def test_an_edit_that_removes_too_much_is_not_written(function, text, arg, monkeypatch):
    real = np._drop
    monkeypatch.setattr(np, "_drop", lambda lines, start, stop: real(lines, start - 1, stop))
    with pytest.raises(np.StepError, match="not written"):
        function(text, arg)


def test_a_guard_that_stops_an_edit_leaves_the_file_as_it_was(tmp_path, monkeypatch, capsys):
    root = make_project(tmp_path)
    real = np._drop
    monkeypatch.setattr(np, "_drop", lambda lines, start, stop: real(lines, start - 1, stop))
    before = (root / "backend/pyproject.toml").read_text()
    code = np.run(root, "demo", check=False, call=Calls())
    assert code == 2 and (root / "backend/pyproject.toml").read_text() == before


# I5: every removed line is printed before the file is written

def test_every_removed_line_is_printed_before_its_file_is_written(tmp_path, capsys, monkeypatch):
    root = make_project(tmp_path)
    real = np._write
    seen: dict[str, str] = {}
    printed = []

    def watch(top, relative, text):
        printed.append(capsys.readouterr().out)
        seen.setdefault(relative, "".join(printed))     # all output before its first write
        return real(top, relative, text)

    monkeypatch.setattr(np, "_write", watch)
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    wanted = {
        REGISTRY: ["from app.modules.sample import routes as sample", "        sample.router,"],
        "backend/pyproject.toml": ["sample = [", '    "one",', '    "two[extra]",'],
        "frontend/package.json": ['    "lib-for-it": "2"'],
        ".env.example": ["SAMPLE_SETTING="],
        "CHANGELOG.md": ["- The first line.", "- The second line."],
    }
    for relative, lines in wanted.items():
        assert relative in seen, relative
        for line in lines:
            assert f"    - {line}\n" in seen[relative], (relative, line)
    assert f"    + {np.STARTER_STEPS_MARK}\n" in seen["progress/step-index.txt"]


# a link on the way to a file that is edited

def test_a_file_behind_a_linked_folder_is_not_edited(tmp_path, capsys):
    root = make_project(tmp_path)
    git(root, "rm", "-rq", "examples/sample", "backend/src/app/modules/sample",
        "backend/tests/modules/sample", "frontend/app", "frontend/components",
        "frontend/tests")
    git(root, "commit", "-qm", "no module")
    git(root, "rm", "-rq", "--cached", "backend/pyproject.toml")
    outside = tmp_path / "outside"
    write(outside / "pyproject.toml", PYPROJECT)
    shutil.rmtree(root / "backend/src", ignore_errors=True)
    shutil.rmtree(root / "backend", ignore_errors=True)
    (root / "backend").symlink_to(outside)
    git(root, "add", "-A")
    git(root, "commit", "-qm", "link")
    before = (outside / "pyproject.toml").read_text()
    code = np.run(root, "demo", check=False, call=Calls())
    assert code == 2 and "link" in capsys.readouterr().out
    assert (outside / "pyproject.toml").read_text() == before


def test_the_commands_do_not_inherit_the_virtual_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("VIRTUAL_ENV", "/somewhere")
    out = tmp_path / "env.json"
    code = f"import json, os; open({str(out)!r}, 'w').write(json.dumps(dict(os.environ)))"
    np.subprocess_call([sys.executable, "-c", code], tmp_path)
    assert "VIRTUAL_ENV" not in json.loads(out.read_text())


# fix round 2

def test_cache_files_are_named_before_they_are_deleted(tmp_path, capsys):
    root = make_project(tmp_path)
    ignore(root, "__pycache__/")
    write(root / PLACES[0] / "__pycache__" / "my-notes.md", "mine")
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    out = capsys.readouterr().out
    assert f"{PLACES[0]}/__pycache__/my-notes.md" in out
    assert out.index("my-notes.md") < out.index(f"delete {PLACES[1]}")


def test_at_most_ten_cache_names_are_shown_and_the_rest_counted(tmp_path, capsys):
    root = make_project(tmp_path)
    ignore(root, "__pycache__/")
    for number in range(12):
        write(root / PLACES[0] / "__pycache__" / f"f{number:02}.pyc", "x")
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    out = capsys.readouterr().out
    assert out.count(".pyc") == 10 and "and 2 more" in out and "12 ignored cache files" in out


def test_the_name_of_an_ignored_file_is_quoted_in_the_plan_line(tmp_path):
    root = make_project(tmp_path)
    ignore(root, "*.data")
    write(root / PLACES[0] / "a\nb.data", "x")
    (line,) = [each for each in np.plan(root, "demo") if "ignored" in each]
    assert "\n" not in line and "a\\nb.data" in line


def test_a_failure_to_list_the_ignored_files_at_step_time_stops_the_step(
        tmp_path, capsys, monkeypatch):
    root = make_project(tmp_path)
    monkeypatch.setattr(np, "ignored_files", lambda top, path: None)
    monkeypatch.setattr(np, "ignored_problems", lambda top, manifest: [])
    out = stopped(root, capsys)
    assert "could not list the ignored files" in out


READ_ONLY_GIT = {"rev-parse", "status", "ls-files"}      # none of them changes the tree or index


def test_every_git_command_of_a_good_run_only_reads(tmp_path, monkeypatch):
    root = make_project(tmp_path)
    seen = []
    real = np._git
    monkeypatch.setattr(np, "_git", lambda top, *args: seen.append(args[0]) or real(top, *args))
    assert np.run(root, "demo", check=True, call=Calls()) == 0
    assert seen and set(seen) <= READ_ONLY_GIT


# final fix wave, C1: what git could not bring back stops the reset

def every_file(root: Path) -> dict[str, str]:
    """A hash of every file below root, the git folders too (the parent's and any inner one)."""
    found = {}
    for path in sorted(root.rglob("*")):
        key = str(path.relative_to(root))
        if path.is_symlink():
            found[key] = "link to " + os.readlink(path)
        elif path.is_file():
            found[key] = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            found[key] = "folder"
    return found


def refused_and_untouched(root: Path, cause: str, capsys) -> str:
    """The real run stops with exit 2 and no file, in or out of a git folder, has changed."""
    before = every_file(root)
    calls = Calls()
    assert np.run(root, "demo", check=False, call=calls) == 2
    out = capsys.readouterr().out
    assert cause in out, out
    assert out.strip().splitlines()[-1] == "Nothing was changed."
    assert every_file(root) == before and calls.seen == []
    return out


def inner_repository(folder: Path) -> None:
    """A repository of its own with one commit and an ignored file. The parent sees no change
    in it: an edit that is not committed would show in the parent's status."""
    subprocess.run(["git", "init", "-q", "-b", "main", str(folder)], check=True)
    write(folder / "work.txt", "committed\n")
    write(folder / ".gitignore", "secret.txt\n")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "Inner work")
    write(folder / "secret.txt", "only here\n")


def test_a_repository_inside_a_listed_folder_that_git_holds_as_one_entry_stops_the_reset(
        tmp_path, capsys):
    root = make_project(tmp_path)
    inner_repository(root / PLACES[0] / "inner")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "A repository inside")
    assert "160000 " in git(root, "ls-files", "-s", "--", PLACES[0])
    out = refused_and_untouched(root, f"{PLACES[0]}/inner", capsys)
    assert "repository of its own" in out
    assert (root / PLACES[0] / "inner/secret.txt").read_text() == "only here\n"


def test_a_repository_hidden_in_a_cache_folder_of_a_listed_folder_stops_the_reset(
        tmp_path, capsys):
    root = make_project(tmp_path)
    ignore(root, "__pycache__/")
    inner_repository(root / PLACES[3] / "__pycache__" / "inner")
    assert git(root, "status", "--porcelain", "--untracked-files=all") == ""
    assert "160000 " not in git(root, "ls-files", "-s")
    out = refused_and_untouched(root, f"{PLACES[3]}/__pycache__/inner/.git", capsys)
    assert "repository of its own" in out


def test_a_repository_inside_the_example_folder_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    inner_repository(root / "examples/sample/data")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "A repository inside")
    refused_and_untouched(root, "examples/sample/data", capsys)


def test_a_submodule_set_to_be_ignored_with_an_edit_inside_stops_the_reset(tmp_path, capsys):
    source = tmp_path / "source"
    subprocess.run(["git", "init", "-q", "-b", "main", str(source)], check=True)
    write(source / "lib.txt", "one\n")
    git(source, "add", "-A")
    git(source, "commit", "-q", "-m", "Lib")
    root = make_project(tmp_path)
    place = f"{PLACES[3]}/lib"
    git(root, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", str(source),
        place)
    git(root, "config", "-f", ".gitmodules", f"submodule.{place}.ignore", "all")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "A submodule")
    write(root / place / "lib.txt", "one\nnot committed\n")
    assert git(root, "status", "--porcelain", "--untracked-files=all") == ""   # hidden
    found = np.plan(root, "demo")
    assert any("not clean" in line for line in found), found      # the status call asks now
    assert any("repository of its own" in line and place in line for line in found), found
    refused_and_untouched(root, place, capsys)
    assert (root / place / "lib.txt").read_text() == "one\nnot committed\n"


def test_an_entry_for_a_repository_with_nothing_on_disk_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    commit = git(root, "rev-parse", "HEAD").strip()
    (root / PLACES[1] / "gone").mkdir()
    git(root, "update-index", "--add", "--cacheinfo", f"160000,{commit},{PLACES[1]}/gone")
    git(root, "commit", "-q", "-m", "An entry for a repository")
    assert git(root, "status", "--porcelain", "--untracked-files=all") == ""
    (found,) = mf.load_all(root)
    assert any(f"{PLACES[1]}/gone" in line for line in np.own_repository_problems(root, found))
    refused_and_untouched(root, f"{PLACES[1]}/gone", capsys)


@pytest.mark.parametrize("flag, tag", [("--skip-worktree", "S"), ("--assume-unchanged", "h")])
def test_a_file_with_a_flag_that_hides_local_text_stops_the_reset(tmp_path, capsys, flag, tag):
    root = make_project(tmp_path)
    name = f"{PLACES[0]}/routes.py"
    git(root, "update-index", flag, name)
    write(root / name, "router = None\n# my own local text\n")
    assert git(root, "status", "--porcelain", "--untracked-files=all") == ""   # git hides it
    assert f"{tag} {name}" in git(root, "ls-files", "-v", "--", PLACES[0])
    out = refused_and_untouched(root, name, capsys)
    assert "flag" in out
    assert (root / name).read_text() == "router = None\n# my own local text\n"


@pytest.mark.parametrize("name", ["CHANGELOG.md", "README.md", "progress/step-index.txt",
                                  "backend/pyproject.toml", "frontend/package.json",
                                  ".env.example", REGISTRY])
def test_a_flag_on_a_file_the_reset_writes_stops_the_reset(tmp_path, capsys, name):
    root = make_project(tmp_path)
    git(root, "update-index", "--skip-worktree", name)
    (root / name).write_text((root / name).read_text() + "\n")
    assert git(root, "status", "--porcelain", "--untracked-files=all") == ""
    refused_and_untouched(root, repr(name), capsys)


def test_a_flag_on_a_file_the_reset_leaves_alone_is_no_problem(tmp_path):
    root = make_project(tmp_path)
    git(root, "update-index", "--skip-worktree", "examples/README.md")
    assert np.plan(root, "demo") == []


def test_a_plain_project_has_none_of_these_problems(tmp_path):
    root = make_project(tmp_path)
    (found,) = mf.load_all(root)
    assert np.own_repository_problems(root, found) == []
    assert np.flag_problems(root, [found]) == []


def test_the_clean_tree_question_asks_about_submodules(tmp_path, monkeypatch):
    root = make_project(tmp_path)
    seen = []
    real = np._git
    monkeypatch.setattr(np, "_git", lambda top, *args: seen.append(args) or real(top, *args))
    assert np.plan(root, "demo") == []
    (status,) = [args for args in seen if args[0] == "status"]
    assert "--ignore-submodules=none" in status


def test_the_questions_to_git_do_not_write_the_index(tmp_path):
    root = make_project(tmp_path)
    os.utime(root / "README.md", (1, 1))       # the index holds another time for this file
    before = (root / ".git/index").read_bytes()
    assert np.plan(root, "demo") == []
    assert (root / ".git/index").read_bytes() == before
    git(root, "status", "--porcelain")          # a plain status does write it
    if (root / ".git/index").read_bytes() == before:
        pytest.skip("this git does not write the index again for a status, so nothing is shown")


def test_the_name_of_a_cache_file_is_quoted_when_it_is_printed(tmp_path, capsys):
    root = make_project(tmp_path)
    ignore(root, "__pycache__/")
    write(root / PLACES[0] / "__pycache__" / "a\nStep 9 of 6: all is well.pyc", "x")
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    out = capsys.readouterr().out
    assert "a\\nStep 9 of 6: all is well.pyc" in out
    assert not any(line.startswith("Step 9") for line in out.splitlines())


def test_a_tracked_file_whose_name_is_not_utf8_does_not_stop_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    try:
        with open(os.fsencode(root) + b"/odd\xff.txt", "wb") as file:
            file.write(b"x")
    except OSError:
        pytest.skip("this disk does not take a file name that is not UTF-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "An odd name")
    assert np.plan(root, "demo") == []
    assert np.run(root, "demo", check=False, call=Calls()) == 0


# final fix wave, I2: a new project starts its own history, and the run says how

def test_name_problems_match_the_reset_rule(tmp_path):
    assert np.name_problems("demo") == []
    for bad in ("Bad_Name", "ab", "x-", "shop-test", "shop-proxy", "shop-observe", "app"):
        assert len(np.name_problems(bad)) == 1, bad
        assert np.check_tree(make_project(tmp_path / bad), bad)[0][:1] == np.name_problems(bad)


GIT_STEP = r"  \d+\. (CHECK_BASE= )?git "
# A project has no step ID (issue #333): the first commit by hand has no Step line.
KEPT_COMMANDS = ["git add -A",
                 'git commit -m "Start demo from the factory starter"',
                 "git remote rename origin starter",
                 "git remote add origin <address of your repository>",
                 "CHECK_BASE= git push -u origin main"]


def test_a_good_run_ends_with_the_kept_history_steps(tmp_path, capsys):
    root, _, code = good_run(tmp_path)
    lines = capsys.readouterr().out.strip().splitlines()
    assert code == 0
    undo = lines.index("To undo: git reset --hard && git clean -fd")
    after = lines[undo + 1:]
    assert after == np.next_lines("demo")
    assert after[0] == ("Next: run ./factory-setup to finish (it does the steps below), "
                        "or do them by hand.")
    commands = [line.split(". ", 1)[1] for line in after if re.match(GIT_STEP, line)]
    assert commands == KEPT_COMMANDS
    assert not any("--orphan" in line for line in after)
    assert not any("progress/steps" in line or "Step:" in line for line in after)


def test_a_run_that_stops_does_not_print_the_next_steps(tmp_path, capsys):
    root = make_project(tmp_path)
    assert np.run(root, "demo", check=True, call=Calls(fail="make check")) == 2
    assert "Next:" not in capsys.readouterr().out
    assert np.run(root, "Bad_Name", check=False, call=Calls()) == 2
    assert "Next:" not in capsys.readouterr().out


def by_hand() -> str:
    guide = (ROOT / "docs/guides/code-skeleton.md").read_text(encoding="utf-8")
    return guide.split("### Left to do by hand", 1)[1].split("\n## ", 1)[0]


def test_the_guide_has_every_command_of_the_next_steps_in_the_same_order():
    part = by_hand()
    numbered = re.findall(r"^\d+\. .*$", part, re.MULTILINE)
    assert [int(line.split(".")[0]) for line in numbered] == list(range(1, len(numbered) + 1))
    commands = [line.split(". ", 1)[1] for line in np.next_lines("<name>")
                if re.match(GIT_STEP, line)]
    assert commands == [c.replace("demo", "<name>") for c in KEPT_COMMANDS]
    places = [part.index(f"`{command}`") for command in commands]      # each is there
    assert places == sorted(places)
    for words in ("CODEOWNERS", "docs/template", "progress/step-index.txt", "./factory-setup"):
        assert words in part, words
    assert "progress/steps/<your first step ID>.md" not in part
    assert "git checkout --orphan" not in part


def test_the_guide_names_what_fails_when_the_starter_s_history_is_kept():
    part = by_hand()
    assert "Not verified: a whole-history check of a kept history on GitHub" in part


# found by a real run: `make dev`, then the reset, then the gate

def test_the_browser_test_builds_without_the_types_the_dev_server_left():
    # `next dev` writes frontend/.next/dev/types/validator.ts, which imports every page it saw.
    # `next build` type-checks that folder, so a page deleted after `make dev` (by the reset,
    # or by hand) failed the build with "Cannot find module". The build of the browser test
    # removes the folder first; the dev server makes it again.
    config = (ROOT / "frontend/playwright.config.ts").read_text(encoding="utf-8")
    assert "rm -rf .next/dev/types && pnpm exec next build && pnpm exec next start" in config
    assert config.count("next build") == 1


def test_a_good_run_empties_the_board_settings(tmp_path):
    root = make_project(tmp_path)
    write(root / ".factory/config.env", "A=1\nBOARD_OWNER=example-org\nBOARD_PROJECT=3\nB=2\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "board")
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    assert (root / ".factory/config.env").read_text().startswith(
        "A=1\nBOARD_OWNER=\nBOARD_PROJECT=\nB=2\n")


# Issue #333: a project keeps no step record and no changelog file per change.

def test_a_good_run_turns_the_step_record_and_the_changelog_record_off(tmp_path):
    root = make_project(tmp_path)
    write(root / ".factory/config.env", "A=1\n# The step record.\nSTEP_RECORD=on\n"
          "CHANGELOG_RECORD=on\nBOARD_OWNER=example-org\nBOARD_PROJECT=3\nB=2\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "records")
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    assert (root / ".factory/config.env").read_text() == (
        "A=1\n# The step record.\nSTEP_RECORD=off\nCHANGELOG_RECORD=off\nBOARD_OWNER=\n"
        "BOARD_PROJECT=\nB=2\n")


def test_the_record_settings_are_added_when_the_file_has_none():
    assert np.project_record_settings("A=1\n") == (
        "A=1\n\n# A project keeps no step record and no changelog file per change "
        "(docs/guides/recording-progress.md).\nSTEP_RECORD=off\nCHANGELOG_RECORD=off\n")
    assert np.project_record_settings("A=1").startswith("A=1\n\n# A project")


def test_a_record_setting_on_two_lines_stops_the_reset():
    with pytest.raises(np.StepError, match="STEP_RECORD"):
        np.project_record_settings("STEP_RECORD=on\nSTEP_RECORD=on\n")


def test_a_good_run_gives_the_project_the_factory_tests_only_when_control_files_change(
        tmp_path):
    # Issue #331: the starter runs its own factory tests always; a project only when the
    # change touches a control file.
    root = make_project(tmp_path)
    write(root / ".factory/config.env", "A=1\nBOARD_OWNER=\nBOARD_PROJECT=\nFACTORY_TESTS=always\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "settings")
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    text = (root / ".factory/config.env").read_text()
    assert "FACTORY_TESTS=when-changed\n" in text and "always" not in text


# Issue #48: the starter's own step IDs are kept below a marker; only the project's are reset.

def test_the_starters_step_ids_go_below_the_marker():
    text = "P1-S1\n# a note\nP2-S5a\n"
    assert np.start_step_index(text) == f"# a note\n{np.STARTER_STEPS_MARK}\nP1-S1\nP2-S5a\n"


def test_with_the_marker_only_the_projects_own_ids_above_it_are_reset():
    text = f"P6-S1\n# mine\nP6-S2\n{np.STARTER_STEPS_MARK}\nP1-S1\nP2-S58\n"
    assert np.start_step_index(text) == f"# mine\n{np.STARTER_STEPS_MARK}\nP1-S1\nP2-S58\n"


def test_a_list_with_no_ids_gets_no_marker():
    assert np.start_step_index("# a note\n") == "# a note\n"
    assert np.start_step_index("") == ""


def test_a_last_line_without_a_line_end_is_kept_apart():
    assert np.start_step_index("# a note\nP1-S1") == (
        f"# a note\n{np.STARTER_STEPS_MARK}\nP1-S1\n")


def test_the_marker_is_a_comment_and_says_what_it_is_for():
    assert np.STARTER_STEPS_MARK.startswith("# ")
    assert "starter" in np.STARTER_STEPS_MARK
    assert "progress/steps/" in np.STARTER_STEPS_MARK
    assert "Add this project's steps" not in np.STARTER_STEPS_MARK


def test_a_marker_of_an_earlier_run_is_still_recognised():
    old = np.OLD_STARTER_STEPS_MARKS[0]
    assert "Add this project's steps above this line." in old
    text = f"P6-S1\n# mine\n{old}\nP1-S1\nP2-S58\n"
    assert np.start_step_index(text) == f"# mine\n{old}\nP1-S1\nP2-S58\n"


def test_the_code_skeleton_guide_quotes_no_instruction_to_add_steps_to_the_list():
    text = (np.DEFAULT_ROOT / "docs/guides/code-skeleton.md").read_text(encoding="utf-8")
    assert "Add this project's steps above this line" not in text


def test_after_new_project_a_starter_commit_passes_the_progress_check(tmp_path):
    root, _, code = good_run(tmp_path)
    assert code == 0
    git(root, "add", "-A")
    git(root, "commit", "-qm", "reset", "-m", "Step: P3-S9")
    base = git(root, "rev-parse", "HEAD").strip()
    write(root / "starter-update.txt", "a fix from the starter\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "a starter fix", "-m", "Step: P10-S2a")
    assert progress_check.main(["--repo", str(root), "--range", f"{base}..HEAD"]) == 0


def test_the_starters_product_entry_files_go_and_the_folders_stay(tmp_path, capsys):
    # Issue #120: the entry files of changelog.d/ are the starter's unreleased changes, like
    # its lines under `Unreleased`. The folders and their README stay; the step files stay,
    # like the starter's lines of progress/step-index.txt.
    root = make_project(tmp_path)
    write(root / "changelog.d/README.md", "# Changelog entries\n")
    write(root / "changelog.d/120-one-file.md", "- A change of the starter.\n")
    write(root / "factory/changelog.d/120-one-file.md", "- A factory change.\n")
    write(root / "progress/steps/README.md", "# Steps\n")
    write(root / "progress/steps/P2-S69.md", "")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "entries")
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    assert "changelog.d/120-one-file.md" in capsys.readouterr().out
    assert sorted(path.name for path in (root / "changelog.d").iterdir()) == ["README.md"]
    assert (root / "factory/changelog.d/120-one-file.md").is_file()
    assert (root / "progress/steps/P2-S69.md").is_file()
    assert (root / "progress/steps/README.md").is_file()



def test_an_entry_file_that_is_a_link_stops_the_reset_before_anything_changes(tmp_path, capsys):
    root = make_project(tmp_path)
    write(root / "changelog.d/README.md", "# Changelog entries\n")
    (root / "changelog.d/5-link.md").symlink_to("README.md")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "link")
    before = snapshot(root)
    assert np.run(root, "demo", check=False, call=Calls()) == 2
    assert "changelog.d/5-link.md" in capsys.readouterr().out
    assert snapshot(root) == before


def test_an_entry_file_with_a_hiding_flag_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    write(root / "changelog.d/5-flag.md", "- A change.\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "entry")
    git(root, "update-index", "--skip-worktree", "changelog.d/5-flag.md")
    before = snapshot(root)
    assert np.run(root, "demo", check=False, call=Calls()) == 2
    assert "changelog.d/5-flag.md" in capsys.readouterr().out
    assert snapshot(root) == before


# --- the production kit's service file (plan 8d, Task 5)

SERVICE_TEXT = ("# a note\nservice: app                     # new_project writes the name here\n"
                "owner: \"@<owner>\"\n")


def test_new_project_writes_the_service_name(tmp_path):
    root = make_project(tmp_path)
    write(root / "deploy/service.yaml", SERVICE_TEXT)
    git(root, "add", "-A")
    git(root, "commit", "-qm", "kit")
    assert np.run(root, "demo-shop", check=False, call=Calls()) == 0
    assert (root / "deploy/service.yaml").read_text() == SERVICE_TEXT.replace(
        "service: app ", "service: demo-shop ")
    assert "deploy/service.yaml" in np.WRITTEN


def test_a_project_without_the_kit_has_no_service_file_to_write(tmp_path, capsys):
    root, _, code = good_run(tmp_path)
    assert code == 0
    assert not (root / "deploy/service.yaml").exists()


@pytest.mark.parametrize("name", ["shop-test", "shop-proxy", "shop-observe", "app"])
def test_new_project_refuses_reserved_endings(tmp_path, name, capsys):
    root = make_project(tmp_path)
    before = snapshot(root)
    assert np.run(root, name, check=False, call=Calls()) == 2
    out = capsys.readouterr().out
    assert f"the name {name!r} is reserved" in out
    assert snapshot(root) == before


# --- issue #314: keep the example module as a reference

def test_a_kept_reset_leaves_the_example_and_still_renames(tmp_path, capsys):
    root = make_project(tmp_path)
    calls = Calls()
    assert np.run(root, "demo", check=False, call=calls, keep_examples=True) == 0
    out = capsys.readouterr().out
    for place in PLACES:
        assert (root / place).exists(), place
    assert (root / "examples/sample/manifest.yaml").is_file()
    assert "sample" in (root / REGISTRY).read_text()
    pyproject = tomllib.loads((root / "backend/pyproject.toml").read_text())
    assert pyproject["project"]["name"] == "demo-backend"
    assert "sample" in pyproject["dependency-groups"]
    assert json.loads((root / "frontend/package.json").read_text())["name"] == "demo-frontend"
    assert '"lib-for-it"' in (root / "frontend/package.json").read_text()
    assert "SAMPLE_SETTING=" in (root / ".env.example").read_text()
    assert (root / "README.md").read_text().startswith("# demo\n")
    assert "- The project demo was started from the factory starter." in (
        root / "CHANGELOG.md").read_text()
    assert np.STARTER_STEPS_MARK in (root / "progress/step-index.txt").read_text()
    assert calls.words() == ["make api-client", "uv lock --project backend"]
    assert "Step 1 of 6: Remove the example modules\n  kept (--keep-examples)" in out
    assert "make remove-example" in out
    changed = {line[3:] for line in git(root, "status", "--porcelain").splitlines()}
    assert not any(name.startswith(("examples/", "backend/src/app/modules/sample"))
                   for name in changed)


def test_keep_examples_on_the_command_line(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(np, "run", lambda root, name, **kwargs: seen.update(kwargs) or 0)
    assert np.main(["--name", "demo", "--no-check", "--keep-examples"]) == 0
    assert seen["keep_examples"] is True and seen["check"] is False
    assert np.main(["--name", "demo"]) == 0
    assert seen["keep_examples"] is False and seen["check"] is True


def test_the_makefile_passes_keep_examples_only_when_asked(tmp_path):
    copy_makefiles(tmp_path)
    (tmp_path / "show.py").write_text("import json, sys; print(json.dumps(sys.argv[1:]))")
    shown = this_python(tmp_path / "show.py")
    for extra, kept in (([], False), (["KEEP_EXAMPLES=1"], True), (["KEEP_EXAMPLES=0"], False)):
        done = subprocess.run(["make", "-s", "new-project", f"FACTORY_RUN={shown}", "NAME=demo",
                               *extra], cwd=tmp_path, capture_output=True, text=True,
                              check=False, env=clean_env())
        assert done.returncode == 0, done.stderr
        words = json.loads(done.stdout.splitlines()[-1])
        assert ("--keep-examples" in words) is kept, (extra, words)
        assert words[words.index("--name") + 1] == "demo"
    done = subprocess.run(["make", "-s", "new-project", f"FACTORY_RUN={shown}", "NAME=demo"],
                          cwd=tmp_path, capture_output=True, text=True, check=False,
                          env=clean_env(KEEP_EXAMPLES="1"))
    assert "--keep-examples" not in done.stdout       # from the environment: does not count


def test_the_next_steps_start_with_make_setup_for_the_hooks():
    # Issue #338: a clone where ./install.sh never ran has no git hooks, so the first commit
    # would go in unchecked. `make setup` points git at .githooks/ (and installs the packages).
    lines = np.next_lines("demo")
    first = next(line for line in lines if re.match(r"  \d+\. ", line))
    assert first.startswith("  1. make setup")
    assert "./install.sh" in first and "git hooks" in first


def test_the_guide_says_what_to_run_before_make_new_project():
    guide = (ROOT / "docs/guides/code-skeleton.md").read_text(encoding="utf-8")
    part = guide.split("## Start a real project", 1)[1].split("\n## ", 1)[0]
    assert "./install.sh" in part and "frontend packages" in part and "git hooks" in part
    assert "about 18 minutes" in part
    assert "`make setup`" in by_hand()


def with_specs(tmp_path):
    root = make_project(tmp_path)
    write(root / "docs/specs/sample.md", "## Acceptance points\n")
    write(root / "docs/specs/health.md", "## Acceptance points\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "specs")
    return root


def test_the_reset_removes_the_spec_of_the_example(tmp_path, capsys):
    # Issue #347: docs/specs/<name>.md belongs to the module; the other specs stay.
    root = with_specs(tmp_path)
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    assert "delete docs/specs/sample.md" in capsys.readouterr().out
    assert not (root / "docs/specs/sample.md").exists()
    assert (root / "docs/specs/health.md").is_file()


def test_the_reset_that_keeps_the_examples_keeps_their_spec(tmp_path):
    root = with_specs(tmp_path)
    assert np.run(root, "demo", check=False, call=Calls(), keep_examples=True) == 0
    assert (root / "docs/specs/sample.md").is_file()


def test_a_spec_of_the_example_that_is_a_link_stops_the_reset(tmp_path, capsys):
    root = make_project(tmp_path)
    write(root / "docs/elsewhere.md", "## Acceptance points\n")
    (root / "docs/specs").mkdir()
    (root / "docs/specs/sample.md").symlink_to("../elsewhere.md")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "a link")
    assert np.run(root, "demo", check=False, call=Calls()) == 2
    out = capsys.readouterr().out
    assert "docs/specs/sample.md" in out and "Nothing was changed." in out
    assert (root / "docs/elsewhere.md").is_file() and (root / PLACES[0]).is_dir()


def test_a_good_run_leaves_the_factory_changelog_rule_off_in_the_project(tmp_path):
    # Issue #381: config.env's comment says a project leaves FACTORY_CHANGELOG_RULE empty (off),
    # as the installer writes; set-up kept the starter's `required`.
    root = make_project(tmp_path)
    write(root / ".factory/config.env", "A=1\nBOARD_OWNER=\nBOARD_PROJECT=\n"
          "FACTORY_CHANGELOG_RULE=required\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "settings")
    assert np.run(root, "demo", check=False, call=Calls()) == 0
    text = (root / ".factory/config.env").read_text()
    assert "FACTORY_CHANGELOG_RULE=\n" in text and "required" not in text


def test_the_changelog_rule_line_is_emptied_and_a_missing_one_stays_missing():
    assert np.project_changelog_rule("A=1\nFACTORY_CHANGELOG_RULE=required\nB=2") == \
        "A=1\nFACTORY_CHANGELOG_RULE=\nB=2"
    assert np.project_changelog_rule("A=1\n") == "A=1\n"
    assert np.project_changelog_rule("# FACTORY_CHANGELOG_RULE=required\n") == \
        "# FACTORY_CHANGELOG_RULE=required\n"


def test_the_starter_s_config_comment_says_a_project_leaves_the_rule_off():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[2] / ".factory/config.env").read_text()
    comment = text.split("FACTORY_CHANGELOG_RULE=")[0].rsplit("\n\n", 1)[-1]
    assert "leaves it empty (off)" in comment
