"""Issue #46: the starter's tests forbade the word eval anywhere in .factory/config.env, with
no reason given, so a product had to rename its own settings. What the rule protects: no
command of the gate runs the eval tools (make eval-checkers, make eval-models, the eval
framework). They are advice only, can cost money and are never part of `make check`.
The rule now reads only the values of the settings, and says why when it fails."""
from pathlib import Path

from gate_helpers import EVAL_RULE_WHY, eval_tools_in_settings

ROOT = Path(__file__).resolve().parents[2]


def test_a_setting_may_have_eval_in_its_name():
    text = "# caps for the evaluation of chats\nCHAT_EVAL_CAP_USD=0.10\nEVAL_CASES=30\n"
    assert eval_tools_in_settings(text) == []


def test_a_setting_whose_value_runs_an_eval_tool_is_found():
    text = ("LINT_CMD=ruff check\n"
            "TEST_CMD=pytest && python factory/scripts/eval_checkers.py\n"
            "# EXTRA_CMD=make eval-models (a comment is not a setting)\n"
            "EXTRA_CMD=evalframework-offline run\n")
    assert eval_tools_in_settings(text) == ["TEST_CMD", "EXTRA_CMD"]


def test_the_reason_names_the_tools_and_allows_the_word_in_a_name():
    for words in ("make eval-checkers", "make eval-models", "advice only", "make check",
                  "may have eval in its name"):
        assert words in EVAL_RULE_WHY, words


def test_this_repositorys_settings_run_no_eval_tool():
    text = (ROOT / ".factory" / "config.env").read_text(encoding="utf-8")
    assert eval_tools_in_settings(text) == [], EVAL_RULE_WHY


def test_the_gate_guide_says_the_rule():
    guide = (ROOT / "docs" / "guides" / "the-gate.md").read_text(encoding="utf-8")
    assert "may have eval in its name" in guide
