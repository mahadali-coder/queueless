"""One file per changelog entry and per step (issue #120): two pull requests from one `main`
never edit the same file, so they merge one after the other with no conflict."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

import changelog_check as cc
import install_repo
import progress_check
from install_helpers import ROOT, install, newer_starter, plain_project
from test_install_upgrade import CHECK, add_line, record_of, upgrade

BASE = "# Changelog\n\n## Unreleased\n\n- Old line.\n\n## 0.1.0 - 2026-01-05\n\n- First.\n"
SEEDS = ("changelog.d/README.md", "progress/steps/README.md")


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.org",
         "-c", "commit.gpgsign=false", *args], capture_output=True, text=True, env=env,
        check=False)


def ok(repo: Path, *args: str) -> str:
    done = git(repo, *args)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def main_repo(tmp_path, monkeypatch):
    monkeypatch.delenv("PROGRESS_FILE", raising=False)
    root = tmp_path / "repo"
    root.mkdir()
    ok(root, "init", "-q", "-b", "main")
    write(root / "backend/src/a.py", "a = 1\n")
    write(root / "backend/src/b.py", "b = 1\n")
    write(root / "CHANGELOG.md", BASE)
    write(root / "changelog.d/README.md", "# Changelog entries\n")
    write(root / "factory/CHANGELOG.md", BASE)
    write(root / "factory/changelog.d/README.md", "# Factory changelog entries\n")
    write(root / "progress/step-index.txt", "P1-S1\n")
    write(root / "progress/steps/README.md", "# Steps\n")
    write(root / ".factory/config.env", "STEP_RECORD=on\nCHANGELOG_RECORD=on\n")
    ok(root, "add", "-A")
    ok(root, "commit", "-q", "-m", "Start\n\nStep: P1-S1")
    return root


def branch(root: Path, name: str, issue: int, step: str, product: str) -> None:
    ok(root, "switch", "-q", "-c", name, "main")
    write(root / product, "changed = True\n")
    write(root / f"changelog.d/{issue}-{name}.md", f"- The change of {name}.\n")
    write(root / f"factory/changelog.d/{issue}-{name}.md", f"- The factory side of {name}.\n")
    write(root / f"progress/steps/{step}.md", f"## {step} · {name}\n")
    ok(root, "add", "-A")
    ok(root, "commit", "-q", "-m", f"{name}\n\nStep: {step}")
    assert cc.report(root, "main") == (0, "")
    assert progress_check.main(["--repo", str(root), "--range", "main..HEAD"]) == 0


def test_two_branches_from_one_main_merge_with_no_conflict(main_repo):
    branch(main_repo, "first", 11, "P2-S1", "backend/src/a.py")
    branch(main_repo, "second", 12, "P2-S2", "backend/src/b.py")
    ok(main_repo, "switch", "-q", "main")
    for name in ("first", "second"):
        done = git(main_repo, "merge", "--no-ff", "-q", "-m", f"Merge {name}", name)
        assert done.returncode == 0, done.stdout + done.stderr
        assert "CONFLICT" not in done.stdout + done.stderr
    assert ok(main_repo, "status", "--porcelain") == ""
    assert sorted(path.name for path in (main_repo / "changelog.d").iterdir()) == [
        "11-first.md", "12-second.md", "README.md"]
    assert sorted(path.name for path in (main_repo / "progress/steps").iterdir()) == [
        "P2-S1.md", "P2-S2.md", "README.md"]
    assert progress_check.main(["--repo", str(main_repo), "--range", "HEAD"]) == 0


def test_the_old_way_conflicts_which_is_why_files_are_used(main_repo):
    # The cause the issue names: both branches add a line at the same place.
    for name, line in (("one", "- One.\n"), ("two", "- Two.\n")):
        ok(main_repo, "switch", "-q", "-c", name, "main")
        write(main_repo / "CHANGELOG.md", BASE.replace("- Old line.\n", f"- Old line.\n{line}"))
        ok(main_repo, "commit", "-qam", name)
    ok(main_repo, "switch", "-q", "main")
    ok(main_repo, "merge", "-q", "--no-ff", "-m", "one", "one")
    assert git(main_repo, "merge", "-q", "--no-ff", "-m", "two", "two").returncode != 0


# --- the progress check ----------------------------------------------------------------------

def commit_step(root: Path, step: str) -> None:
    write(root / "file.txt", step)
    ok(root, "add", "-A")
    ok(root, "commit", "-q", "-m", f"work\n\nStep: {step}")


def test_a_step_with_only_its_own_file_passes(main_repo):
    write(main_repo / "progress/steps/P3-S4.md", "")
    commit_step(main_repo, "P3-S4")
    assert progress_check.main(["--repo", str(main_repo), "--range", "HEAD~1..HEAD"]) == 0


def test_a_step_with_no_file_and_no_line_fails_and_names_the_file(main_repo, capsys):
    commit_step(main_repo, "P3-S5")
    assert progress_check.main(["--repo", str(main_repo), "--range", "HEAD~1..HEAD"]) == 2
    assert "progress/steps/P3-S5.md" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["README.md", "P3-S6.txt", "p3-s6.md", "notes/P3-S6.md"])
def test_other_files_in_the_folder_are_not_steps(main_repo, name):
    write(main_repo / "progress/steps" / name, "P3-S6\n")
    commit_step(main_repo, "P3-S6")
    assert progress_check.main(["--repo", str(main_repo), "--range", "HEAD~1..HEAD"]) == 2


def test_the_old_forms_still_pass(main_repo):
    write(main_repo / "progress/step-index.txt", "P1-S1\nP3-S7\n## 2026-10-22 · P3-S8 · x\n")
    commit_step(main_repo, "P3-S7")
    commit_step(main_repo, "P3-S8")
    assert progress_check.main(["--repo", str(main_repo), "--range", "HEAD~2..HEAD"]) == 0


def test_the_folder_alone_is_enough_when_the_list_is_gone(main_repo):
    (main_repo / "progress/step-index.txt").unlink()
    write(main_repo / "progress/steps/P3-S9.md", "")
    commit_step(main_repo, "P3-S9")
    assert progress_check.main(["--repo", str(main_repo), "--range", "HEAD~1..HEAD"]) == 0


# --- the starter itself, its docs and new projects ------------------------------------------

def test_the_starter_has_the_three_folders_with_a_readme():
    for folder in ("changelog.d", "factory/changelog.d", "progress/steps"):
        assert (ROOT / folder / "README.md").is_file(), folder


def test_the_starter_readmes_equal_what_the_installer_seeds():
    for path in SEEDS:
        wanted = next(item for item in install_repo.common_part(ROOT, ROOT, "").files
                      if item.path == path)
        assert wanted.kind == "seed"
        assert wanted.content == (ROOT / path).read_bytes(), path


GUIDES = {
    "AGENTS.md": ("progress/steps/", "holds its progress entry", "changelog.d/"),
    "backend/AGENTS.md": ("changelog.d/",),
    "frontend/AGENTS.md": ("changelog.d/",),
    "factory/install-templates/agents-block.md": ("progress/steps/", "changelog.d/"),
    "factory/install-templates/steps-readme.md": ("progress/PROGRESS.md",),
    "docs/guides/recording-progress.md": ("progress/steps/",),
    "docs/guides/code-skeleton.md": ("progress/steps/", "changelog.d/",
                                     "make changelog-release"),
    "docs/guides/the-gate.md": ("changelog.d/", "progress/steps/"),
    "factory/README.md": ("factory/changelog.d/", "make changelog-release"),
    "progress/PROGRESS.md": ("steps/",),
}
# The old ways that make every pull request edit one shared file.
SHARED = ("Add one line under `Unreleased`", "entry in `progress/PROGRESS.md`",
          "entry in progress/PROGRESS.md", "listed in `progress/step-index.txt`")


@pytest.mark.parametrize("path", sorted(GUIDES))
def test_the_guides_say_to_add_a_file(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    for words in GUIDES[path]:
        assert words in text, (path, words)
    for words in SHARED:
        assert words not in text, (path, words)


def test_the_closing_lines_of_new_project_ask_for_no_step_file():
    import new_project
    text = "\n".join(new_project.next_lines("demo"))
    assert "progress/steps/" not in text      # a project has no step record (issue #333)
    for words in SHARED:
        assert words not in text, words


# --- the installer --------------------------------------------------------------------------

def test_an_install_seeds_the_two_folders(tmp_path):
    target = plain_project(tmp_path)
    code, out, err = install(target)
    assert code == 0, err
    for path in SEEDS:
        assert (target / path).is_file(), path
        assert record_of(target)["files"][path]["kind"] == "seed"
        assert f"seed {path}" in out


def test_an_upgrade_adds_the_folders_and_moves_no_line(tmp_path, monkeypatch):
    real = install_repo.common_part

    def before_120(starter, target_, owner):
        found = real(starter, target_, owner)
        found.files = [item for item in found.files if item.path not in SEEDS]
        return found
    target = plain_project(tmp_path)
    with monkeypatch.context() as patched:
        patched.setattr(install_repo, "common_part", before_120)
        assert install(target)[0] == 0
    assert not (target / "changelog.d").exists() and not (target / "progress/steps").exists()
    write(target / "CHANGELOG.md", BASE)
    write(target / "progress/step-index.txt", "P4-S1\n")    # an older project keeps its list
    kept = {path: (target / path).read_bytes()
            for path in ("CHANGELOG.md", "progress/step-index.txt")}
    newer = newer_starter(tmp_path, record_of(target)["version"], add_line(CHECK))
    code, out, err = upgrade(target, newer)
    assert code == 0, err
    for path in SEEDS:
        assert (target / path).is_file() and f"seed {path}" in out, path
    for path, data in kept.items():
        assert (target / path).read_bytes() == data, path


def test_an_install_and_an_upgrade_keep_a_readme_the_project_already_has(tmp_path):
    target = plain_project(tmp_path)
    write(target / "changelog.d/README.md", "Our own words.\n")
    assert install(target)[0] == 0
    assert (target / "changelog.d/README.md").read_text() == "Our own words.\n"
    newer = newer_starter(tmp_path, record_of(target)["version"], add_line(CHECK))
    code, _, err = upgrade(target, newer)
    assert code == 0, err
    assert (target / "changelog.d/README.md").read_text() == "Our own words.\n"


def test_an_upgrade_names_the_unreleased_factory_entry_files(tmp_path):
    target = plain_project(tmp_path)
    assert install(target)[0] == 0

    def entry(root: Path) -> None:
        write(root / "factory/changelog.d/99-new-thing.md", "- A new thing in the factory.\n")
    newer = newer_starter(tmp_path, record_of(target)["version"], entry)
    code, out, err = upgrade(target, newer)
    assert code == 0, err
    assert "- A new thing in the factory." in out


# --- issue #170: no shared step list at all ---------------------------------------------------

def test_two_branches_merge_with_no_conflict_when_there_is_no_step_list(main_repo):
    (main_repo / "progress/step-index.txt").unlink()
    ok(main_repo, "commit", "-qam", "Drop the list\n\nStep: P1-S1")
    write(main_repo / "progress/steps/P1-S1.md", "")
    ok(main_repo, "add", "-A")
    ok(main_repo, "commit", "-q", "--amend", "--no-edit")
    branch(main_repo, "first", 21, "P2-S1", "backend/src/a.py")
    branch(main_repo, "second", 22, "P2-S2", "backend/src/b.py")
    ok(main_repo, "switch", "-q", "main")
    for name in ("first", "second"):
        done = git(main_repo, "merge", "--no-ff", "-q", "-m", f"Merge {name}", name)
        assert done.returncode == 0, done.stdout + done.stderr
    assert not (main_repo / "progress/step-index.txt").exists()
    assert ok(main_repo, "diff", "--name-only", "HEAD~2", "HEAD").count("progress/") == 2
    assert progress_check.main(["--repo", str(main_repo), "--range", "HEAD"]) == 0


def test_a_fresh_install_has_no_step_list_and_the_check_reads_the_step_files(tmp_path):
    target = plain_project(tmp_path)
    assert install(target)[0] == 0
    assert not (target / "progress/step-index.txt").exists()
    assert "step-index" not in (target / ".factory/config.env").read_text()
    assert "step-index" not in record_of(target)["files"]
    ok(target, "add", "-A")
    ok(target, "commit", "-q", "-m", "Install\n\nStep: P0-S1")
    # An installed project keeps no step record unless it turns STEP_RECORD on.
    assert "STEP_RECORD=off" in (target / ".factory/config.env").read_text()
    assert progress_check.main(["--repo", str(target), "--range", "HEAD"]) == 0
    on = ["--repo", str(target), "--range", "HEAD", "--step-record", "on"]
    assert progress_check.main(on) == 2
    write(target / "progress/steps/P0-S1.md", "")
    ok(target, "add", "-A")
    ok(target, "commit", "-q", "-m", "Record\n\nStep: P0-S1")
    assert progress_check.main(on) == 0


def test_the_installer_template_names_no_step_list():
    for path in ("factory/install-templates/config.env",
                 "factory/install-templates/steps-readme.md",
                 "factory/install-templates/agents-block.md"):
        assert "step-index" not in (ROOT / path).read_text(encoding="utf-8"), path


def test_the_docs_say_how_to_remove_the_old_list():
    text = (ROOT / "docs/guides/recording-progress.md").read_text(encoding="utf-8")
    assert "git rm progress/step-index.txt" in text
