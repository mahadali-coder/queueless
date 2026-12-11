"""One file per changelog entry (issue #120): `changelog.d/<issue>-<short-name>.md` for the
product, `factory/changelog.d/<issue>-<short-name>.md` for the factory layer. A new line under
`Unreleased` still counts, so existing repositories keep working."""
import pytest

import changelog_check as cc
from gate_helpers import git

BASE = "# Changelog\n\n## Unreleased\n\n- Old line.\n\n## 0.1.0 - 2026-01-05\n\n- First.\n"
WITH_NEW_LINE = BASE.replace("- Old line.", "- Old line.\n- New line.")
PRODUCT = ["backend/src/app/api/greet.py"]


def test_a_product_change_with_a_new_entry_file_passes():
    entries = {"changelog.d/12-greet.md": "- The greet route answers.\n"}
    assert cc.problems(PRODUCT, BASE, BASE, entries) == []


def test_a_product_change_with_neither_an_entry_file_nor_a_line_fails():
    (problem,) = cc.problems(PRODUCT, BASE, BASE, {})
    assert "changelog.d/" in problem and "Unreleased" in problem


def test_a_new_unreleased_line_still_counts_without_an_entry_file():
    assert cc.problems(PRODUCT, BASE, WITH_NEW_LINE, {}) == []


@pytest.mark.parametrize("text, word", [
    ("", "empty"),
    ("\n\n", "empty"),
    ("- One.\n- Two.\n", "more than one line"),
    ("- One.\nmore words\n", "more than one line"),
    ("One line without the mark.\n", "does not start with '- '"),
    ("* A star.\n", "does not start with '- '"),
    ("- \n", "followed by text"),
    ("-  \n", "followed by text"),
])
def test_a_bad_entry_file_fails(text, word):
    entries = {"changelog.d/12-greet.md": text}
    found = cc.problems(PRODUCT, BASE, BASE, entries)
    assert any(word in line and "changelog.d/12-greet.md" in line for line in found), found


def test_a_bad_entry_file_fails_even_with_no_product_change():
    found = cc.problems([], BASE, BASE, {"changelog.d/12-x.md": "no mark\n"})
    assert len(found) == 1 and "changelog.d/12-x.md" in found[0]


def test_a_released_section_still_may_not_change_with_an_entry_file():
    entries = {"changelog.d/12-greet.md": "- The greet route.\n"}
    found = cc.problems(PRODUCT, BASE, BASE.replace("- First.", "- Other."), entries)
    assert len(found) == 1 and "0.1.0" in found[0]


@pytest.mark.parametrize("path, entry", [
    ("changelog.d/12-greet.md", True),
    ("changelog.d/README.md", False),
    ("changelog.d/.gitkeep", False),
    ("changelog.d/notes.txt", False),
    ("changelog.d/deep/12-x.md", False),
    ("factory/changelog.d/12-x.md", False),
    ("other/changelog.d/12-x.md", False),
])
def test_which_paths_are_product_entry_files(path, entry):
    assert cc.is_entry(path, cc.ENTRY_DIR) is entry


def test_which_paths_are_factory_entry_files():
    assert cc.is_entry("factory/changelog.d/12-x.md", cc.FACTORY_ENTRY_DIR)
    assert not cc.is_entry("changelog.d/12-x.md", cc.FACTORY_ENTRY_DIR)
    assert not cc.is_entry("factory/changelog.d/README.md", cc.FACTORY_ENTRY_DIR)


# --- the factory layer -----------------------------------------------------------------------

FACTORY_BASE = "# Factory\n\n## Unreleased\n\n## 0.1.0 - 2026-10-19\n\n- First.\n"
SOURCES = {"factory/scripts/check.sh"}


def test_a_factory_change_with_a_factory_entry_file_passes():
    entries = {"factory/changelog.d/12-check.md": "- The gate says more.\n"}
    assert cc.factory_problems(list(SOURCES), SOURCES, FACTORY_BASE, FACTORY_BASE,
                               entries) == []


def test_a_factory_change_with_no_entry_file_and_no_line_fails():
    (problem,) = cc.factory_problems(list(SOURCES), SOURCES, FACTORY_BASE, FACTORY_BASE, {})
    assert "factory/changelog.d/" in problem


def test_a_bad_factory_entry_file_fails():
    entries = {"factory/changelog.d/12-check.md": "- One.\n- Two.\n"}
    found = cc.factory_problems(list(SOURCES), SOURCES, FACTORY_BASE, FACTORY_BASE, entries)
    assert any("more than one line" in line for line in found), found


# --- git: the entry files come from the change itself -------------------------------------

