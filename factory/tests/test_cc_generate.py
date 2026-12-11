import json
import os
import re
import shutil
from pathlib import Path

import cc_generate
import cc_hook
import pytest

import validators
from make_helpers import makefile_text

ROOT = Path(__file__).resolve().parents[2]
HOOK = '"$CLAUDE_PROJECT_DIR"/factory/ai-tools/claude-code/hook.sh '


@pytest.fixture
def root(tmp_path):
    """A folder that holds only the sources the generator reads."""
    (tmp_path / "factory" / "ai-tools").mkdir(parents=True)
    shutil.copy(ROOT / cc_generate.RECORD, tmp_path / cc_generate.RECORD)
    shutil.copytree(ROOT / "factory" / "validators", tmp_path / "factory" / "validators")
    return tmp_path


SIX = (("SessionStart", "start"), ("PreToolUse", "pre"), ("PostToolUse", "post"),
       ("Stop", "stop"), ("UserPromptSubmit", "prompt"), ("SessionEnd", "end"))


def test_the_settings_set_six_hooks_and_no_environment():
    data = cc_generate.settings()
    # never "env": see docs/guides/ai-tool-setup.md
    assert set(data) == {"$schema", "permissions", "hooks"}
    assert set(data["hooks"]) == {event for event, _ in SIX}
    for event, argument in SIX:
        (group,) = data["hooks"][event]
        (handler,) = group["hooks"]
        assert handler["type"] == "command"
        tail = cc_generate.FAIL_CLOSED if argument == "pre" else ""     # #278
        assert handler["command"] == HOOK + argument + tail
        assert 0 < handler["timeout"] <= 900


def test_the_hooks_cover_every_tool_the_adapter_maps():
    hooks = cc_generate.settings()["hooks"]
    before = hooks["PreToolUse"][0]["matcher"]
    after = hooks["PostToolUse"][0]["matcher"]
    assert re.fullmatch(r"[A-Za-z|]+", before) and re.fullmatch(r"[A-Za-z|]+", after)
    assert set(before.split("|")) == {"Bash", *cc_hook.WRITE_TOOLS, *cc_hook.READ_TOOLS}
    assert set(after.split("|")) == set(cc_hook.WRITE_TOOLS)
    assert "matcher" not in hooks["Stop"][0]
    assert "matcher" not in hooks["SessionStart"][0]
    assert "matcher" not in hooks["UserPromptSubmit"][0]
    assert "matcher" not in hooks["SessionEnd"][0]


def test_the_settings_deny_the_secret_files_to_the_file_tools():
    """#344: Read and Edit rules (Claude Code applies Read rules to Grep and Glob too). A deny
    rule cannot spare `.env.example` from `.env.*`, so the other `.env.` files are left to the
    guard's hook on Read and Grep."""
    deny = cc_generate.settings()["permissions"]["deny"]
    assert set(deny) == {f"{tool}({path})" for tool in ("Read", "Edit")
                         for path in cc_generate.SECRET_PATHS}
    # `/` is the project (the settings file's own folder), `~/` the home folder.
    for path in ("/**/.env", "/.factory/local.env", "~/.config/factory/**", "~/.config/gh/**",
                 "/**/*.pem", "/**/*.key", "/**/id_rsa", "/**/id_ed25519",
                 "~/.git-credentials", "~/.netrc", "~/.claude/.credentials.json",
                 "~/.docker/config.json"):
        assert f"Read({path})" in deny
    assert not any(".env.*" in rule or "example" in rule for rule in deny)
    assert "allow" not in cc_generate.settings()["permissions"]


def test_the_two_hooks_of_a_run_are_short():
    hooks = cc_generate.settings()["hooks"]
    assert hooks["UserPromptSubmit"][0]["hooks"][0]["timeout"] == 10
    assert hooks["SessionEnd"][0]["hooks"][0]["timeout"] == 60


def test_the_committed_record_lists_the_same_six_hooks():
    data = json.loads((ROOT / cc_generate.RECORD).read_text())
    assert set(data["generated"]["hooks"]) == {event for event, _ in SIX}
    assert data["generated"]["hooks"]["UserPromptSubmit"] == "every"
    assert data["generated"]["hooks"]["SessionEnd"] == "every"


def test_the_hook_script_can_be_run():
    assert os.access(ROOT / "factory" / "ai-tools" / "claude-code" / "hook.sh", os.X_OK)


