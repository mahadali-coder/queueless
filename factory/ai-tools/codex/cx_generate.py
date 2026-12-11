"""Codex adapter: writes the Codex files of this repository.

    make ai-tools          the committed files: the skills and .codex/config.toml
    make ai-tools-local    the file of this machine: .codex/hooks.json

.codex/hooks.json holds the full path of this copy of the repository, so it is never committed.
A hook command with a relative path does not run when Codex starts in a subfolder (Codex
0.163.0), and the hook then fails open, so the path stays full.
"""
from __future__ import annotations

import argparse
import shlex
import sys
from pathlib import Path

import generate_core

ROOT = Path(__file__).resolve().parents[3]
SOURCE = "factory/ai-tools/codex/cx_generate.py"
HOOKS = ".codex/hooks.json"
CONFIG = ".codex/config.toml"
SKILL = ".agents/skills/validate/SKILL.md"      # Codex reads skills from .agents/skills/
FACTORY_SKILL = ".agents/skills/factory"
GENERATED_DIRS = (".agents/skills",)
GUARDED_TOOLS = ("Bash", "apply_patch")         # the shell and the patch tool
# What Codex does on its own beyond the model call, each turned off. Found in Codex 0.163.0
# (`codex features list`, `codex doctor`, the config schema); the list is not proven complete.
OFF_FEATURES = ("daemon_auto_start", "apps", "plugins", "remote_plugin",
                "plugin_sharing")
CONFIG_TEXT = """\
{note}
# Codex reads this file only after a person trusts the folder in the Codex TUI.

# Least privilege: writes only in the project, no network, and a person approves the rest.
sandbox_mode = "workspace-write"
approval_policy = "on-request"
# Nothing beyond the model call: no update check, no usage data, no feedback upload.
check_for_update_on_startup = false
# Web search is a top-level setting. `web_search` under [features] is not a feature name and
# does nothing (starter issue #152).
web_search = "disabled"

[sandbox_workspace_write]
network_access = false

[analytics]
enabled = false

[feedback]
enabled = false

[features]
{features}
"""


def config(by: str) -> str:
    note = generate_core.NOTE.format(by=by, source=SOURCE)
    features = "".join(f"{name} = false\n" for name in OFF_FEATURES)
    return CONFIG_TEXT.format(note=note, features=features.rstrip("\n"))


def render_committed(root: Path, by: str = generate_core.DEFAULT_BY) -> dict[str, str]:
    """The files every copy of the repository shares: the skills and the project config. No
    checker files: a Codex role's `sandbox_mode` is not applied, so the checkers run outside
    the session (plan 7b, rule F)."""
    files = {SKILL: generate_core.validate_skill(root, by), CONFIG: config(by)}
    files.update(generate_core.factory_skill(root, FACTORY_SKILL, by))
    return files


def render_machine(root: Path) -> dict[str, str]:
    # One quoted path and one word: it reads the same with or without a shell in between,
    # as long as the path has no space. hook.sh finds the project folder itself.
    command = f"{shlex.quote(str(root))}/factory/ai-tools/codex/hook.sh pre"
    groups = [{"matcher": tool, "hooks": [{"type": "command", "command": command}]}
              for tool in GUARDED_TOOLS]
    return {HOOKS: generate_core.to_json({"hooks": {"PreToolUse": groups}})}


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description="Write the Codex files of this repository.")
    parser.add_argument("--committed", action="store_true",
                        help="the committed files (make ai-tools), not the machine's hook file")
    parser.add_argument("--check", action="store_true",
                        help="write nothing; exit 2 when a file differs")
    args = parser.parse_args(argv)
    if args.committed:
        try:
            files = render_committed(root)
        except generate_core.GenerateError as error:
            print(f"ai-tools: {error}", file=sys.stderr)
            return 2
        return generate_core.write_or_check(root, files, GENERATED_DIRS, args.check)
    return generate_core.write_or_check(root, render_machine(root), (), args.check,
                                        by="make ai-tools-local")


if __name__ == "__main__":
    sys.exit(main())
