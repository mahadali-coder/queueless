import re
from pathlib import Path

import pytest

import compat_scorecard
import setups
from make_helpers import makefile_text
from tools import load_tools

ROOT = Path(__file__).resolve().parents[2]
KEYS = ["claude-code", "qwen-code", "opencode", "claude-code-local", "codex-local", "codex",
        "opencode-frontier"]
FIELDS = {"key", "needs", "tool", "model", "data_stays", "wired", "compat", "family", "reviews"}
FAMILIES = {"claude-code": "anthropic", "qwen-code": "local", "opencode": "local",
            "claude-code-local": "local", "codex-local": "local", "codex": "openai",
            "opencode-frontier": "by-model"}
REVIEWERS = ["claude-code", "qwen-code", "claude-code-local", "codex"]


def test_the_seven_setups_are_listed_with_every_field():
    setups = compat_scorecard.load(ROOT)["setups"]
    assert [setup["key"] for setup in setups] == KEYS
    assert all(set(setup) == FIELDS for setup in setups)
    assert all(setup["data_stays"] in (False, "not-verified") for setup in setups)
    assert [setup["data_stays"] for setup in setups] == [False] + ["not-verified"] * 4 + [False] * 2


def test_each_setup_names_its_model_family_and_whether_it_can_review():
    listed = setups.load(ROOT)
    assert list(listed) == KEYS
    assert {key: setup.family for key, setup in listed.items()} == FAMILIES
    assert [key for key, setup in listed.items() if setup.reviews] == REVIEWERS
    # A setup that keeps code on the team's machines is a local one, and the other way round.
    assert all(setup.local == (setup.data_stays is not False) for setup in listed.values())


def test_the_codex_setup_is_a_reviewer_on_the_persons_own_sign_in_with_a_frontier_smoke_test():
    codex = setups.load(ROOT)["codex"]
    assert (codex.needs, codex.tool, codex.family) == ("codex", "Codex", "openai")
    assert codex.data_stays is False and codex.reviews and not codex.local
    raw = next(setup for setup in compat_scorecard.load(ROOT)["setups"] if setup["key"] == "codex")
    assert raw["compat"] == "codex/cx_frontier_compat.py" and "sign-in" in raw["model"]
    assert "outside the session" in raw["wired"] and "second reviewer" in raw["wired"]


def test_opencode_frontier_is_opencode_on_a_frontier_model_of_the_teams_provider():
    frontier = setups.load(ROOT)["opencode-frontier"]
    assert (frontier.needs, frontier.tool, frontier.family) == ("opencode", "OpenCode", "by-model")
    assert frontier.data_stays is False and not frontier.reviews and not frontier.local
    raw = next(setup for setup in compat_scorecard.load(ROOT)["setups"]
               if setup["key"] == "opencode-frontier")
    assert raw["compat"] == "opencode/oc_frontier_compat.py"
    assert raw["model"] == "frontier model, by the provider the team chooses"


def test_each_setup_names_a_driver_that_exists_and_the_makefile_agrees():
    makefile = makefile_text()
    in_make = dict(re.findall(r"^COMPAT_([a-z-]+) := (\S+)$", makefile, flags=re.MULTILINE))
    tested = [setup for setup in compat_scorecard.load(ROOT)["setups"]
              if setup["compat"] != compat_scorecard.NO_SMOKE_TEST]
    for setup in tested:
        assert (ROOT / "factory" / "ai-tools" / setup["compat"]).is_file()
        assert in_make[setup["key"]] == setup["compat"]
    assert sorted(in_make) == sorted(setup["key"] for setup in tested)
    assert sorted(set(KEYS) - set(in_make)) == []               # every setup has a smoke test


def test_each_way_to_work_names_listed_setups():
    data = compat_scorecard.load(ROOT)
    assert sorted(data["ways"]) == ["frontier", "hybrid", "open-weight"]
    for way in data["ways"].values():
        assert set(way) == {"plans", "builds", "checks"} and set(way.values()) <= set(KEYS)


def test_the_guide_names_every_setup():
    text = (ROOT / "docs" / "guides" / "choosing-a-setup.md").read_text(encoding="utf-8")
    assert all(f"`{key}`" in text for key in KEYS)
    assert "not offered" in text and "local.env" in text


def test_the_guide_states_the_limits_the_real_runs_showed():
    text = (ROOT / "docs" / "guides" / "choosing-a-setup.md").read_text(encoding="utf-8")
    assert "instead of the required JSON" in text
    assert "Codex guards commands and its patch tool" in text
    assert "not verified" in text
    assert "kept by agreement, not enforced" in text


def test_the_qwen_readme_states_the_time_out_unit_and_the_checker_answers():
    text = (ROOT / "factory/ai-tools/qwen-code/README.md").read_text(encoding="utf-8")
    assert "milliseconds" in text and "instead of the required JSON" in text


