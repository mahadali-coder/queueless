from pathlib import Path

from make_helpers import makefile_text

ROOT = Path(__file__).resolve().parents[2]


def test_issue_template_asks_for_acceptance_points_and_a_spec():
    text = (ROOT / ".github" / "ISSUE_TEMPLATE" / "task.md").read_text()
    assert text.startswith("---\nname: Task\n")
    for heading in ("## What to build", "## Acceptance points", "## Spec"):
        assert heading in text


def test_pull_request_template_asks_for_the_issue_and_checks_and_no_step():
    text = (ROOT / ".github" / "pull_request_template.md").read_text()
    for part in ("Closes #", "## Checks", "## Proof"):
        assert part in text
    # The issue number is the link on a project (issue #333); the starter adds its own line.
    assert "Step:" not in text


def test_data_rules_name_the_classes_and_the_never_list():
    text = (ROOT / "docs" / "guides" / "data-rules.md").read_text()
    for part in ("| Public |", "| Internal |", "| Secret |", "| Personal |",
                 "## Never in a log", "## What may be sent to a model provider"):
        assert part in text


def test_pull_request_template_names_only_make_targets_that_exist():
    import re
    template = (ROOT / ".github" / "pull_request_template.md").read_text()
    makefile = makefile_text()
    named = re.findall(r"`make ([a-z-]+)`", template)
    assert named, "the template should name the checks to run"
    for target in named:
        assert re.search(rf"^{target}:", makefile, re.M), f"make {target} does not exist"


def test_the_ai_tool_folder_is_a_control_folder_everywhere():
    import guard
    assert ".claude" in guard.CONTROL_DIRS
    assert "/.claude/" in (ROOT / "CODEOWNERS").read_text()
    assert "`.claude/`" in (ROOT / "AGENTS.md").read_text()
    assert ".claude/settings.local.json" in (ROOT / ".gitignore").read_text()


def test_the_adapter_folder_exists_and_tests_can_import_from_it():
    import sys
    folder = ROOT / "factory" / "ai-tools" / "claude-code"
    assert (folder / "README.md").is_file()
    assert str(folder) in sys.path


# lessons from a seminar on agents and large code bases (step P4-S0b)

def test_issue_template_asks_how_we_know_it_is_done_and_leaves_the_kind_to_the_label():
    text = (ROOT / ".github" / "ISSUE_TEMPLATE" / "task.md").read_text()
    assert "## How we know it is done" in text
    # Issue #333: the kind of work is a label only; no Step section either.
    assert "## Kind of work" not in text and "## Step" not in text
    # A Step line only for a repository that keeps a step record (the starter).
    steps = [line for line in text.splitlines() if "Step:" in line]
    assert steps == [line for line in steps if line.startswith("Only where `STEP_RECORD=on`")]
    assert "labels: the agent suggests; a person approves with ready-for-factory" in text
    order = [text.index(h) for h in ("## Acceptance points", "## How we know it is done",
                                     "## Notes")]
    assert order == sorted(order)


def test_the_tasks_guide_explains_both_new_parts_of_the_template():
    guide = (ROOT / "docs" / "guides" / "tasks.md").read_text()
    for part in ("How we know it is done", "`routine`", "`judgment`", "never sets"):
        assert part in guide, part


def test_data_rules_say_what_protects_data_at_a_model_provider():
    text = (ROOT / "docs" / "guides" / "data-rules.md").read_text()
    assert "protected by the provider's terms only" in text
    assert "Nothing technical stops" in text


def test_the_rules_for_agents_hold_a_map_of_every_top_folder():
    import subprocess
    text = (ROOT / "AGENTS.md").read_text()
    assert "## Map" in text
    part = text.split("## Map", 1)[1].split("\n## ", 1)[0]
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True,
                             text=True, check=True).stdout.splitlines()
    folders = sorted({name.split("/", 1)[0] for name in tracked if "/" in name})
    assert folders, "no tracked folder found"
    for folder in folders:
        assert f"`{folder}/`" in part, f"the map does not name {folder}/"


def test_status_says_the_starter_is_mostly_proven_on_a_small_code_base():
    text = (ROOT / "docs" / "STATUS.md").read_text()
    for part in ("small code base", "tried once", "CI stages proven with no parts only"):
        assert part in text, part


# --- plan 7d, Task 6: folder rules and starting points -------------------------------------------

FOLDER_RULE = ("Before you change a file, read the AGENTS.md of its folder and of each folder "
               "above it, if there is one.")


def test_folder_rule_line():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    part = text.split("\n## Folder rules\n", 1)[1].split("\n## ", 1)[0]
    lines = [line for line in part.splitlines() if line.strip()]
    assert lines[0] == FOLDER_RULE


def test_agents_file_under_150_lines():
    assert len((ROOT / "AGENTS.md").read_text(encoding="utf-8").splitlines()) < 150


def test_task_template_has_starting_points():
    text = (ROOT / ".github" / "ISSUE_TEMPLATE" / "task.md").read_text(encoding="utf-8")
    assert ("## Starting points\n\nThe folders or files to read first. Needed when the repository "
            "is over the size limit of make readiness; a short list, not the whole tree.\n") in text
    headings = [line for line in text.splitlines() if line.startswith("## ")]
    assert headings[headings.index("## Acceptance points") + 1] == "## Starting points"
    guide = (ROOT / "docs" / "guides" / "tasks.md").read_text(encoding="utf-8")
    assert "starting points" in guide.lower()
