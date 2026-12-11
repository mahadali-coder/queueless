"""Qwen Code adapter: writes the Qwen Code files of this machine.

    make ai-tools-local                          write the files
    make ai-tools-local AI_TOOLS_ARGS=--check    write nothing; exit 2 when a file differs

The files hold the address of the model server and the names of the models, read from
.factory/local.env. They are never committed. They never hold a key.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import generate_core
import local_models
import validators

ROOT = Path(__file__).resolve().parents[3]
BY = "make ai-tools-local"
SETTINGS = ".qwen/settings.json"
SKILL = ".qwen/skills/validate/SKILL.md"
FACTORY_SKILL = ".qwen/skills/factory"
GENERATED_DIRS = (".qwen/agents", ".qwen/skills")
HOOK = '"$QWEN_PROJECT_DIR"/factory/ai-tools/qwen-code/hook.sh'
TIMEOUT_UNIT = 1000         # Qwen Code reads a hook's `timeout` in milliseconds (measured).
HOOKS = (                   # Qwen Code event, the argument of hook.sh, seconds allowed
    ("SessionStart", "start", 30),
    ("PreToolUse", "pre", 30),
    ("PostToolUse", "post", 120),
    ("Stop", "stop", 900),
)
TOOL = "local"                                  # the column of factory/validators/models.yaml
READ_ONLY_TOOLS = "read_file, grep_search, glob"
SKILL_DESCRIPTION = ("Run the gate, then the five read-only checkers, and write one report. "
                     "Advice only: it does not block a merge.")
SKILL_NOTES = """
## In Qwen Code

- The checkers are these agents: {agents}. Start the ones named in the `run:` line with the \
agent tool.
- An agent cannot write a file. Its last message is its answer. You write that answer, \
unchanged, to `<folder>/<checker>.raw.txt` with the write_file tool.
- If the person named a file path, use it as the spec path. If they named a number, use it as \
the task.
"""


def settings(local: local_models.Local) -> dict[str, object]:
    """The content of .qwen/settings.json. No `env` part, and no key: only the key's variable."""
    def config(role: str) -> dict[str, object]:
        found: dict[str, object] = ({} if local.context_tokens is None
                                    else {"contextWindowSize": local.context_tokens})
        if local.extra(role):
            found["extra_body"] = local.extra(role)
        return found
    providers = [{"id": local.model(role), "name": f"local {role} model",
                  "envKey": local_models.KEY_VARIABLE, "baseUrl": local.base(role),
                  "generationConfig": config(role)} for role in local_models.ROLES]
    hooks = {event: [{"hooks": [{"type": "command", "command": f"{HOOK} {argument}",
                                 "timeout": seconds * TIMEOUT_UNIT}]}]
             for event, argument, seconds in HOOKS}
    return {"modelProviders": {"openai": providers},
            "security": {"auth": {"selectedType": "openai"}},
            "model": {"name": local.coding}, "hooks": hooks}


def skill(root: Path) -> str:
    source = "factory/validators/validate.md"
    try:
        text = (root / source).read_text(encoding="utf-8")
    except OSError as error:
        raise generate_core.GenerateError(f"cannot read {source}: {error}") from error
    fields = {"name": "validate", "description": json.dumps(SKILL_DESCRIPTION)}
    names = ", ".join(f"`{name}-checker`" for name in validators.NAMES)
    return (generate_core.front(source, fields, BY) + text.rstrip("\n") + "\n"
            + SKILL_NOTES.format(agents=names))


def render(root: Path, local: local_models.Local) -> dict[str, str]:
    """Every generated file: its path from the top of the repository, and its content."""
    files = {SETTINGS: generate_core.to_json(settings(local))}
    files.update(generate_core.checker_files(root, TOOL, ".qwen/agents", READ_ONLY_TOOLS,
                                             local.model, BY))
    files[SKILL] = skill(root)
    files.update(generate_core.factory_skill(root, FACTORY_SKILL, BY))
    return files


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description="Write the Qwen Code files of this machine.")
    parser.add_argument("--check", action="store_true",
                        help="write nothing; exit 2 when a file differs")
    args = parser.parse_args(argv)
    try:
        files = render(root, local_models.load(root))
    except (generate_core.GenerateError, local_models.LocalError) as error:
        print(f"ai-tools-local: {error}", file=sys.stderr)
        return 2
    return generate_core.write_or_check(root, files, GENERATED_DIRS, args.check, BY)


if __name__ == "__main__":
    sys.exit(main())
