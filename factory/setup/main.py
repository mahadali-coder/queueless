"""./factory-setup: one script that sets up a project. See docs/designs/factory-setup.md."""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import child_env
from setup import agent_identity_step, machine, models_step, state
from setup.ask import TerminalAsk
from setup.first_push import first_push_stages
from setup.github_steps import github_stages
from setup.machine import machine_stages
from setup.new_project_path import new_project_stages
from setup.run import LoggedRun, default_log
from setup.runner_step import runner_stage
from setup.screen import Screen, call
from setup.stages import Ask, Context, Run, run_stages, total_line
from setup.summary import BACKLOG, renew_lines

ROOT = Path(__file__).resolve().parents[2]
PATHS = ["New project", "Add to an existing repository", "Update", "Production"]
PART_NAMES = ["production", "runner", "agent-identity", "protection", "board-env", "parts"]
BUILT_PARTS = ("runner", "agent-identity")
FINISHED = "This clone is already the project {name}; there is nothing to set up here."
TEAMMATE = ("To work in it: ./install.sh, sign in to the AI tool, then talk to the agent "
            "(make next N=<n> starts the spec step, then the build after spec-approved). "
            "./factory-setup --ai sets the models: the model you host and the checker on this "
            "machine, and the profile in .factory/config.env, which it changes for everyone.")


# #403: a new project starts from the latest release; the README's clone takes it.
STARTER = "ElevexAISystems/factory-starter"
FROM_RELEASE = "Starting from the release {tag}."
FROM_TEST_TAG = ("Starting from the test tag {tag}: a release branch's head, to check set-up "
                 "before the release (docs/guides/releasing.md).")
NOT_RELEASE = ("This clone is not at a release, so every factory test runs on the first push. "
               "For the latest release: TAG=$(gh release view -R {repo} --json tagName -q "
               '.tagName); gh repo clone {repo} <name> -- --branch "$TAG"')


def say_release(ctx: Context) -> None:
    """Before the first commit: the release this clone is at, or one line when it is at none."""
    tag = state.release_tag(ctx.root)
    if tag:
        ctx.values["release"] = tag
        ctx.say(FROM_RELEASE.format(tag=tag))
        return
    test = state.test_tag(ctx.root)
    if test:
        ctx.say(FROM_TEST_TAG.format(tag=test))
        return
    found = state.remote_repo(ctx.root, "starter") or state.remote_repo(ctx.root, "origin")
    ctx.say(NOT_RELEASE.format(repo="/".join(found) if found else STARTER))


def not_built(what: str) -> int:
    print(f"{what} is not built yet. It is on the list in issue {BACKLOG}.")
    return 2


def new_project(ctx: Context, name: str | None) -> int:
    """Path 1: the machine, the local stages, the GitHub stages, then the first commit, the
    first push, the first CI run and the summary. A clone of a project that is already set up
    (a teammate's, or the owner's after the first pull request merged) stops at once."""
    if state.set_up_already(ctx.root):
        ctx.say(FINISHED.format(name=state.project_name(ctx.root) or ctx.root.name))
        ctx.say(TEAMMATE)
        return 0
    begun = time.monotonic()
    if state.first_commit(ctx.root) is None:
        say_release(ctx)
    code = run_stages(ctx, machine_stages() + new_project_stages(name) + github_stages()
                      + first_push_stages())
    if code == 0:       # the whole set-up's time, on screen (#382); each stage's is in the log
        call(ctx.say, "outcome", total_line(ctx, time.monotonic() - begun, "every stage done"))
    return code


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="factory-setup", description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--new", metavar="NAME", help="turn this clone into the project NAME")
    group.add_argument("--existing", metavar="PATH",
                       help="add the factory to the repository at PATH")
    group.add_argument("--update", metavar="PATH", help="bring the project at PATH up to date")
    group.add_argument("--add", choices=PART_NAMES, help="set up one part later")
    group.add_argument("--ai", action="store_true",
                       help="set up or change the models: the mode, the harness, the model you "
                            "host and the checker model")
    group.add_argument("--join", metavar="PATH", help="set up a teammate's machine for PATH")
    group.add_argument("--renew-board-token", action="store_true",
                       help="replace the board token (not built yet)")
    cli.add_argument("--keep-history", action="store_true",
                     help="with --new: build on the starter's history (updates by git merge) "
                          "instead of a fresh one")
    cli.add_argument("--verbose", action="store_true", help="accepted; has no effect yet")
    return cli


def give_back_the_persons_environment(environ=os.environ) -> None:
    """Put back what the person had before ./factory-setup (issues #421, #422).

    The wrapper adds factory/ and factory/scripts/ to PYTHONPATH so that this Python finds its
    code, and `uv run` adds its own environment (VIRTUAL_ENV, factory/.venv/bin on PATH, UV,
    UV_RUN_RECURSION_DEPTH, and LC_CTYPE where Python coerced the C locale); all that has done
    its work by now. What set-up starts (make check, git, gh, the installer) gets the person's
    own values, or none, as if it were run by hand. PATH keeps ~/.local/bin, which the wrapper
    adds on purpose: uv and the tools the installer gets are there. The PATH from before that
    folder goes to ./install.sh only (setup.machine.SHELL_PATH, #432).
    """
    child_env.give_back(environ)
    machine.keep_shell_path(environ)


def main(argv: list[str] | None = None, ask: Ask | None = None,
         run: Run | None = None) -> int:
    give_back_the_persons_environment()
    args = parser().parse_args(argv)
    if args.keep_history and (args.existing or args.update or args.add or args.ai or args.join
                              or args.renew_board_token):
        print("--keep-history goes with --new only.")
        return 2
    if args.existing:
        return not_built("Adding to an existing repository")
    if args.update:
        return not_built("Update")
    if args.add and args.add not in BUILT_PARTS:
        return not_built(f"Setting up {args.add}")
    if args.join:
        return not_built("Joining a project")
    if args.renew_board_token:
        print(f"Renewing the board token is not built yet (issue {BACKLOG}). By hand:")
        for line in renew_lines(state.repo_from_origin(ROOT) or "<owner/name>"):
            print(line)
        return 2

    log = default_log(ROOT.name)
    screen = Screen()
    ctx = Context(root=ROOT, ask=ask or TerminalAsk(margin=lambda: screen.margin),
                  run=run or LoggedRun(log, say=screen), say=screen,
                  values={**({"verbose": "1"} if args.verbose else {}),
                          **({"keep_history": "yes"} if args.keep_history else {})}, log=log)
    if args.add == "runner":
        return run_stages(ctx, [runner_stage()])
    if args.add == "agent-identity":
        return run_stages(ctx, [agent_identity_step.stage()])
    if args.ai:
        return run_stages(ctx, [models_step.models_stage(again=True)])
    if args.new:
        return new_project(ctx, args.new)
    choice = ctx.ask.choose("What do you want to do?", PATHS, 0)
    if choice == 0:
        return new_project(ctx, None)
    return not_built(("", "Adding to an existing repository", "Update", "Production")[choice])


if __name__ == "__main__":
    sys.exit(main())
