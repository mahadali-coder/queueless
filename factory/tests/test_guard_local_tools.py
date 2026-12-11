import json
import os
import subprocess
from pathlib import Path

import pytest

import tools

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / "factory" / "scripts" / "guard.sh"


def ask(root, data, **more):
    env = {**os.environ, "FACTORY_ROOT": str(root), **more}
    return subprocess.run([str(GUARD)], input=json.dumps(data), cwd=root, env=env,
                          capture_output=True, text=True, check=False)


@pytest.mark.parametrize("path", [
    ".qwen/settings.json", ".opencode/plugins/factory-guard.js", ".codex/hooks.json",
    ".agents/skills/validate/SKILL.md", ".factory/local.env", "opencode.json",
    ".factory/machine.json", "install.sh"])
def test_an_agent_does_not_write_the_files_of_the_local_tools(repo, path):
    done = ask(repo, {"tool": "write", "path": path})
    assert done.returncode == 2 and done.stderr.startswith("guard:")


@pytest.mark.parametrize("line", [".qwen/", ".opencode/", ".codex/hooks.json", "opencode.json",
                                  ".factory/local.env"])
def test_the_local_files_are_never_committed(line):
    assert line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("name", ["qwen-code", "opencode", "codex"])
def test_the_three_tools_are_listed_as_optional(name):
    listed = {tool.name: tool for tool in tools.load_tools(ROOT / "factory" / "tools.yaml")}
    assert listed[name].kind == "ai-tool" and listed[name].needed == "optional"


def test_the_installer_and_its_record_are_control_files_everywhere():
    import guard
    assert {".factory/machine.json", "install.sh"} <= set(guard.CONTROL_FILES)
    for name in ("AGENTS.md", "docs/guides/the-gate.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "`install.sh`" in text and "`.factory/machine.json`" in text, name
    assert "/install.sh " in (ROOT / "CODEOWNERS").read_text(encoding="utf-8")


def test_the_guard_reads_paths_from_the_folder_a_hook_names(repo):
    touch = {"tool": "command", "command": "touch x"}
    assert ask(repo, touch).returncode == 0
    named = ask(repo, touch, FACTORY_GUARD_CWD=str(repo / "factory" / "not-there-yet"))
    assert named.returncode == 2 and "control file" in named.stderr
    # A value that is not a full path is not believed.
    assert ask(repo, touch, FACTORY_GUARD_CWD="factory").returncode == 0
