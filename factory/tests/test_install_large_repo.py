"""The installer places the large-repo pieces of plan 7d (step P7-S19): the map block in
`AGENTS.md` and the folder `AGENTS.md` files as seeds, the new gate settings, and the
two-stage workflows."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

import context_files
import install_record
import marked_blocks
from install_helpers import ROOT, git, install, newer_starter, plain_project
from test_ci_files import COMPLETE_ENV, COMPLETE_LINES, GATE_LINES

RECORD = ".factory/installed.json"
MAP_KEY = "AGENTS.md#map"
NOW = (ROOT / "factory/VERSION").read_text(encoding="utf-8").strip()
TEMPLATES = ROOT / "factory" / "install-templates"
SEARCH_LINE = "Search for a function before you write a new one: the code may already have it."
FOLDER_LINE = ("Before you change a file, read the AGENTS.md of its folder and of each folder "
               "above it, if there is one.")
SETTINGS = {"GATE_PARTS": "", "GATE_ALL_PATHS": "", "COMPLETE_STAGE": "before-merge",
            "GATE_PARTS_FROM_LINES": "100000", "GATE_LIMIT_MINUTES": ""}
K8S_AGENTS = "# Kubernetes\n\nRules of the project for agents.\n"
VENDOR_AGENTS = "# otel\n\nThe vendored library's own rules.\n"
VENDOR_CLAUDE = "Read AGENTS.md.\n"


def record_of(target: Path) -> dict:
    return json.loads((target / RECORD).read_text(encoding="utf-8"))


def committed(target: Path, message: str = "install") -> None:
    git(target, "add", "-A")
    git(target, "commit", "-q", "-m", f"{message}\n\nStep: P0-S2")


def k8s_project(tmp_path: Path) -> Path:
    """Shaped like Kubernetes: its own AGENTS.md with no map, no top CLAUDE.md, a vendored
    AGENTS.md and CLAUDE.md, one top folder of 10,000 source lines and one small one."""
    target = tmp_path / "k8s"
    (target / "pkg").mkdir(parents=True)
    (target / "pkg" / "big.go").write_text("package pkg\n" + "var _ = 1\n" * 9_999)
    (target / "cmd").mkdir()
    (target / "cmd" / "main.go").write_text("package main\n\nfunc main() {}\n")
    (target / "vendor" / "x").mkdir(parents=True)
    (target / "vendor" / "x" / "AGENTS.md").write_text(VENDOR_AGENTS)
    (target / "vendor" / "x" / "CLAUDE.md").write_text(VENDOR_CLAUDE)
    (target / "vendor" / "x" / "x.go").write_text("package x\n" * 20_000)
    (target / "AGENTS.md").write_text(K8S_AGENTS)
    (target / "go.mod").write_text("module example.test/k8s\n")
    git(target, "init", "-q", "-b", "main")
    committed(target, "The sample project")
    return target


def map_lines(text: str) -> list[str]:
    lines = text.splitlines()
    start, end = lines.index(context_files.MAP_BEGIN), lines.index(context_files.MAP_END)
    return lines[start:end + 1]


def outside_both_blocks(text: str) -> str:
    """The text with the factory block and the map block taken out, each with the empty line
    that was added before it."""
    text = marked_blocks.without_block(text, "md")
    lines = text.split("\n")
    start = lines.index(context_files.MAP_BEGIN)
    end = lines.index(context_files.MAP_END)
    assert lines[start - 1] == ""
    return "\n".join(lines[:start - 1] + lines[end + 1:])


# --- the map and the folder files ----------------------------------------------------------------

def test_install_inserts_the_map_once_and_records_a_seed(tmp_path):
    target = k8s_project(tmp_path)
    code, out, err = install(target)
    assert code == 0, err
    text = (target / "AGENTS.md").read_text()
    assert text.count(context_files.MAP_BEGIN) == 1
    assert "| `pkg/` |" in text and "| `cmd/` |" in text and "`vendor/`" not in text
    entry = record_of(target)["files"][MAP_KEY]
    assert entry["kind"] == "seed"
    found = context_files.map_text(text)
    assert entry["sha256"] == install_record.sha256(found.encode())
    assert f"seed {MAP_KEY}" in out


def test_install_places_folder_files_as_seeds(tmp_path):
    target = k8s_project(tmp_path)
    assert install(target)[0] == 0
    files = record_of(target)["files"]
    assert files["pkg/AGENTS.md"]["kind"] == "seed"
    assert (target / "pkg/AGENTS.md").read_text().startswith("# Rules for pkg\n")
    assert "cmd/AGENTS.md" not in files and not (target / "cmd/AGENTS.md").exists()


@pytest.mark.parametrize("make", [k8s_project, plain_project])
def test_map_and_block_in_one_write(tmp_path, make):
    target = make(tmp_path)
    before = (target / "AGENTS.md").read_text()
    assert install(target)[0] == 0
    after = (target / "AGENTS.md").read_text()
    assert marked_blocks.block_of(after, "md") is not None
    assert outside_both_blocks(after) == before


def test_second_run_changes_nothing(tmp_path):
    target = k8s_project(tmp_path)
    assert install(target)[0] == 0
    committed(target)
    before = {path: (target / path).read_bytes() for path in
              ("AGENTS.md", "pkg/AGENTS.md", RECORD)}
    code, out, _ = install(target)
    assert code == 0 and out.strip() == "nothing to change"
    assert git(target, "status", "--porcelain") == ""
    assert before == {path: (target / path).read_bytes() for path in before}


def fill_map(target: Path) -> None:
    path = target / "AGENTS.md"
    path.write_text(path.read_text().replace(context_files.ROW_TEXT, "Filled in by a person."))
    folder = target / "pkg/AGENTS.md"
    folder.write_text(folder.read_text().replace("<fill in: one or two lines>", "The packages."))


def block_line(root: Path) -> None:
    with (root / "factory/install-templates/agents-block.md").open("a") as out:
        out.write("- A rule of a newer commit.\n")


def test_filled_map_never_conflicts_on_upgrade(tmp_path):
    first = newer_starter(tmp_path, NOW, lambda root: None)
    target = k8s_project(tmp_path)
    assert install(target, starter=first)[0] == 0
    fill_map(target)
    committed(target)
    filled = (target / "AGENTS.md").read_text()
    newer = newer_starter(tmp_path, NOW, block_line, base=first)
    code, out, err = install(target, "--upgrade", tools=None, owner=None, starter=newer)
    assert code == 0, out + err
    assert "conflict" not in out and not list(target.rglob("*.new"))
    after = (target / "AGENTS.md").read_text()
    assert "- A rule of a newer commit." in after
    assert map_lines(after) == map_lines(filled)
    assert "The packages." in (target / "pkg/AGENTS.md").read_text()


def test_deleted_map_is_not_put_back(tmp_path):
    target = k8s_project(tmp_path)
    assert install(target)[0] == 0
    text = (target / "AGENTS.md").read_text()
    (target / "AGENTS.md").write_text(text.replace("\n".join(map_lines(text)) + "\n", ""))
    committed(target)
    code, out, _ = install(target)
    assert code == 0
    assert f"seed {MAP_KEY}: kept out (removed by a person)" in out
    assert context_files.MAP_BEGIN not in (target / "AGENTS.md").read_text()
    assert MAP_KEY in record_of(target)["files"]


def test_deleted_folder_seed_is_not_put_back(tmp_path):
    target = k8s_project(tmp_path)
    assert install(target)[0] == 0
    (target / "pkg/AGENTS.md").unlink()
    committed(target)
    code, out, _ = install(target)
    assert code == 0
    assert "seed pkg/AGENTS.md: kept out (removed by a person)" in out
    assert not (target / "pkg/AGENTS.md").exists()
    assert "pkg/AGENTS.md" in record_of(target)["files"]


def test_upgrade_never_removes_an_unfilled_seed(tmp_path):
    first = newer_starter(tmp_path, NOW, lambda root: None)
    target = k8s_project(tmp_path)
    assert install(target, starter=first)[0] == 0
    committed(target)
    folder = (target / "pkg/AGENTS.md").read_bytes()
    newer = newer_starter(tmp_path, NOW, block_line, base=first)
    code, out, err = install(target, "--upgrade", tools=None, owner=None, starter=newer)
    assert code == 0, out + err
    assert "remove" not in out
    assert (target / "pkg/AGENTS.md").read_bytes() == folder
    assert context_files.MAP_BEGIN in (target / "AGENTS.md").read_text()
    files = record_of(target)["files"]
    assert files["pkg/AGENTS.md"]["kind"] == "seed" and files[MAP_KEY]["kind"] == "seed"


def test_map_not_inserted_inside_the_factory_block(tmp_path):
    target = plain_project(tmp_path)
    (target / "AGENTS.md").unlink()
    committed(target, "no AGENTS.md")
    assert install(target)[0] == 0
    lines = (target / "AGENTS.md").read_text().splitlines()
    begin, end = marked_blocks.STYLES["md"]
    assert lines[0] == begin
    assert lines.index(context_files.MAP_BEGIN) > lines.index(end)
    assert lines[lines.index(end) + 1] == ""
    assert lines[lines.index(end) + 2] == context_files.MAP_BEGIN


def as_0_2_0(target: Path) -> None:
    """Turn a fresh install into what 0.2.0 left: no map, no folder files, the block of
    0.2.0 (without the two lines of this release) and a record of 0.2.0 with no commit."""
    template = (TEMPLATES / "agents-block.md").read_text()
    old_block = "".join(line for line in template.splitlines(keepends=True)
                        if SEARCH_LINE not in line and FOLDER_LINE not in line)
    begin, end = marked_blocks.STYLES["md"]
    (target / "AGENTS.md").write_text(f"{begin}\n{old_block}{end}\n")
    data = record_of(target)
    data["version"] = "0.2.0"
    del data["starter_commit"]
    data["files"] = {key: value for key, value in data["files"].items()
                     if key != MAP_KEY and not key.endswith("/AGENTS.md")}
    data["files"]["AGENTS.md"]["sha256"] = install_record.sha256(old_block.encode())
    (target / RECORD).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    committed(target, "0.2.0")


def test_upgrade_from_0_2_0_without_agents_md_adds_the_map_without_conflict(tmp_path):
    target = plain_project(tmp_path)
    (target / "AGENTS.md").unlink()
    committed(target, "no AGENTS.md")
    assert install(target)[0] == 0
    as_0_2_0(target)
    code, out, err = install(target, "--upgrade", tools=None, owner=None)
    assert code == 0, out + err
    assert "conflict" not in out and not list(target.rglob("*.new"))
    text = (target / "AGENTS.md").read_text()
    block = marked_blocks.block_of(text, "md")
    assert block == (TEMPLATES / "agents-block.md").read_text()
    data = record_of(target)
    assert data["files"]["AGENTS.md"]["sha256"] == install_record.sha256(block.encode())
    assert context_files.MAP_BEGIN in text and data["files"][MAP_KEY]["kind"] == "seed"


def test_existing_map_heading_counts(tmp_path):
    target = k8s_project(tmp_path)
    (target / "AGENTS.md").write_text(K8S_AGENTS + "\n## Map\n\n| `pkg/` | The code. |\n")
    committed(target, "a map of our own")
    assert install(target)[0] == 0
    text = (target / "AGENTS.md").read_text()
    assert context_files.MAP_BEGIN not in text and text.count("## Map") == 1
    assert MAP_KEY not in record_of(target)["files"]


def test_vendor_agents_untouched(tmp_path):
    target = k8s_project(tmp_path)
    assert install(target)[0] == 0
    assert (target / "vendor/x/AGENTS.md").read_text() == VENDOR_AGENTS
    assert (target / "vendor/x/CLAUDE.md").read_text() == VENDOR_CLAUDE
    assert not any(key.startswith("vendor/") for key in record_of(target)["files"])
    assert "@AGENTS.md" in (target / "CLAUDE.md").read_text()      # the installer made it


def test_record_key_with_hash_passes_load(tmp_path):
    target = k8s_project(tmp_path)
    assert install(target)[0] == 0
    record = install_record.load(target)
    assert record is not None and MAP_KEY in record.files
    install_record.check_key(target, MAP_KEY)
    for bad in ("AGENTS.md#../x", "../AGENTS.md#map", "AGENTS.md#a/b", "a\\b#map"):
        with pytest.raises(install_record.RecordError):
            install_record.check_key(target, bad)


# --- the templates -------------------------------------------------------------------------------

def test_agents_block_has_search_and_folder_lines():
    text = (TEMPLATES / "agents-block.md").read_text()
    assert f"- {SEARCH_LINE}\n" in text
    assert f"- {FOLDER_LINE}\n" in text
    starter = (ROOT / "AGENTS.md").read_text()
    assert FOLDER_LINE in starter     # the same line as the starter's own "Folder rules"


def settings_of(text: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in text.splitlines()
                if "=" in line and not line.startswith("#"))


def test_config_template_has_the_7d_settings():
    text = (TEMPLATES / "config.env").read_text()
    values = settings_of(text)
    for name, value in SETTINGS.items():
        assert values[name] == value, name
        before = text.split(f"\n{name}=", 1)[0].splitlines()[-1]
        assert before.startswith("# "), name           # each with its comment


def workflow(name: str) -> dict:
    return yaml.safe_load((TEMPLATES / name).read_text())


def test_workflow_templates_have_the_stages_and_nightly(tmp_path):
    check = workflow("factory-check.yml")
    job = check["jobs"]["check"]
    assert job["env"] == {"FACTORY_GATE_RUN": "${{ github.run_id }}-${{ github.run_attempt }}"}
    steps = job["steps"]
    gate = next(i for i, step in enumerate(steps) if step["name"] == "Run the gate on the change")
    assert steps[gate]["run"].splitlines() == GATE_LINES
    complete = steps[gate + 1]
    assert complete["name"] == "The complete stage"
    assert complete["working-directory"] == "work" and complete["env"] == COMPLETE_ENV
    assert complete["run"].splitlines() == COMPLETE_LINES

    text = (TEMPLATES / "factory-nightly.yml").read_text()
    nightly = yaml.safe_load(text)
    assert set(nightly[True]) == {"schedule", "workflow_dispatch"}     # never a pull request
    assert nightly["permissions"] == {"contents": "read"} and "secrets." not in text
    (night,) = nightly["jobs"].values()
    assert night["env"]["EVENT"] == "schedule"
    assert night["env"]["FACTORY_GATE_RUN"] == job["env"]["FACTORY_GATE_RUN"]
    due = next(step for step in night["steps"] if step.get("id") == "due")
    assert "python3 factory/scripts/nightly_due.py .factory/config.env" in due["run"]
    after = night["steps"][night["steps"].index(due) + 1:]
    for step in after:
        if step["name"] not in ("Clean the gate's events", "Keep the gate's events"):
            due_if = "steps.due.outputs.run == 'yes'"            # the caches add theirs
            assert step["if"] == due_if or step["if"].startswith(f"{due_if} && "), step["name"]
    (run,) = [step for step in night["steps"] if "check.sh" in step.get("run", "")]
    assert "../gate/factory/scripts/check.sh --full --stage complete --base HEAD" in run["run"]
    assert run["working-directory"] == "work"
    assert night["steps"][-2:] == steps[-2:]          # the events, kept as the check keeps them
    # Rule R1: both checkouts are main's (a schedule runs on the default branch), no token kept.
    checkouts = [step for step in night["steps"] if "actions/checkout" in step.get("uses", "")]
    assert len(checkouts) == 2
    for step in checkouts:
        assert step["with"]["persist-credentials"] is False and "ref" not in step["with"]
    starter = (ROOT / ".github/workflows/factory-nightly.yml").read_text()
    for action in re.findall(r"uses:\s*(\S+)", text):
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action) and action in starter, action
    assert "bootstrap.sh" not in text and "playwright" not in text and "make setup" in text

    target = plain_project(tmp_path)
    assert install(target)[0] == 0
    placed = target / ".github/workflows/factory-nightly.yml"
    assert placed.read_text() == text
    assert record_of(target)["files"][".github/workflows/factory-nightly.yml"]["kind"] == \
        "generated"


def test_upgrade_prints_the_7d_settings_and_keeps_config_env(tmp_path):
    first = newer_starter(tmp_path, NOW, lambda root: None)
    target = plain_project(tmp_path)
    assert install(target, starter=first)[0] == 0
    config = target / ".factory/config.env"
    older = "".join(line for line in config.read_text().splitlines(keepends=True)
                    if line.split("=", 1)[0] not in SETTINGS)
    config.write_text(older)
    committed(target)
    newer = newer_starter(tmp_path, NOW, block_line, base=first)
    code, out, err = install(target, "--upgrade", tools=None, owner=None, starter=newer)
    assert code == 0, out + err
    printed = out.split("New settings: add them to .factory/config.env yourself\n", 1)[1]
    for name, value in SETTINGS.items():
        assert f"\n{name}={value}\n" in "\n" + printed, name
    assert config.read_text() == older


def test_version_0_4_0_is_released():
    # The newest version is named by factory/VERSION; 0.4.0 stays a section of its own.
    assert (ROOT / "factory/VERSION").read_text(encoding="utf-8").strip() == NOW
    log = (ROOT / "factory/CHANGELOG.md").read_text(encoding="utf-8")
    unreleased = log.split("## Unreleased\n", 1)[1].split("\n## ", 1)[0]
    section = log.split("\n## 0.4.0 - 2026-10-22\n", 1)[1].split("\n## ", 1)[0]
    assert "factory-nightly.yml" in section and "AGENTS.md#map" in section
    # The release moved its lines out of Unreleased; later changes may add new ones.
    released = {line for line in section.splitlines() if line.startswith("- ")}
    assert not released & set(unreleased.splitlines())
    assert log.index("## 0.4.0 - ") < log.index("## 0.3.0 - ")


# --- fix round 1 of the review --------------------------------------------------------------------

def big_folder(target: Path, name: str) -> None:
    (target / name).mkdir()
    (target / name / "big.go").write_text("package x\n" * 10_000)


def test_a_folder_with_hash_in_its_name_gets_no_seed(tmp_path):
    # `c#/AGENTS.md` would be read as the block `/AGENTS.md` of the file `c`: a broken record.
    target = k8s_project(tmp_path)
    big_folder(target, "c#")
    committed(target, "a folder with # in its name")
    assert install(target)[0] == 0
    committed(target)
    code, out, err = install(target)
    assert code == 0, out + err
    assert not any(key.startswith("c#") for key in record_of(target)["files"])
    assert not (target / "c#/AGENTS.md").exists()
    assert install_record.load(target) is not None


def test_context_files_after_an_install_records_its_seeds(tmp_path):
    target = k8s_project(tmp_path)
    assert install(target)[0] == 0
    big_folder(target, "lib")
    committed(target)
    assert context_files.main(["--repo", str(target)]) == 0
    assert record_of(target)["files"]["lib/AGENTS.md"]["kind"] == "seed"
    (target / "lib/AGENTS.md").unlink()
    committed(target, "we do not want it")
    code, out, _ = install(target)
    assert code == 0
    assert "seed lib/AGENTS.md: kept out (removed by a person)" in out
    assert not (target / "lib/AGENTS.md").exists()


def test_files_of_context_files_before_the_install_are_taken_into_the_record(tmp_path):
    target = k8s_project(tmp_path)
    assert context_files.main(["--repo", str(target)]) == 0
    committed(target, "make context-files")
    assert install(target)[0] == 0
    files = record_of(target)["files"]
    assert files["pkg/AGENTS.md"]["kind"] == "seed" and files[MAP_KEY]["kind"] == "seed"
    committed(target)
    (target / "pkg/AGENTS.md").unlink()
    text = (target / "AGENTS.md").read_text()
    (target / "AGENTS.md").write_text(text.replace("\n".join(map_lines(text)) + "\n", ""))
    committed(target, "we do not want them")
    code, out, _ = install(target)
    assert code == 0
    assert "seed pkg/AGENTS.md: kept out (removed by a person)" in out
    assert f"seed {MAP_KEY}: kept out (removed by a person)" in out
    assert not (target / "pkg/AGENTS.md").exists()
    assert context_files.MAP_BEGIN not in (target / "AGENTS.md").read_text()


def test_a_map_merged_from_a_new_file_and_then_deleted_is_not_put_back(tmp_path):
    target = plain_project(tmp_path)
    (target / "AGENTS.md").unlink()
    committed(target, "no AGENTS.md")
    assert install(target)[0] == 0
    as_0_2_0(target)
    path = target / "AGENTS.md"
    path.write_text(path.read_text().replace("- Write the test before the code it covers.",
                                             "- Write the test first."))
    committed(target, "our edit of the block")
    code, out, _ = install(target, "--upgrade", tools=None, owner=None)
    assert code == 1 and "conflict AGENTS.md: the block of the factory layer was edited" in out
    assert context_files.MAP_BEGIN in (target / "AGENTS.md.new").read_text()
    path.write_text((target / "AGENTS.md.new").read_text())      # the person merges it
    (target / "AGENTS.md.new").unlink()
    committed(target, "merged")
    assert install(target)[0] == 0
    assert record_of(target)["files"][MAP_KEY]["kind"] == "seed"
    committed(target)
    text = path.read_text()
    path.write_text(text.replace("\n".join(map_lines(text)) + "\n", ""))
    committed(target, "no map")
    code, out, _ = install(target)
    assert code == 0 and f"seed {MAP_KEY}: kept out (removed by a person)" in out
    assert context_files.MAP_BEGIN not in path.read_text()


def test_the_map_key_is_not_named_as_hidden(tmp_path):
    target = k8s_project(tmp_path)
    (target / ".gitignore").write_text("*#*\n")
    committed(target, "ignore rules")
    code, out, _ = install(target)
    assert code == 0, out
    assert "hidden" not in out and MAP_KEY in record_of(target)["files"]


# --- fix round 2 of the review --------------------------------------------------------------------

@pytest.mark.parametrize("ignored", [True, False])
def test_a_folder_file_git_does_not_track_is_not_taken_in(tmp_path, ignored):
    target = k8s_project(tmp_path)
    (target / "pkg/AGENTS.md").write_text("# Our own notes, not in git\n")
    if ignored:
        (target / ".gitignore").write_text("pkg/AGENTS.md\n")
        committed(target, "ignore our notes")
    code, out, _ = install(target)
    assert code == 0, out
    assert "hidden" not in out
    assert "pkg/AGENTS.md" not in record_of(target)["files"]
    assert (target / "pkg/AGENTS.md").read_text() == "# Our own notes, not in git\n"


def test_context_files_replaces_the_record_through_a_new_file(tmp_path):
    target = k8s_project(tmp_path)
    assert install(target)[0] == 0
    big_folder(target, "lib")
    committed(target)
    before = (target / RECORD).stat().st_ino
    assert context_files.main(["--repo", str(target)]) == 0
    assert (target / RECORD).stat().st_ino != before        # renamed over, not written in place
    assert record_of(target)["files"]["lib/AGENTS.md"]["kind"] == "seed"
    assert not [path for path in (target / ".factory").iterdir() if path.name.endswith(".tmp")]
