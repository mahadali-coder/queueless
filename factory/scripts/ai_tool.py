"""The person's AI tool (#383): the one `make next` starts, whose sign-in set-up asks, and that
`make doctor` and the set-up machine stage check.

One source, read by `chosen`:
1. `AI_TOOL` in .factory/local.env (or the file FACTORY_LOCAL_ENV names): claude-code, codex,
   qwen or opencode. Set-up writes it from the harness the person chose; it wins.
2. Without it, the machine record (.factory/machine.json, what `./install.sh --setup <key>`
   installed): Claude Code when a recorded setup runs it (a project from before #383, or one
   that added Codex as a second reviewer, is unchanged), else the tool of the last recorded
   setup (the one `./install.sh` takes again).
3. Neither: Claude Code, as before.

A value that is not one of the four is an error: `make next` refuses, `make doctor` says so.
The value is never printed (it may be anything).
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import codex_model
import local_models
import machine_record
import next_model
import setups

KEY = "AI_TOOL"
DEFAULT = "claude-code"
AS_AGENT = "factory/scripts/as_agent.sh"
# Claude Code's model names: another tool cannot take them.
CLAUDE_MODEL = re.compile(r"(opus|sonnet|haiku|fable|default|opusplan)(\[\w+\])?|claude-.*")


class ToolError(Exception):
    """AI_TOOL cannot be used. The text never holds its value."""


@dataclass(frozen=True)
class Tool:
    value: str          # the AI_TOOL value
    name: str           # its name in factory/tools.yaml (a setup's `needs`)
    label: str          # as a person reads it
    program: str        # the command
    sign_in: str        # how to sign in, as a sentence part: "run codex login"
    sign_in_short: str  # the same, for the summary's make doctor line
    setup: str          # the setup ./install.sh --setup installs for it, when none is recorded
    model_flag: str     # the flag that takes a model; "" when its sessions take none
    prompt_flag: str    # the flag before the first prompt of an interactive session; "" none
    # #404: the tool's own sign-in check, exit code 0 when signed in; () when it has no reliable
    # one (then set-up asks).
    status: tuple[str, ...] = ()


TOOLS: dict[str, Tool] = {tool.value: tool for tool in (
    Tool("claude-code", "claude-code", "Claude Code", "claude", "run claude, then type /login",
         "claude, then /login", "claude-code", "--model", "", ("claude", "auth", "status")),
    Tool("codex", "codex", "Codex", "codex", "run codex login", "codex login", "codex", "-m", "",
         ("codex", "login", "status")),
    Tool("qwen", "qwen-code", "Qwen Code", "qwen", "run qwen, then type /auth",
         "qwen, then /auth", "qwen-code", "-m", "-i"),
    Tool("opencode", "opencode", "OpenCode", "opencode", "run opencode auth login",
         "opencode auth login", "opencode-frontier", "", "--prompt"),
)}
BY_NAME = {tool.name: tool.value for tool in TOOLS.values()}
UNKNOWN = f"{KEY} in .factory/local.env is not one of {', '.join(TOOLS)}"


def sign_in_line(tool: Tool) -> str:
    """The instruction, on its own line before the question (#404)."""
    return f"To sign in to {tool.label}: in another terminal {tool.sign_in}."


def sign_in_question(tool: Tool) -> str:
    return f"Are you signed in to {tool.label}?"


def sign_in_later(tool: Tool) -> str:
    return f"Sign in before make next: {tool.sign_in}."


def local_value(root: Path, environ: Mapping[str, str] | None = None) -> str:
    """AI_TOOL of the local file, "" when it has none. ToolError for a value not known, or a
    local file that cannot be read."""
    try:
        value = local_models.read_values(root, os.environ if environ is None else environ
                                         ).get(KEY, "").strip()
    except local_models.LocalError as error:
        raise ToolError(str(error).rstrip(".")) from None
    if value and value not in TOOLS:
        raise ToolError(UNKNOWN)
    return value


def of_setup(root: Path, key: str) -> str | None:
    """The AI_TOOL value of a setup key of factory/ai-tools/setups.yaml; None when not known."""
    try:
        needs = setups.needs(root)
    except (ValueError, OSError):
        return None
    return BY_NAME.get(needs.get(key, ""))


def recorded(root: Path) -> list[str]:
    """The AI_TOOL values of the setups in the machine record, in its order. A record that
    cannot be read is none (make doctor names its problem)."""
    try:
        record = machine_record.load(root)
    except machine_record.RecordError:
        return []
    if record is None:
        return []
    return [value for key in record.setups if (value := of_setup(root, key))]


def chosen(root: Path, environ: Mapping[str, str] | None = None) -> str:
    """The AI_TOOL value in force (the module's rule)."""
    value = local_value(root, environ)
    if value:
        return value
    found = recorded(root)
    if not found or DEFAULT in found:
        return DEFAULT
    return found[-1]


def tool_of(root: Path, environ: Mapping[str, str] | None = None) -> Tool:
    return TOOLS[chosen(root, environ)]


def install_setup(root: Path, environ: Mapping[str, str] | None = None) -> str | None:
    """The setup key `./install.sh --setup` needs: only when AI_TOOL names a tool no recorded
    setup installed. None: plain ./install.sh does it (it takes the recorded setup)."""
    try:
        value = local_value(root, environ)
    except ToolError:
        return None
    if not value or value in recorded(root):
        return None
    return TOOLS[value].setup


def model_args(tool: Tool, choice: next_model.Choice, local: Mapping[str, str]
               ) -> tuple[list[str], str, str | None]:
    """(the arguments before the prompt, the model line, a problem that stops the session).
    Claude Code takes the choice as it is. Another tool takes a model only when NEXT_MODEL named
    it and it is no Claude Code name; Codex reaches a local role (coding, fast) through the
    Codex profile in CODEX_PROFILE, and otherwise takes CODEX_MODEL and CODEX_EFFORT (#455).
    Anything else: no model argument and one line saying the model line is not applied
    (Review Focus 4)."""
    if tool.value == DEFAULT:
        return list(choice.args), choice.why, choice.problem
    model = choice.model
    not_applied = (f"model: the model line ({model or 'Claude Code default'}) is not applied: "
                   f"{tool.label} cannot take it, so it starts on the model of its own settings.")
    if model in local_models.ROLES:
        if tool.value != "codex":
            return [], not_applied, None
        profile = local.get("CODEX_PROFILE", "").strip()
        if not profile or profile.startswith("-"):
            return [], "", (f"make next builds on the model you host ({model}) and CODEX_PROFILE "
                            "is not set in .factory/local.env, so Codex would use a hosted "
                            "model: set it (./install.sh --setup codex-local asks it)")
        return (["--oss", "--profile", profile],
                f"model: {model} (the model you host), by your Codex profile (CODEX_PROFILE)",
                None)
    if tool.value == "codex":
        return _codex_args(choice, local)
    if choice.named and model and tool.model_flag and not CLAUDE_MODEL.fullmatch(model):
        return [tool.model_flag, model], choice.why, None
    return [], not_applied, None


def _codex_args(choice: next_model.Choice, local: Mapping[str, str]
                ) -> tuple[list[str], str, str | None]:
    """#455: Codex on a hosted model. The model: one NEXT_MODEL named (no Claude Code name),
    else CODEX_MODEL, else Codex's own default. The reasoning level always: CODEX_EFFORT, else
    high. A value that is not used gets one line of its own."""
    saved, effort, notes = codex_model.settings(local)
    model = choice.model
    if choice.named and model and codex_model.good_model(model) and \
            not CLAUDE_MODEL.fullmatch(model):
        line = f"{choice.why}, reasoning {effort}"
    else:
        if choice.named and model and not CLAUDE_MODEL.fullmatch(model):
            notes = [*notes, f"note: NEXT_MODEL ({model[:40]}) is not a model name, so it is "
                             "not used"]
        model = saved
        line = f"model: {codex_model.describe(model, effort)}" + \
            (f" ({codex_model.WHERE})" if model else "")
    args = (["-m", model] if model else []) + codex_model.effort_args(effort)
    return args, "\n".join([*notes, line]), None


def command(tool: Tool, args: list[str], prompt: str, root: Path, agent: bool) -> list[str]:
    """The command that starts the session. A tool other than Claude Code goes through
    as_agent.sh when the project has an agent login (AGENT_LOGIN): the agent's own GitHub
    identity (#340). Claude Code's start hook does that itself."""
    words = [tool.program, *args, *([tool.prompt_flag] if tool.prompt_flag else []), prompt]
    if tool.value != DEFAULT and agent:
        return [str(root / AS_AGENT), *words]
    return words


def session_args(tool: Tool, session_id: str) -> list[str]:
    """Issue #437: the arguments that give a new session the id `make next` chose. Only Claude
    Code takes one; Codex's start is recorded by its hook instead."""
    return ["--session-id", session_id] if tool.value == DEFAULT else []


# Issue #437: how each tool opens a recorded session again; a tool not named has no way.
RESUME = {"claude-code": ("--resume",), "codex": ("resume",)}


def resume_command(tool: Tool, session_id: str, args: list[str], prompt: str, root: Path,
                   agent: bool) -> list[str] | None:
    """The command that reopens session `session_id` with a new prompt, or None when the tool
    has no resume command (Qwen Code, OpenCode). Like `command`, a tool other than Claude Code
    goes through as_agent.sh when the project has an agent login."""
    if tool.value not in RESUME:
        return None
    words = [tool.program, *RESUME[tool.value], session_id, *args, prompt]
    if tool.value != DEFAULT and agent:
        return [str(root / AS_AGENT), *words]
    return words