@pytest.fixture
def work(tmp_path):
    root = tmp_path / "work"
    git(tmp_path, "init", "-q", "-b", "main", "work")
    git(root, "config", "user.email", "dev@example.org")
    git(root, "config", "user.name", "Dev")
    (root / "backend" / "src").mkdir(parents=True)
    (root / "backend" / "src" / "a.py").write_text("a = 1\n")
    (root / "changelog.d").mkdir()
    (root / "changelog.d" / "README.md").write_text("# Changelog entries\n\nOne file.\n")
    (root / "CHANGELOG.md").write_text(BASE)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Start")
    git(root, "switch", "-q", "-c", "topic")
    return root


def commit(root, message="Change"):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


def test_a_committed_entry_file_passes_a_product_change(work):
    (work / "backend" / "src" / "a.py").write_text("a = 2\n")
    (work / "changelog.d" / "7-a-two.md").write_text("- a is two now.\n")
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 0


def test_an_entry_file_not_committed_yet_counts(work):
    (work / "backend" / "src" / "a.py").write_text("a = 2\n")
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 2
    (work / "changelog.d" / "7-a-two.md").write_text("- a is two now.\n")   # not git-added
    assert cc.main(["--base", "main", "--root", str(work)]) == 0


def test_a_changed_readme_of_the_folder_is_not_an_entry(work, capsys):
    (work / "backend" / "src" / "a.py").write_text("a = 2\n")
    (work / "changelog.d" / "README.md").write_text("- looks like an entry\n")
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 2
    assert "backend/src/a.py" in capsys.readouterr().err


def test_an_entry_file_of_main_does_not_count_for_the_branch(work, capsys):
    git(work, "switch", "-q", "main")
    (work / "changelog.d" / "1-old.md").write_text("- An old change.\n")
    commit(work, "Old entry")
    git(work, "switch", "-q", "topic")
    git(work, "merge", "-q", "main")
    (work / "backend" / "src" / "a.py").write_text("a = 2\n")
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 2


def test_a_deleted_entry_file_is_not_a_new_entry(work):
    git(work, "switch", "-q", "main")
    (work / "changelog.d" / "1-old.md").write_text("- An old change.\n")
    commit(work, "Old entry")
    git(work, "switch", "-q", "topic")
    git(work, "merge", "-q", "main")
    git(work, "branch", "-f", "main", "HEAD")
    (work / "changelog.d" / "1-old.md").unlink()
    (work / "backend" / "src" / "a.py").write_text("a = 2\n")
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 2


def test_a_bad_committed_entry_file_fails(work, capsys):
    (work / "changelog.d" / "7-bad.md").write_text("no mark\n")
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 2
    assert "changelog.d/7-bad.md" in capsys.readouterr().err


def test_the_factory_rule_reads_the_factory_entry_files(work):
    (work / "factory" / "scripts").mkdir(parents=True)
    (work / "factory" / "scripts" / "check.sh").write_text("#!/bin/sh\n")
    (work / "factory" / "changelog.d").mkdir()
    (work / "factory" / "changelog.d" / "README.md").write_text("# Entries\n")
    (work / "factory" / "CHANGELOG.md").write_text(FACTORY_BASE)
    commit(work, "Factory")
    git(work, "branch", "-f", "main", "HEAD")
    (work / "factory" / "scripts" / "check.sh").write_text("#!/bin/sh\necho x\n")
    commit(work)
    assert cc.factory_report(work, "main", "required", SOURCES)[0] == 2
    (work / "factory" / "changelog.d" / "9-echo.md").write_text("- The gate echoes x.\n")
    commit(work)
    assert cc.factory_report(work, "main", "required", SOURCES) == (0, "")


# --- fix round 1: names, links, and only added entries count ----------------------------

@pytest.mark.parametrize("name", ["whatever.md", "12_greet.md", "12-Greet.md", "0-greet.md",
                                  "12-.md", "12-greet-.md", "greet-12.md", "12--greet.md"])
def test_an_entry_file_with_a_name_out_of_form_fails(name):
    found = cc.problems(PRODUCT, BASE, BASE, {f"changelog.d/{name}": "- A change.\n"})
    assert any(name in line and "<issue>-<short-name>.md" in line for line in found), found


@pytest.mark.parametrize("name", ["12-greet.md", "120-one-file-per-change.md", "7-a2b.md"])
def test_an_entry_file_with_a_name_in_form_passes(name):
    assert cc.problems(PRODUCT, BASE, BASE, {f"changelog.d/{name}": "- A change.\n"}) == []


