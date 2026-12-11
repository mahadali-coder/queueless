"""`make remove-example`: removes the example module a new project kept as a reference
(issue #314). The tests use the small repository of `setup_fakes` with real git; the commands
(`make`, `uv`, `pnpm`) are answered by a stand-in."""
import json
import subprocess
import sys

import manifest as mf
import new_project as np
import remove_example as rx
from make_helpers import copy_makefiles
from setup_fakes import MANIFEST, PLACES, REGISTRY, Calls, git, make_project, write


def kept_project(tmp_path):
    """A project after a reset that kept the example, with that reset committed."""
    root = make_project(tmp_path)
    assert np.run(root, "demo", check=False, call=Calls(), keep_examples=True) == 0
    git(root, "add", "-A")
    git(root, "commit", "-qm", "Start demo")
    return root


def test_it_removes_exactly_the_paths_of_the_manifest(tmp_path, capsys):
    root = kept_project(tmp_path)
    write(root / "backend/src/app/modules/other.py", "keep\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "another module")
    listed = mf.load_all(root)[0]
    calls = Calls()
    assert rx.run(root, call=calls) == 0
    out = capsys.readouterr().out
    for place in (*listed.paths, "examples/sample"):
        assert not (root / place).exists(), place
    assert (root / "backend/src/app/modules/other.py").is_file()
    assert (root / "examples/README.md").is_file()
    assert "sample" not in (root / REGISTRY).read_text()
    assert "SAMPLE_SETTING" not in (root / ".env.example").read_text()
    assert "lib-for-it" not in (root / "frontend/package.json").read_text()
    assert json.loads((root / "frontend/package.json").read_text())["name"] == "demo-frontend"
    deleted = {line[3:] for line in git(root, "status", "--porcelain").splitlines()
               if line.startswith(" D")}
    expected = {name for name in git(root, "ls-files").splitlines()
                if any(name == p or name.startswith(p + "/")
                       for p in (*PLACES, "examples/sample"))}
    assert deleted == expected
    assert calls.words() == ["make api-client", "uv lock --project backend",
                             "pnpm --config.ignore-pnpmfile=true --dir frontend install "
                             "--lockfile-only"]
    assert "git add -A" in out and "not committed" in out
    assert "Step:" not in out                   # a project keeps no step record (issue #333)
    assert git(root, "log", "--oneline").count("\n") == 3       # it never commits


def test_no_pnpm_run_when_the_example_has_no_package(tmp_path):
    root = make_project(tmp_path)
    write(root / "examples/sample/manifest.yaml", MANIFEST.replace("[lib-for-it]", "[]"))
    git(root, "commit", "-qam", "no package")
    calls = Calls()
    assert rx.run(root, call=calls) == 0
    assert calls.words() == ["make api-client", "uv lock --project backend"]


def test_a_dirty_tree_is_refused_like_the_reset(tmp_path, capsys):
    root = kept_project(tmp_path)
    write(root / "notes.txt", "mine\n")
    calls = Calls()
    assert rx.run(root, call=calls) == 2
    out = capsys.readouterr().out
    assert "the tree is not clean" in out and "Nothing was changed." in out
    assert calls.seen == [] and (root / "examples/sample/manifest.yaml").is_file()


def test_no_example_left_changes_nothing(tmp_path, capsys):
    root = kept_project(tmp_path)
    assert rx.run(root, call=Calls()) == 0
    git(root, "add", "-A")
    git(root, "commit", "-qm", "removed")
    calls = Calls()
    assert rx.run(root, call=calls) == 0
    assert "No example module to remove." in capsys.readouterr().out
    assert calls.seen == [] and git(root, "status", "--porcelain") == ""


def test_a_failed_command_ends_with_the_undo_line(tmp_path, capsys):
    root = kept_project(tmp_path)
    assert rx.run(root, call=Calls(fail="uv lock")) == 2
    assert f"To undo: {np.UNDO}" in capsys.readouterr().out


def test_the_make_target_runs_the_script(tmp_path):
    copy_makefiles(tmp_path)
    (tmp_path / "show.py").write_text("import json, sys; print(json.dumps(sys.argv[1:]))")
    shown = f"{sys.executable} {tmp_path / 'show.py'}"
    done = subprocess.run(["make", "-s", "remove-example", f"FACTORY_RUN={shown}"],
                          cwd=tmp_path, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    words = json.loads(done.stdout.splitlines()[-1])
    assert words == ["python", "factory/scripts/remove_example.py"]


def test_the_next_line_names_a_step_only_where_the_step_record_is_on(tmp_path):
    root = tmp_path
    (root / ".factory").mkdir()
    (root / ".factory" / "config.env").write_text("STEP_RECORD=off\n")
    assert not [line for line in rx.next_lines(root) if "Step" in line]
    assert any('git commit -m "Remove the example module"' in line for line in rx.next_lines(root))
    (root / ".factory" / "config.env").write_text("STEP_RECORD=on\n")
    assert any('-m "Step: <your step ID>"' in line for line in rx.next_lines(root))


def test_it_removes_the_spec_of_the_example_and_keeps_the_others(tmp_path, capsys):
    # Issue #347: the example's spec, docs/specs/<name>.md, goes with the example.
    root = kept_project(tmp_path)
    write(root / "docs/specs/sample.md", "## Acceptance points\n")
    write(root / "docs/specs/health.md", "## Acceptance points\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "specs")
    assert rx.run(root, call=Calls()) == 0
    assert "delete docs/specs/sample.md" in capsys.readouterr().out
    assert not (root / "docs/specs/sample.md").exists()
    assert (root / "docs/specs/health.md").is_file()


def test_an_example_without_a_spec_is_removed_as_before(tmp_path):
    root = kept_project(tmp_path)
    assert rx.run(root, call=Calls()) == 0
    assert not (root / "examples/sample").exists()
