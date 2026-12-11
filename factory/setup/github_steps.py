"""Path 1, the GitHub part: the repository and its remotes, the set-up issue, the labels and
the board. No token passes through this program: `gh` asks for it."""
from __future__ import annotations

import contextlib
import datetime
import json
import os
import re
from pathlib import Path
from typing import Any

import board_setup
import new_project
from board import GhError
from setup import personal_board, state
from setup.new_project_path import _login, _name, answers, owner_stages, save_answer
from setup.run import open_log
from setup.stages import Context, Stage, Stopped, Waiting
from setup.starter_text import get_setting, set_setting
from setup.summary import TOKEN_PAGE, renew_lines

HOST = "github.com"
VISIBILITIES = ("private", "public", "internal")
TEMPLATE = ".github/ISSUE_TEMPLATE/task.md"
LABELS_SCRIPT = "factory/scripts/labels.sh"
LABEL_LINE = re.compile(r"^label\s+(\S+)\s", flags=re.M)
TOKEN_DAYS = 90
ORG_TOKENS = board_setup.ORG_TOKENS
NOT_YET = "The GitHub repository is still to do. Run ./factory-setup again when you want it."
ISSUE_TEXT = {
    "What to build": "Set up {name} from the factory starter with ./factory-setup: the local "
                     "files, the GitHub repository, the labels, the board and the first push.",
    "Acceptance points": "- [ ] `./factory-setup` ends with \"All set.\".\n"
                         "- [ ] The first CI run on `main` is green.",
    "Starting points": "`docs/designs/factory-setup.md`",
    "How we know it is done": "none: the acceptance points only",
    "Spec": "none: the set-up is not a `make next` task, so it has no spec step; the "
            "acceptance points above are its check",
    "Branch": "The first commit goes straight to `main` of the new, empty repository, and "
              "says `Refs #<this issue>`.",
    "Notes": "Opened by ./factory-setup.",
}


def _say_line(output: str) -> str:
    """The first non-empty line of a child's output, for one line on the screen."""
    return next((line.strip() for line in output.splitlines() if line.strip()), "no reason given")


def _remotes(ctx: Context) -> list[str]:
    code, text = ctx.run(["git", "remote"], ctx.root)
    return text.split() if code == 0 else []


def _repo(ctx: Context) -> str:
    repo = ctx.values.get("repo") or state.repo_from_origin(ctx.root)
    if not repo:
        raise Stopped("the GitHub repository is not known yet.")
    ctx.values["repo"] = repo
    return repo


def _owner_type(ctx: Context, repo: str) -> str:
    if not ctx.values.get("owner_type"):
        code, text = ctx.run(["gh", "api", f"repos/{repo}", "-q", ".owner.type"], ctx.root)
        kind = text.strip()
        if code != 0 or kind not in ("Organization", "User"):
            raise Stopped(f"GitHub did not say who owns {repo}. See {ctx.log}.")
        ctx.values["owner_type"] = kind
    return ctx.values["owner_type"]


def _repo_check(answer: str) -> str | None:
    return None if board_setup.REPO_NAME.fullmatch(answer) else \
        "Please type it as owner/name, like acme/my-shop."


REPO_PART = re.compile(r"[\w.-]+")
OTHER_NAME = ("Another name for the repository (under {owner}; an empty line: choose the owner "
              "again)")
TAKEN = "{repo} is taken: it is not an empty repository of yours."
# #413: GitHub deletes a pull request's branch once it is merged
BRANCHES_ON = ("Merged branches are deleted on GitHub (delete_branch_on_merge); locally, git "
               "fetch --prune drops their remote names.")
BRANCHES_LATER = ("Merged branches stay on GitHub for now: {cause}. Later: gh repo edit {repo} "
                  "--delete-branch-on-merge")
BRANCHES_ADMIN = "the setting needs an admin of {repo}; an admin runs the command"
BRANCHES_SIGNED_OUT = "gh is not signed in (gh auth login)"
BRANCHES_OFFLINE = "GitHub cannot be reached (check the network)"


def _name_part_check(owner: str):
    """The name alone (#404): the owner is chosen already. Empty: back to the owner list."""
    def check(answer: str) -> str | None:
        if not answer or REPO_PART.fullmatch(answer):
            return None
        return f"Type the name alone, like my-shop: it goes under {owner}."
    return check


# --- 1. GitHub repository

def _set_default(ctx: Context, repo: str) -> None:
    """gh's default repository for this clone. A stop right after `git remote add` left it
    unset, so a later run sets it too, when it is not `repo` already."""
    code, text = ctx.run(["gh", "repo", "set-default", "--view"], ctx.root)
    if code == 0 and text.strip() == repo:
        return
    if ctx.run(["gh", "repo", "set-default", repo], ctx.root)[0] != 0:
        raise Stopped(f"gh could not make {repo} the default repository. See {ctx.log}.")


