"""Claude Code adapter: writes the Claude Code files of this repository from tool-neutral sources.

    make ai-tools                          write the files
    make ai-tools AI_TOOLS_ARGS=--check    write nothing; exit 2 when a committed file differs
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cc_hook

import generate_core

ROOT = Path(__file__).resolve().parents[3]
RECORD = "factory/ai-tools/claude-code.json"
SETTINGS = ".claude/settings.json"
GENERATED_DIRS = (".claude/agents", ".claude/skills")
HOOK = '"$CLAUDE_PROJECT_DIR"/factory/ai-tools/claude-code/hook.sh'
EVERY = ""
# #278: Claude Code blocks a call only when a PreToolUse hook exits 2; any other failure (the
# script missing, not runnable, or failing) lets the call through. So the guard's hook fails
# closed: every exit but 0 and 2 becomes 2.
FAIL_CLOSED = ('; code=$?; [ "$code" -eq 0 ] && exit 0; [ "$code" -eq 2 ] || echo "guard: the '
               'hook did not run (exit $code), so the call is blocked. Ask a person." >&2; exit 2')
HOOKS = (     # Claude Code event, the tools it is for, the argument of hook.sh, seconds allowed
    ("SessionStart", EVERY, "start", 30),
    ("PreToolUse", "|".join(("Bash", *cc_hook.WRITE_TOOLS, *cc_hook.READ_TOOLS)), "pre", 30),
    ("PostToolUse", "|".join(cc_hook.WRITE_TOOLS), "post", 120),
    ("Stop", EVERY, "stop", 900),
    ("UserPromptSubmit", EVERY, "prompt", 10),
    ("SessionEnd", EVERY, "end", 60),
)
# #344: the secret files the file tools may not read or edit, in Claude Code's rule syntax
# (gitignore patterns; `/` is the project, the settings file's own folder; `~/` the home folder).
# A deny rule cannot spare `.env.example` from `.env.*`: the guard's hook on Read and Grep blocks
# the other `.env.` files. Claude Code applies Read rules to Grep and Glob as best it can.
SECRET_PATHS = ("/**/.env", "/.factory/local.env", "/**/*.pem", "/**/*.key", "/**/*.p12",
                "/**/*.pfx", "/**/id_rsa", "/**/id_ed25519", "~/.config/factory/**",
                "~/.config/gh/**", "~/.git-credentials", "~/.netrc", "~/.claude/.credentials.json",
                "~/.docker/config.json")
TOOL = "claude-code"                      # this AI tool's name in factory/validators/models.yaml
READ_ONLY_TOOLS = "Read, Grep, Glob"
SKILL = ".claude/skills/validate/SKILL.md"
FACTORY_SKILL = ".claude/skills/factory"
GenerateError = generate_core.GenerateError
_json = generate_core.to_json


def settings() -> dict[str, object]:
    """The content of .claude/settings.json. It never has an `env` part: a variable set there
    would reach every hook, and the hooks trust only what a person set in the shell."""
    hooks: dict[str, object] = {}
    for event, matcher, argument, seconds in HOOKS:
        group: dict[str, object] = {"matcher": matcher} if matcher else {}
        tail = FAIL_CLOSED if argument == "pre" else ""
        group["hooks"] = [{"type": "command", "command": f"{HOOK} {argument}{tail}",
                           "timeout": seconds}]
        hooks[event] = [group]
    deny = [f"{tool}({path})" for tool in ("Read", "Edit") for path in SECRET_PATHS]
    return {"$schema": "https://json.schemastore.org/claude-code-settings.json",
            "permissions": {"deny": deny}, "hooks": hooks}


def record(root: Path, files: list[str], by: str = generate_core.DEFAULT_BY) -> str:
    """The record file: its hand-written parts as they are, and what was generated."""
    try:
        data = json.loads((root / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise GenerateError(f"cannot read {RECORD}: {error}") from error
    if not isinstance(data, dict):
        raise GenerateError(f"{RECORD} must hold named values")
    data["generated"] = {"by": by, "files": files,
                         "hooks": {event: matcher or "every" for event, matcher, _, _ in HOOKS}}
    return _json(data)


def agent_name(checker: str) -> str:
    return f"{checker}-checker"


def agents(root: Path, by: str = generate_core.DEFAULT_BY) -> dict[str, str]:
    """One read-only agent file per checker, with the model of its level."""
    return generate_core.checker_files(root, TOOL, ".claude/agents", READ_ONLY_TOOLS,
                                       lambda name: name, by)


def skill(root: Path, by: str = generate_core.DEFAULT_BY) -> str:
    """The /validate skill: one text for every tool (generate_core.validate_skill)."""
    return generate_core.validate_skill(root, by)


def factory_skill(root: Path, by: str = generate_core.DEFAULT_BY) -> dict[str, str]:
    """The factory skill: a map of the settings, the make targets and the guides (#371)."""
    return generate_core.factory_skill(root, FACTORY_SKILL, by)


def render(root: Path, by: str = generate_core.DEFAULT_BY) -> dict[str, str]:
    """Every generated file: its path from the top of the repository, and its content.
    `by` is the command named in each file's note: `make ai-tools` here, `factory/install`
    in a repository the installer placed the files in."""
    files = {SETTINGS: _json(settings())}
    files.update(agents(root, by))
    files[SKILL] = skill(root, by)
    files.update(factory_skill(root, by))
    files[RECORD] = record(root, sorted(files), by)
    return files


def strangers(root: Path, files: dict[str, str]) -> list[str]:
    return generate_core.strangers(root, files, GENERATED_DIRS)


differing = generate_core.differing


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description="Write the Claude Code files of this repository.")
    parser.add_argument("--check", action="store_true",
                        help="write nothing; exit 2 when a committed file differs")
    args = parser.parse_args(argv)
    try:
        files = render(root)
    except GenerateError as error:
        print(f"ai-tools: {error}", file=sys.stderr)
        return 2
    return generate_core.write_or_check(root, files, GENERATED_DIRS, args.check)


if __name__ == "__main__":
    sys.exit(main())
