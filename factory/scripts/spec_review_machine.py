"""The spec review and the drift check on this machine (issue #365).

    make spec-review PR=<n>   review pull request n and post `factory/spec-review` on its head
    make drift                the weekly drift check: main as it is, drifts become issues

The same steps as .github/workflows/spec-review.yml and spec-drift.yml, for a project whose
checker model only this machine reaches (SPEC_REVIEW_WHERE=machine in origin/main's
.factory/config.env). A person runs them in a terminal of their own: both refuse when
CLAUDECODE is set, and the guard blocks them in an agent's shell. Only a login in
QUEUE_APPROVERS (and not AGENT_LOGIN) posts.

Nothing of the branch that is checked out here is read or run for the review:
- origin/main's `factory/` and `.factory/config.env` are copied into a temporary folder
  (`git archive`); the scripts, the prompts and every setting come from that copy, and run with
  `uv run --frozen --project <copy>/factory`;
- the pull request's head is checked out in a detached worktree of its own and read through
  `--root`; drift reads a detached worktree of origin/main. Both are removed at the end.

The model's three CHECKER_MODEL_* values (checker_model.machine_env: the environment, then
.factory/local.env, then ~/.config/factory/checker-key) go only into the environment of the read
step. They are never on a command line, on the screen or in a file. A model that cannot be asked
posts nothing and prints the line to retry. The read's result is kept in
.factory/spec-review/<pr>-<sha>.json (ignored by git): a second run on the same head applies a
new override comment with the judge alone, without the model.

Exit 0: posted (or published). Exit 1: the review did not run; nothing was posted. Exit 2:
refused.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

import checker_model
import leftover_worktree
import model_profiles
from child_env import MAKE_VARIABLES
from config_file import read_config

ROOT = Path(__file__).resolve().parents[2]
Run = Callable[..., "subprocess.CompletedProcess[str]"]
Out = Callable[[str], None]

CONTEXT = "factory/spec-review"
LIMIT = 140                     # spec_review_ci.LIMIT: GitHub's limit of a status description
CACHE = Path(".factory") / "spec-review"
WHERE = "machine"
SWITCHES = ("SPEC_REVIEW_ENABLED", "DRIFT_ENABLED")
# The settings read here (test_settings_named); SWITCHES are GitHub variables, not settings.
SETTINGS_READ = (model_profiles.WHERE_KEY, "QUEUE_APPROVERS", "AGENT_LOGIN",
                 *checker_model.SETTINGS_READ)
SETS_IT = "./factory-setup --ai sets it (the Models stage)."
AGENT_MARKERS = ("CLAUDECODE",)
STATES = ("success", "failure", "pending")
SCRIPTS = ("spec_review_read.py", "spec_review_judge.py", "spec_review_ci.py", "drift_publish.py")
SHA = re.compile(r"[0-9a-f]{40}")
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
REPO = re.compile(r"[\w.-]+/[\w.-]+")
BRANCH = re.compile(r"[\w][\w./-]*")
# The read's notes when the model was not reached (spec_review_read.py): nothing is posted then.
MODEL_FAILED = re.compile(r"checker could not be (?:asked|reached)|the review could not run \(")
GH_TIMEOUT_SECONDS = 120
# Never passed on: the outer make's values, the model's settings (only the read gets them, from
# machine_env) and git's own place variables (a git hook's GIT_DIR would point elsewhere).
DROPPED = (*MAKE_VARIABLES, *checker_model.ENV_NAMES, "UV_PROJECT_ENVIRONMENT", "GIT_DIR",
           "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR",
           "GIT_PREFIX", "GIT_ALTERNATE_OBJECT_DIRECTORIES")
# The read step holds the model's key and no GitHub token, as the read job in CI.
TOKENS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
FROM_AN_AGENT = ("make spec-review and make drift post with your own login and use the checker's "
                 "key: run them in a terminal of your own, not from an agent")
HTTP_NOTE = "; plain http"
# C0 controls but tab and newline, DEL and C1 (as next_task.CONTROL): text from GitHub or the
# model is shown, never run by the terminal.
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\x80-\x9f]")
PLAIN_HTTP = "machine_plain_http"       # in the kept review: the checker was on plain http


class ReviewError(Exception):
    """The command stops here; the message is the reason."""


class Refused(ReviewError):
    """Refused before anything was asked or posted."""


class NotRun(ReviewError):
    """The review (or the drift check) did not run: nothing was posted; retry."""


def not_run_line(what: str, reason: str, pr: int | None) -> str:
    """The line a review or a drift check that did not run prints: nothing was posted."""
    if what == "review":
        return f"the review did not run: {reason}; retry: make spec-review PR={pr}"
    return f"the drift check did not run: {reason}; retry: make drift"


@dataclass
class Place:
    """Where the command works: the checkout, the tools and the copy of origin/main."""
    root: Path
    run: Run
    environ: Mapping[str, str]
    home: Path
    tmp: Path
    out: Out
    repo: str = ""
    default: str = ""
    copy: Path = Path()
    login: str = ""
    settings: dict[str, str] | None = None


# --- small parts -------------------------------------------------------------------------------


def _say(text: str) -> None:
    print(CONTROL.sub("?", text))


def _env(environ: Mapping[str, str], model: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment of a child: without DROPPED; the read's also without a GitHub token and
    with the model's three values."""
    env = {key: value for key, value in environ.items() if key not in DROPPED}
    if model is not None:
        for key in TOKENS:
            env.pop(key, None)
        env.update({key: model.get(key, "") for key in checker_model.ENV_NAMES})
    return env


