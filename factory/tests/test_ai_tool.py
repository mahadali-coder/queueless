"""#383: the person's AI tool. One source (ai_tool.chosen), the sign-in words of each tool, and
how `make next` starts it. Nothing here starts a tool."""
from __future__ import annotations

from pathlib import Path

import pytest

import ai_tool
import codex_model
import machine_record
import next_model

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A project with the starter's setups list and tool list, and no local.env, no record."""
    folder = tmp_path / "project"
    (folder / "factory" / "ai-tools").mkdir(parents=True)
    (folder / ".factory").mkdir()
    for name in ("factory/ai-tools/setups.yaml", "factory/tools.yaml"):
        (folder / name).write_text((ROOT / name).read_text())
    return folder


def record(root: Path, *keys: str) -> None:
    machine_record.save(root, machine_record.Record(setups=keys))


def local(root: Path, text: str) -> None:
    (root / ".factory" / "local.env").write_text(text)


def test_the_four_values_and_their_tools():
    assert tuple(ai_tool.TOOLS) == ("claude-code", "codex", "qwen", "opencode")
    assert ai_tool.TOOLS["codex"].program == "codex"
    assert ai_tool.TOOLS["qwen"].name == "qwen-code" and ai_tool.TOOLS["qwen"].program == "qwen"
    assert ai_tool.TOOLS["opencode"].program == "opencode"


def test_no_value_and_no_record_is_claude_code(root):
    assert ai_tool.chosen(root, {}) == "claude-code"


def test_the_record_decides_without_a_value(root):
    record(root, "codex")
    assert ai_tool.chosen(root, {}) == "codex"
    record(root, "codex", "qwen-code")       # the last setup, as ./install.sh takes it
    assert ai_tool.chosen(root, {}) == "qwen"


def test_a_record_with_claude_code_stays_claude_code(root):
    # Review Focus 3: a Claude Code project that added Codex as its second reviewer is unchanged
    record(root, "claude-code", "codex")
    assert ai_tool.chosen(root, {}) == "claude-code"
    record(root, "codex-local", "claude-code-local")
    assert ai_tool.chosen(root, {}) == "claude-code"


def test_local_env_wins_over_the_record(root):
    record(root, "claude-code")
    local(root, "AI_TOOL=codex\n")
    assert ai_tool.chosen(root, {}) == "codex"
    record(root, "codex")
    local(root, "AI_TOOL=claude-code\n")
    assert ai_tool.chosen(root, {}) == "claude-code"


def test_the_file_factory_local_env_names_is_read(root, tmp_path):
    other = tmp_path / "other.env"
    other.write_text("AI_TOOL=opencode\n")
    assert ai_tool.chosen(root, {"FACTORY_LOCAL_ENV": str(other)}) == "opencode"


def test_an_unknown_value_is_an_error_without_the_value(root):
    local(root, "AI_TOOL=cursor-secret\n")
    with pytest.raises(ai_tool.ToolError) as error:
        ai_tool.chosen(root, {})
    assert "cursor-secret" not in str(error.value)
    assert "claude-code, codex, qwen, opencode" in str(error.value)


def test_an_unreadable_record_falls_back_to_claude_code(root):
    (root / machine_record.FILE).write_text("not json")
    assert ai_tool.chosen(root, {}) == "claude-code"


def test_setups_map_to_their_tool(root):
    assert ai_tool.of_setup(root, "codex-local") == "codex"
    assert ai_tool.of_setup(root, "opencode-frontier") == "opencode"
    assert ai_tool.of_setup(root, "qwen-code") == "qwen"
    assert ai_tool.of_setup(root, "claude-code-local") == "claude-code"
    assert ai_tool.of_setup(root, "no-such-setup") is None


def test_install_setup_only_when_the_value_has_no_recorded_setup(root):
    assert ai_tool.install_setup(root, {}) is None
    local(root, "AI_TOOL=codex\n")
    assert ai_tool.install_setup(root, {}) == "codex"
    record(root, "codex-local")
    assert ai_tool.install_setup(root, {}) is None


