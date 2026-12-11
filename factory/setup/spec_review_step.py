"""The optional spec review in CI (#360): asked once, in the Models stage (#404: where the review
runs, SPEC_REVIEW_WHERE); this stage reads that answer. In CI it stores the checker model's three
secrets with `gh secret set` (the address and the name on its standard input, the key at gh's
own prompt) and sets the repository variables SPEC_REVIEW_ENABLED and DRIFT_ENABLED. No value
is ever on a command line, on the screen or in the log. See docs/guides/checkers.md."""
from __future__ import annotations

import json

import checker_model
import config_file
import model_profiles
from setup import state
from setup.new_project_path import answers, save_answer
from setup.stages import Context, Stage, Stopped

TITLE = "Spec review in CI"
SECRETS = ("CHECKER_MODEL_URL", "CHECKER_MODEL_NAME", "CHECKER_MODEL_KEY")
VARIABLES = ("SPEC_REVIEW_ENABLED", "DRIFT_ENABLED")
AGREE_OFF = ("The spec review was answered no before, so SPEC_REVIEW_WHERE is now off in "
             ".factory/config.env. ./factory-setup --ai turns it on.")
INTRO = ("The spec review runs in CI (your answer in Models): on each pull request a checker "
         "model reads the change against the specs and posts the status factory/spec-review; "
         "once a week it looks for drift on main. It needs an OpenAI-style model endpoint: its "
         "address, model name and key. No checker model yet? An empty line: off for now.")
OFF_NOW = ("The spec review is off for now: SPEC_REVIEW_WHERE=off in .factory/config.env. "
           "./factory-setup --ai turns it on.")
URL_QUESTION = "The checker model's address (the part before /chat/completions)"
NAME_QUESTION = "The checker model's name"
KEY_NOTE = "Paste the key at gh's prompt. It is kept as the secret CHECKER_MODEL_KEY."
URL_RULE = ("Give an https:// address, or http:// only to 127.0.0.1, localhost, [::1] or a "
            "private address (10/8, 172.16/12, 192.168/16, fd00::/8).")


def url_check(answer: str, resolve: checker_model.Resolve | None = None) -> str | None:
    """The address rule of checker_model.py (rule B). A host name is judged by what it
    resolves to now; the review checks it again at each call."""
    if answer.rstrip("/").endswith("/chat/completions"):
        return "Leave out /chat/completions: the review adds it."
    problem, _ = checker_model.address_problem(answer, resolve or checker_model._resolve)
    if problem == checker_model.UNRESOLVED:
        return "That host name could not be resolved. Check it and give it again."
    return URL_RULE if problem else None


def url_warning(answer: str, resolve: checker_model.Resolve | None = None) -> str | None:
    return checker_model.address_problem(answer, resolve or checker_model._resolve)[1]


def _name_check(answer: str) -> str | None:
    return None if answer else "Give the model's name."


def _repo(ctx: Context) -> str:
    repo = ctx.values.get("repo") or state.repo_from_origin(ctx.root)
    if not repo:
        raise Stopped("the GitHub repository is not known yet.")
    ctx.values["repo"] = repo
    return repo


def _stored(ctx: Context, repo: str) -> set[str]:
    code, text = ctx.run(["gh", "secret", "list", "--repo", repo, "--json", "name"], ctx.root)
    try:
        return {item["name"] for item in json.loads(text)} if code == 0 else set()
    except (ValueError, TypeError, KeyError):
        return set()


def _on(ctx: Context, repo: str, variable: str) -> bool:
    code, text = ctx.run(["gh", "variable", "get", variable, "--repo", repo], ctx.root)
    return code == 0 and text.strip() == "yes"


def _url_or_empty(answer: str) -> str | None:
    return None if not answer.strip() else url_check(answer)


def _off(ctx: Context, line: str) -> None:
    _write_off(ctx)
    ctx.say(line)
    ctx.values["spec_review"] = "off"


def _write_off(ctx: Context) -> None:
    """SPEC_REVIEW_WHERE=off in .factory/config.env: the line replaced, or added at the end."""
    path = ctx.root / model_profiles.CONFIG
    try:
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    except OSError:
        raise Stopped(f"{model_profiles.CONFIG} cannot be read.") from None
    line = f"{model_profiles.WHERE_KEY}=off\n"
    at = [i for i, one in enumerate(lines)
          if one.partition("=")[0].strip() == model_profiles.WHERE_KEY
          and not one.lstrip().startswith("#")]
    if at:
        lines[at[-1]] = line
    else:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append(line)
    path.write_text("".join(lines), encoding="utf-8")


