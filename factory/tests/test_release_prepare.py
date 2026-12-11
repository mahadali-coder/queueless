"""`make release VERSION=x.y.z STEP=<step>` (issue #406): every preparation step of the release
guide, in order, on a fixture repository; the refusals change nothing."""
import subprocess
import sys
from pathlib import Path

import pytest

import release_tree
from gate_helpers import git

ROOT = Path(__file__).resolve().parents[2]
DAY = "2026-11-17"
README = "# Starter\n\n## Status\n\nVersion 1.0.9. We use and test it on Linux.\n"
STATUS = "# Status\n\nLast updated: 2026-10-27.\n\nVersion 1.0.9. Used and tested on Linux.\n"
LOG = "# Changelog\n\nOne line per change.\n\n## Unreleased\n\n## 1.0.9 - 2026-11-16\n\n- Old.\n"
GOLDEN = '{\n  "tools": [\n    "codex"\n  ],\n  "version": "1.0.9"\n}\n'


def write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def starter(tmp_path):
    """A starter at release 1.0.9 with one product entry and two factory entries."""
    root = tmp_path / "starter"
    files = {
        "README.md": README, "docs/STATUS.md": STATUS, "factory/VERSION": "1.0.9\n",
        "CHANGELOG.md": LOG, "changelog.d/README.md": "# Entries\n",
        "changelog.d/402-ci-caches.md": "- Caches (issue #402).\n",
        "factory/CHANGELOG.md": LOG.replace("# Changelog", "# Factory layer changelog"),
        "factory/changelog.d/README.md": "# Entries\n",
        "factory/changelog.d/406-release.md": "- One command (issue #406).\n",
        "factory/changelog.d/402-ci-caches.md": "- Caches in CI (issue #402).\n",
        "factory/scripts/a.py": "x = 1\n",
        "factory/tests/golden/install/codex/installed.json.golden": GOLDEN,
        "factory/tests/golden/install/opencode/installed.json.golden": GOLDEN,
        ".factory/config.env": "STEP_RECORD=on\nFACTORY_CHANGELOG_RULE=required\n",
        ".github/workflows/check.yml": "name: check\n",
        "progress/steps/README.md": "# Steps\n",
    }
    for name, text in files.items():
        write(root, name, text)
    git(tmp_path, "init", "-q", "-b", "main", str(root))
    git(root, "config", "user.email", "dev@example.org")
    git(root, "config", "user.name", "Dev")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Start", "-m", "Step: P1-S1")
    git(root, "switch", "-q", "-c", "release-1.0.10")
    return root


def run(root: Path, *args: str) -> tuple[int, str]:
    done = subprocess.run(
        [sys.executable, str(ROOT / "factory/scripts/release_prepare.py"), "--root", str(root),
         "--date", DAY, *args], capture_output=True, text=True, check=False)
    return done.returncode, done.stdout + done.stderr


def head(root: Path) -> str:
    return git(root, "rev-parse", "HEAD").strip()


def test_every_file_is_written_in_two_commits_and_the_record_fits(starter):
    code, text = run(starter, "--version", "1.0.10", "--step", "P9-S170", "--issue", "406")
    assert code == 0, text
    read = lambda name: (starter / name).read_text(encoding="utf-8")  # noqa: E731
    assert "## 1.0.10 - 2026-11-17\n\n- Old.\n" not in read("CHANGELOG.md")
    assert "## Unreleased\n\n## 1.0.10 - 2026-11-17\n\n- Caches (issue #402).\n" \
        in read("CHANGELOG.md")
    assert ("## 1.0.10 - 2026-11-17\n\n- Caches in CI (issue #402).\n"
            "- One command (issue #406).\n") in read("factory/CHANGELOG.md")
    assert sorted(p.name for p in (starter / "factory/changelog.d").iterdir()) == ["README.md"]
    assert read("factory/VERSION") == "1.0.10\n"
    assert "Version 1.0.10. We use and test it on Linux." in read("README.md")
    assert "Version 1.0.10. Used and tested on Linux." in read("docs/STATUS.md")
    for tool in ("codex", "opencode"):
        golden = read(f"factory/tests/golden/install/{tool}/installed.json.golden")
        assert golden == GOLDEN.replace("1.0.9", "1.0.10")
    step = read("progress/steps/P9-S170.md")
    assert step.startswith("## 2026-11-17 · P9-S170 · Release 1.0.10 (#402, #406)\n")
    assert "make release VERSION=1.0.10" in step
    # Two commits, as the guide says: the release, then its record, written last.
    subjects = git(starter, "log", "--format=%s", "main..HEAD").splitlines()
    assert subjects == ["Release 1.0.10: record its control files", "Release 1.0.10"]
    body = git(starter, "log", "-1", "--format=%B", "HEAD~1")
    assert "Refs #406\nStep: P9-S170" in body
    assert git(starter, "show", "--name-only", "--format=", "HEAD").split() == \
        ["factory/RELEASE_TREE"]
    assert release_tree.check_rev(starter, "HEAD")[0] == 0
    assert git(starter, "status", "--porcelain") == ""
    assert "Release 1.0.10" in text and "release.yml" in text      # the next steps


