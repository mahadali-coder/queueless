"""#323 item 3: the guard's false block of `uv run ... pytest -p no:cacheprovider`, and its
message for git in another worktree. The real blocks next to them stay."""
import os
from pathlib import Path

import pytest

import guard

TEST_IN_A_COPY = "uv run --frozen --project factory pytest -q -p no:cacheprovider --rootdir {d} {d}"


def decide(repo, command, branch="323-x"):
    return guard.decide({"tool": "command", "command": command, "path": ""}, repo, branch, False)


@pytest.mark.parametrize("command", [
    TEST_IN_A_COPY.format(d="/scratch-area/copy"),
    "uv run --frozen --project factory pytest -q -p no:cacheprovider factory/tests",
    "uv run --frozen --project factory pytest --python-files x factory/tests",
    "uv run --frozen --project factory -- pytest -p no:randomly factory/tests",
    "uv --project factory run --frozen pytest -p no:cacheprovider",
])
def test_a_pytest_option_after_the_command_is_not_uvs(repo, command):
    # uv's own options end at the command word; `-p` after `pytest` is pytest's (a plugin).
    assert decide(repo, command) is None, command


@pytest.mark.parametrize("command", [
    "uv add --project factory x",
    "uv sync --project factory",
    "uv lock --upgrade --project factory",
    "uv pip install -p factory/.venv x",
    "uv pip install --python factory/.venv/bin/python x",
    # -p or --upgrade before the command word is uv's: a new interpreter or a changed lock.
    "uv run --frozen --project factory -p 3.11 pytest -q -p no:cacheprovider",
    "uv run --frozen --project factory --python 3.11 pytest -p no:cacheprovider",
    "uv run --frozen --project factory --upgrade pytest -p no:cacheprovider",
    "uv run --frozen --project factory -p3.11 pytest -p no:cacheprovider",
    # An option the guard does not know may take a value: the old reading stays.
    "uv run --project factory --some-new-option pytest -p 3.11 x",
])
def test_uv_changing_the_factory_project_still_blocks(repo, command):
    assert decide(repo, command) == guard.INSTALL_REASON, command


def test_the_guard_interpreter_rule_is_unchanged(repo):
    python = os.path.realpath(guard.sys.executable)
    assert decide(repo, f"uv pip install -p {python} x") is not None


@pytest.mark.parametrize("command, name", [
    ("git -C /scratch-area/other-worktree log", "GIT_LOCATION_REASON"),
    ("git --git-dir=/scratch-area/other/.git log", "GIT_LOCATION_REASON"),
    ("git -C /scratch-area/other-worktree commit -m x", "GIT_LOCATION_REASON"),
    ("cd /scratch-area/other-worktree && git log", "GIT_AWAY_REASON"),
    ("cd /scratch-area/other-worktree && git show HEAD", "GIT_AWAY_REASON"),
])
def test_git_in_another_worktree_stays_blocked_and_says_how_to_look(repo, command, name):
    # Another work tree's config may set a pager or fsmonitor that git runs: still a block.
    reason = decide(repo, command)
    assert reason == getattr(guard, name), command
    assert "git log <branch>" in reason and "git show <branch>:<file>" in reason


@pytest.mark.parametrize("command", [
    "git log other-branch",
    "git show other-branch:README.md",
    "git diff main other-branch",
    "git worktree list",
])
def test_the_way_the_message_names_is_allowed(repo, command):
    assert decide(repo, command) is None, command


def test_the_guide_gives_the_patch_way_next_to_the_switch():
    guide = (Path(__file__).resolve().parents[2] / "docs/guides/ai-tool-setup.md").read_text()
    section = guide.split("## Changing control files", 1)[1].split("\n## ", 1)[0]
    for words in ("patch", "scratchpad", "git apply", "FACTORY_GUARD_CONTROL=allow"):
        assert words in section, words
    assert section.index("git apply") < section.index("FACTORY_GUARD_CONTROL=allow")
