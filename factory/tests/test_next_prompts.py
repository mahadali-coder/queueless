"""Issue #347: the spec and build prompts of `make next` teach the multi-file spec format."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "factory" / "next" / "spec-prompt.md"
BUILD = ROOT / "factory" / "next" / "build-prompt.md"


def test_prompts_name_the_formats():
    spec = SPEC.read_text()
    build = BUILD.read_text()
    assert "## Spec changes" in spec and "No spec change: <reason>" in spec
    assert "spec: <ID>" in build and "DOCS_PATHS" in build


def test_the_spec_prompt_teaches_the_spec_changes_format():
    spec = SPEC.read_text()
    for words in ("docs/specs/", "### docs/specs/", "(new file)", "whole `## ` section",
                  "the whole file", "next free number", "- [ ] <ID>: <text>",
                  "- [ ] <ID> (manual): <text>", "last"):
        assert words in spec, words


def test_the_build_prompt_copies_the_spec_changes_word_for_word_first():
    build = BUILD.read_text()
    steps = [line for line in build.splitlines() if line[:1].isdigit() or line.startswith("{if")]
    assert "## Spec changes" in steps[1] and "word for word" in steps[1]
    assert "open FAIL" in build and "gh pr create" in build


def test_the_spec_prompt_asks_for_the_design_choices_and_the_options_not_taken():
    # Issue #414: a judgment issue goes through the same spec step; the person reads the
    # choices before adding spec-approved.
    spec = SPEC.read_text()
    assert "design choice" in spec and "options you did not take" in spec


def test_454_the_spec_prompt_posts_a_changed_spec_again_and_never_edits_one():
    text = (Path(__file__).resolve().parents[2] / "factory" / "next" / "spec-prompt.md").read_text(
        encoding="utf-8")
    assert "post it again as a new comment" in text
    assert "Never edit or delete a posted comment" in text