def test_sign_in_words_of_each_tool():
    claude = ai_tool.TOOLS["claude-code"]
    # #404: the instruction is a line of its own, before the question
    assert ai_tool.sign_in_line(claude) == (
        "To sign in to Claude Code: in another terminal run claude, then type /login.")
    assert ai_tool.sign_in_question(claude) == "Are you signed in to Claude Code?"
    assert claude.status == ("claude", "auth", "status")
    assert ai_tool.TOOLS["codex"].status == ("codex", "login", "status")
    assert ai_tool.sign_in_later(claude) == ("Sign in before make next: run claude, then type "
                                             "/login.")
    codex = ai_tool.TOOLS["codex"]
    assert "codex login" in ai_tool.sign_in_line(codex)
    assert "Claude" not in (ai_tool.sign_in_line(codex) + ai_tool.sign_in_question(codex)
                            + ai_tool.sign_in_later(codex))
    assert "/auth" in ai_tool.TOOLS["qwen"].sign_in
    assert "opencode auth login" in ai_tool.TOOLS["opencode"].sign_in


def choice(model, named=False, args=None):
    return next_model.Choice(model, args if args is not None else ["--model", model],
                             f"model: {model}", named=named)


def test_claude_code_keeps_the_choice_as_it_is():
    given = choice("opus", args=["--model", "opus", "--effort", "high"])
    args, line, problem = ai_tool.model_args(ai_tool.TOOLS["claude-code"], given, {})
    assert args == ["--model", "opus", "--effort", "high"] and line == "model: opus"
    assert problem is None


EFFORT_HIGH = ["-c", "model_reasoning_effort=high"]


def test_codex_takes_a_model_named_by_next_model():
    # NEXT_MODEL still wins over CODEX_MODEL (#455), and the level is passed too
    args, line, problem = ai_tool.model_args(ai_tool.TOOLS["codex"], choice("gpt-9", True),
                                             {"CODEX_MODEL": "gpt-6.1-sol"})
    assert args == ["-m", "gpt-9", *EFFORT_HIGH] and problem is None
    assert line == "model: gpt-9, reasoning high"


@pytest.mark.parametrize("model", ["opus", "sonnet", "claude-opus-5-5", "", "haiku"])
def test_a_claude_model_or_a_routed_one_gives_codex_its_own_default(model):
    # #455: no CODEX_MODEL: Codex's own model, at reasoning high
    args, line, problem = ai_tool.model_args(ai_tool.TOOLS["codex"], choice(model, True), {})
    assert args == EFFORT_HIGH and problem is None
    assert line == "model: your Codex default, reasoning high"


def test_codex_takes_codex_model_and_codex_effort():
    local = {"CODEX_MODEL": "gpt-6.1-sol", "CODEX_EFFORT": "xhigh"}
    args, line, problem = ai_tool.model_args(ai_tool.TOOLS["codex"], choice("opus"), local)
    assert args == ["-m", "gpt-6.1-sol", "-c", "model_reasoning_effort=xhigh"]
    assert problem is None
    assert line == ("model: gpt-6.1-sol, reasoning xhigh (CODEX_MODEL, CODEX_EFFORT in "
                    ".factory/local.env)")


def test_codex_with_codex_model_empty_takes_its_default_at_the_saved_level():
    local = {"CODEX_MODEL": "", "CODEX_EFFORT": "low"}
    args, line, _ = ai_tool.model_args(ai_tool.TOOLS["codex"], choice("opus"), local)
    assert args == ["-c", "model_reasoning_effort=low"]
    assert line == "model: your Codex default, reasoning low"


@pytest.mark.parametrize("bad", ["-oops", "gpt 6", "a;b", "--dangerously-bypass"])
def test_a_bad_codex_model_is_not_passed_and_one_line_says_so(bad):
    args, line, problem = ai_tool.model_args(ai_tool.TOOLS["codex"], choice("opus"),
                                             {"CODEX_MODEL": bad})
    assert args == EFFORT_HIGH and problem is None
    assert line.splitlines() == [codex_model.BAD_MODEL, "model: your Codex default, reasoning high"]
    assert bad not in line