@pytest.mark.starter_only
def test_the_readme_links_the_guides():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "docs/guides/choosing-a-setup.md" in text


def test_the_guide_and_the_status_row_say_no_more_than_was_seen():
    guide = (ROOT / "docs" / "guides" / "choosing-a-setup.md").read_text(encoding="utf-8")
    assert "dollar" not in guide and "US $" not in guide
    assert "Meant to (not verified)" in guide and "network traffic" in guide
    status = (ROOT / "docs" / "STATUS.md").read_text(encoding="utf-8")
    assert "no pass rate" in status and "prose instead of JSON" in status


def test_the_guide_says_what_the_codex_smoke_test_reads():
    guide = (ROOT / "docs" / "guides" / "choosing-a-setup.md").read_text(encoding="utf-8")
    readme = (ROOT / "factory/ai-tools/codex/README.md").read_text(encoding="utf-8")
    assert "reads neither file" not in guide
    for text in (guide, readme):
        assert "reads your Codex config" in text and "sign-in file is not copied" in text


def test_the_guide_says_how_a_local_smoke_test_runs():
    guide = (ROOT / "docs" / "guides" / "choosing-a-setup.md").read_text(encoding="utf-8")
    assert "approvals off" in guide and "throwaway copy" in guide


def test_every_tool_has_its_line_on_a_guard_or_a_hook_that_cannot_run():
    guide = (ROOT / "docs" / "guides" / "ai-tool-setup.md").read_text(encoding="utf-8")
    assert "A guard that crashes" in guide and "hook script itself cannot start" in guide
    for tool in ("Claude Code", "Qwen Code", "OpenCode", "Codex"):
        assert tool in guide.split("hook script itself cannot start", 1)[1].split("\n", 1)[0]
    for folder in ("qwen-code", "opencode", "codex"):
        readme = (ROOT / "factory/ai-tools" / folder / "README.md").read_text(encoding="utf-8")
        assert "guard that crashes" in readme, folder


def test_each_setup_needs_one_ai_tool_of_the_tool_list():
    listed = {tool.name: tool for tool in load_tools(ROOT / "factory" / "tools.yaml")}
    needs = setups.needs(ROOT)
    assert needs == {"claude-code": "claude-code", "qwen-code": "qwen-code",
                     "opencode": "opencode", "claude-code-local": "claude-code",
                     "codex-local": "codex", "codex": "codex",
                     "opencode-frontier": "opencode"}
    assert list(needs) == KEYS and setups.DEFAULT == KEYS[0]
    assert all(listed[name].kind == "ai-tool" for name in needs.values())


SETUP = ("setups:\n  - key: one\n    tool: One\n    model: m\n    data_stays: false\n"
         "    wired: guard\n    compat: one/one.py\n")
REVIEW = "    family: local\n    reviews: false\n"


@pytest.mark.parametrize("line, message", [
    ("", "lacks the field needs"),
    ("    needs: 7\n", "needs must be the name of one tool"),
    ("    needs: ''\n", "needs must be the name of one tool"),
    ("    needs: [a, b]\n", "needs must be the name of one tool"),
])
def test_a_setup_without_a_usable_needs_is_refused_on_load(tmp_path, line, message):
    (tmp_path / "factory" / "ai-tools").mkdir(parents=True)
    (tmp_path / compat_scorecard.FILE).write_text(SETUP + REVIEW + line, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        setups.needs(tmp_path)


@pytest.mark.parametrize("lines, message", [
    ("    reviews: true\n", "lacks the field family"),
    ("    family: local\n", "lacks the field reviews"),
    ("    family: 7\n    reviews: true\n", "family must be one word"),
    ("    family: two words\n    reviews: true\n", "family must be one word"),
    ("    family: ''\n    reviews: true\n", "family must be one word"),
    ("    family: local\n    reviews: yes please\n", "reviews must be true or false"),
    ("    family: local\n    reviews: 1\n", "reviews must be true or false"),
])
def test_a_setup_without_a_usable_family_or_reviews_is_refused_on_load(tmp_path, lines, message):
    (tmp_path / "factory" / "ai-tools").mkdir(parents=True)
    (tmp_path / compat_scorecard.FILE).write_text(SETUP + "    needs: one\n" + lines,
                                                  encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        setups.load(tmp_path)


def test_the_guide_says_what_a_local_smoke_test_does_not_pass_on():
    guide = (ROOT / "docs" / "guides" / "choosing-a-setup.md").read_text(encoding="utf-8")
    line = next(line for line in guide.splitlines() if "no proxy address either" in line)
    assert "Certificate variables" in line and "Not verified" in line
