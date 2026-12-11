"""The fixes of the plan 7a final review (P7-S10c): the starter commit in the record, a clean
target and starter, the first install's CI, files the project's ignore rules hide, leftover
`.new` files, a project's own factory/ folder, and a neutral local.env example."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

import doctor
import install_record
import local_models
from install_helpers import ROOT, git, install, newer_starter, plain_project, snapshot

RECORD = ".factory/installed.json"
CHECK = "factory/scripts/check.py"
NOW = (ROOT / "factory/VERSION").read_text().strip()
TEMPLATE = ROOT / "factory/install-templates/factory-check.yml"


def record_of(target: Path) -> dict:
    return json.loads((target / RECORD).read_text(encoding="utf-8"))


def head(folder: Path) -> str:
    return git(folder, "rev-parse", "HEAD").strip()


def add_line(path: str, line: str = "# a change of a newer commit\n"):
    def change(root: Path) -> None:
        with (root / path).open("a", encoding="utf-8") as out:
            out.write(line)
    return change


def unreleased_line(root: Path) -> None:
    log = root / "factory/CHANGELOG.md"
    text = log.read_text(encoding="utf-8")
    log.write_text(text.replace("## Unreleased\n", "## Unreleased\n\n- A test change.\n", 1),
                   encoding="utf-8")
    add_line(CHECK)(root)


def committed(target: Path) -> None:
    git(target, "add", "-A")
    git(target, "commit", "-q", "-m", "install\n\nStep: P0-S2")


# --- I1: the starter commit -----------------------------------------------------------------------

def test_the_record_names_the_starter_commit(tmp_path):
    starter = newer_starter(tmp_path, NOW, lambda root: None)
    target = plain_project(tmp_path)
    assert install(target, starter=starter, checks=True)[0] == 0
    assert record_of(target)["starter_commit"] == head(starter)


def test_a_plain_run_from_an_older_commit_at_the_same_version_is_refused(tmp_path):
    # The review's case: a project upgraded from a newer starter, then a person with an older
    # clone at the same version number adds a tool.
    older = newer_starter(tmp_path, NOW, lambda root: None)
    newer = newer_starter(tmp_path, NOW, add_line(CHECK), base=older)
    target = plain_project(tmp_path)
    assert install(target, starter=newer)[0] == 0
    committed(target)
    before = snapshot(target)
    code, _, err = install(target, tools="codex", owner=None, starter=older)
    assert code == 2 and "older" in err and "--allow-older" in err
    assert snapshot(target) == before


def test_an_upgrade_from_an_older_commit_is_refused_and_allow_older_goes_back(tmp_path):
    older = newer_starter(tmp_path, NOW, lambda root: None)
    newer = newer_starter(tmp_path, NOW, add_line(CHECK), base=older)
    target = plain_project(tmp_path)
    assert install(target, starter=newer)[0] == 0
    committed(target)
    code, _, err = install(target, "--upgrade", tools=None, owner=None, starter=older)
    assert code == 2 and "older" in err
    code, out, err = install(target, "--upgrade", "--allow-older", tools=None, owner=None,
                             starter=older)
    assert code == 0, err
    assert f"update {CHECK}" in out
    assert record_of(target)["starter_commit"] == head(older)


def test_a_plain_run_from_a_newer_commit_at_the_same_version_says_use_upgrade(tmp_path):
    older = newer_starter(tmp_path, NOW, lambda root: None)
    newer = newer_starter(tmp_path, NOW, add_line(CHECK), base=older)
    target = plain_project(tmp_path)
    assert install(target, starter=older)[0] == 0
    committed(target)
    before = snapshot(target)
    code, _, err = install(target, tools=None, owner=None, starter=newer)
    assert code == 2 and "run with --upgrade" in err
    assert snapshot(target) == before


def test_an_upgrade_at_the_same_version_prints_the_unreleased_changes(tmp_path):
    older = newer_starter(tmp_path, NOW, lambda root: None)
    newer = newer_starter(tmp_path, NOW, unreleased_line, base=older)
    target = plain_project(tmp_path)
    assert install(target, starter=older)[0] == 0
    committed(target)
    code, out, err = install(target, "--upgrade", tools=None, owner=None, starter=newer)
    assert code == 0, err
    assert "## Unreleased" in out and "- A test change." in out
    assert record_of(target)["starter_commit"] == head(newer)


def test_a_starter_that_does_not_know_the_recorded_commit_is_refused(tmp_path):
    first = newer_starter(tmp_path, NOW, lambda root: None)
    stranger = newer_starter(tmp_path, NOW, add_line(CHECK), related=False)
    target = plain_project(tmp_path)
    assert install(target, starter=first)[0] == 0
    committed(target)
    code, _, err = install(target, "--upgrade", tools=None, owner=None, starter=stranger)
    assert code == 2 and "does not know" in err and "--allow-older" in err
    code, _, err = install(target, "--upgrade", "--allow-older", tools=None, owner=None,
                           starter=stranger)
    assert code == 0, err


def test_a_record_without_a_starter_commit_needs_upgrade_and_then_names_one(tmp_path):
    starter = newer_starter(tmp_path, NOW, lambda root: None)
    target = plain_project(tmp_path)
    assert install(target, starter=starter)[0] == 0
    data = record_of(target)
    del data["starter_commit"]
    (target / RECORD).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    committed(target)
    code, _, err = install(target, tools="codex", owner=None, starter=starter)
    assert code == 2 and "names no starter commit" in err and "--upgrade" in err
    code, _, err = install(target, "--upgrade", tools=None, owner=None, starter=starter)
    assert code == 0, err
    assert record_of(target)["starter_commit"] == head(starter)


def test_a_starter_with_uncommitted_layer_changes_is_refused_unless_allowed(tmp_path):
    starter = newer_starter(tmp_path, NOW, lambda root: None)
    add_line(CHECK)(starter)
    target = plain_project(tmp_path)
    before = snapshot(target)
    code, _, err = install(target, starter=starter, checks=True)
    assert code == 2 and "uncommitted" in err and "--allow-dirty-starter" in err
    assert snapshot(target) == before
    code, _, err = install(target, "--allow-dirty-starter", starter=starter, checks=True)
    assert code == 0, err


# --- I2: a clean target ---------------------------------------------------------------------------

def test_a_target_with_uncommitted_changes_is_refused_and_nothing_written(tmp_path):
    target = plain_project(tmp_path)
    (target / "notes.txt").write_text("mine\n", encoding="utf-8")
    before = snapshot(target)
    code, _, err = install(target, "--allow-dirty-starter", checks=True)
    assert code == 2 and "uncommitted changes" in err and "--allow-dirty" in err
    assert "clean tree" in err
    assert snapshot(target) == before


def test_allow_dirty_installs_on_a_target_with_changes(tmp_path):
    target = plain_project(tmp_path)
    (target / "notes.txt").write_text("mine\n", encoding="utf-8")
    code, _, err = install(target, "--allow-dirty", "--allow-dirty-starter", checks=True)
    assert code == 0, err
    assert (target / "notes.txt").read_text() == "mine\n"


def test_a_dry_run_on_a_target_with_changes_is_allowed(tmp_path):
    target = plain_project(tmp_path)
    (target / "notes.txt").write_text("mine\n", encoding="utf-8")
    before = snapshot(target)
    code, out, _ = install(target, "--dry-run", "--allow-dirty-starter", checks=True)
    assert code == 0 and "would create" in out
    assert snapshot(target) == before


@pytest.mark.parametrize("guide", ["installing-into-a-repo.md", "upgrade.md"])
def test_the_guides_say_start_from_a_clean_tree(guide):
    text = (ROOT / "docs/guides" / guide).read_text(encoding="utf-8")
    assert "clean tree on a new branch" in text and "--allow-dirty" in text


def test_the_guides_name_the_commit_rule():
    text = (ROOT / "docs/guides/upgrade.md").read_text(encoding="utf-8")
    assert "starter_commit" in text and "--allow-older" in text
    assert "--allow-dirty-starter" in (ROOT / "docs/guides/installing-into-a-repo.md").read_text()


# --- I3: the first install's pull request ---------------------------------------------------------

def steps() -> list[dict]:
    return yaml.safe_load(TEMPLATE.read_text(encoding="utf-8"))["jobs"]["check"]["steps"]


def step(name: str) -> dict:
    found = [item for item in steps() if item.get("name") == name]
    assert len(found) == 1, name
    return found[0]


def run_step(script: str, cwd: Path, temp: Path) -> subprocess.CompletedProcess[str]:
    (temp / "output").touch()
    env = {**os.environ, "RUNNER_TEMP": str(temp), "GITHUB_OUTPUT": str(temp / "output")}
    return subprocess.run(["sh", "-ec", script], cwd=cwd, env=env, capture_output=True,
                          text=True, check=False)


def test_the_workflow_never_uses_pull_request_target():
    text = TEMPLATE.read_text(encoding="utf-8")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "pull_request_target" not in code
    assert set(yaml.safe_load(TEMPLATE.read_text())[True]) == {"pull_request", "push"}


def test_a_first_install_uses_the_changes_gate_only_when_the_default_branch_has_none(tmp_path):
    first = step("The gate of a first install")
    assert first["if"] == "github.event_name == 'pull_request'" and first["id"] == "first"
    names = [item.get("name") for item in steps()]
    assert names.index("The gate") < names.index("The gate of a first install") \
        < names.index("Set up the gate's tools")
    # The default branch has a gate: it stays, nothing is marked.
    for case, has_gate in (("with", True), ("without", False)):
        here = tmp_path / case
        (here / "work/factory/scripts").mkdir(parents=True)
        (here / "work/factory/scripts/check.sh").write_text("change's gate\n")
        (here / "gate").mkdir()
        if has_gate:
            (here / "gate/factory/scripts").mkdir(parents=True)
            (here / "gate/factory/scripts/check.sh").write_text("main's gate\n")
        temp = here / "temp"
        temp.mkdir()
        done = run_step(first["run"], here, temp)
        assert done.returncode == 0, done.stderr
        gate = (here / "gate/factory/scripts/check.sh").read_text()
        output = (temp / "output").read_text()
        if has_gate:
            assert gate == "main's gate\n" and "first=yes" not in output
        else:
            assert gate == "change's gate\n" and output.splitlines() == ["first=yes"]
            assert "::warning" in done.stdout and "first install" in done.stdout


def test_the_changes_own_code_never_gets_the_token():
    # A step output is fixed once the step ends: the change's own `make setup`, which runs
    # after it, cannot undo it the way it could delete a file.
    board = step("Find the issue the pull request names")
    assert "GH_TOKEN" in board.get("env", {})
    assert board["if"] == ("github.event_name == 'pull_request' "
                           "&& steps.first.outputs.first != 'yes'")
    assert "factory-first-install" not in TEMPLATE.read_text(encoding="utf-8")
    names = [item.get("name") for item in steps()]
    assert names.index("The gate of a first install") < names.index("Set up the gate's tools")


def test_the_release_holds_the_commit_check():
    # Starters from before the commit check say 0.2.0; a higher version makes them refuse.
    assert tuple(int(part) for part in NOW.split(".")) >= (0, 3, 0)
    log = (ROOT / "factory/CHANGELOG.md").read_text(encoding="utf-8")
    section = log.split("\n## 0.3.0 - ", 1)[1].split("\n## ", 1)[0]
    assert "starter_commit" in section and "--allow-dirty" in section


def test_the_install_guide_explains_the_first_pull_request():
    text = (ROOT / "docs/guides/installing-into-a-repo.md").read_text(encoding="utf-8")
    assert "first pull request" in text and "pull_request_target" in text


# --- m1: files the project's ignore rules hide ----------------------------------------------------

def test_a_file_the_projects_ignore_rules_hide_is_named(tmp_path):
    target = plain_project(tmp_path)
    with (target / ".gitignore").open("a", encoding="utf-8") as out:
        out.write("*.env\n.python-version\n")
    committed(target)
    code, out, _ = install(target)
    assert code == 1
    assert "hidden .factory/config.env" in out
    assert "hidden factory/.python-version" in out
    assert "!/.factory/config.env" in out


def test_no_hidden_line_on_a_plain_project(tmp_path):
    target = plain_project(tmp_path)
    code, out, _ = install(target)
    assert code == 0 and "hidden" not in out


# --- m2: leftover .new files ----------------------------------------------------------------------

def test_doctor_names_the_new_files_the_installer_left(tmp_path):
    (tmp_path / ".factory").mkdir()
    (tmp_path / "Makefile.new").write_text("x\n")
    record = install_record.Record("0.2.0", ("claude-code",), "", {},
                                   {"Makefile.new": "0" * 64, "gone.new": "0" * 64})
    (tmp_path / RECORD).write_text(install_record.dump(record), encoding="utf-8")
    assert install_record.leftover_new(tmp_path) == ["Makefile.new"]
    lines = doctor.leftover_lines(tmp_path)
    assert any("Makefile.new" in line for line in lines)
    assert not any("gone.new" in line for line in lines)


def test_doctor_has_nothing_to_say_without_a_record(tmp_path):
    assert install_record.leftover_new(tmp_path) == []
    assert doctor.leftover_lines(tmp_path) == []


# --- m4: a project's own factory/ folder ----------------------------------------------------------

def test_a_projects_own_factory_folder_is_refused(tmp_path):
    target = plain_project(tmp_path)
    (target / "factory").mkdir()
    (target / "factory/app.py").write_text("print('mine')\n")
    committed(target)
    before = snapshot(target)
    code, _, err = install(target)
    assert code == 2 and "factory/ already holds" in err and "factory/app.py" in err
    assert snapshot(target) == before


def test_a_factory_folder_of_the_layer_is_not_refused_for_that(tmp_path):
    target = plain_project(tmp_path)
    (target / "factory/scripts").mkdir(parents=True)
    shutil.copy2(ROOT / "factory/scripts/check.sh", target / "factory/scripts/check.sh")
    committed(target)
    _, _, err = install(target)
    assert "factory/ already holds" not in err


def test_the_guide_names_factory_as_a_reserved_folder():
    text = (ROOT / "docs/guides/installing-into-a-repo.md").read_text(encoding="utf-8")
    assert "`factory/` is reserved" in text


# --- m5: the status row ---------------------------------------------------------------------------

def test_status_row_20_names_the_merge_way_for_a_copied_starter():
    row = [line for line in (ROOT / "docs/STATUS.md").read_text().splitlines()
           if line.startswith("| 20 ")][0]
    assert "copied the whole starter" in row and "merge" in row


# --- m6: a neutral local.env example --------------------------------------------------------------

def example_values() -> dict[str, str]:
    text = (ROOT / ".factory/local.env.example").read_text(encoding="utf-8")
    return {line.split("=", 1)[0]: line.split("=", 1)[1] for line in text.splitlines()
            if "=" in line and not line.lstrip().startswith("#")}


def test_the_local_env_example_names_no_address_port_or_context_size():
    values = example_values()
    assert values["LOCAL_BASE_URL"] == "http://coding-model.example/v1"
    assert values["LOCAL_CONTEXT_TOKENS"] == "" and values["GATEWAY_PORT"] == ""
    text = (ROOT / ".factory/local.env.example").read_text(encoding="utf-8")
    assert "localhost" not in text and "131072" not in text and "4000" not in text


def test_an_empty_context_size_is_left_to_the_tool():
    local = local_models.read("LOCAL_BASE_URL=http://coding-model.example/v1\n"
                              "LOCAL_CODING_MODEL=coder-a\nLOCAL_FAST_MODEL=fast-b\n"
                              "LOCAL_CONTEXT_TOKENS=\n")
    assert local.context_tokens is None