@pytest.mark.parametrize("bad", ["max", "-x", "HIGH", "ultra"])
def test_a_bad_codex_effort_is_not_passed_and_high_is_used(bad):
    args, line, _ = ai_tool.model_args(ai_tool.TOOLS["codex"], choice("opus"),
                                       {"CODEX_MODEL": "gpt-6", "CODEX_EFFORT": bad})
    assert args == ["-m", "gpt-6", *EFFORT_HIGH]
    assert line.splitlines()[0] == codex_model.BAD_EFFORT


def test_a_next_model_starting_with_a_dash_is_never_passed():
    args, _, _ = ai_tool.model_args(ai_tool.TOOLS["codex"], choice("-x", True), {})
    assert args == EFFORT_HIGH


def test_claude_code_ignores_the_codex_settings():
    given = choice("opus", args=["--model", "opus", "--effort", "high"])
    local = {"CODEX_MODEL": "gpt-6.1-sol", "CODEX_EFFORT": "low"}
    assert ai_tool.model_args(ai_tool.TOOLS["claude-code"], given, local) == \
        (["--model", "opus", "--effort", "high"], "model: opus", None)


def test_a_routed_model_is_not_applied_even_when_it_is_no_claude_name():
    args, line, _ = ai_tool.model_args(ai_tool.TOOLS["qwen"], choice("gpt-9"), {})
    assert args == [] and "not applied" in line


def test_opencode_never_takes_the_model():
    args, line, problem = ai_tool.model_args(ai_tool.TOOLS["opencode"], choice("gpt-9", True), {})
    assert args == [] and "not applied" in line and problem is None


def test_codex_on_a_local_role_uses_the_codex_profile():
    given = choice("coding", True)
    args, line, problem = ai_tool.model_args(ai_tool.TOOLS["codex"], given,
                                             {"CODEX_PROFILE": "mine", "CODEX_MODEL": "gpt-6",
                                              "CODEX_EFFORT": "low"})     # #455: not used here
    assert args == ["--oss", "--profile", "mine"] and problem is None
    assert "CODEX_PROFILE" in line and "mine" not in line


def test_codex_on_a_local_role_without_a_profile_stops():
    # without it Codex would send the code to a hosted model
    _, _, problem = ai_tool.model_args(ai_tool.TOOLS["codex"], choice("coding", True), {})
    assert problem is not None and "CODEX_PROFILE" in problem


def test_qwen_on_a_local_role_uses_its_own_settings():
    args, line, problem = ai_tool.model_args(ai_tool.TOOLS["qwen"], choice("coding", True), {})
    assert args == [] and problem is None and "not applied" in line


def test_the_start_command_of_each_tool(tmp_path):
    prompt = "the prompt"
    assert ai_tool.command(ai_tool.TOOLS["claude-code"], ["--model", "opus"], prompt, tmp_path,
                           agent=True) == ["claude", "--model", "opus", prompt]
    script = str(tmp_path / ai_tool.AS_AGENT)
    assert ai_tool.command(ai_tool.TOOLS["codex"], ["-m", "x"], prompt, tmp_path, agent=True) \
        == [script, "codex", "-m", "x", prompt]
    assert ai_tool.command(ai_tool.TOOLS["codex"], [], prompt, tmp_path, agent=False) \
        == ["codex", prompt]
    assert ai_tool.command(ai_tool.TOOLS["qwen"], [], prompt, tmp_path, agent=True) \
        == [script, "qwen", "-i", prompt]
    assert ai_tool.command(ai_tool.TOOLS["opencode"], [], prompt, tmp_path, agent=True) \
        == [script, "opencode", "--prompt", prompt]


def test_as_agent_script_is_there():
    assert (ROOT / ai_tool.AS_AGENT).is_file()


def test_an_upgraded_project_with_only_a_qwen_or_codex_record_starts_that_tool(root):
    # Upgrade note (#383): a 1.0.9 project whose record has no Claude Code setup now starts
    # that tool; AI_TOOL=claude-code in .factory/local.env keeps Claude Code
    record(root, "qwen-code")
    assert ai_tool.chosen(root, {}) == "qwen"
    record(root, "codex")
    assert ai_tool.chosen(root, {}) == "codex"
    local(root, "AI_TOOL=claude-code\n")
    assert ai_tool.chosen(root, {}) == "claude-code"
