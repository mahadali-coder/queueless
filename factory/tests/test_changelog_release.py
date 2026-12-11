"""`make changelog-release VERSION=x.y.z [WHICH=factory]` (issue #120): every entry file goes
under a new version heading, in the order of the file names, and the files are deleted."""
import subprocess
import sys
from pathlib import Path

import pytest

import changelog_check as cc
import changelog_release as cr

ROOT = Path(__file__).resolve().parents[2]
HEAD = "# Changelog\n\nOne line per change.\n\n"
OLD = HEAD + "## Unreleased\n\n## 0.1.0 - 2026-01-05\n\n- First.\n"
DAY = "2026-10-22"


def project(tmp_path: Path, text: str = OLD, entries: dict[str, str] | None = None,
            folder: str = "changelog.d", log: str = "CHANGELOG.md") -> Path:
    (tmp_path / log).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / log).write_text(text, encoding="utf-8")
    (tmp_path / folder).mkdir(parents=True, exist_ok=True)
    (tmp_path / folder / "README.md").write_text("# Entries\n", encoding="utf-8")
    for name, line in (entries or {}).items():
        (tmp_path / folder / name).write_text(line, encoding="utf-8")
    return tmp_path


def release(root: Path, *more: str) -> int:
    return cr.main(["--version", "0.2.0", "--date", DAY, "--root", str(root), *more])


def test_the_entries_go_under_a_new_heading_in_the_order_of_the_file_names(tmp_path):
    root = project(tmp_path, entries={"12-b.md": "- Twelve.\n", "3-a.md": "- Three.\n",
                                      "120-c.md": "- One hundred twenty.\n"})
    assert release(root) == 0
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert text == (HEAD + "## Unreleased\n\n## 0.2.0 - 2026-10-22\n\n- Twelve.\n"
                    "- One hundred twenty.\n- Three.\n\n## 0.1.0 - 2026-01-05\n\n- First.\n")
    assert cc.latest(text) == "0.2.0"
    assert next(iter(cc.sections(text))) == "Unreleased"


def test_the_entry_files_are_deleted_and_the_readme_stays(tmp_path):
    root = project(tmp_path, entries={"1-a.md": "- A.\n", "2-b.md": "- B.\n"})
    assert release(root) == 0
    assert sorted(path.name for path in (root / "changelog.d").iterdir()) == ["README.md"]


def test_old_unreleased_lines_come_first_and_are_moved_too(tmp_path):
    text = OLD.replace("## Unreleased\n", "## Unreleased\n\n- An old line.\n")
    root = project(tmp_path, text, {"1-a.md": "- A.\n"})
    assert release(root) == 0
    after = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert cc.sections(after)["0.2.0"] == "- An old line.\n- A."
    assert cc.sections(after)["Unreleased"] == ""


def test_a_second_run_with_no_files_changes_nothing(tmp_path, capsys):
    root = project(tmp_path, entries={"1-a.md": "- A.\n"})
    assert release(root) == 0
    before = (root / "CHANGELOG.md").read_bytes()
    capsys.readouterr()
    assert cr.main(["--version", "0.3.0", "--date", DAY, "--root", str(root)]) == 0
    assert "nothing to release" in capsys.readouterr().out
    assert (root / "CHANGELOG.md").read_bytes() == before


def test_a_changelog_with_no_released_version_gets_its_first(tmp_path):
    root = project(tmp_path, HEAD + "## Unreleased\n", {"1-a.md": "- A.\n"})
    assert release(root) == 0
    assert (root / "CHANGELOG.md").read_text(encoding="utf-8") == (
        HEAD + "## Unreleased\n\n## 0.2.0 - 2026-10-22\n\n- A.\n")


@pytest.mark.parametrize("version", ["0.1.0", "0.0.9", "v0.2.0", "0.2", "0.2.0.1"])
def test_a_version_that_is_not_new_or_not_x_y_z_is_refused(tmp_path, version, capsys):
    root = project(tmp_path, entries={"1-a.md": "- A.\n"})
    before = (root / "CHANGELOG.md").read_bytes()
    assert cr.main(["--version", version, "--date", DAY, "--root", str(root)]) == 2
    assert version in capsys.readouterr().err
    assert (root / "CHANGELOG.md").read_bytes() == before
    assert (root / "changelog.d" / "1-a.md").is_file()


