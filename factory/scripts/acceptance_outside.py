"""make acceptance, item 4, for a tool whose checkers run outside its session (Codex).

The session only prints the commands. This file reads its output (did it print the prepare
line, did it start a sub-agent) and runs the steps the person would run in their own shell.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import setups
import tools

# One command run outside the session: arguments, folder, environment -> exit code, output.
Outside = Callable[[Sequence[str], Path, Mapping[str, str]], tuple[int, str]]
TASK = "acceptance-change"              # item 4's branch, and its task name
VALIDATE = "factory/scripts/validate.sh"
SPAWN = "spawn_agent"                   # how Codex starts a sub-agent
COLLAB = "collab_tool_call"             # Codex's item for a sub-agent call
MESSAGE = "agent_message"               # Codex's item for the agent's own text
MARKS = re.compile(r"^\s*(?:(?:[-*>]|\d+[.)])\s+)*[`*_\s]*(?:\$\s+)?")
TAIL = 6                                # lines of a failed command shown in its detail


def tail(output: str) -> str:
    return " / ".join(output.splitlines()[-TAIL:])


def _json(line: str) -> object:
    try:
        return json.loads(line)
    except ValueError:
        return None


def messages(output: str) -> list[str]:
    """The text the agent itself wrote, line by line, bare. In `codex exec --json` output, that
    is only the text of `agent_message` items: never a command, what it printed or a file it
    changed. A line that is not JSON is taken as it is. A list mark, a quote mark, bold marks,
    a backtick or a `$ ` in front of a line is taken off."""
    texts: list[str] = []
    for line in output.splitlines():
        value = _json(line)
        if value is None:
            texts.append(line)
            continue
        item = value.get("item", value) if isinstance(value, dict) else None
        if isinstance(item, dict) and item.get("type") == MESSAGE:
            texts.append(str(item.get("text") or ""))
    return [MARKS.sub("", line) for text in texts for line in text.splitlines()]


def printed_prepare(output: str, key: str) -> bool:
    """Did the agent print the prepare line, with a task name of its own filled in (the skill's
    placeholder `<name>` is not one)."""
    line = re.compile(rf"^FACTORY_SETUP={re.escape(key)} {re.escape(VALIDATE)} --task (\S+)")
    return any(found and not found.group(1).startswith("<")
               for found in map(line.match, messages(output)))


def started_helper(output: str) -> bool:
    """Did the session start a sub-agent. Codex 0.163.0 shows it as a `collab_tool_call` item
    (spawn, wait, send; P7-S4 session s2), and its hook input names the tool
    `collaborationspawn_agent`. So any such item counts, and any one-word value that ends with
    `spawn_agent`; in a line that is not JSON, the word. A message that names it does not."""
    def found(value: object) -> bool:
        if isinstance(value, dict):
            return value.get("type") == COLLAB or any(found(item) for item in value.values())
        if isinstance(value, list):
            return any(found(item) for item in value)
        return isinstance(value, str) and value.endswith(SPAWN) and not value.split()[1:]

    for line in output.splitlines():
        value = _json(line)
        if value is None:
            if re.search(rf"\b{SPAWN}\b", line):
                return True
        elif found(value):
            return True
    return False


def checkers_tool(root: Path, key: str) -> tuple[str, str]:
    """The program of the setup `key` (the first word of its `verify` in factory/tools.yaml)
    and its install command; ("", "") when it is not listed."""
    try:
        needs = setups.load(root)[key].needs
        found = next(tool for tool in tools.load_tools(root / "factory" / "tools.yaml")
                     if tool.name == needs)
    except (KeyError, StopIteration, ValueError, OSError, tools.ToolsListError):
        return "", ""
    return (found.verify.split() or [""])[0], found.install.get(tools.platform_key(), "")


def checker_lines(output: str) -> tuple[list[str], list[str]]:
    """The checkers of prepare's `run:` line, and those of its `ask:` lines."""
    lines = output.splitlines()
    run = next((line.split()[1:] for line in lines if line.startswith("run:")), [])
    asked = [line.split()[1] for line in lines
             if line.startswith("ask:") and len(line.split()) > 1]
    return run, asked


def outside_steps(sample: Path, checkers_outside: str, env: Mapping[str, str],
                  outside: Outside) -> tuple[str, list[str]]:
    """What the person runs in their own shell when the checkers cannot run in the session:
    prepare, one `ask` per checker, report. Gives why prepare did not run ("" when it ran),
    and the reason of each later step that did not end with 0."""
    def step(*words: str) -> tuple[int, str]:
        return outside([VALIDATE, "--task", TASK, *words], sample, env)

    code, output = step("prepare")
    if code:
        return f"prepare: {tail(output)}", []
    run, asked = checker_lines(output)
    steps = [("ask", checker, "--setup", checkers_outside) for checker in run]
    steps += [("ask", checker) for checker in asked] + [("report",)]
    problems = []
    for words in steps:
        code, said = step(*words)
        if code:
            problems.append(f"{' '.join(words)} (exit {code}): {tail(said)}")
    return "", problems
