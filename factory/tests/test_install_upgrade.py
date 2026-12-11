"""factory/install --upgrade (plan 7a, P7-S3). A second starter is a copy of this one at
another version (install_helpers.newer_starter)."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

import install_record
import install_repo
import marked_blocks
from install_helpers import ROOT, git, install, newer_starter, plain_project, snapshot

RECORD = ".factory/installed.json"
CHECK = "factory/scripts/check.py"
LABELS = "factory/scripts/labels.sh"
NOW = (ROOT / "factory/VERSION").read_text().strip()
NEXT = ".".join([*NOW.split(".")[:1], str(int(NOW.split(".")[1]) + 1), "0"])


def record_of(target: Path) -> dict:
    return json.loads((target / RECORD).read_text(encoding="utf-8"))


def installed(tmp_path: Path, tools: str = "claude-code") -> Path:
    target = plain_project(tmp_path)
    assert install(target, tools=tools)[0] == 0
    return target


def add_line(path: str, line: str = "# a change of the newer version\n"):
    def change(root: Path) -> None:
        with (root / path).open("a", encoding="utf-8") as out:
            out.write(line)
    return change


def drop(path: str):
    def change(root: Path) -> None:
        (root / path).unlink()
    return change


def upgrade(target: Path, starter: Path, *more: str) -> tuple[int, str, str]:
    return install(target, "--upgrade", *more, tools=None, owner=None, starter=starter)


def test_upgrade_updates_unedited_files_and_records_the_new_version(tmp_path):
    target = installed(tmp_path)
    newer = newer_starter(tmp_path, NEXT, add_line(CHECK))
    code, out, err = upgrade(target, newer)
    assert code == 0, err
    assert f"update {CHECK}" in out
    assert (target / CHECK).read_bytes() == (newer / CHECK).read_bytes()
    assert record_of(target)["version"] == NEXT
    assert (target / "factory/VERSION").read_text().strip() == NEXT


def test_upgrade_with_an_edited_file_writes_new_and_a_conflict_and_the_edit_survives(tmp_path):
    # Spec 07, done when, line 3.
    target = installed(tmp_path)
    edited = (target / CHECK).read_text() + "# my own edit\n"
    (target / CHECK).write_text(edited)
    newer = newer_starter(tmp_path, NEXT, add_line(CHECK))
    code, out, _ = upgrade(target, newer)
    assert code == 1
    assert f"conflict {CHECK}: edited since the last install" in out
    assert (target / f"{CHECK}.new").read_bytes() == (newer / CHECK).read_bytes()
    assert (target / CHECK).read_text() == edited
    assert record_of(target)["version"] == NEXT


def test_upgrade_removes_a_dropped_unedited_file(tmp_path):
    target = installed(tmp_path)
    newer = newer_starter(tmp_path, NEXT, drop(LABELS))
    code, out, _ = upgrade(target, newer)
    assert code == 0
    assert f"remove {LABELS}" in out
    assert not (target / LABELS).exists()
    assert LABELS not in record_of(target)["files"]


def test_upgrade_keeps_a_dropped_edited_file_and_names_it(tmp_path):
    target = installed(tmp_path)
    (target / LABELS).write_text("# mine now\n")
    newer = newer_starter(tmp_path, NEXT, drop(LABELS))
    code, out, _ = upgrade(target, newer)
    assert code == 0
    assert f"keep {LABELS}: no longer part of the factory; kept because it was edited" in out
    assert (target / LABELS).read_text() == "# mine now\n"
    assert LABELS not in record_of(target)["files"]


def without_claude_md(monkeypatch):
    real = install_repo.TOOL_PARTS["claude-code"]

    def part(starter):
        found = real(starter)
        found.files = [item for item in found.files if item.path != "CLAUDE.md"]
        return found
    monkeypatch.setitem(install_repo.TOOL_PARTS, "claude-code", part)


def test_upgrade_removes_a_dropped_unedited_block_and_keeps_an_edited_one(tmp_path,
                                                                          monkeypatch):
    # "A block a newer version stops writing" (review N5).
    target = installed(tmp_path)
    (target / "CLAUDE.md").write_text("# Ours\n\n" + (target / "CLAUDE.md").read_text())
    edited = plain_project(tmp_path, "edited")
    assert install(edited)[0] == 0
    text = (edited / "CLAUDE.md").read_text().replace("@AGENTS.md", "@AGENTS.md\n@MORE.md")
    (edited / "CLAUDE.md").write_text(text)
    newer = newer_starter(tmp_path, NEXT, add_line(CHECK))
    without_claude_md(monkeypatch)
    code, out, _ = upgrade(target, newer)
    assert code == 0 and "remove CLAUDE.md: the block of the factory layer" in out
    assert (target / "CLAUDE.md").read_text() == "# Ours\n"
    assert "CLAUDE.md" not in record_of(target)["files"]
    code, out, _ = upgrade(edited, newer)
    assert code == 0
    assert "keep CLAUDE.md: no longer part of the factory; kept because it was edited" in out
    assert (edited / "CLAUDE.md").read_text() == text


def test_a_dropped_block_alone_in_its_file_removes_the_file(tmp_path, monkeypatch):
    target = installed(tmp_path)
    newer = newer_starter(tmp_path, NEXT, add_line(CHECK))
    without_claude_md(monkeypatch)
    assert upgrade(target, newer)[0] == 0
    assert not (target / "CLAUDE.md").exists()


def test_upgrade_never_removes_under_a_linked_parent(tmp_path):
    target = installed(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    shutil.move(target / "factory/scripts", elsewhere)
    (target / "factory/scripts").symlink_to(elsewhere, target_is_directory=True)
    newer = newer_starter(tmp_path, NEXT, drop(LABELS))
    code, out, _ = upgrade(target, newer)
    assert code == 1
    assert f"keep {LABELS}: a link; the installer does not remove through links" in out
    assert (elsewhere / "labels.sh").is_file()


def test_upgrade_never_removes_an_unfilled_seed(tmp_path):
    # Plan 7d, R6: the dropped-file rule skips every seed.
    target = installed(tmp_path)
    before = (target / "progress/steps/README.md").read_bytes()

    def no_step_index(root: Path) -> None:
        pass
    newer = newer_starter(tmp_path, NEXT, no_step_index)
    real = install_repo.common_part

    def part(starter, target_, owner):
        found = real(starter, target_, owner)
        found.files = [item for item in found.files if item.path != "progress/steps/README.md"]
        return found
    install_repo_common = pytest.MonkeyPatch()
    install_repo_common.setattr(install_repo, "common_part", part)
    try:
        code, out, _ = upgrade(target, newer)
    finally:
        install_repo_common.undo()
    assert code == 0 and "progress/steps/README.md" not in out
    assert (target / "progress/steps/README.md").read_bytes() == before


def test_upgrade_prints_new_settings_and_leaves_config_env_alone(tmp_path):
    target = installed(tmp_path)
    config = (target / ".factory/config.env").read_bytes()
    newer = newer_starter(tmp_path, NEXT, add_line(
        "factory/install-templates/config.env", "# A setting of the newer version.\nNEW_ONE=\n"))
    code, out, _ = upgrade(target, newer)
    assert code == 0
    lines = out.splitlines()
    start = lines.index("New settings: add them to .factory/config.env yourself")
    assert lines[start + 1:start + 3] == ["# A setting of the newer version.", "NEW_ONE="]
    assert (target / ".factory/config.env").read_bytes() == config


def test_upgrade_prints_the_changelog_between_the_versions(tmp_path):
    target = installed(tmp_path)
    newer = newer_starter(tmp_path, NEXT, add_line(CHECK))
    _, out, _ = upgrade(target, newer)
    assert f"## {NEXT}" in out and f"- The changes of {NEXT}." in out
    assert f"## {NOW} " not in out


def test_plain_run_on_an_older_install_says_use_upgrade(tmp_path):
    target = installed(tmp_path)
    newer = newer_starter(tmp_path, NEXT, add_line(CHECK))
    before = snapshot(target)
    code, _, err = install(target, tools=None, owner=None, starter=newer)
    assert code == 2 and f"installed {NOW}, this starter is {NEXT}: run with --upgrade" in err
    assert snapshot(target) == before


def test_upgrade_with_an_older_starter_is_refused(tmp_path):
    target = installed(tmp_path)
    older = newer_starter(tmp_path, "0.0.1", add_line(CHECK))
    before = snapshot(target)
    code, _, err = upgrade(target, older)
    assert code == 2 and "older" in err
    assert snapshot(target) == before


def test_upgrade_at_the_same_version_with_nothing_to_write_says_already_at(tmp_path):
    target = installed(tmp_path)
    before = snapshot(target)
    code, out, _ = upgrade(target, ROOT)
    assert code == 0 and out.strip() == f"already at {NOW}"
    assert snapshot(target) == before


def test_upgrade_at_the_same_version_with_changed_files_writes_them(tmp_path):
    target = installed(tmp_path)
    same = newer_starter(tmp_path, NOW, add_line(CHECK))
    code, out, _ = upgrade(target, same)
    assert code == 0 and "already at" not in out
    assert (target / CHECK).read_bytes() == (same / CHECK).read_bytes()


def test_upgrade_without_a_record_is_refused(tmp_path):
    target = plain_project(tmp_path)
    code, _, err = upgrade(target, ROOT)
    assert code == 2 and "not installed here; run without --upgrade" in err
    assert not (target / "factory").exists()


def test_upgrade_twice_changes_nothing_the_second_time(tmp_path):
    target = installed(tmp_path)
    (target / CHECK).write_text("# my edit\n")
    newer = newer_starter(tmp_path, NEXT, drop(LABELS))
    assert upgrade(target, newer)[0] == 1
    before = snapshot(target)
    code, out, _ = upgrade(target, newer)
    assert code == 1 and f"conflict {CHECK}" in out and "already at" not in out
    assert snapshot(target) == before


def test_upgrade_can_add_a_tool(tmp_path):
    target = installed(tmp_path)
    code, _, _ = upgrade(target, ROOT, "--tool", "codex")
    assert code == 0
    assert record_of(target)["tools"] == ["claude-code", "codex"]
    assert (target / "factory/ai-tools/codex/hook.sh").is_file()
    assert (target / "CLAUDE.md").is_file()


def test_version_tuple():
    assert install_repo.version_tuple("0.10.0") > install_repo.version_tuple("0.9.0")
    assert install_repo.version_tuple("1.2.3") == (1, 2, 3)
    for bad in ("1.2", "1.2.3.4", "v1.2.3", ""):
        with pytest.raises(install_repo.Refused):
            install_repo.version_tuple(bad)


def test_sources_cover_every_copied_and_generated_file():
    sources = install_repo.sources(ROOT)
    assert CHECK in sources and "factory/validators/spec.md" in sources
    assert "factory/install-templates/config.env" in sources
    assert "factory/ai-tools/opencode/oc_generate.py" in sources
    assert "factory/tests/test_install_repo.py" not in sources
    assert "backend/src/app/main.py" not in sources
    assert marked_blocks  # the module the blocks come from is part of the scripts


def test_upgrade_never_removes_what_is_not_a_regular_file(tmp_path):
    # Review of #69/#70, I2 carried into remove: a folder where a dropped file was is kept.
    target = installed(tmp_path)
    (target / LABELS).unlink()
    (target / LABELS).mkdir()
    (target / LABELS / "ours.txt").write_text("ours\n")
    newer = newer_starter(tmp_path, NEXT, drop(LABELS))
    code, out, _ = upgrade(target, newer)
    assert code == 0
    assert f"keep {LABELS}: not a regular file; the installer does not replace it" in out
    assert (target / LABELS / "ours.txt").read_text() == "ours\n"


def test_a_record_key_with_a_bad_block_name_is_refused_before_any_remove(tmp_path):
    # Review of #69/#70, I1: the whole key is checked before an upgrade walks the record.
    target = installed(tmp_path)
    record = record_of(target)
    record["files"]["x#/../../../escape"] = {"kind": "copied", "sha256": "0" * 64}
    (target / RECORD).write_text(json.dumps(record))
    newer = newer_starter(tmp_path, NEXT, drop(LABELS))
    before = snapshot(target)
    code, _, err = upgrade(target, newer)
    assert code == 2 and "x#/../../../escape" in err
    assert snapshot(target) == before


# --- re-review of #69/#70: R1, R2, R3 ------------------------------------------------------------

def test_something_in_the_way_of_the_record_refuses_before_writing(tmp_path):
    target = plain_project(tmp_path)
    (target / ".factory").write_text("a file, not a folder\n")
    before = snapshot(target)
    code, _, err = install(target)
    assert code == 2 and ".factory" in err
    assert snapshot(target) == before


def test_a_block_left_behind_in_the_root_codeowners_is_removed(tmp_path):
    target = installed(tmp_path)
    assert marked_blocks.block_of((target / "CODEOWNERS").read_text(), "hash")
    (target / ".github").mkdir(exist_ok=True)
    (target / ".github/CODEOWNERS").write_text("* @someone\n")
    code, out, _ = install(target, tools=None, owner=None)
    assert code == 0
    assert "remove CODEOWNERS: the block of the factory layer" in out
    assert marked_blocks.block_of((target / ".github/CODEOWNERS").read_text(), "hash")


# The copied set of plan 7a, ruling 1, written out here on its own (not read from install_repo),
# so a change to the installer's parts that copies more or less than this fails.
COMMON_DIRS = ("factory/scripts/", "factory/validators/", ".githooks/", "factory/taskqueue/",
               "factory/next/", "factory/profiles/")
COMMON_FILES = ("factory/VERSION", "factory/CHANGELOG.md", "factory/factory.mk",
                "factory/pyproject.toml", "factory/uv.lock", "factory/.python-version",
                "factory/tools.yaml", "factory/gitleaks.toml", "factory/osv-scanner.toml",
                "factory/routing.yaml", "factory/ai-tools/setups.yaml",
                "factory/ai-tools/prices.yaml")
TOOL_EXTRA = {"claude-code": (), "codex": (), "opencode": (".factory/local.env.example",)}


@pytest.mark.parametrize("tools", ["claude-code", "codex", "opencode",
                                   "claude-code,codex,opencode"])
def test_the_copied_list_per_tool_equals_git_ls_files(tmp_path, tools):
    tracked = set(git(ROOT, "ls-files", "-z").split("\0")) - {""}
    names = tools.split(",")
    expected = {path for path in tracked
                if path.startswith(COMMON_DIRS) or path in COMMON_FILES
                or any(path.startswith(f"factory/ai-tools/{name}/") for name in names)
                or any(path in TOOL_EXTRA[name] for name in names)}
    target = plain_project(tmp_path)
    assert install(target, tools=tools)[0] == 0
    copied = {path for path, entry in record_of(target)["files"].items()
              if entry["kind"] == "copied"}
    assert copied == expected


def test_an_edited_block_left_behind_in_the_root_codeowners_is_kept_and_named(tmp_path):
    target = installed(tmp_path)
    text = (target / "CODEOWNERS").read_text().replace("/Makefile ", "/Makefile.x ")
    (target / "CODEOWNERS").write_text(text)
    (target / ".github").mkdir(exist_ok=True)
    (target / ".github/CODEOWNERS").write_text("* @someone\n")
    code, out, _ = install(target, tools=None, owner=None)
    assert code == 0
    assert "keep CODEOWNERS: no longer part of the factory; kept because it was edited" in out
    assert (target / "CODEOWNERS").read_text() == text


# --- review of #73: I1 (record keys in .git or not in normal form), M2, M4 ------------------------

def forge(target: Path, key: str, data: bytes) -> None:
    record = record_of(target)
    record["files"][key] = {"kind": "copied", "sha256": install_record.sha256(data)}
    (target / RECORD).write_text(json.dumps(record))


@pytest.mark.parametrize("key", [".git/config", ".GIT/config", ".git"])
def test_a_record_key_under_dot_git_is_refused(tmp_path, key):
    target = installed(tmp_path)
    config = (target / ".git/config").read_bytes()
    forge(target, key, config)
    newer = newer_starter(tmp_path, NEXT, add_line(CHECK))
    code, _, err = upgrade(target, newer)
    assert code == 2 and ".git" in err.lower()
    assert (target / ".git/config").read_bytes() == config


@pytest.mark.parametrize("key", ["factory//scripts/check.py", "factory/./scripts/check.py",
                                 "./factory/scripts/check.py", "factory/scripts/",
                                 "factory/scripts/check.py/."])
def test_a_record_key_not_in_normal_form_is_refused(tmp_path, key):
    target = installed(tmp_path)
    forge(target, key, (target / CHECK).read_bytes())
    newer = newer_starter(tmp_path, NEXT, add_line(LABELS))
    before = snapshot(target)
    code, _, err = upgrade(target, newer)
    assert code == 2 and "normal form" in err
    assert snapshot(target) == before


def test_apply_does_not_remove_through_a_link_made_after_the_plan(tmp_path):
    target = installed(tmp_path)
    newer = newer_starter(tmp_path, NEXT, drop(LABELS))
    result = install_repo.plan(newer, target, (), "", upgrade=True)
    assert LABELS in result.removes
    elsewhere = tmp_path / "elsewhere"
    shutil.move(target / "factory/scripts", elsewhere)
    (target / "factory/scripts").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(OSError):
        install_repo.apply(target, result)
    assert (elsewhere / "labels.sh").is_file()


def test_a_dropped_file_forgets_its_new_and_names_it(tmp_path):
    target = installed(tmp_path)
    (target / LABELS).write_text("# mine\n")
    stale = newer_starter(tmp_path, NOW, add_line(LABELS))
    assert upgrade(target, stale)[0] == 1                       # edited: labels.sh.new
    assert f"{LABELS}.new" in record_of(target)["new_files"]
    newer = newer_starter(tmp_path, NEXT, drop(LABELS), base=stale)
    code, out, _ = upgrade(target, newer)
    assert code == 0
    assert f"{LABELS}.new is no longer needed" in out
    assert f"{LABELS}.new" not in record_of(target)["new_files"]


@pytest.mark.parametrize("key", ["sub/.git/config", "a/.GIT/HEAD", "x/.Git"])
def test_a_record_key_with_any_part_named_dot_git_is_refused(tmp_path, key):
    # Re-review of #73, R4: a nested repository's .git is git's own too.
    with pytest.raises(install_record.RecordError):
        install_record.check_key(tmp_path, key)
    target = installed(tmp_path)
    forge(target, key, b"x\n")
    before = snapshot(target)
    code, _, err = upgrade(target, ROOT)
    assert code == 2 and ".git" in err.lower()
    assert snapshot(target) == before


@pytest.mark.parametrize("key", [".github/workflows/x.yml", ".gitignore", "a/.gitmodules",
                                 "x.git", "git/x", ".git2/x", "AGENTS.md#map"])
def test_a_record_key_that_only_looks_like_dot_git_is_accepted(tmp_path, key):
    # Review of #80, M5: R4 refuses no key that is not under a .git.
    install_record.check_key(tmp_path, key)


# --- plan 7b, Task 2: a project installed by 7a with Codex --------------------------------------

def codex_part_of_7a(starter: Path) -> install_repo.Part:
    """What 7a's installer wanted for Codex: the adapter only, and `.codex/` ignored whole."""
    files = install_repo.tracked(starter)
    part = install_repo.Part(install_repo._copy(starter, files, install_repo._under(
        files, "factory/ai-tools/codex/")))
    part.ignore = [".codex/"]
    return part