def _call(place: Place, args: list[str], *, cwd: Path | None = None,
          env: dict[str, str] | None = None,
          timeout: float | None = GH_TIMEOUT_SECONDS) -> subprocess.CompletedProcess[str]:
    try:
        return place.run(args, cwd=str(cwd or place.root),
                         env=env if env is not None else _env(place.environ),
                         capture_output=True, text=True, check=False, timeout=timeout)
    except FileNotFoundError:
        raise Refused(f"{args[0]} is not installed") from None
    except subprocess.TimeoutExpired:
        raise NotRun(f"{args[0]} did not answer in time") from None


def _last_line(done: subprocess.CompletedProcess[str]) -> str:
    lines = (done.stderr or done.stdout or "").strip().splitlines()
    return lines[-1] if lines else f"exit {done.returncode}"


def _must(done: subprocess.CompletedProcess[str], what: str,
          error: type[ReviewError] = NotRun) -> str:
    if done.returncode != 0:
        raise error(f"{what} failed: {_last_line(done)}")
    return done.stdout or ""


def _gh_json(place: Place, path: str, what: str) -> object:
    text = _must(_call(place, ["gh", "api", path]), what)
    try:
        return json.loads(text)
    except ValueError:
        raise NotRun(f"{what}: GitHub's answer is not JSON") from None


def _git(place: Place, *args: str) -> subprocess.CompletedProcess[str]:
    return _call(place, ["git", "-C", str(place.root), *args], timeout=None)


