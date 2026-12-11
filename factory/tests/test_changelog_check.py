import pytest

import changelog_check as cc
from gate_helpers import git

BASE = "# Changelog\n\n## Unreleased\n\n- Old line.\n\n## 0.1.0 - 2026-01-05\n\n- First.\n"
WITH_NEW_LINE = BASE.replace("- Old line.", "- Old line.\n- New line.")


def test_a_product_change_with_a_new_line_passes():
    assert cc.problems(["backend/src/app/api/greet.py"], BASE, WITH_NEW_LINE) == []


@pytest.mark.parametrize("path", ["frontend/app/globals.css", "frontend/lib/messages.json",
                                  "frontend/public/logo.svg", "frontend/hooks/useX.ts"])
def test_a_file_of_any_ending_under_a_frontend_folder_needs_a_line(path):
    (problem,) = cc.problems([path], BASE, BASE)
    assert path in problem


def test_a_product_change_without_a_new_line_is_a_problem():
    (problem,) = cc.problems(["frontend/app/page.tsx"], BASE, BASE)
    assert "Unreleased" in problem and "frontend/app/page.tsx" in problem


def test_a_changed_old_line_is_a_new_line():
    new = BASE.replace("- Old line.", "- Old line, said better.")
    assert cc.problems(["frontend/lib/x.ts"], BASE, new) == []


def test_a_line_that_is_not_a_list_item_is_not_a_change():
    new = BASE.replace("- Old line.", "- Old line.\nSome words.")
    assert len(cc.problems(["backend/src/app/main.py"], BASE, new)) == 1


@pytest.mark.parametrize("path", ["backend/tests/test_x.py", "docs/guides/x.md",
                                  "factory/scripts/x.py", "frontend/lib/api/schema.d.ts",
                                  "frontend/tests/x.test.ts", "backend/srcx/a.py"])
def test_a_change_outside_the_product_paths_needs_no_line(path):
    assert cc.problems([path], BASE, BASE) == []


def test_a_released_section_may_not_change():
    (problem,) = cc.problems([], BASE, BASE.replace("- First.", "- First, improved."))
    assert "0.1.0" in problem


def test_a_trailing_space_at_the_end_of_a_line_is_not_a_change():
    assert cc.problems([], BASE, BASE.replace("- First.", "- First.  ")) == []


def test_a_space_inside_a_line_is_a_change():
    assert cc.problems([], BASE, BASE.replace("- First.", "-  First.")) != []


def test_a_removed_released_section_is_a_problem():
    new = BASE.split("## 0.1.0")[0]
    (problem,) = cc.problems([], BASE, new)
    assert "0.1.0" in problem


def test_a_release_moves_the_lines_under_a_new_heading_and_passes():
    new = BASE.replace("## Unreleased\n\n- Old line.",
                       "## Unreleased\n\n## 0.2.0 - 2026-02-01\n\n- Old line.")
    assert cc.problems(["backend/src/app/main.py"], BASE, new) == []


def test_reordered_released_sections_are_a_problem():
    two = BASE + "\n## 0.0.9 - 2025-12-01\n\n- Zero.\n"
    swapped = ("# Changelog\n\n## Unreleased\n\n- Old line.\n\n## 0.0.9 - 2025-12-01\n\n- Zero.\n"
               "\n## 0.1.0 - 2026-01-05\n\n- First.\n")
    assert cc.problems([], two, two) == []
    assert cc.problems([], two, swapped) != []


@pytest.mark.parametrize("heading, word", [
    ("## v0.2.0\n", "v0.2.0"),
    ("## 0.1.0 - 2026-01-05\n", "twice"),
    ("## 0.0.9 - 2026-02-01\n", "order"),
    ("## 0.2.0 - 2026-13-45\n", "0.2.0"),
])
def test_a_wrong_heading_a_repeated_version_and_a_lower_version_are_problems(heading, word):
    new = BASE.replace("## 0.1.0", heading + "\n## 0.1.0", 1)
    if word == "0.2.0":
        new = BASE.replace("## 0.1.0", heading + "\n- Line.\n\n## 0.1.0", 1)
    (problem,) = cc.problems([], BASE, new)
    assert word in problem


def test_a_heading_of_another_level_is_not_a_section():
    assert "Other" in cc.sections(BASE + "\n### Other\n\n- x\n")["0.1.0"]


def test_no_changelog_at_the_base_is_fine_when_the_new_one_has_a_line():
    assert cc.problems(["backend/src/app/main.py"], None, WITH_NEW_LINE) == []
    empty = "# Changelog\n\n## Unreleased\n"
    assert len(cc.problems(["backend/src/app/main.py"], None, empty)) == 1


def test_a_changelog_without_unreleased_is_a_problem():
    (problem,) = cc.problems([], BASE, "# Changelog\n\n## 0.1.0 - 2026-01-05\n\n- First.\n")
    assert "Unreleased" in problem


def test_two_unreleased_headings_are_a_problem():
    with pytest.raises(cc.ChangelogError, match="twice"):
        cc.sections(BASE + "\n## Unreleased\n")


