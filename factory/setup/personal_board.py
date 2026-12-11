"""Path 1's Board stage on a personal account (issue #407): the board is made with the person's
own gh sign-in (scope `project`, since #396), and no token is asked for or stored. The set-up
issue's card goes on it, the built-in Done workflows are read, and one line gives the URL.
An organization's Board stage is in github_steps.py, as before."""
from __future__ import annotations

import board_personal
import new_project
from board import GhError
from board_project import Board, BoardError
from setup.stages import Context, Stopped
from setup.starter_text import get_setting, set_setting


def _steps():
    from setup import github_steps
    return github_steps


def done(ctx: Context, repo: str) -> bool:
    """Both settings are set and name this repository's owner (the starter's own values, left
    by a reset, are not this board)."""
    config = _steps()._config(ctx)
    owner = (get_setting(config, "BOARD_OWNER") or "").strip()
    number = (get_setting(config, "BOARD_PROJECT") or "").strip()
    return bool(number) and owner.lower() == repo.split("/")[0].lower()


def _settings(ctx: Context, owner: str, number: int) -> None:
    steps = _steps()
    try:
        config = new_project.empty_board_settings(steps._config(ctx))
        config = set_setting(config, "BOARD_OWNER", owner)
        steps._write_config(ctx, set_setting(config, "BOARD_PROJECT", str(number)))
    except (new_project.StepError, ValueError) as problem:
        raise Stopped(str(problem)) from None


def _setup_card(ctx: Context, gh, repo: str, owner: str, number: int) -> None:
    """The set-up issue's card, In progress: the set-up is that work. Best effort."""
    issue = ctx.values.get("issue", "")
    if not issue.isdigit():
        return
    try:
        Board(gh, owner, number).move(repo, int(issue), board_personal.STARTED)
    except (GhError, BoardError, KeyError, ValueError, TypeError, AttributeError) as problem:
        ctx.say(f"  The card of #{issue} could not be added ({problem}); add it on the board.")


def _workflows(ctx: Context, gh, owner: str, number: int) -> None:
    try:
        off = board_personal.workflows_off(gh, owner, number)
    except (GhError, KeyError, ValueError, TypeError, AttributeError) as problem:
        ctx.say(f"  The built-in workflows could not be read ({problem}); check them at "
                f"{board_personal.project_url(owner, number)}/workflows.")
        return
    ctx.say(board_personal.workflow_line(owner, number, off))


def do(ctx: Context, repo: str) -> None:
    steps = _steps()
    made = steps._make_board(ctx, repo)
    owner, number = made["owner"], int(made["number"])
    _settings(ctx, owner, number)
    ctx.say(f"The board: {board_personal.project_url(owner, number)} (BOARD_OWNER and "
            f"BOARD_PROJECT in {new_project.CONFIG}).")
    gh = steps.RunGh(ctx)
    _setup_card(ctx, gh, repo, owner, number)
    _workflows(ctx, gh, owner, number)
    for line in board_personal.TOKEN_LINES:
        ctx.say(line)