def _visibility(ctx: Context, repo: str) -> None:
    """GitHub's word for the repository (private, public, internal), lowercase; empty when
    GitHub did not say."""
    code, text = ctx.run(["gh", "api", f"repos/{repo}", "-q", ".visibility"], ctx.root)
    word = text.strip().lower()
    ctx.values["visibility"] = word if code == 0 and word in VISIBILITIES else ""


def _first_push_made(ctx: Context) -> bool:
    """True once the first commit (the one after the starter's main with a `Refs #` line; a
    project's first commit has no `Step:` line, issue #333) is in `origin/main`. Read here,
    with git alone."""
    base = state.base_ref(ctx.root)
    if base is None:
        return False
    code, text = ctx.run(["git", "log", "--format=%H", "--grep=^Refs #[0-9]", f"{base}..HEAD"],
                         ctx.root)
    commits = text.split() if code == 0 else []
    if not commits:
        return False
    return ctx.run(["git", "merge-base", "--is-ancestor", commits[-1],
                    "refs/remotes/origin/main"], ctx.root)[0] == 0


def _usable(ctx: Context, repo: str) -> bool:
    """A repository the set-up may write to: empty and the person's own, or already holding
    the first push."""
    return _first_push_made(ctx) or _empty_and_mine(ctx, repo)


NOT_USABLE = ("{repo} is not an empty repository that you own. The set-up writes an issue, "
              "labels, variables and a board to a new, empty repository only.")


def _repo_done(ctx: Context) -> bool:
    repo = state.repo_from_origin(ctx.root)
    if not repo or ctx.run(["gh", "repo", "view", repo, "--json", "name"], ctx.root)[0] != 0:
        return False
    if not _usable(ctx, repo):
        raise Stopped(NOT_USABLE.format(repo=repo) + " Point origin at a new, empty "
                      "repository of yours, then run ./factory-setup again.")
    _set_default(ctx, repo)
    ctx.values["repo"] = repo
    _visibility(ctx, repo)
    _owner_type(ctx, repo)
    return True


def _choose_owner(ctx: Context) -> str:
    """The person's own account first and the default (#404); then their organisations."""
    login = _login(ctx)
    code, text = ctx.run(["gh", "api", "user/orgs", "-q", ".[].login"], ctx.root)
    orgs = [line.strip() for line in text.splitlines() if line.strip()] if code == 0 else []
    owners = [login, *[org for org in orgs if org != login]]
    if len(owners) == 1:
        return login
    return owners[ctx.ask.choose("Who owns the new repository?", owners, 0)]


def _url(ctx: Context, repo: str) -> str:
    code, text = ctx.run(["gh", "config", "get", "git_protocol", "-h", HOST], ctx.root)
    if code == 0 and text.strip() == "ssh":
        return f"git@{HOST}:{repo}.git"
    return f"https://{HOST}/{repo}.git"


def _empty_and_mine(ctx: Context, repo: str) -> bool:
    code, empty = ctx.run(["gh", "repo", "view", repo, "--json", "isEmpty", "-q", ".isEmpty"],
                          ctx.root)
    if code != 0 or empty.strip() != "true":
        return False
    code, admin = ctx.run(["gh", "api", f"repos/{repo}", "-q", ".permissions.admin"], ctx.root)
    return code == 0 and admin.strip() == "true"


def _create(ctx: Context, owner: str, name: str, confirm: bool = True) -> str | None:
    """Creates owner/name, or uses an empty one of the person's. It looks first (#404): a name
    that exists is never tried with `gh repo create`. A name that is taken (or an empty one the
    person does not want) asks for another name under the same owner; an empty line goes back
    to the owner list. `confirm`: ask before the first create. None: the person said no to it.
    Nothing local changes here."""
    while True:
        repo = f"{owner}/{name}"
        code, output = ctx.run(["gh", "repo", "view", repo, "--json", "name"], ctx.root)
        if code == 0:
            if _empty_and_mine(ctx, repo):
                if ctx.ask.yes(f"{repo} already exists and is empty. Use it?", True):
                    return repo
            else:
                ctx.say(TAKEN.format(repo=repo))
        elif _missing(output):
            if confirm and not ctx.ask.yes(f"Create {repo} as a private repository?", True):
                return None
            code, output = ctx.run(["gh", "repo", "create", repo, "--private"], ctx.root)
            if code == 0:
                return repo
            ctx.say(f"{repo} could not be made: {_say_line(output)}")
        else:
            # review M5: offline or signed out: another name would not help
            raise Stopped(f"{repo} cannot be read on GitHub: {_say_line(output)} Check the "
                          "network and gh auth status, then run ./factory-setup again.")
        confirm = False         # a name the person typed is theirs to make
        answer = ctx.ask.text(OTHER_NAME.format(owner=owner), None,
                              _name_part_check(owner)).strip()
        if answer:
            name = answer
        else:
            owner, name = _choose_owner(ctx), _name(ctx)


