import json
import re
import shlex
import subprocess
import tomllib
from pathlib import Path

import cx_generate

import generate_core
import setups
import validators
from make_helpers import makefile_text

ROOT = Path(__file__).resolve().parents[2]
SKILL = ".agents/skills/validate/SKILL.md"
CONFIG = ".codex/config.toml"


def codex_section(text: str) -> str:
    return text.split("## In Codex\n", 1)[1].split("\n## ", 1)[0]


def test_hooks_guard_commands_and_the_patch_tool(tmp_path):
    data = json.loads(cx_generate.render_machine(tmp_path)[".codex/hooks.json"])
    groups = data["hooks"]["PreToolUse"]
    assert list(data["hooks"]) == ["PreToolUse"]
    assert [group["matcher"] for group in groups] == ["Bash", "apply_patch"]
    for group in groups:
        assert group["hooks"][0]["type"] == "command"
        assert group["hooks"][0]["command"].endswith("/factory/ai-tools/codex/hook.sh pre")


def test_the_hook_command_survives_a_space_in_the_path(tmp_path):
    root = tmp_path / "my project's folder"
    script = root / "factory" / "ai-tools" / "codex"
    script.mkdir(parents=True)
    (script / "hook.sh").write_text('#!/bin/sh\nprintf "%s" "$1"\n', encoding="utf-8")
    (script / "hook.sh").chmod(0o755)
    command = json.loads(cx_generate.render_machine(root)[".codex/hooks.json"])["hooks"][
        "PreToolUse"][0]["hooks"][0]["command"]
    done = subprocess.run(["sh", "-c", command], capture_output=True, text=True, check=True)
    assert done.stdout == "pre" and shlex.quote(str(root)) in command


def test_codex_checkers_run_outside_the_session():
    # Plan 7b, Task 2, branch F: no checker runs inside the Codex session.
    files = cx_generate.render_committed(ROOT, "make ai-tools")
    section = codex_section(files[SKILL])
    for part in ("in your own shell, outside the Codex session",
                 "Do not start a sub-agent", "Do not run `validate.sh` yourself",
                 "`FACTORY_SETUP=codex factory/scripts/validate.sh --task <name> prepare`",
                 "`factory/scripts/validate.sh --task <name> ask <checker>`",
                 "With no `--setup`, Codex answers", "--setup claude-code",
                 "another family is stronger",
                 "`factory/scripts/validate.sh --task <name> report`"):
        assert part in section, part
    # Review I1: a codex-local builder names itself; it cannot review, so it names a setup.
    assert "write `FACTORY_SETUP=codex-local` instead" in section
    assert "step 2 then needs `--setup <setup>`" in section
    for key, setup in setups.load(ROOT).items():
        if setup.family == "openai":
            assert f"--setup {key}" not in section, key
    # No checker agent files: the two skills (the factory skill's folder, #371) and the config.
    others = [name for name in files if not name.startswith(f"{cx_generate.FACTORY_SKILL}/")]
    assert sorted(others) == sorted([CONFIG, SKILL])
    readme = (ROOT / "factory/ai-tools/codex/README.md").read_text(encoding="utf-8")
    does_not = readme.split("What does not work", 1)[1]
    assert "the checkers inside the session" in does_not
    assert "`sandbox_mode` is not applied" in does_not


def test_codex_config_turns_off_what_sends_data():
    # Branch C: least privilege, and nothing beyond the model call.
    data = tomllib.loads(cx_generate.render_committed(ROOT, "make ai-tools")[CONFIG])
    assert data["sandbox_mode"] == "workspace-write"
    assert data["approval_policy"] == "on-request"
    assert data["sandbox_workspace_write"]["network_access"] is False
    assert data["check_for_update_on_startup"] is False
    assert data["analytics"]["enabled"] is False
    assert data["feedback"]["enabled"] is False
    assert data["features"]["daemon_auto_start"] is False
    for feature in ("apps", "plugins", "remote_plugin", "plugin_sharing"):
        assert data["features"][feature] is False, feature
    # Issue #152: `web_search` is not a feature name. The top-level setting is the one that works.
    assert data["web_search"] == "disabled"
    assert "web_search" not in data["features"]


def test_the_committed_config_file_sets_web_search_at_the_top():
    data = tomllib.loads((ROOT / CONFIG).read_text(encoding="utf-8"))
    assert data["web_search"] == "disabled"
    assert "web_search" not in data["features"]


def test_the_skill_is_the_shared_text():
    text = cx_generate.render_committed(ROOT, "factory/install")[SKILL]
    assert text == generate_core.validate_skill(ROOT, "factory/install")
    fields, _ = validators.split_front_matter(text)
    assert fields["name"] == "validate" and fields["description"]


def test_the_committed_codex_files_are_what_the_generator_writes():
    assert cx_generate.main(["--committed", "--check"], ROOT) == 0


def test_make_ai_tools_also_writes_the_codex_files():
    makefile = makefile_text()
    assert re.search(r"^\t@.*cx_generate\.py --committed \$\(AI_TOOLS_ARGS\)$", makefile, re.M)


def test_the_machine_file_is_ignored_and_the_committed_ones_are_not():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".codex/hooks.json" in lines and ".codex/" not in lines
    owners = (ROOT / "CODEOWNERS").read_text(encoding="utf-8")
    assert "/.agents/ " in owners and "/.codex/ " in owners


def test_the_docs_say_the_guard_is_off_until_the_hook_is_trusted():
    # Review I2: Codex skips an untrusted hook entry silently (probe (d)), so the guard is off.
    readme = (ROOT / "factory/ai-tools/codex/README.md").read_text(encoding="utf-8")
    assert "the guard is off for it" in readme and "`codex exec` never asks" in readme
    log = (ROOT / "factory/CHANGELOG.md").read_text(encoding="utf-8")
    # Released in 0.4.0 (step P7-S19).
    released = log.split("\n## 0.4.0 - ", 1)[1].split("\n## ", 1)[0]
    assert "trust the hook again in the Codex TUI" in released