def commit_all(target: Path, message: str) -> None:
    git(target, "add", "-A")
    git(target, "commit", "-q", "-m", f"{message}\n\nStep: P0-S2")


def test_upgrade_of_a_7a_codex_install_adds_the_skill_and_keeps_a_persons_file(tmp_path,
                                                                             monkeypatch):
    skill, config = ".agents/skills/validate/SKILL.md", ".codex/config.toml"
    older = newer_starter(tmp_path, NOW, lambda root: None)
    newer = newer_starter(tmp_path, NOW, add_line(CHECK), base=older)
    target = plain_project(tmp_path)
    with monkeypatch.context() as patched:
        patched.setitem(install_repo.TOOL_PARTS, "codex", codex_part_of_7a)
        code, _, err = install(target, tools="codex", starter=older, checks=True)
    assert code == 0, err
    assert not (target / skill).exists()
    ignore = (target / ".gitignore").read_text(encoding="utf-8")
    assert ".codex/\n" in ignore
    (target / ".gitignore").write_text("# mine, above the block\n" + ignore + "mine.log\n",
                                       encoding="utf-8")
    commit_all(target, "install the factory with 7a")
    mine = "---\nname: validate\ndescription: my own\n---\nMy own steps.\n"
    (target / skill).parent.mkdir(parents=True)
    (target / skill).write_text(mine, encoding="utf-8")
    commit_all(target, "my own skill")
    code, out, err = install(target, "--upgrade", tools=None, owner=None, starter=newer,
                             checks=True)
    assert code == 1, err
    assert f"conflict {skill}" in out
    assert (target / skill).read_text(encoding="utf-8") == mine
    assert (target / f"{skill}.new").read_text(encoding="utf-8").startswith("---\n")
    assert f"create {config}" in out and (target / config).is_file()
    lines = (target / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".codex/hooks.json" in lines and ".codex/" not in lines
    assert lines[0] == "# mine, above the block" and lines[-1] == "mine.log"
    assert "two parts of the factory want" not in out + err