RELEASED = BASE.replace("## Unreleased\n\n- Old line.\n",
                        "## Unreleased\n\n## 0.2.0 - 2026-02-01\n\n- Old line.\n- Gone.\n")


def test_a_deleted_unreleased_entry_fails():
    found = cc.problems([], BASE, BASE, {}, {"changelog.d/3-gone.md": "- Gone.\n"})
    assert len(found) == 1 and "changelog.d/3-gone.md" in found[0] and "release" in found[0]


def test_a_deleted_entry_moved_under_a_new_version_is_a_release_and_passes():
    assert cc.problems([], BASE, RELEASED, {}, {"changelog.d/3-gone.md": "- Gone.\n"}) == []


def test_a_deleted_entry_not_under_the_new_version_fails():
    found = cc.problems([], BASE, RELEASED, {}, {"changelog.d/3-other.md": "- Other.\n"})
    assert len(found) == 1 and "changelog.d/3-other.md" in found[0]


@pytest.fixture
def with_entry(work):
    git(work, "switch", "-q", "main")
    (work / "changelog.d" / "1-old.md").write_text("- An old change.\n")
    commit(work, "Old entry")
    git(work, "switch", "-q", "topic")
    git(work, "merge", "-q", "main")
    return work


def test_an_edited_entry_of_another_change_is_not_a_new_entry(with_entry, capsys):
    (with_entry / "backend" / "src" / "a.py").write_text("a = 2\n")
    (with_entry / "changelog.d" / "1-old.md").write_text("- An old change, now mine.\n")
    commit(with_entry)
    assert cc.main(["--base", "main", "--root", str(with_entry)]) == 2
    assert "backend/src/a.py" in capsys.readouterr().err


def test_a_renamed_entry_of_another_change_fails(with_entry, capsys):
    (with_entry / "backend" / "src" / "a.py").write_text("a = 2\n")
    (with_entry / "changelog.d" / "1-old.md").rename(with_entry / "changelog.d" / "7-mine.md")
    commit(with_entry)
    assert cc.main(["--base", "main", "--root", str(with_entry)]) == 2
    assert "changelog.d/1-old.md" in capsys.readouterr().err


def test_a_deleted_entry_of_another_change_fails_even_with_an_own_entry(with_entry, capsys):
    (with_entry / "changelog.d" / "1-old.md").unlink()
    (with_entry / "changelog.d" / "7-mine.md").write_text("- Mine.\n")
    commit(with_entry)
    assert cc.main(["--base", "main", "--root", str(with_entry)]) == 2
    assert "changelog.d/1-old.md" in capsys.readouterr().err


def test_a_release_on_the_branch_passes(with_entry):
    import changelog_release
    assert changelog_release.main(["--version", "0.2.0", "--date", "2026-10-22",
                                   "--root", str(with_entry)]) == 0
    commit(with_entry, "Release")
    assert cc.main(["--base", "main", "--root", str(with_entry)]) == 0


def test_an_entry_file_that_is_a_link_fails(work, tmp_path, capsys):
    (tmp_path / "elsewhere.md").write_text("- Not ours.\n")
    (work / "backend" / "src" / "a.py").write_text("a = 2\n")
    (work / "changelog.d" / "7-link.md").symlink_to(tmp_path / "elsewhere.md")
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 2
    assert "changelog.d/7-link.md is a link" in capsys.readouterr().err


# --- fix round 2 (N-1): an edited entry is still checked, though it is not a new entry -----

def test_an_edited_entry_made_invalid_fails(with_entry, capsys):
    (with_entry / "changelog.d" / "7-mine.md").write_text("- Mine.\n")
    (with_entry / "changelog.d" / "1-old.md").write_text("two lines\nwith no mark\n")
    commit(with_entry)
    assert cc.main(["--base", "main", "--root", str(with_entry)]) == 2
    assert "changelog.d/1-old.md" in capsys.readouterr().err


def test_an_entry_replaced_by_a_link_fails(with_entry, tmp_path, capsys):
    (tmp_path / "elsewhere.md").write_text("- Not ours.\n")
    (with_entry / "changelog.d" / "1-old.md").unlink()
    (with_entry / "changelog.d" / "1-old.md").symlink_to(tmp_path / "elsewhere.md")
    commit(with_entry)
    assert cc.main(["--base", "main", "--root", str(with_entry)]) == 2
    assert "changelog.d/1-old.md is a link" in capsys.readouterr().err


def test_an_edited_entry_that_stays_valid_passes(with_entry):
    (with_entry / "changelog.d" / "1-old.md").write_text("- An old change, said better.\n")
    commit(with_entry)
    assert cc.main(["--base", "main", "--root", str(with_entry)]) == 0