def _connect(ctx: Context, repo: str) -> None:
    """`origin` becomes the new repository; updates come from the starter repository, as the
    git remote `starter`."""
    remotes = _remotes(ctx)
    if "starter" not in remotes and "origin" in remotes:
        if ctx.run(["git", "remote", "rename", "origin", "starter"], ctx.root)[0] != 0:
            raise Stopped(f"git could not rename the remote origin to starter. See {ctx.log}.")
        remotes = _remotes(ctx)
    if "origin" not in remotes:
        if ctx.run(["git", "remote", "add", "origin", _url(ctx, repo)], ctx.root)[0] != 0:
            raise Stopped(f"git could not add the remote origin. See {ctx.log}.")
    elif state.repo_from_origin(ctx.root) != repo:
        raise Stopped(f"the remote origin points somewhere else, not at {repo}. Check "
                      "`git remote -v`.")
    if ctx.run(["gh", "repo", "set-default", repo], ctx.root)[0] != 0:
        raise Stopped(f"gh could not make {repo} the default repository. See {ctx.log}.")
    ctx.values["repo"] = repo
    ctx.values.pop("owner_type", None)
    _owner_type(ctx, repo)
    _visibility(ctx, repo)


def _missing(output: str) -> bool:
    low = output.lower()
    return "could not resolve to a repository" in low or "http 404" in low


def _resume_repo(ctx: Context) -> str:
    """A stop between the two remote commands: the repository exists, `origin` is gone. A typed
    name passes the same checks as a new one; one that does not exist can be created."""
    default = ctx.values.get("repo") or f"{_login(ctx)}/{_name(ctx)}"
    while True:
        repo = ctx.ask.text("The project's repository on GitHub (owner/name)", default,
                            _repo_check)
        problems = new_project.name_problems(repo.split("/")[-1])
        if problems:
            ctx.say(problems[0])
            continue
        code, output = ctx.run(["gh", "repo", "view", repo, "--json", "name"], ctx.root)
        if code == 0:
            if _usable(ctx, repo):
                return repo
            ctx.say(NOT_USABLE.format(repo=repo))
        elif _missing(output):
            ctx.say(f"{repo} does not exist on GitHub.")
            if ctx.ask.yes(f"Create {repo} as a private repository?", True):
                made = _create(ctx, *repo.split("/", 1), confirm=False)
                if made:
                    return made
        else:
            ctx.say(f"{repo} cannot be read: {_say_line(output)}")


def _repo_do(ctx: Context) -> None:
    remotes = _remotes(ctx)
    if "starter" in remotes and "origin" not in remotes:
        _connect(ctx, _resume_repo(ctx))
        return
    if "starter" in remotes:
        raise Stopped(f"the remote origin ({state.repo_from_origin(ctx.root) or 'not GitHub'}) "
                      "cannot be read on GitHub. Check `git remote -v` and `gh auth status`.")
    if "origin" not in remotes:
        raise Stopped("this clone has no remote origin (the starter). Clone the starter again.")
    repo = _create(ctx, _choose_owner(ctx), _name(ctx))
    if repo is None:
        raise Waiting(NOT_YET)
    _connect(ctx, repo)


# --- 2. Set-up issue

def _issue_done(ctx: Context) -> bool:
    number = state.setup_issue(ctx.run, ctx.root, _repo(ctx))
    if number is not None:
        ctx.values["issue"] = str(number)
    return number is not None


def issue_body(root: Path, name: str) -> str:
    """The Task template's headings, each with the set-up's own text."""
    try:
        template = (root / TEMPLATE).read_text(encoding="utf-8")
    except OSError:
        raise Stopped(f"{TEMPLATE} cannot be read.") from None
    headings = [line[3:].strip() for line in template.splitlines() if line.startswith("## ")]
    parts = [f"## {heading}\n\n" + ISSUE_TEXT.get(heading, "-").format(name=name)
             for heading in headings]
    return "\n\n".join(parts) + "\n"