def test_a_broken_changelog_at_the_base_does_not_hide_a_problem_of_the_new_one():
    assert cc.problems([], "no headings at all", "no headings at all") != []
    assert cc.problems([], "no headings at all", BASE) == []


def test_latest():
    assert cc.latest(BASE) == "0.1.0"
    assert cc.latest("# Changelog\n\n## Unreleased\n") is None


def test_section_text_of_one_version():
    assert cc.sections(BASE)["0.1.0"].strip() == "- First."
    assert cc.sections(BASE)["Unreleased"].strip() == "- Old line."


# --- git: the changed files and the old text come from the repository itself ---------------

@pytest.fixture
def work(tmp_path):
    root = tmp_path / "work"
    git(tmp_path, "init", "-q", "-b", "main", "work")
    git(root, "config", "user.email", "dev@example.org")
    git(root, "config", "user.name", "Dev")
    (root / "backend" / "src").mkdir(parents=True)
    (root / "backend" / "src" / "a.py").write_text("a = 1\n")
    (root / "docs.md").write_text("x\n")
    (root / "CHANGELOG.md").write_text(BASE)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Start")
    git(root, "switch", "-q", "-c", "topic")
    return root


def commit(root, message="Change"):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


def test_a_product_file_changed_without_a_line_fails(work, capsys):
    (work / "backend" / "src" / "a.py").write_text("a = 2\n")
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 2
    assert "backend/src/a.py" in capsys.readouterr().err


def test_the_same_change_with_a_line_passes(work):
    (work / "backend" / "src" / "a.py").write_text("a = 2\n")
    (work / "CHANGELOG.md").write_text(WITH_NEW_LINE)
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 0


def test_a_file_outside_the_product_needs_no_line(work):
    (work / "docs.md").write_text("y\n")
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 0


def test_a_deletion_of_a_product_file_needs_a_line(work, capsys):
    (work / "backend" / "src" / "a.py").unlink()
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 2
    assert "backend/src/a.py" in capsys.readouterr().err


def test_a_rename_out_of_the_product_paths_needs_a_line(work, capsys):
    (work / "backend" / "src" / "a.py").rename(work / "a.py")
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 2
    assert "backend/src/a.py" in capsys.readouterr().err


def test_a_rename_into_the_product_paths_needs_a_line(work, capsys):
    (work / "docs.md").rename(work / "backend" / "src" / "docs.md")
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 2
    assert "backend/src/docs.md" in capsys.readouterr().err


def test_the_comparison_starts_at_the_merge_base(work):
    # main moves on with a release. The topic branch must not look like it removed it.
    released = BASE.replace("## Unreleased\n\n- Old line.",
                            "## Unreleased\n\n## 0.2.0 - 2026-02-01\n\n- Old line.")
    git(work, "switch", "-q", "main")
    (work / "CHANGELOG.md").write_text(released)
    commit(work, "Release")
    git(work, "switch", "-q", "topic")
    (work / "docs.md").write_text("y\n")
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 0


def test_a_released_section_edited_on_the_branch_fails(work, capsys):
    (work / "CHANGELOG.md").write_text(BASE.replace("- First.", "- Other."))
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 2
    assert "0.1.0" in capsys.readouterr().err


def test_a_deleted_changelog_is_a_problem(work, capsys):
    (work / "CHANGELOG.md").unlink()
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 2
    assert "CHANGELOG.md" in capsys.readouterr().err


def test_a_new_changelog_with_a_line_passes_when_the_base_has_none(work):
    git(work, "rm", "-q", "--cached", "CHANGELOG.md")
    git(work, "commit", "-q", "-m", "Drop")
    git(work, "branch", "-f", "main", "HEAD")
    (work / "backend" / "src" / "a.py").write_text("a = 2\n")
    (work / "CHANGELOG.md").write_text(WITH_NEW_LINE)
    commit(work)
    assert cc.main(["--base", "main", "--root", str(work)]) == 0


def test_an_unknown_base_fails_with_a_message(work, capsys):
    assert cc.main(["--base", "nowhere", "--root", str(work)]) == 2
    assert "nowhere" in capsys.readouterr().err


def test_a_git_variable_of_another_repository_is_ignored(work, tmp_path, monkeypatch, capsys):
    other = tmp_path / "other"
    git(tmp_path, "init", "-q", "other")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert cc.main(["--base", "main", "--root", str(work)]) == 0


def test_latest_prints_the_version(work, capsys):
    assert cc.main(["--latest", "--root", str(work)]) == 0
    assert capsys.readouterr().out == "0.1.0\n"


def test_latest_without_a_release_exits_2_with_a_message(work, capsys):
    (work / "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased\n\n- x\n")
    assert cc.main(["--latest", "--root", str(work)]) == 2
    assert capsys.readouterr().err == "No released version in CHANGELOG.md.\n"


def test_section_prints_the_text_of_a_version(work, capsys):
    assert cc.main(["--section", "0.1.0", "--root", str(work)]) == 0
    assert capsys.readouterr().out == "- First.\n"