def test_a_step_file_already_written_is_kept(starter):
    write(starter, "progress/steps/P9-S170.md", "## mine\n")
    git(starter, "add", "-A")
    git(starter, "commit", "-q", "-m", "step", "-m", "Step: P9-S170")
    code, text = run(starter, "--version", "1.0.10", "--step", "P9-S170")
    assert code == 0, text
    assert (starter / "progress/steps/P9-S170.md").read_text() == "## mine\n"
    assert "Refs" not in git(starter, "log", "-1", "--format=%B", "HEAD~1")


def test_without_a_step_record_no_step_is_needed_and_no_file_is_written(starter):
    write(starter, ".factory/config.env", "STEP_RECORD=off\nFACTORY_CHANGELOG_RULE=required\n")
    git(starter, "commit", "-qam", "off")
    code, text = run(starter, "--version", "1.0.10")
    assert code == 0, text
    assert not (starter / "progress/steps/P9-S170.md").exists()
    assert "Step:" not in git(starter, "log", "-1", "--format=%B", "HEAD~1")


def test_a_co_author_trailer_ends_both_commits(starter):
    code, text = run(starter, "--version", "1.0.10", "--step", "P9-S170",
                     "--co-author", "Helper <helper@example.org>")
    assert code == 0, text
    for rev in ("HEAD", "HEAD~1"):
        body = git(starter, "log", "-1", "--format=%B", rev).rstrip("\n")
        assert body.endswith("Step: P9-S170\n\nCo-Authored-By: Helper <helper@example.org>")


def refused(root: Path, *args: str) -> str:
    before = head(root), git(root, "status", "--porcelain")
    code, text = run(root, *args)
    assert code == 2, text
    assert (head(root), git(root, "status", "--porcelain")) == before   # nothing changed
    (line,) = text.strip().splitlines()
    assert line.startswith("release: ") and line.endswith("Nothing was changed.")
    return line


@pytest.mark.parametrize("rule", ["", "off"])
def test_a_project_is_refused_it_never_changes_factory_version(starter, rule):
    write(starter, ".factory/config.env", f"STEP_RECORD=on\nFACTORY_CHANGELOG_RULE={rule}\n")
    git(starter, "commit", "-qam", "a project")
    line = refused(starter, "--version", "1.0.10", "--step", "P9-S170")
    assert "make changelog-release" in line


def test_a_dirty_tree_is_refused(starter):
    write(starter, "factory/scripts/a.py", "x = 2\n")
    assert "commit or stash" in refused(starter, "--version", "1.0.10", "--step", "P9-S170")


def test_a_file_not_tracked_is_refused_too(starter):
    write(starter, "notes.txt", "x\n")
    assert "notes.txt" in refused(starter, "--version", "1.0.10", "--step", "P9-S170")


def test_an_existing_tag_is_refused(starter):
    git(starter, "tag", "v1.0.10")
    assert "v1.0.10 exists" in refused(starter, "--version", "1.0.10", "--step", "P9-S170")


def test_a_tag_on_the_remote_is_refused(starter, tmp_path):
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(starter, "remote", "add", "origin", str(remote))
    git(starter, "push", "-q", "origin", "HEAD:refs/tags/v1.0.10")
    assert "v1.0.10 exists on origin" in refused(starter, "--version", "1.0.10",
                                                 "--step", "P9-S170")


@pytest.mark.parametrize("version", ["1.0.9", "1.0.8", "0.9.99"])
def test_a_version_not_above_the_last_is_refused(starter, version):
    line = refused(starter, "--version", version, "--step", "P9-S170")
    assert "is not above the last, 1.0.9" in line


@pytest.mark.parametrize("version", ["1.0", "v1.0.10", "1.0.10-rc1", ""])
def test_a_version_not_x_y_z_is_refused(starter, version):
    assert "x.y.z" in refused(starter, "--version", version, "--step", "P9-S170")


def test_a_step_is_needed_where_the_step_record_is_on(starter):
    assert "STEP=" in refused(starter, "--version", "1.0.10")
    assert "STEP=" in refused(starter, "--version", "1.0.10", "--step", "S170")


def test_a_missing_version_line_is_refused(starter):
    write(starter, "docs/STATUS.md", "# Status\n")
    git(starter, "commit", "-qam", "no line")
    assert "docs/STATUS.md" in refused(starter, "--version", "1.0.10", "--step", "P9-S170")


def test_an_install_golden_with_another_version_is_refused(starter):
    # Never "0 of 2" and a commit anyway: the goldens must say the last version, once each.
    write(starter, "factory/tests/golden/install/opencode/installed.json.golden",
          GOLDEN.replace("1.0.9", "1.0.8"))
    git(starter, "commit", "-qam", "stale golden")
    assert "opencode" in refused(starter, "--version", "1.0.10", "--step", "P9-S170")


def test_nothing_to_release_is_refused(starter):
    for folder in ("changelog.d", "factory/changelog.d"):
        for path in (starter / folder).iterdir():
            if path.name != "README.md":
                path.unlink()
    git(starter, "commit", "-qam", "empty")
    assert "nothing to release" in refused(starter, "--version", "1.0.10", "--step", "P9-S170")


def test_make_release_wants_the_version_on_the_command_line():
    done = subprocess.run(["make", "-s", "-C", str(ROOT), "release"], capture_output=True,
                          text=True, check=False, env={"PATH": "/usr/bin:/bin",
                                                       "VERSION": "9.9.9"})
    assert done.returncode == 2
    assert "make release VERSION=x.y.z" in done.stderr
