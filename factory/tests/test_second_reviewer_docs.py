"""What the guides say about the second reviewer, and that the list of setups is true."""
import datetime
import re
from pathlib import Path

import pytest

import cross_check
import document_review
import reviewers
import second_report
import setups

ROOT = Path(__file__).resolve().parents[2]


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def section(text, heading):
    """The text from this heading to the next heading of the same level."""
    level = heading.split(" ", 1)[0]
    rest = text.split(f"\n{heading}\n", 1)[1]
    return re.split(rf"\n{level} ", rest, maxsplit=1)[0]


def test_every_setup_that_says_it_reviews_has_its_driver_with_a_read_only_mode():
    listed = setups.load(ROOT)
    can = [key for key, setup in listed.items() if setup.reviews]
    assert can == ["claude-code", "qwen-code", "claude-code-local", "codex"]
    for key in can:
        path = ROOT / "factory" / "ai-tools" / reviewers.FILES[listed[key].needs]
        text = path.read_text(encoding="utf-8")
        assert "def reviewer(setup" in text, key
        assert "READ_ONLY" in text, key


def test_the_checkers_guide_has_the_second_reviewer_with_its_settings_and_commands():
    part = section(read("docs", "guides", "checkers.md"), "## A second reviewer")
    for words in ("make cross-check", "make cross-check FILE=<path>", "SECOND_REVIEWER=codex",
                  "SECOND_REVIEWER_MODEL", "SECOND_REVIEWER_SECONDS", "CODE_MAY_LEAVE=no",
                  "only when a person asks", "Advice only", "clean copy of the repository",
                  ".factory/reports/<task>-validate.md",
                  ".factory/reports/<document name>-review.md", "codex login"):
        assert words in part, words
    for line in (reviewers.DIFFERENT, reviewers.OTHER_MODEL, reviewers.SAME_MODEL,
                 second_report.FRIENDLY, document_review.ONE_REVIEWER):
        assert line in part, line


def test_the_guide_names_every_setup_that_can_review_and_no_other():
    part = section(read("docs", "guides", "checkers.md"), "## A second reviewer")
    row = next(line for line in part.splitlines() if line.startswith("The setups that can"))
    listed = setups.load(ROOT)
    assert re.findall(r"`([a-z-]+)`", row) == cross_check.can_review(listed)


def test_the_guide_says_what_the_exit_codes_are_and_what_make_does_to_them():
    part = section(read("docs", "guides", "checkers.md"), "## A second reviewer")
    table = [line for line in part.splitlines() if re.match(r"\| [012] \|", line)]
    assert len(table) == 3 and "whatever the verdicts" in table[0]
    assert "`make` itself ends with 2 for both 1 and 2" in part
    assert "factory/scripts/cross_check.py" in part       # how to see the real code


def test_the_guide_says_what_is_not_verified_about_the_second_reviewer():
    part = section(read("docs", "guides", "checkers.md"), "## A second reviewer")
    limits = section(part + "\n### end\n", "### Limits")
    assert limits.count("ot verified") >= 3
    for words in ("only the files git tracks", "any tracked file", "not a wall", "No winner",
                  "no scorecard", "Two local model families"):
        assert words in limits, words


def test_the_document_review_is_explained_with_its_six_questions():
    part = section(read("docs", "guides", "checkers.md"), "## A second reviewer")
    document = section(part + "\n### end\n", "### Reviewing a document")
    for question in ("Gaps", "Contradictions", "Unclear wording", "Not testable", "Scope",
                     "Trace"):
        assert f"| {question} |" in document, question
    assert "secret scan" in document and "never changed" in document
    assert "no spec found" in document


def test_the_scorecard_of_a_reviewer_is_explained():
    guide = read("docs", "guides", "checkers.md")
    part = section(guide, "### The same cases through a second reviewer")
    for words in ("make eval-checkers REVIEWER=codex", "EVAL_ARGS=--yes", "[y/n, Enter = n]",
                  "scorecard-<setup key>.json", "72", "not known before the run"):
        assert words in part, words


def test_the_setup_guide_lists_seven_setups_and_says_what_codex_does():
    guide = read("docs", "guides", "choosing-a-setup.md")
    assert "## The seven setups" in guide and "## The six setups" not in guide
    row = next(line for line in guide.splitlines() if line.startswith("| `codex` |"))
    assert "second reviewer" in row and "No, it goes to the model's host" in row
    assert "outside the session" in row       # plan 7b, Task 2: its checkers, by another setup
    assert "Can be the second reviewer" in guide
    assert "docs/guides/checkers.md" in guide or "`checkers.md`" in guide
    assert "reviewing or cross-checking with a local setup, are not verified" in guide


@pytest.mark.starter_only
def test_the_readme_points_to_it():
    assert "docs/guides/checkers.md" in read("README.md")
    assert "make cross-check" in read("docs", "README.md")   # the short README links the index


def test_the_other_pages_point_to_it():
    tools = read("docs", "guides", "ai-tool-setup.md")
    assert "seven setups" in tools and "A reviewer driver" in tools
    assert "| `codex` | Nothing." in read("docs", "guides", "installing.md")
    for folder in ("codex", "claude-code", "qwen-code"):
        text = read("factory", "ai-tools", folder, "README.md")
        assert "make cross-check" in text, folder
        assert "clean copy of the repository" in text, folder


def test_the_guide_says_what_a_stopped_review_looks_like_and_how_two_findings_are_paired():
    part = section(read("docs", "guides", "checkers.md"), "## A second reviewer")
    assert second_report.NOT_FINISHED.split(":")[0] in part         # the words of the report
    for words in ("Ctrl-C", "how many checkers answered", "A leading `a/` or `b/`",
                  "`a/src/x.py` and `src/x.py` are the same file", "a real folder named `a`"):
        assert words in part, words
    json_part = section(read("docs", "guides", "checkers.md"), "## The answer format")
    assert "more than one JSON object with a verdict" in json_part


def test_the_installing_guide_says_what_to_do_when_pnpm_cannot_install_node():
    text = read("docs", "guides", "installing.md")
    for words in ("ERR_PNPM_CANNOT_MANAGE_NODE", "was not installed by `make setup`",
                  "Install Node.js 26 yourself"):
        assert words in text, words


def test_the_status_page_says_what_was_built_and_what_was_not_run():
    status = read("docs", "STATUS.md")
    row11 = next(line for line in status.splitlines() if line.startswith("| 11 |"))
    assert "`make cross-check`" in row11 and "| Beta |" in row11
    assert "run for real once" in row11 and "no real review was run" not in row11
    row20 = next(line for line in status.splitlines() if line.startswith("| 20 |"))
    assert "Seven setups" in row20 and "`codex`" in row20 and "`opencode-frontier`" in row20
    match = re.search(r"^Last updated: (\d{4}-\d{2}-\d{2})\.$", status, re.MULTILINE)
    assert match, "the status page needs a line like: Last updated: YYYY-MM-DD."
    datetime.date.fromisoformat(match.group(1))      # a real date, not only the right form


def test_no_guide_names_a_private_thing_or_promises_a_gate():
    # The gateway's product name may be named: the factory brings that gateway. An address
    # may not, except one on this machine.
    for name in ("checkers.md", "choosing-a-setup.md", "local-models.md"):
        text = read("docs", "guides", name)
        assert "marker-" not in text, name
        for host in re.findall(r"https?://([^/:\s`'\"<>)]+)", text):
            assert host in ("127.0.0.1", "localhost"), (name, host)
    part = section(read("docs", "guides", "checkers.md"), "## A second reviewer")
    assert "never part of `make check`" in part and "No CI job" in part
