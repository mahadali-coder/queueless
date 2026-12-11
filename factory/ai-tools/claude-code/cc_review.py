"""Claude Code adapter: the reviewer driver. Claude Code reads a change or a document and answers.

The call is the one the checker tests use (cc_eval_runner): headless, one agent, no hooks. The
agent file is what makes it read-only: its `tools:` line lists only tools that read, the same
line the committed checker agents carry. The driver writes that file into the folder the
session starts in, with the checker's prompt unchanged, so the same code serves every checker
and the document review.

That folder is a copy of the repository, and the copy may hold `.claude/` of the project: its
checker agents and its settings with hooks. The driver's agent file takes the place of the
project's. The project's settings file is replaced in the copy by one that only turns hooks
off, so no hook of the project runs after a review, on either setup.

Two setups share this file. `claude-code`: a frontier model, as the person, with the person's
own sign-in. `claude-code-local`: a local model through the person's gateway; their own
settings file is passed on and never read, and the session gets none of their sign-in.

The core (cross_check.py) starts the command; this file starts nothing.
"""
from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path

import cc_compat
import cc_eval_runner
import cc_generate
import cc_local_compat

import local_models
import reviewers
import validators
from setups import Setup

ROOT = Path(__file__).resolve().parents[3]
KEYS = ("claude-code", "claude-code-local")
READ_ONLY_TOOLS = cc_generate.READ_ONLY_TOOLS       # "Read, Grep, Glob"
BUDGET = "1.00"             # US dollars for one question; the tool stops above it
INHERIT = "inherit"         # the agent takes the model of the session: the gateway decides
SIGN_IN = "run `claude`, then type /login"
GATEWAY = "start your gateway, then try again"


def agent_text(call: reviewers.Call, model: str) -> str:
    """The agent the reviewer runs as: tools that read, and the checker's prompt unchanged."""
    name = cc_generate.agent_name(call.checker)
    fields = {"name": name,
              "description": json.dumps(f"The {call.checker} checker, as a second reviewer. "
                                        "Read-only."),
              "tools": READ_ONLY_TOOLS, "model": model}
    head = "\n".join(["---", *(f"{key}: {value}" for key, value in fields.items()), "---"])
    return f"{head}\n\n{call.body}"


def write_agent(call: reviewers.Call, model: str) -> None:
    folder = call.work / ".claude"
    reviewers.write_own(folder / "agents" / f"{cc_generate.agent_name(call.checker)}.md",
                        agent_text(call, model))
    # On a local model the command's own settings are the person's gateway file, which does
    # not turn hooks off. So the project's settings must not be in the folder at all.
    reviewers.write_own(folder / "settings.json", cc_eval_runner.NO_HOOKS + "\n")
    (folder / "settings.local.json").unlink(missing_ok=True)


def read_answer(call: reviewers.Call, done: reviewers.Done) -> str:
    return cc_eval_runner.read_answer(done.out)[0]


def level_models(factory: Path = ROOT) -> dict[str, str]:
    """Level -> the model family the committed checker agents ask for."""
    models = validators.load_models(factory / "factory" / "validators" / "models.yaml")
    return {level: tools[cc_generate.TOOL] for level, tools in models.items()}


def hosted(setup: Setup, model: str) -> reviewers.Reviewer:
    try:
        by_level = level_models()
    except (validators.PromptError, KeyError) as error:
        raise reviewers.NotReady(f"factory/validators/models.yaml cannot be used: {error}") \
            from error
    return reviewers.Reviewer(
        key=setup.key, label=setup.tool, binary="claude", sign_in=SIGN_IN,
        command=lambda call: cc_eval_runner.command(
            cc_generate.agent_name(call.checker), call.rest, budget=cc_compat.run_budget(BUDGET)),
        read_answer=read_answer,
        set_up=lambda call: write_agent(call, model or by_level[call.level]))


def gateway_settings(root: Path) -> str:
    """The path of the person's own settings file for the gateway. It is never opened here:
    it can hold a key."""
    try:
        path = local_models.load(root).gateway_claude_settings
    except local_models.LocalError as error:
        raise reviewers.NotReady(str(error)) from error
    if not path:
        raise reviewers.NotReady(f"GATEWAY_CLAUDE_SETTINGS is empty in {local_models.FILE}. "
                                 "Give the path of your Claude Code settings file for the "
                                 "gateway.")
    if not os.path.isabs(path):
        raise reviewers.NotReady("GATEWAY_CLAUDE_SETTINGS must be a full path.")
    if not os.path.isfile(path):
        raise reviewers.NotReady("the file named in GATEWAY_CLAUDE_SETTINGS is not a file.")
    return path


def local_environment(environ: Mapping[str, str], call: reviewers.Call) -> dict[str, str]:
    """No variable of the person's own Claude Code session, and a config folder of its own:
    the session must not find the person's sign-in and go to a hosted model with it."""
    env = {key: value for key, value in environ.items()
           if key not in cc_local_compat.PERSONAL
           and not key.startswith(cc_local_compat.PERSONAL_STARTS) and key != "PWD"}
    env["CLAUDE_CONFIG_DIR"] = str(call.work.parent / "claude-config")
    return env


def local(setup: Setup, model: str, root: Path) -> reviewers.Reviewer:
    if model != reviewers.DEFAULT_ROLE:
        raise reviewers.Broken(f"for `{setup.key}`, your gateway settings file decides the "
                               "model. Leave SECOND_REVIEWER_MODEL empty.")
    settings = gateway_settings(root)
    return reviewers.Reviewer(
        key=setup.key, label=setup.tool, binary="claude", sign_in=GATEWAY,
        command=lambda call: cc_eval_runner.command(
            cc_generate.agent_name(call.checker), call.rest, settings=settings,
            budget=cc_compat.run_budget(BUDGET)),
        read_answer=read_answer, environment=local_environment,
        set_up=lambda call: write_agent(call, INHERIT))


def reviewer(setup: Setup, model: str, root: Path,
             environ: Mapping[str, str]) -> reviewers.Reviewer:
    if setup.key not in KEYS:
        raise reviewers.Broken(f"the Claude Code reviewer driver serves {' and '.join(KEYS)}, "
                               f"not `{setup.key}`.")
    return local(setup, model, root) if setup.local else hosted(setup, model)
