"""The optional CI runner of your own. The setup only asks, looks at GitHub's list of runners
and sets the repository variable CI_RUNNER. It never registers a runner: it never runs
config.sh, never sees a registration token and never uses sudo."""
from __future__ import annotations

import json

from setup import state
from setup.new_project_path import answers, save_answer
from setup.stages import Context, Stage, Stopped, Waiting

QUESTION = ("Run CI on a machine of your own instead of GitHub's? It saves GitHub Actions "
            "minutes; only for a private repository whose members you trust, on a machine "
            "that does nothing else.")
KEEP_WAITING = "Keep waiting for your runner?"
PUBLIC = ("This is a public repository: a self-hosted runner could run strangers' pull request "
          "code, so CI stays on GitHub's runners.")
ONLINE_QUESTION = "Is the runner online now?"
# #404: on the new-project path this is a default, not a question.
DEFAULT_LINE = ("CI runs on GitHub's runners. To use a runner of your own later: "
                "./factory-setup --add runner (docs/guides/ci-runner.md).")
WAITING = ("Run ./factory-setup again when the runner is online, or answer No to keep "
           "GitHub's runners.")
STEPS = [
    "No runner of yours is online for this repository yet. To add one:",
    "  1. On GitHub open the repository's Settings > Actions > Runners > New self-hosted "
    "runner (Linux, x64).",
    "  2. On the runner machine, as the user that will own the runner, run the commands "
    "GitHub shows. The token is only on GitHub's page: do not paste it here.",
    "  3. Make it a service, as in step 3 of docs/guides/ci-runner.md, so it keeps running.",
]


def _repo(ctx: Context) -> str:
    repo = ctx.values.get("repo") or state.repo_from_origin(ctx.root)
    if not repo:
        raise Stopped("the GitHub repository is not known yet.")
    ctx.values["repo"] = repo
    return repo


def _done(ctx: Context) -> bool:
    kept = answers(ctx).get("ci_runner")
    if kept not in ("github", "self-hosted"):
        return False
    ctx.values["ci_runner"] = kept
    if kept == "github":
        return True
    code, text = ctx.run(["gh", "variable", "get", "CI_RUNNER", "--repo", _repo(ctx)], ctx.root)
    return code == 0 and text.strip() == "self-hosted"


def _online(ctx: Context, repo: str) -> bool:
    code, output = ctx.run(["gh", "api", f"repos/{repo}/actions/runners"], ctx.root)
    if code != 0:
        line = output.strip().splitlines()[-1] if output.strip() else "no answer"
        raise Stopped(f"the list of runners could not be read: {line}")
    try:
        runners = json.loads(output).get("runners", [])
    except (ValueError, AttributeError):
        raise Stopped("the list of runners could not be read: GitHub's answer was not "
                      "understood.") from None
    return any(one.get("status") == "online"
               and "self-hosted" in [label.get("name") for label in one.get("labels", [])]
               for one in runners)


def _github(ctx: Context, line: str) -> None:
    save_answer(ctx, "ci_runner", "github")
    ctx.values["ci_runner"] = "github"
    ctx.say(line)


def _default(ctx: Context) -> None:
    """The new-project path: GitHub's runners, said in one line (a runner chosen by an older
    set-up that is still waiting goes on as before)."""
    if answers(ctx).get("ci_runner") == "self-hosted":
        _do(ctx)
        return
    _github(ctx, DEFAULT_LINE)


def _do(ctx: Context) -> None:
    repo = _repo(ctx)
    if answers(ctx).get("ci_runner") == "self-hosted":
        if not ctx.ask.yes(KEEP_WAITING, True):
            save_answer(ctx, "ci_runner", "github")
            ctx.values["ci_runner"] = "github"
            ctx.say("CI stays on GitHub's runners.")
            return
    else:
        if "visibility" not in ctx.values:
            from setup.github_steps import _visibility
            _visibility(ctx, repo)
        if ctx.values.get("visibility") == "public":
            save_answer(ctx, "ci_runner", "github")
            ctx.values["ci_runner"] = "github"
            ctx.say(PUBLIC)
            return
        if not ctx.ask.yes(QUESTION, False):
            save_answer(ctx, "ci_runner", "github")
            ctx.values["ci_runner"] = "github"
            ctx.say("CI stays on GitHub's runners.")
            return
        save_answer(ctx, "ci_runner", "self-hosted")
    if not _online(ctx, repo):
        for line in STEPS:
            ctx.say(line)
        if not ctx.ask.yes(ONLINE_QUESTION, False) or not _online(ctx, repo):
            raise Waiting(WAITING)
    code, output = ctx.run(["gh", "variable", "set", "CI_RUNNER", "--body", "self-hosted",
                            "--repo", repo], ctx.root)
    if code != 0:
        raise Stopped(f"CI_RUNNER could not be set: {output.strip() or 'no answer'}")
    ctx.values["ci_runner"] = "self-hosted"


def runner_stage(ask: bool = True) -> Stage:
    """`ask`: `./factory-setup --add runner` asks; the new-project path takes the default."""
    return Stage("CI runner", _done, _do if ask else _default)