def _where(ctx: Context) -> str:
    """SPEC_REVIEW_WHERE of .factory/config.env: `ci` when it is not set (today's way)."""
    path = ctx.root / model_profiles.CONFIG
    return model_profiles.where(config_file.read_config(path) if path.is_file() else {})


def switches_on(ctx: Context, repo: str) -> list[str]:
    """The CI switches (SPEC_REVIEW_ENABLED, DRIFT_ENABLED) that are `yes` on the repository."""
    return [name for name in VARIABLES if _on(ctx, repo, name)]


def stop_ci_switches(ctx: Context, repo: str) -> None:
    """With the review on this machine (or off) the CI switches must not be `yes`: the lines
    that turn them off, and after a yes they run here (set-up is the person, not an agent)."""
    on = switches_on(ctx, repo)
    if not on:
        return
    ctx.say(f"SPEC_REVIEW_WHERE is {_where(ctx)}, but CI still has {' and '.join(on)} on. "
            "The lines that turn them off:")
    commands = [["gh", "variable", "delete", name, "--repo", repo] for name in on]
    for command in commands:
        ctx.say("  " + " ".join(command))
    if not ctx.ask.yes("Run them now?", True):
        ctx.say("Run them yourself: until then CI reviews too.")
        return
    for command in commands:
        code, _ = ctx.run(command, ctx.root)
        if code != 0:
            raise Stopped(f"{command[3]} could not be deleted (gh ended with {code}).")
    ctx.say("The CI spec review and drift check are off.")


def _done(ctx: Context) -> bool:
    where = _where(ctx)
    if where != "ci":
        # The review runs on this machine (make spec-review, make drift) or nowhere: nothing
        # is set in CI. Only switches left on from before need this stage.
        repo = ctx.values.get("repo") or state.repo_from_origin(ctx.root)
        ctx.values["spec_review"] = where
        return not (repo and switches_on(ctx, repo))
    if answers(ctx).get("spec_review") == "no":
        return False        # #404: an older no with SPEC_REVIEW_WHERE=ci written: _do settles it
    repo = _repo(ctx)
    if all(_on(ctx, repo, name) for name in VARIABLES) and set(SECRETS) <= _stored(ctx, repo):
        ctx.values["spec_review"] = "yes"
        return True
    return False


def _set_secret(ctx: Context, repo: str, name: str, value: str | None) -> None:
    command = ["gh", "secret", "set", name, "--repo", repo]
    if value is None:
        code, output = ctx.run(command, ctx.root, interactive=True)
    else:
        code, output = ctx.run(command, ctx.root, stdin=value)
    if code != 0:
        raise Stopped(f"the secret {name} could not be stored (gh ended with {code}).")


def _do(ctx: Context) -> None:
    if _where(ctx) != "ci":
        stop_ci_switches(ctx, _repo(ctx))
        return
    if answers(ctx).get("spec_review") == "no":
        # #404: an older set-up's no, with SPEC_REVIEW_WHERE=ci written: the no wins, and the
        # settings are made to agree.
        _off(ctx, AGREE_OFF)
        return
    ctx.say(INTRO)
    repo = _repo(ctx)
    url = ctx.ask.text(URL_QUESTION, None, check=_url_or_empty)
    if not url.strip():
        _off(ctx, OFF_NOW)      # review M2: no checker model yet
        return
    if warning := url_warning(url):
        ctx.say(warning)
    name = ctx.ask.text(NAME_QUESTION, None, check=_name_check)
    _set_secret(ctx, repo, "CHECKER_MODEL_URL", url)
    _set_secret(ctx, repo, "CHECKER_MODEL_NAME", name)
    ctx.say(KEY_NOTE)
    _set_secret(ctx, repo, "CHECKER_MODEL_KEY", None)
    missing = [one for one in SECRETS if one not in _stored(ctx, repo)]
    if missing:
        raise Stopped(f"the secret {', '.join(missing)} is not stored on {repo}.")
    for variable in VARIABLES:
        code, _ = ctx.run(["gh", "variable", "set", variable, "--body", "yes", "--repo", repo],
                          ctx.root)
        if code != 0:
            raise Stopped(f"{variable} could not be set (gh ended with {code}).")
    save_answer(ctx, "spec_review", "yes")
    ctx.values["spec_review"] = "yes"


def spec_review_stage() -> Stage:
    return Stage(TITLE, _done, _do)
