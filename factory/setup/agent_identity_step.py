"""`./factory-setup --add agent-identity`: the agent's own GitHub login (issue #340).

It asks the agent's login (a machine user the owner made on GitHub) and its fine-grained token,
with echo off. It checks the token with `gh api user` (the token in the child's environment,
never on its command line), then writes AGENT_LOGIN to .factory/config.env and the token to
~/.config/factory/agent-token (folder 700, file 600). It never prints the token and never logs
it. See docs/guides/agent-identity.md.
"""
from __future__ import annotations

import os
from pathlib import Path

import agent_identity as ai
import config_file
from setup.stages import Context, Stage, Stopped
from setup.starter_text import get_setting, set_setting

TITLE = "Agent identity"
CONFIG = Path(".factory") / "config.env"
STEPS = [
    "The agent gets a GitHub login of its own, so GitHub's record shows who set each label.",
    "On GitHub, as the owner (the guide has each click: " + ai.GUIDE + "):",
    "  1. Make a machine user: a second GitHub account for the agent, with its own email.",
    "  2. Invite it to the organization as a member, then give it the role Write on this "
    "repository (not Maintain, not Admin); accept the invitation as that user. A repository "
    "of a personal account is not supported: a fine-grained token cannot reach it.",
    "  3. As that user, make a fine-grained token for this repository only, with an expiry: "
    "Contents, Pull requests and Issues read and write; Metadata read. No Administration, "
    "no Workflows.",
]
LOGIN_QUESTION = "The agent's GitHub login (the machine user)"
TOKEN_QUESTION = "The agent's fine-grained token (paste it; it is not shown)"
KNOWN_LOGIN = ("AGENT_LOGIN is {login}. Paste the token of {login}: made while signed in as "
               "that account (" + ai.GUIDE + ", step 2), by whoever holds it. One token per "
               "machine is best: each can be revoked on its own.")


def _home(ctx: Context) -> Path:
    return Path(ctx.values.get("home") or Path.home())


def _config(ctx: Context) -> dict[str, str]:
    return config_file.read_config(ctx.root / CONFIG)


def _call(ctx: Context) -> ai.Call:
    return lambda command, env: ctx.run(command, ctx.root, env=env)


def _repo(ctx: Context) -> str:
    repo = ctx.values.get("repo") or ai.origin_repo(ctx.root)
    if not repo:
        raise Stopped("origin is not a GitHub repository, so the agent's access to it cannot "
                      "be checked. Set origin to the project's GitHub address first.")
    return repo


def _done(ctx: Context) -> bool:
    login = ai.agent_login(_config(ctx))
    home = _home(ctx)
    if not login or ai.token_problem(home) is not None:
        return False
    try:
        token = ai.read_token(home)
    except (OSError, ValueError):
        return False
    return ai.token_check(token, login, _repo(ctx), _call(ctx), os.environ) is None


def _login_problem(answer: str) -> str | None:
    return None if ai.LOGIN.fullmatch(answer.strip()) else (
        "A GitHub login: letters, digits and single dashes, for example acme-agent.")


def _not_an_approver(ctx: Context, login: str) -> None:
    if login in ai.approvers(_config(ctx)):
        raise Stopped(f"{login} is in QUEUE_APPROVERS. The agent's login must never approve: "
                      "use a separate machine user, or take it out of QUEUE_APPROVERS first.")


def _save_login(ctx: Context, login: str) -> None:
    path = ctx.root / CONFIG
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if get_setting(text, "AGENT_LOGIN") is None:
        text += ("" if text.endswith("\n") or not text else "\n") + f"AGENT_LOGIN={login}\n"
    else:
        text = set_setting(text, "AGENT_LOGIN", login)
    path.write_text(text, encoding="utf-8")
    ctx.say(f"AGENT_LOGIN={login} is now in .factory/config.env. Commit it in a pull request, "
            "so the queue and `make doctor` on every machine know it.")


def _do(ctx: Context) -> None:
    login = ai.agent_login(_config(ctx))
    repo = _repo(ctx)
    if login:
        _not_an_approver(ctx, login)
        ctx.say(KNOWN_LOGIN.format(login=login))
    else:
        for line in STEPS:
            ctx.say(line)
        login = ctx.ask.text(LOGIN_QUESTION, None, _login_problem).strip().lower()
        _not_an_approver(ctx, login)
    token = ctx.ask.secret(TOKEN_QUESTION).strip()
    problem = ai.token_format_problem(token)
    if problem:
        raise Stopped(problem)
    problem = ai.token_check(token, login, repo, _call(ctx), os.environ)
    if problem:
        raise Stopped(f"{problem}. Then run this again.")
    if ai.agent_login(_config(ctx)) != login:
        _save_login(ctx, login)
    try:
        ai.save_token(_home(ctx), token)
    except (OSError, ValueError) as error:
        raise Stopped(f"the token could not be saved: {error}") from None
    ctx.say(f"The token is in {ai.SHOWN} (only you can read it). New Claude Code sessions in "
            f"this project use {login}; for Codex or OpenCode start them with "
            "factory/scripts/as_agent.sh. `make doctor` checks it.")


def stage() -> Stage:
    return Stage(TITLE, _done, _do)
