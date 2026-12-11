"""The docs of ./factory-setup say what the code does, and the first step ID reads the same
everywhere."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "factory"))
sys.path.insert(0, str(ROOT / "factory" / "scripts"))

from setup import main as setup_main  # noqa: E402
from setup import summary  # noqa: E402

import new_project  # noqa: E402


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


@pytest.mark.starter_only  # a project's README is its own (setup writes a short one)
def test_readme_start_here_names_factory_setup():
    text = read("README.md")
    # #370: one way to start, the next commands at the end of set-up, about 75 lines
    here = text.split("## Start here", 1)[1].split("\n## ", 1)[0]
    assert './factory-setup --new "$NAME"' in here  # #374: the name is typed once, in NAME
    assert text.index("accounts-and-costs") < text.index("## Start here")
    assert here.index("./factory-setup") < here.index("first change")
    assert "## Start a real project" not in text and "## Already have a project?" not in text
    assert len(text.splitlines()) <= 85


def test_setup_guide_names_the_paths_and_flags():
    text = read("docs", "guides", "setup.md")
    for name in setup_main.PATHS:
        assert name in text, name
    for flag in ("--new", "--existing", "--update", "--add production", "--ai", "--join",
                 "--renew-board-token", "--verbose"):
        assert flag in text, flag
    assert summary.BACKLOG == "#292" and "#292" in text
    for name in setup_main.PART_NAMES:
        assert name in text, name


def test_setup_guide_lists_the_items_not_set_yet():
    text = read("docs", "guides", "setup.md")
    for word in ("QUEUE_RISKS", "INFRA_COSTS_FILE", "UNIT_TEST_LIMIT_SECONDS",
                 "GATE_LIMIT_MINUTES", "CI_RUNNER", "REPORT_DIR", "LOG_ARCHIVE_DIR",
                 "CHANGELOG.md", "~/.cache/factory-setup/<project>.log", "teammate"):
        assert word in text, word
    for line in summary.summary_lines({}):
        for name in ("QUEUE_RISKS", "INFRA_COSTS_FILE", "REPORT_DIR"):
            if name in line:
                assert name in text


def test_docs_index_lists_setup_first():
    index = read("docs", "README.md")
    start = index.split("## 1. Start", 1)[1]
    first = start.split("1. ", 1)[1].splitlines()[0]
    assert "guides/setup.md" in first
    assert index.count("guides/setup.md") == 1


def test_installing_guide_says_machine_versus_project():
    text = read("docs", "guides", "installing.md")
    assert "`./install.sh` sets up a machine" in text
    assert "`./factory-setup` sets up a project" in text
    board = read("docs", "guides", "issues-and-board.md")
    assert "./factory-setup" in board and "step 4b" in board
    assert "personal account" in board.split("./factory-setup", 1)[1][:600]


def test_a_project_has_no_first_step_id():
    """Issue #333: neither the steps by hand nor ./factory-setup give a project a step ID."""
    by_hand = "\n".join(new_project.next_lines("demo"))
    assert "P1-S1" not in by_hand and "P12-S1" not in by_hand
    assert "<your first step ID>" not in by_hand
    for text in (read("docs", "designs", "factory-setup.md"),
                 read("docs", "guides", "code-skeleton.md"),
                 read("docs", "guides", "setup.md")):
        assert "P12-S1" not in text and "`P1-S1`" not in text


def test_guides_say_new_projects_and_upgrades_start_from_the_latest_release():
    """#403: a new project starts from the latest release, and so does the upgrade path."""
    setup_guide = read("docs", "guides", "setup.md")
    assert "latest release" in setup_guide and "gh release view" in setup_guide
    assert setup_main.FROM_RELEASE.split("{")[0] in setup_guide
    assert "latest release" in read("docs", "guides", "releasing.md")
    assert "latest release" in read("docs", "guides", "upgrade.md")


def test_setup_guide_names_no_removed_question():
    """#404: the questions set-up no longer asks are gone from the guide, and the defaults it
    takes instead are named."""
    text = read("docs", "guides", "setup.md")
    for gone in ("Go on?", "Keep the example module as a reference", "Commit these changes?",
                 "Turn on the spec review in CI?", "[y/N]", "[Y/n]", "stays as the git remote"):
        assert gone not in text, gone
    for default in ("All rights reserved", "git config user.name", "orgs/<org>",
                    "--add runner", "off for now", "[y/n, Enter = y]",
                    "Another name for the repository", "codex login status",
                    "claude auth status"):
        assert default in text, default


def test_an_empty_tag_has_a_troubleshooting_line():
    """#403 review M1: when `gh release view` fails, the clone says `Remote branch  not
    found`; the guide names the cause and the fix."""
    text = read("docs", "guides", "troubleshooting.md")
    assert "Remote branch  not found" in text and "gh auth status" in text


def test_guides_name_the_branch_clean_up():
    """#413: setup.md and the list of GitHub settings name the setting and the local prune."""
    setup_guide = read("docs", "guides", "setup.md")
    settings = read("docs", "guides", "what-runs-where.md")
    for text in (setup_guide, settings):
        assert "delete_branch_on_merge" in text and "git fetch --prune" in text
    assert "--delete-branch-on-merge" in setup_guide