def _script(place: Place, name: str, *args: str, env: dict[str, str] | None = None,
            cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """A script of origin/main's copy, in the copy's own project."""
    factory = place.copy / "factory"
    return _call(place, ["uv", "run", "--frozen", "--project", str(factory), "python",
                         str(factory / "scripts" / name), *args],
                 cwd=cwd or place.copy, env=env, timeout=None)


def _names(text: str) -> set[str]:
    return {name.lower() for name in re.split(r"[\s,]+", text) if name}


def _scrub(text: str, secrets: Mapping[str, str]) -> str:
    """`text` with the key, if it is in it, replaced: a child's words are shown as they are."""
    for key in ("CHECKER_MODEL_KEY",):
        value = secrets.get(key, "")
        if value:
            text = text.replace(value, "***")
    return text


@contextlib.contextmanager
def _worktree(place: Place, folder: Path, commit: str) -> Iterator[Path]:
    """A detached worktree at `commit`, removed at the end, also on an error or Ctrl-C."""
    _must(_git(place, "worktree", "add", "--detach", str(folder), commit), "git worktree add")
    try:
        yield folder
    finally:
        with leftover_worktree.no_interrupt():
            _git(place, "worktree", "remove", "--force", str(folder))
            _git(place, "worktree", "prune")


# --- the steps both commands share -------------------------------------------------------------


def _prepare(place: Place) -> None:
    """The guards and the copy of origin/main: refused in an agent's shell, when origin/main's
    SPEC_REVIEW_WHERE is not `machine`, for a login not in its QUEUE_APPROVERS, and while a CI
    switch is on."""
    if any(name in place.environ for name in AGENT_MARKERS):
        raise Refused(FROM_AN_AGENT)
    found = _must(_call(place, ["gh", "repo", "view", "--json", "nameWithOwner,defaultBranchRef"]),
                  "gh repo view", Refused)
    try:
        data = json.loads(found)
        place.repo = str(data["nameWithOwner"])
        place.default = str(data["defaultBranchRef"]["name"])
    except (ValueError, KeyError, TypeError):
        raise Refused("gh repo view: the answer could not be read") from None
    if not REPO.fullmatch(place.repo) or not BRANCH.fullmatch(place.default):
        raise Refused("gh repo view: not a repository and branch name")
    main = f"origin/{place.default}"
    _must(_git(place, "fetch", "origin",
               f"+refs/heads/{place.default}:refs/remotes/{main}"), "git fetch")
    tar = place.tmp / "main.tar"
    place.copy = place.tmp / "main"
    place.copy.mkdir()
    _must(_git(place, "archive", "--format=tar", "-o", str(tar), main, "factory",
               ".factory/config.env"), f"copying {main}'s factory/ and .factory/config.env",
          Refused)
    _must(_call(place, ["tar", "-x", "-f", str(tar), "-C", str(place.copy)], timeout=None),
          "tar", Refused)
    place.settings = read_config(place.copy / ".factory" / "config.env")
    where = model_profiles.where(place.settings)
    if where != WHERE:
        runs = "in CI" if where == "ci" else "nowhere" if where == "off" else f"as {where!r}"
        raise Refused(f"SPEC_REVIEW_WHERE is {where} in {main}'s .factory/config.env: the spec "
                      f"review runs {runs}, not on this machine")
    scripts = place.copy / "factory" / "scripts"
    missing = [name for name in SCRIPTS if not (scripts / name).is_file()]
    if missing:
        raise Refused(f"{main} has no {', '.join(missing)} yet")
    login = _must(_call(place, ["gh", "api", "user", "--jq", ".login"]), "gh api user",
                  Refused).strip()
    if not LOGIN.fullmatch(login):
        raise Refused("gh api user: not a login")
    approvers = _names(place.settings.get("QUEUE_APPROVERS", ""))
    agent = place.settings.get("AGENT_LOGIN", "").strip().lower()
    if login.lower() not in approvers or login.lower() == agent:
        raise Refused(f"{login} is not in QUEUE_APPROVERS in {main}'s .factory/config.env "
                      "(or is AGENT_LOGIN): only an approver posts the spec review")
    place.login = login
    on = _switches_on(place)
    if on:
        raise Refused("the CI spec review is still switched on (" + ", ".join(on) + " is yes): "
                      "both places would post. The owner runs: "
                      + "; ".join(f"gh variable delete {name}" for name in on))


def _switches_on(place: Place) -> list[str]:
    """The CI switches that are `yes`: the repository's variables, then the organisation's that
    reach it (a user's repository has none: that read may fail)."""
    on: list[str] = []
    for name in SWITCHES:
        done = _call(place, ["gh", "api", f"repos/{place.repo}/actions/variables/{name}",
                             "--jq", ".value"])
        if done.returncode == 0:
            if done.stdout.strip() == "yes":
                on.append(name)
        elif "404" not in (done.stderr or ""):
            raise Refused(f"the repository variable {name} could not be read: {_last_line(done)}")
    shared = _call(place, ["gh", "api", f"repos/{place.repo}/actions/organization-variables"
                           "?per_page=100"])
    if shared.returncode == 0:
        try:
            listed = json.loads(shared.stdout).get("variables") or []
        except (ValueError, AttributeError):
            listed = []
        for item in listed:
            if (isinstance(item, dict) and item.get("name") in SWITCHES
                    and item.get("value") == "yes" and item["name"] not in on):
                on.append(str(item["name"]))
    return on


def _model(place: Place) -> tuple[dict[str, str], str | None]:
    """The model's three values and the warning of its address. NotRun when a setting is
    missing, the key file is wrong or the address may not be used: then nothing is asked."""
    try:
        model = checker_model.machine_env(place.root, place.environ, place.home)
        if names := checker_model.missing(model):
            raise checker_model.ModelError(f"not set: {', '.join(names)}. {SETS_IT}")
        checker_model.caller(model)         # checks the settings and the address now
    except checker_model.ModelError as error:
        raise NotRun(f"the checker model cannot be asked: {error}") from None
    _, warning = checker_model.address_problem(model["CHECKER_MODEL_URL"].strip())
    if warning:
        place.out(f"note: {warning}")
    return model, warning


# --- the review --------------------------------------------------------------------------------


@dataclass
class Pull:
    number: int
    head: str
    base: str
    base_ref: str
    author: str
    url: str
    body: str
    fork: bool
    state: str


def _pull(place: Place, pr: int) -> Pull:
    data = _gh_json(place, f"repos/{place.repo}/pulls/{pr}", "reading the pull request")
    try:
        assert isinstance(data, dict)
        head_repo = data["head"].get("repo") or {}
        pull = Pull(pr, str(data["head"]["sha"]), str(data["base"]["sha"]),
                    str(data["base"]["ref"]), str(data["user"]["login"]), str(data["html_url"]),
                    str(data.get("body") or ""),
                    str(head_repo.get("full_name") or "").lower() != place.repo.lower(),
                    str(data.get("state") or ""))
    except (AssertionError, KeyError, TypeError, AttributeError):
        raise NotRun("the pull request could not be read") from None
    if not SHA.fullmatch(pull.head) or not SHA.fullmatch(pull.base):
        raise NotRun("the pull request's head or base is not a commit")
    return pull


def _cache_path(place: Place, pr: int, head: str) -> Path:
    return place.root / CACHE / f"{pr}-{head}.json"


def _cached(path: Path, pr: int, head: str) -> dict | None:
    try:
        review = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(review, dict) and review.get("head") == head and review.get("pr") == pr:
        return review
    return None


def _keep(path: Path, review: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(path.name + ".new")
    new.write_text(json.dumps(review, indent=2) + "\n", encoding="utf-8")
    os.replace(new, path)


def _fails_alone(place: Place, pull: Pull, review: dict) -> bool:
    """Whether origin/main's judge gives `failure` for `review` with no comment. A kept review
    exists only so an override can be applied to a failure; anything else in the folder (a
    review planted to pass) is never used."""
    comments = place.tmp / "no-comments.json"
    comments.write_text("[]", encoding="utf-8")
    body = place.tmp / "pr-body-kept.txt"
    body.write_text(pull.body, encoding="utf-8")
    kept = place.tmp / "review-kept.json"
    kept.write_text(json.dumps(review), encoding="utf-8")
    done = _script(place, "spec_review_judge.py", str(kept), "--comments", str(comments),
                   "--pushed-at", "", "--head", pull.head, "--pr", str(pull.number),
                   "--base-ref", pull.base_ref, "--pr-body-file", str(body),
                   "--config", str(place.copy / ".factory" / "config.env"))
    try:
        return done.returncode == 0 and json.loads(done.stdout).get("state") == "failure"
    except (ValueError, AttributeError):
        return False


def _read(place: Place, pull: Pull, use_cache: bool = True) -> tuple[dict, bool]:
    """review.json of the head and whether the checker was reached by plain http to a private
    address: from the kept review when it fails on its own (so only an override can change
    it), else from the read step on the model."""
    path = _cache_path(place, pull.number, pull.head)
    review = _cached(path, pull.number, pull.head) if use_cache else None
    if review is not None:
        if _fails_alone(place, pull, review):
            place.out(f"spec review: the review of {pull.head[:12]} is kept in {CACHE}/: "
                      "the model is not asked again")
            return review, review.get(PLAIN_HTTP) is True
        place.out(f"spec review: the kept review of {pull.head[:12]} does not fail on its own, "
                  "so it is not used: the model is asked")
    model, warning = _model(place)
    _must(_git(place, "fetch", "origin", f"refs/pull/{pull.number}/head"),
          "fetching the pull request's head")
    for commit in (pull.head, pull.base):
        if _git(place, "cat-file", "-e", f"{commit}^{{commit}}").returncode != 0:
            raise NotRun(f"the commit {commit[:12]} is not here after the fetch")
    body = place.tmp / "pr-body.txt"
    body.write_text(pull.body + "\n", encoding="utf-8")
    out = place.tmp / "review.json"
    with _worktree(place, place.tmp / "head", pull.head) as head:
        done = _script(place, "spec_review_read.py", "--root", str(head), "--base", pull.base,
                       "--head", pull.head, "--author", pull.author, "--pr", str(pull.number),
                       "--base-ref", pull.base_ref, "--pr-body-file", str(body),
                       "--out", str(out), env=_env(place.environ, model))
    for line in (done.stdout or "").strip().splitlines():
        place.out(_scrub(line, model))
    if done.returncode != 0:
        raise NotRun(_scrub(f"the read step failed: {_last_line(done)}", model))
    try:
        review = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise NotRun("the read step left no review.json") from None
    if not isinstance(review, dict):
        raise NotRun("the read step's review.json is not an object")
    if review.get("state") == "cannot_run" and MODEL_FAILED.search(str(review.get("note"))):
        raise NotRun(_scrub(str(review.get("note")), model))
    review[PLAIN_HTTP] = bool(warning)      # a key the judge does not read
    _keep(path, review)
    return review, bool(warning)


def _pushed_at(place: Place, pull: Pull) -> str:
    """When the head was last pushed to this PR: as the CI judge, the newest pull_request run
    tied to the PR (spec_review_ci.py pushed-at), a time GitHub sets. With no such run: "", so
    no override comment counts (a commit's own date is set by whoever pushes)."""
    pages = place.tmp / "head-runs.json"
    done = _call(place, ["gh", "api", "--paginate",
                         f"repos/{place.repo}/actions/runs?event=pull_request"
                         f"&head_sha={pull.head}&per_page=100"])
    pages.write_text(_must(done, "reading the head's workflow runs"), encoding="utf-8")
    found = _script(place, "spec_review_ci.py", "pushed-at", str(pages), "--head", pull.head,
                    "--pr", str(pull.number), "--default-branch", place.default)
    pushed = (found.stdout or "").strip() if found.returncode == 0 else ""
    if not pushed:
        place.out(f"no pull_request run for {pull.head}: override comments do not count")
    return pushed


def description(text: str, login: str, warning: bool) -> str:
    """The judge's description, ending in `(run on <login>'s machine)`, within LIMIT."""
    tail = (HTTP_NOTE if warning else "") + f" (run on {login}'s machine)"
    text = " ".join(text.split())
    room = LIMIT - len(tail)
    if len(text) > room:
        text = text[:room - 3].rstrip() + "..."
    return text + tail


def _judge(place: Place, pull: Pull, review: dict | None, warning: bool) -> dict:
    """The judge and status-body of origin/main's copy, as the CI judge job runs them."""
    pages = place.tmp / "comment-pages.json"
    pages.write_text(_must(_call(place, [
        "gh", "api", "--paginate", f"repos/{place.repo}/issues/{pull.number}/comments?per_page=100"
    ]), "reading the pull request's comments"), encoding="utf-8")
    comments = place.tmp / "comments.json"
    comments.write_text(_must(_script(place, "spec_review_ci.py", "comments", str(pages)),
                              "spec_review_ci.py comments"), encoding="utf-8")
    pushed = _pushed_at(place, pull)
    body = place.tmp / "pr-body-now.txt"
    body.write_text(pull.body, encoding="utf-8")
    args = ["--comments", str(comments), "--pushed-at", pushed, "--head", pull.head,
            "--pr", str(pull.number), "--base-ref", pull.base_ref, "--pr-body-file", str(body),
            "--config", str(place.copy / ".factory" / "config.env")]
    if pull.fork:
        args.append("--fork")
    elif review is not None:
        review_file = place.tmp / "review-judged.json"
        review_file.write_text(json.dumps(review), encoding="utf-8")
        args.insert(0, str(review_file))
    judged = place.tmp / "judged.json"
    judged.write_text(_must(_script(place, "spec_review_judge.py", *args), "the judge"),
                      encoding="utf-8")
    status = _must(_script(place, "spec_review_ci.py", "status-body", str(judged), "--url",
                           pull.url), "spec_review_ci.py status-body")
    try:
        answer = json.loads(status)
    except ValueError:
        raise NotRun("the status could not be read") from None
    if (not isinstance(answer, dict) or answer.get("state") not in STATES
            or answer.get("context") != CONTEXT):
        raise NotRun("the status could not be read")
    answer["description"] = description(str(answer.get("description") or ""), place.login,
                                        warning)
    answer["target_url"] = pull.url
    return answer


def _post(place: Place, sha: str, status: dict) -> None:
    _must(_call(place, ["gh", "api", "-X", "POST", f"repos/{place.repo}/statuses/{sha}",
                        "-f", f"state={status['state']}", "-f", f"context={CONTEXT}",
                        "-f", f"description={status['description']}",
                        "-f", f"target_url={status['target_url']}"]), "posting the status")


def review(pr: int, root: Path = ROOT, environ: Mapping[str, str] | None = None,
           run: Run = subprocess.run, home: Path | None = None, out: Out = _say,
           use_cache: bool = True) -> int:
    """Review pull request `pr` and post its status. Raises Refused or NotRun. `use_cache`
    False (after a `make next` build) never reads a kept review: the model is asked."""
    environ = os.environ if environ is None else environ
    if any(name in environ for name in AGENT_MARKERS):
        raise Refused(FROM_AN_AGENT)            # before any command runs
    with _place(root, environ, run, home, out) as place:
        _prepare(place)
        pull = _pull(place, pr)
        if pull.state != "open":
            raise Refused(f"PR #{pr} is {pull.state or 'not open'}: only an open pull request "
                          "is reviewed")
        if pull.base_ref != place.default:
            raise Refused(f"PR #{pr} goes into {pull.base_ref}, not {place.default}: no spec "
                          "review")
        review_json, warning = (None, False) if pull.fork else _read(place, pull, use_cache)
        now = _pull(place, pr)                 # the description as it is now, and the head
        pull.body = now.body
        status = _judge(place, pull, review_json, warning)
        _post(place, pull.head, status)
        out(f"spec review: posted {CONTEXT} {status['state']} on {pull.head[:12]}: "
            f"{status['description']}")
        if now.head != pull.head:
            out(f"note: PR #{pr} moved to {now.head[:12]} while this ran: the status is on "
                f"{pull.head[:12]} only. Review the new head: make spec-review PR={pr}")
    return 0


# --- the drift check ---------------------------------------------------------------------------


def drift(root: Path = ROOT, environ: Mapping[str, str] | None = None, run: Run = subprocess.run,
          home: Path | None = None, out: Out = _say) -> int:
    """spec_review_read.py --whole-main, then drift_publish.py, from origin/main's copy."""
    environ = os.environ if environ is None else environ
    if any(name in environ for name in AGENT_MARKERS):
        raise Refused(FROM_AN_AGENT)            # before any command runs
    with _place(root, environ, run, home, out) as place:
        _prepare(place)
        model, _ = _model(place)
        findings = place.tmp / "findings.json"
        main = _must(_git(place, "rev-parse", f"origin/{place.default}"), "git rev-parse").strip()
        with _worktree(place, place.tmp / "main-tree", main) as tree:
            done = _script(place, "spec_review_read.py", "--whole-main", "--root", str(tree),
                           "--out", str(findings), env=_env(place.environ, model), cwd=tree)
        for line in (done.stdout or "").strip().splitlines():
            out(_scrub(line, model))
        if done.returncode != 0 or not findings.is_file():
            raise NotRun(_scrub(f"the read step failed: {_last_line(done)}", model))
        token = _must(_call(place, ["gh", "auth", "token"]), "gh auth token").strip()
        env = _env(place.environ)
        env.update({"GITHUB_TOKEN": token, "GITHUB_REPOSITORY": place.repo})
        done = _script(place, "drift_publish.py", str(findings), env=env)
        for line in (done.stdout or "").strip().splitlines():
            out(line.replace(token, "***") if token else line)
        if done.returncode != 0:
            raise NotRun(f"publishing failed: {_last_line(done).replace(token, '***')}")
    return 0


@contextlib.contextmanager
def _place(root: Path, environ: Mapping[str, str], run: Run, home: Path | None,
           out: Out) -> Iterator[Place]:
    tmp = Path(tempfile.mkdtemp(prefix="factory-spec-review-"))
    try:
        yield Place(root, run, environ, home or Path.home(), tmp, out)
    finally:
        with leftover_worktree.no_interrupt():
            shutil.rmtree(tmp, ignore_errors=True)
            # A worktree whose folder went with the temporary folder is forgotten too.
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                run(["git", "-C", str(root), "worktree", "prune"], env=_env(environ),
                    capture_output=True, text=True, check=False)


# --- the command -------------------------------------------------------------------------------


def main(argv: list[str] | None = None, root: Path = ROOT,
         environ: Mapping[str, str] | None = None, run: Run = subprocess.run,
         home: Path | None = None) -> int:
    parser = argparse.ArgumentParser(prog="spec_review_machine.py",
                                     description=(__doc__ or "").split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("review").add_argument("--pr", default="")
    sub.add_parser("drift")
    args = parser.parse_args(argv)
    pr = None
    try:
        if args.command == "review":
            if not re.fullmatch(r"[1-9][0-9]*", args.pr):
                raise Refused("PR must be the pull request's number: make spec-review PR=<n>")
            pr = int(args.pr)
            return review(pr, root, environ, run, home)
        return drift(root, environ, run, home)
    except NotRun as error:
        print(CONTROL.sub("?", f"spec-review: {not_run_line(args.command, str(error), pr)}"),
              file=sys.stderr)
        return 1
    except Refused as error:
        print(CONTROL.sub("?", f"spec-review: {error}"), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
