"""The docs audit after 1.0.0 (issue #260, step P9-S84): one reading order, no private text,
and the task template and prompts in the form `make next` reads."""
import re
from pathlib import Path

import pytest
import queue_rules

from spec_format import parse_spec

ROOT = Path(__file__).resolve().parents[2]
NEW_PAGES = ("accounts-and-costs.md", "what-runs-where.md", "troubleshooting.md")


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def docs():
    return sorted((ROOT / "docs").rglob("*.md"))


def test_no_doc_names_a_spec_or_a_repository_that_is_not_shipped():
    for path in [*docs(), ROOT / "README.md", ROOT / "AGENTS.md"]:
        text = path.read_text(encoding="utf-8").lower()
        assert "spec 05" not in text, path
        assert not re.search(r"\bthe lab\b", text), path


def test_no_guide_names_an_internal_phase_or_plan():
    for path in (ROOT / "docs" / "guides").glob("*.md"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\bPhase \d|\bplan \d+[a-z]\b|\blevel B\b", text), path


def test_the_task_template_has_no_step_line():
    # Issue #333: a project has no step IDs; the starter writes its own `Step:` line.
    text = read(".github/ISSUE_TEMPLATE/task.md")
    assert queue_rules.ANY_STEP_LINE.findall(text) == []


def test_every_guide_is_linked_once_from_the_docs_index():
    index = read("docs/README.md")
    for path in (ROOT / "docs" / "guides").glob("*.md"):
        assert index.count(f"](guides/{path.name})") == 1, path.name


@pytest.mark.starter_only
def test_the_new_pages_exist_and_both_indexes_link_them():
    readme, index = read("README.md"), read("docs/README.md")
    for name in NEW_PAGES:
        assert (ROOT / "docs" / "guides" / name).is_file(), name
        assert f"](guides/{name})" in index, name
        assert f"](docs/guides/{name})" in readme, name
    assert "](docs/README.md)" in readme


@pytest.mark.starter_only
def test_the_readme_has_a_first_change_walk_and_says_no_licence_is_granted():
    readme = read("README.md")
    first = readme.split("\n## Your first change\n", 1)[1].split("\n## ", 1)[0]
    for words in ("make next N=<n>", "make check", "](docs/guides/how-work-flows.md)"):
        assert words in first, words
    # #370: the record rules moved to recording-progress.md
    record = read("docs/guides/recording-progress.md")
    for words in ("make start", "Step:", "progress/steps/", "CHANGELOG_RECORD=on"):
        assert words in record, words
    assert "No licence is granted yet" in readme


def test_the_spec_prompt_shows_the_headings_and_the_forms_the_code_reads():
    spec = read("factory/next/spec-prompt.md")
    for heading in ("## What to build", "## Acceptance points", "## How we know it is done"):
        assert heading in spec, heading
    assert "- [ ]" in spec


def test_the_build_prompt_runs_the_checkers_on_the_task_file():
    build = read("factory/next/build-prompt.md")
    assert "/validate {task_file}" in build


def test_agents_md_has_the_push_rule_as_its_own_bullet_and_no_controller():
    agents = read("AGENTS.md")
    assert re.search(r"^- Never push", agents, re.MULTILINE)
    assert "controller" not in agents


@pytest.mark.starter_only
def test_the_readme_shows_a_project_that_already_exists_how_to_install():
    readme = read("README.md")
    section = readme.split("\n## Other situations\n", 1)[1].split("\n## ", 1)[0]
    for words in ("](docs/guides/installing-into-a-repo.md)", "](docs/guides/upgrade.md)"):
        assert words in section, words
    # #370: the commands are in the guide, not in the README
    guide = read("docs/guides/installing-into-a-repo.md")
    for words in ("factory/install", "--dry-run", "--repo", "uv"):
        assert words in guide, words


def test_the_specs_readme_says_specs_are_current_and_shows_real_points():
    # Issue #347: a spec changes with the code, in the same pull request; the examples are in
    # the form the gate reads.
    text = read("docs/specs/README.md")
    assert "in their own pull request" not in text
    example = "\n".join(line[4:] for line in text.splitlines() if line.startswith("    "))
    spec = parse_spec(example, "docs/specs/README.md")
    assert spec.points and not spec.loose
    assert any(point.manual for point in spec.points)


@pytest.mark.starter_only
def test_the_label_lines_and_the_first_change_name_the_spec_step():
    # Issue #347 fix round 1: every issue gets a spec step, so `ready-for-factory` alone does
    # not start a build; the build waits for `spec-approved`.
    for path in ("docs/guides/how-work-flows.md", "docs/guides/tasks.md", "docs/glossary.md",
                 "docs/guides/issues-and-board.md"):
        for line in read(path).splitlines():
            if "only label a task needs" in line or "Only `ready-for-factory` is needed" in line:
                assert "spec-approved" in line, (path, line)
    first = read("README.md").split("\n## Your first change\n", 1)[1].split("\n## ", 1)[0]
    assert "spec-approved" in first and "I approve the spec on #<n>" in first
    flow = read("docs/guides/how-work-flows.md").split("\n3. ", 1)[1].split("\n4. ", 1)[0]
    assert "spec-approved" in flow
