"""The docs about issues and the board (step P2-S53)."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUIDE = "docs/guides/issues-and-board.md"
LINK = "issues-and-board.md"


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def section(text, heading):
    return text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


def test_agents_md_states_the_rule_in_three_lines():
    tasks = section(read("AGENTS.md"), "Tasks")
    assert "issue before any code" in tasks.lower()
    assert "<issue number>-<short name>" in tasks
    assert "Closes #n" in tasks and "Refs #n" in tasks
    assert "Only CI moves cards" in tasks
    assert "agent never" in tasks.lower()
    assert "ready-for-factory" in tasks and LINK in tasks


def test_the_guide_has_the_table_the_setup_and_not_verified():
    text = read(GUIDE)
    for column in ("Backlog", "Ready", "In progress", "Review", "Done"):
        assert f"`{column}`" in text
    for heading in ("The five columns", "Set up the board", "Not verified", "A card is wrong"):
        assert f"\n## {heading}\n" in text
    assert "<!-- status -->" in text and "BOARD_TOKEN" in text


def test_the_pull_request_template_asks_for_closes_or_refs():
    text = read(".github/pull_request_template.md")
    assert "Closes #" in text and "Refs #" in text


def test_the_task_template_names_the_branch_rule():
    text = read(".github/ISSUE_TEMPLATE/task.md")
    assert "<issue number>-<short name>" in text


def test_the_gate_guide_lists_issue_link():
    text = read("docs/guides/the-gate.md")
    assert "\n### The issue link\n" in text
    assert "`issue_link`" in text and LINK in text


def test_tasks_md_no_longer_says_nothing_is_synced():
    text = read("docs/guides/tasks.md")
    assert "Nothing is synced" not in text
    assert "view of the same issues" in text and LINK in text


def test_the_setup_walk_has_all_six_steps_and_never_puts_the_token_on_a_command_line():
    walk = section(read(GUIDE), "Set up the board")
    steps = re.findall(r"^### Step (\d)\b", walk, re.MULTILINE)
    assert steps == ["1", "2", "3", "4", "5", "6"]
    for needle in ("gh auth refresh -s project", "gh auth status",
                   "organizations/<org>/settings/personal-access-tokens",
                   "settings/personal-access-tokens/new", "board-<repo>", "90 days",
                   "Actions: read", "Metadata: read",
                   "gh secret set BOARD_TOKEN --repo <org>/<repo>",
                   "gh secret list", "make board", "BOARD_OWNER", "BOARD_PROJECT",
                   ".factory/config.env", "Backlog", "personal account"):
        assert needle in walk, needle
    # The token never follows the command on the same line.
    for line in (ROOT / GUIDE).read_text(encoding="utf-8").splitlines():
        if "gh secret set" in line:
            assert line.strip().rstrip("`").endswith("<org>/<repo>"), line
        assert not re.search(r"github_pat_|ghp_", line)
        assert "--body" not in line and "BOARD_TOKEN=" not in line


@pytest.mark.starter_only
def test_the_readme_links_the_issues_and_board_guide():
    assert LINK in read("README.md")


def test_code_skeleton_and_installing_link_the_guide():
    for path in ("docs/guides/code-skeleton.md", "docs/guides/installing.md", "AGENTS.md"):
        assert LINK in read(path), path


def test_a_closed_issue_is_moved_by_the_board_workflow():
    guide = read("docs/guides/issues-and-board.md")
    row = next(line for line in guide.splitlines() if line.startswith("| The issue is closed"))
    assert "board workflow" in row and "built-in" not in row
    # Only a personal account's board leans on GitHub's built-in workflows (issue #407).
    personal = guide.split("\n### A personal account instead of an organization\n", 1)[1]
    personal = personal.split("\n## ", 1)[0]
    assert "Item closed" in personal and "built-in" in personal
    for gone in ("built-in", "only a person can do", "Item closed"):
        assert gone not in guide.replace(personal, ""), gone
    assert "not verified" in guide.lower() and "closed and reopened" in guide


def test_the_guide_says_a_lost_run_is_healed_by_the_next_one_and_why():
    guide = read(GUIDE)
    line = next(line for line in guide.splitlines() if "cancelled" in line and "board" in line)
    assert "next" in line and "one waiting run" in line


# Final review.

def test_refs_leaves_the_issue_open_and_closes_closes_it_in_every_doc():
    guide = read(GUIDE)
    assert "`Refs #n`" in guide and "stays where it is" in guide
    assert "Closes" in guide and "Fixes" in guide and "Resolves" in guide
    tasks = section(read("AGENTS.md"), "Tasks")
    assert "Refs #n" in tasks and "left open" in tasks
    template = read(".github/pull_request_template.md")
    assert "left open" in template


def test_the_guide_names_forks_the_cap_the_races_and_the_gaps():
    guide = read(GUIDE)
    assert "fork" in guide and "does nothing" in guide
    assert "first five" in guide
    assert "race" in guide and "share one status comment" in guide
    assert "opened before" in guide and "by hand" in guide
    assert "default branch" in section(guide, "Set up the board")
    status = next(line for line in guide.splitlines() if "<!-- status -->" in line)
    assert "commits" in status and "the branch" not in status
    not_verified = section(guide, "Not verified")
    for words in ("closed and reopened", "GitHub's own runners", "fork", "first pull request"):
        assert words in not_verified, words


def test_the_config_comment_says_anything_but_required_skips_the_step():
    text = read(".factory/config.env")
    assert "Anything but\n# `required` skips the step" in text or \
        "anything but `required` skips the step" in text.lower().replace("\n# ", " ")


def test_every_doc_says_refs_overrides_the_branch_number():
    assert "overrides the branch" in read(GUIDE)
    assert "overrides the branch" in section(read("AGENTS.md"), "Tasks")
    assert "overrides the branch" in read(".github/pull_request_template.md")


# The card moves when the work starts (issue #29, step P2-S56).

def test_the_guide_says_to_start_with_make_start_and_why_the_push_holds_no_token():
    guide = read(GUIDE)
    assert "make start ISSUE=<n> NAME=<short-name>" in guide
    row = next(line for line in guide.splitlines() if line.startswith("| The branch is pushed"))
    assert "`In progress`" in row and "Backlog" in row and "Ready" in row
    part = section(guide, "Who holds the token")
    assert "start.yml" in part and "own copy" in part and "never" in part
    columns = section(guide, "The five columns")
    row = next(line for line in columns.splitlines() if line.startswith("| `In progress`"))
    assert "pushed" in row
    assert "Start #<n>" in read("docs/guides/recording-progress.md")


def test_agents_md_says_to_start_the_work_with_make_start():
    tasks = section(read("AGENTS.md"), "Tasks")
    assert "make start ISSUE=<n> NAME=<short-name>" in tasks
    assert "Start #<n>" in section(read("AGENTS.md"), "Progress")