def test_a_bad_entry_file_stops_the_release_and_nothing_changes(tmp_path, capsys):
    root = project(tmp_path, entries={"1-a.md": "- A.\n", "2-b.md": "no mark\n"})
    before = (root / "CHANGELOG.md").read_bytes()
    assert release(root) == 2
    assert "changelog.d/2-b.md" in capsys.readouterr().err
    assert (root / "CHANGELOG.md").read_bytes() == before
    assert (root / "changelog.d" / "1-a.md").is_file()


def test_which_factory_releases_the_factory_changelog(tmp_path):
    root = project(tmp_path, folder="factory/changelog.d", log="factory/CHANGELOG.md",
                   entries={"9-x.md": "- A factory change.\n"})
    project(tmp_path, entries={"8-p.md": "- A product change.\n"})
    assert release(root, "--which", "factory") == 0
    factory = (root / "factory/CHANGELOG.md").read_text(encoding="utf-8")
    assert cc.sections(factory)["0.2.0"] == "- A factory change."
    assert not (root / "factory/changelog.d/9-x.md").exists()
    assert (root / "changelog.d/8-p.md").is_file()          # the product's stay
    assert "0.2.0" not in (root / "CHANGELOG.md").read_text(encoding="utf-8")


def test_a_missing_changelog_is_refused(tmp_path, capsys):
    (tmp_path / "changelog.d").mkdir()
    assert release(tmp_path) == 2
    assert "CHANGELOG.md" in capsys.readouterr().err


def test_a_missing_entry_folder_is_no_entry(tmp_path):
    (tmp_path / "CHANGELOG.md").write_text(OLD.replace("## Unreleased\n",
                                                       "## Unreleased\n\n- Old.\n"))
    assert release(tmp_path) == 0
    assert cc.latest((tmp_path / "CHANGELOG.md").read_text()) == "0.2.0"


def make(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["make", "-s", "-n", "-C", str(root), *args], capture_output=True,
                          text=True, check=False,
                          env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home())})


def test_the_make_target_passes_the_version_and_which(tmp_path):
    done = make(ROOT, "changelog-release", "VERSION=1.2.3")
    assert done.returncode == 0, done.stderr
    assert "changelog_release.py --version \"$VERSION\" --which \"$WHICH\"" in done.stdout
    real = subprocess.run(["make", "-s", "-C", str(ROOT), "changelog-release"],
                          capture_output=True, text=True, check=False,
                          env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home()),
                               "VERSION": "9.9.9"})
    assert real.returncode == 2 and "VERSION=x.y.z" in real.stderr


def test_the_script_runs_on_its_own(tmp_path):
    root = project(tmp_path, entries={"1-a.md": "- A.\n"})
    done = subprocess.run([sys.executable, str(ROOT / "factory/scripts/changelog_release.py"),
                           "--version", "0.2.0", "--root", str(root)],
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert "## 0.2.0 - " in (root / "CHANGELOG.md").read_text(encoding="utf-8")


def test_an_entry_file_that_is_a_link_stops_the_release(tmp_path, capsys):
    root = project(tmp_path, entries={"1-a.md": "- A.\n"})
    (tmp_path / "elsewhere.md").write_text("- Not ours.\n")
    (root / "changelog.d" / "2-b.md").symlink_to(tmp_path / "elsewhere.md")
    assert release(root) == 2
    assert "changelog.d/2-b.md" in capsys.readouterr().err
    assert (root / "changelog.d" / "1-a.md").is_file()


def test_a_broken_link_entry_stops_the_release(tmp_path, capsys):
    root = project(tmp_path, entries={"1-a.md": "- A.\n"})
    (root / "changelog.d" / "2-b.md").symlink_to(tmp_path / "nowhere.md")
    assert release(root) == 2
    assert "changelog.d/2-b.md" in capsys.readouterr().err


def test_an_entry_that_is_not_utf8_stops_the_release(tmp_path, capsys):
    root = project(tmp_path, entries={"1-a.md": "- A.\n"})
    (root / "changelog.d" / "2-b.md").write_bytes(b"- \xff\xfe\n")
    before = (root / "CHANGELOG.md").read_bytes()
    assert release(root) == 2
    assert "changelog.d/2-b.md" in capsys.readouterr().err
    assert (root / "CHANGELOG.md").read_bytes() == before


def test_a_file_that_cannot_be_deleted_says_git_is_the_undo(tmp_path, capsys, monkeypatch):
    root = project(tmp_path, entries={"1-a.md": "- A.\n"})

    def refuse(self, *args, **kwargs):
        raise PermissionError("no")
    monkeypatch.setattr(Path, "unlink", refuse)
    assert release(root) == 2
    err = capsys.readouterr().err
    assert "changelog.d/1-a.md" in err and "git" in err