def _issue_do(ctx: Context) -> None:
    repo = _repo(ctx)
    code, output = ctx.run(["gh", "issue", "create", "--repo", repo, "--title",
                            state.SETUP_ISSUE_TITLE, "--body",
                            issue_body(ctx.root, _name(ctx))], ctx.root)
    if code != 0:
        raise Stopped(f"the set-up issue could not be opened: {_say_line(output)}")
    found = re.search(r"/issues/(\d+)", output)
    number = found.group(1) if found else str(state.setup_issue(ctx.run, ctx.root, repo) or "")
    if not number:
        raise Stopped(f"the set-up issue was opened but cannot be found. See {ctx.log}.")
    ctx.values["issue"] = number
    ctx.say(f"Issue #{number}: {state.SETUP_ISSUE_TITLE}")
    _assign_issue(ctx, repo, number)


def _assign_issue(ctx: Context, repo: str, number: str) -> None:
    """Issue #410: the set-up issue is the person's own work. Best effort: one line on a
    failure, and set-up goes on."""
    code, output = ctx.run(["gh", "issue", "edit", number, "--repo", repo, "--add-assignee",
                            "@me"], ctx.root)
    if code != 0:
        ctx.say(f"The set-up issue #{number} is not assigned to you ({_say_line(output)}); "
                "assign it on GitHub if you want.")


# --- 3. Labels

def label_names(root: Path) -> list[str]:
    try:
        return LABEL_LINE.findall((root / LABELS_SCRIPT).read_text(encoding="utf-8"))
    except OSError:
        raise Stopped(f"{LABELS_SCRIPT} cannot be read.") from None


def _labels_done(ctx: Context) -> bool:
    code, text = ctx.run(["gh", "label", "list", "--repo", _repo(ctx), "--limit", "200",
                          "--json", "name"], ctx.root)
    try:
        have = {item["name"] for item in json.loads(text)} if code == 0 else set()
    except (ValueError, TypeError, KeyError):
        return False
    return set(label_names(ctx.root)) <= have


def _labels_do(ctx: Context) -> None:
    repo = _repo(ctx)
    code, output = ctx.run(["sh", LABELS_SCRIPT], ctx.root, env={**os.environ, "GH_REPO": repo})
    if code != 0:
        raise Stopped(f"the labels could not be made: {_say_line(output)}")


# --- 4. Board

class RunGh(board_setup.GhCli):
    """`board_setup`'s `Gh`, over `ctx.run`: the calls are logged, and tests answer them."""

    def __init__(self, ctx: Context):
        self.ctx = ctx

    def _run(self, command: list[str], body: dict | None) -> Any:
        data = json.dumps(body) if body is not None else None
        code, output = self.ctx.run(command, self.ctx.root, stdin=data)
        if code != 0:
            raise GhError(f"gh answered with an error: {_say_line(output)[:300]}",
                          not_found="HTTP 404" in output)
        try:
            return json.loads(output) if output.strip() else None
        except ValueError:
            raise GhError("gh gave an answer that is not JSON") from None


def _config(ctx: Context) -> str:
    try:
        return (ctx.root / new_project.CONFIG).read_text(encoding="utf-8")
    except OSError:
        raise Stopped(f"{new_project.CONFIG} cannot be read.") from None


def _write_config(ctx: Context, text: str) -> None:
    (ctx.root / new_project.CONFIG).write_text(text, encoding="utf-8")


def _board_settings(ctx: Context) -> list[str]:
    config = _config(ctx)
    return [get_setting(config, key) or "" for key in new_project.BOARD_SETTINGS]


def _secret_stored(ctx: Context, repo: str) -> bool:
    code, text = ctx.run(["gh", "secret", "list", "--repo", repo], ctx.root)
    return code == 0 and any(line.split()[:1] == [board_setup.SECRET]
                             for line in text.splitlines())


def _board_done(ctx: Context) -> bool:
    repo = _repo(ctx)
    if _owner_type(ctx, repo) == "User":
        return personal_board.done(ctx, repo)
    settings = _board_settings(ctx)
    if not (all(settings) and _secret_stored(ctx, repo)):
        return False
    expires = answers(ctx).get("token_expires")
    if expires:
        ctx.values["token_expires"] = expires
    return True


def _org_policy(ctx: Context, org: str) -> None:
    if ctx.ask.yes(f"Are you an owner of {org}?", False):
        return
    ctx.say(f"An owner of {org} must allow the board's token, at:")
    ctx.say(f"  {ORG_TOKENS.format(org=org)}")
    ctx.say("  Allow fine-grained personal access tokens, and approve the token if the "
            "organization asks for approval.")
    ctx.say("  Until it is approved, the board job on GitHub fails (red).")
    ctx.ask.wait(f"Ask an owner of {org} to do this.")