def test_the_record_keeps_its_hand_written_parts(root):
    before = json.loads((root / cc_generate.RECORD).read_text())
    after = json.loads(cc_generate.render(root)[cc_generate.RECORD])
    for key in ("tool", "tested_version", "plugins", "mcp_servers"):
        assert after[key] == before[key]
    assert ".claude/settings.json" in after["generated"]["files"]
    assert after["generated"]["hooks"]["PreToolUse"] == "Bash|Write|Edit|NotebookEdit|Read|Grep"
    assert after["generated"]["hooks"]["Stop"] == "every"


def test_check_passes_after_a_write_and_fails_after_an_edit_by_hand(root, capsys):
    assert cc_generate.main(["--check"], root) == 2          # nothing is written yet
    assert cc_generate.main([], root) == 0
    assert cc_generate.main(["--check"], root) == 0
    path = root / ".claude" / "settings.json"
    path.write_text(path.read_text().replace('"Stop"', '"Stopped"'))
    capsys.readouterr()
    assert cc_generate.main(["--check"], root) == 2
    assert ".claude/settings.json differs" in capsys.readouterr().err


def test_a_file_that_nothing_generates_is_reported(root, capsys):
    cc_generate.main([], root)
    (root / ".claude" / "agents").mkdir(parents=True, exist_ok=True)
    (root / ".claude" / "agents" / "helper.md").write_text("x\n")
    assert cc_generate.main(["--check"], root) == 2
    assert ".claude/agents/helper.md is not a generated file" in capsys.readouterr().err


def test_the_committed_files_are_what_the_generator_writes():
    assert cc_generate.main(["--check"], ROOT) == 0


def test_make_ai_tools_runs_the_generator():
    makefile = makefile_text()
    assert re.search(r"^ai-tools:\n\t@.*cc_generate\.py \$\(AI_TOOLS_ARGS\)$", makefile, re.M)


def checker_files():
    files = cc_generate.render(ROOT)
    return {name: validators.split_front_matter(files[f".claude/agents/{name}-checker.md"])
            for name in validators.NAMES}


def test_each_checker_has_an_agent_file_with_the_model_of_its_level():
    folder = ROOT / "factory" / "validators"
    models = validators.load_models(folder / "models.yaml")
    generated = checker_files()
    for prompt in validators.load_all(folder):
        fields, _ = generated[prompt.name]
        assert fields["name"] == f"{prompt.name}-checker"
        assert fields["model"] == models[prompt.level]["claude-code"]
        assert fields["description"] == prompt.description


def test_every_checker_agent_has_only_tools_that_read():
    for name, (fields, _) in checker_files().items():
        tools = {tool.strip() for tool in fields["tools"].split(",")}
        assert tools and tools <= {"Read", "Grep", "Glob"}, name


def test_the_agent_prompt_is_the_tool_neutral_prompt_unchanged():
    generated = checker_files()
    for prompt in validators.load_all(ROOT / "factory" / "validators"):
        assert generated[prompt.name][1] == prompt.body


def test_the_skill_names_the_agents_the_script_and_the_argument():
    fields, body = validators.split_front_matter(
        cc_generate.render(ROOT)[".claude/skills/validate/SKILL.md"])
    assert fields["name"] == "validate"
    assert fields["allowed-tools"] == "Bash(factory/scripts/validate.sh *)"
    for part in ("`spec-checker`", "`security-checker`", "`test-checker`",
                 "`architecture-checker`", "validate.sh prepare", "validate.sh report",
                 "$ARGUMENTS"):
        assert part in body, part


def test_a_level_without_a_claude_code_model_is_an_error(root, capsys):
    models = root / "factory" / "validators" / "models.yaml"
    models.write_text("levels:\n  strongest: {other-tool: big}\n  mid: {claude-code: sonnet}\n")
    assert cc_generate.main([], root) == 2
    assert "no claude-code model for the level strongest" in capsys.readouterr().err


def test_a_stranger_file_under_the_skills_folder_is_reported(root, capsys):
    cc_generate.main([], root)
    (root / ".claude" / "skills" / "other").mkdir(parents=True)
    (root / ".claude" / "skills" / "other" / "SKILL.md").write_text("x\n")
    assert cc_generate.main(["--check"], root) == 2
    assert ".claude/skills/other/SKILL.md is not a generated file" in capsys.readouterr().err