def test_section_of_an_unknown_version_exits_2(work, capsys):
    assert cc.main(["--section", "9.9.9", "--root", str(work)]) == 2
    assert "9.9.9" in capsys.readouterr().err


def test_an_edit_that_is_not_committed_yet_counts(work, capsys):
    (work / "backend" / "src" / "a.py").write_text("a = 2\n")
    assert cc.main(["--base", "main", "--root", str(work)]) == 2
    (work / "CHANGELOG.md").write_text(WITH_NEW_LINE)
    assert cc.main(["--base", "main", "--root", str(work)]) == 0


def test_a_version_before_unreleased_is_a_problem():
    moved = ("# Changelog\n\n## 0.1.0 - 2026-01-05\n\n- First.\n\n## Unreleased\n\n- Old line.\n")
    with pytest.raises(cc.ChangelogError, match="Unreleased must be the first heading"):
        cc.sections(moved)
    (problem,) = cc.problems([], BASE, moved)
    assert "Unreleased must be the first heading" in problem
    with pytest.raises(cc.ChangelogError):
        cc.latest(moved)                      # the release job reads through the same rule


# --- the factory changelog rule (plan 7a, P7-S3) ------------------------------------------------

FACTORY_BASE = "# Factory\n\n## Unreleased\n\n## 0.1.0 - 2026-10-19\n\n- First.\n"
FACTORY_NEW = FACTORY_BASE.replace("## Unreleased\n", "## Unreleased\n\n- A factory change.\n")


@pytest.fixture
def factory_work(work):
    (work / "factory" / "scripts").mkdir(parents=True)
    (work / "factory" / "scripts" / "check.sh").write_text("#!/bin/sh\n")
    (work / "factory" / "CHANGELOG.md").write_text(FACTORY_BASE)
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "Factory")
    git(work, "branch", "-f", "main")
    return work


def test_factory_change_without_an_unreleased_line_fails(factory_work):
    (factory_work / "factory" / "scripts" / "check.sh").write_text("#!/bin/sh\necho x\n")
    commit(factory_work)
    code, text = cc.factory_report(factory_work, "main", "required",
                                   {"factory/scripts/check.sh"})
    assert code == 2
    assert "factory/scripts/check.sh" in text and "factory/CHANGELOG.md" in text


def test_factory_change_with_an_unreleased_line_passes(factory_work):
    (factory_work / "factory" / "scripts" / "check.sh").write_text("#!/bin/sh\necho x\n")
    (factory_work / "factory" / "CHANGELOG.md").write_text(FACTORY_NEW)
    commit(factory_work)
    assert cc.factory_report(factory_work, "main", "required",
                             {"factory/scripts/check.sh"}) == (0, "")


def test_factory_rule_is_off_when_the_setting_is_empty(factory_work):
    (factory_work / "factory" / "scripts" / "check.sh").write_text("#!/bin/sh\necho x\n")
    commit(factory_work)
    assert cc.factory_report(factory_work, "main", "", {"factory/scripts/check.sh"}) == (0, "")


def test_a_change_outside_the_factory_sources_needs_no_factory_line(factory_work):
    (factory_work / "docs.md").write_text("y\n")
    commit(factory_work)
    assert cc.factory_report(factory_work, "main", "required",
                             {"factory/scripts/check.sh"}) == (0, "")


def test_a_released_factory_section_may_not_change(factory_work):
    (factory_work / "factory" / "CHANGELOG.md").write_text(FACTORY_BASE.replace("First", "Other"))
    commit(factory_work)
    code, text = cc.factory_report(factory_work, "main", "required", set())
    assert code == 2 and "0.1.0" in text


@pytest.mark.starter_only
def test_the_starter_turns_the_factory_rule_on_and_the_template_leaves_it_off():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    assert "FACTORY_CHANGELOG_RULE=required" in (root / ".factory/config.env").read_text()
    template = (root / "factory/install-templates/config.env").read_text().splitlines()
    assert "FACTORY_CHANGELOG_RULE=" in template


def test_the_full_gate_runs_the_factory_rule_only_when_it_is_required(monkeypatch, tmp_path):
    import install_repo
    import product_check as pc
    seen = []
    monkeypatch.setattr(cc, "report", lambda *args: (0, ""))
    monkeypatch.setattr(cc, "factory_report", lambda *args: seen.append(args[2]) or (2, "no line"))
    monkeypatch.setattr(install_repo, "sources", lambda root: {"factory/x"})
    monkeypatch.setattr(pc, "file_length", type("F", (), {"report": staticmethod(
        lambda root: (0, ""))}))
    for name in pc.MARKERS["backend"]:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    run = lambda command, cwd: (0, "")   # noqa: E731
    on = {"PRODUCT_PARTS": "backend", "FACTORY_CHANGELOG_RULE": "required"}
    assert pc.run_step("lint", tmp_path, on, tmp_path, "main", run) == (2, "no line")
    off = {"PRODUCT_PARTS": "backend", "FACTORY_CHANGELOG_RULE": ""}
    assert pc.run_step("lint", tmp_path, off, tmp_path, "main", run)[0] == 0
    assert seen == ["required"]