def _make_board(ctx: Context, repo: str) -> dict:
    with open_log(ctx.log) as handle, contextlib.redirect_stdout(handle):
        try:
            return board_setup.set_up(RunGh(ctx), repo)
        except GhError as problem:
            raise Stopped(f"the board could not be made: {problem}") from None
        except (KeyError, ValueError, TypeError):
            raise Stopped(f"GitHub's answer about the board was not understood. See {ctx.log}."
                          ) from None


def token_permission_lines(org: str) -> list[str]:
    """GitHub lists Projects under "Organization permissions", further down the page than the
    repository ones, and only when the organization allows fine-grained tokens."""
    return board_setup.permission_lines(org, True)


def _token(ctx: Context, org: str, repo: str) -> None:
    ctx.say(f"Make a fine-grained token for the board at {TOKEN_PAGE}")
    ctx.say(f"  Name: board-{_name(ctx)}. Owner: {org}. Repository access: only {repo}. "
            f"Expiry: {TOKEN_DAYS} days.")
    for line in token_permission_lines(org):
        ctx.say(line)
    ctx.ask.wait("Make the token and copy it.")
    ctx.say(f"Paste the token at gh's prompt. It is kept as the secret {board_setup.SECRET}.")
    code, _ = ctx.run(["gh", "secret", "set", board_setup.SECRET, "--repo", repo], ctx.root,
                      interactive=True)
    if code != 0 or not _secret_stored(ctx, repo):
        raise Stopped(f"the secret {board_setup.SECRET} is not stored on {repo}.")
    expires = (datetime.date.today() + datetime.timedelta(days=TOKEN_DAYS)).isoformat()
    ctx.values["token_expires"] = expires
    save_answer(ctx, "token_expires", expires)
    ctx.say(f"The token expires on {expires}. Before then, replace it by hand:")
    for line in renew_lines(repo):
        ctx.say(line)


def _board_do(ctx: Context) -> None:
    repo = _repo(ctx)
    if _owner_type(ctx, repo) == "User":
        personal_board.do(ctx, repo)
        return
    org = repo.split("/")[0]
    _org_policy(ctx, org)
    done = _make_board(ctx, repo)
    try:
        config = set_setting(_config(ctx), "BOARD_OWNER", done["owner"])
        _write_config(ctx, set_setting(config, "BOARD_PROJECT", str(done["number"])))
    except ValueError as problem:
        raise Stopped(str(problem)) from None
    ctx.say(f"The board: project {done['number']} of {done['owner']} "
            f"(BOARD_OWNER and BOARD_PROJECT in {new_project.CONFIG}).")
    _token(ctx, org, repo)


# --- Branch clean-up (#413)

def _branches_done(ctx: Context) -> bool:
    repo = _repo(ctx)
    code, text = ctx.run(["gh", "api", f"repos/{repo}", "-q", ".delete_branch_on_merge"],
                         ctx.root)
    return code == 0 and text.strip() == "true"


def _branches_do(ctx: Context) -> None:
    """Never stops set-up: a failure is one line with its cause and the command for later."""
    repo = _repo(ctx)
    code, output = ctx.run(["gh", "repo", "edit", repo, "--delete-branch-on-merge"], ctx.root)
    if code == 0:
        ctx.say(BRANCHES_ON)
        return
    ctx.say(BRANCHES_LATER.format(cause=_branches_cause(output, repo), repo=repo))


def _branches_cause(output: str, repo: str) -> str:
    """Re-review N1: the cause gh's answer names, not always the admin right."""
    text = output.lower()
    if "admin" in text or "403" in text or "must have" in text:
        return BRANCHES_ADMIN.format(repo=repo)
    if "auth login" in text or "401" in text or "not logged" in text:
        return BRANCHES_SIGNED_OUT
    if any(word in text for word in ("connect", "network", "timeout", "timed out",
                                     "no such host", "dial tcp")):
        return BRANCHES_OFFLINE
    return f"gh said: {_say_line(output).rstrip('.')}"


def github_stages() -> list[Stage]:
    from setup.runner_step import runner_stage
    from setup.spec_review_step import spec_review_stage
    return [
        Stage("GitHub repository", _repo_done, _repo_do),
        Stage("Branch clean-up", _branches_done, _branches_do),
        *owner_stages(),        # #404: their defaults need the repository's owner
        Stage("Set-up issue", _issue_done, _issue_do),
        Stage("Labels", _labels_done, _labels_do),
        runner_stage(ask=False),
        spec_review_stage(),
        Stage("Board", _board_done, _board_do),
    ]
