"""`./factory-setup --new`: the GitHub stages (repository, set-up issue, labels, board).
Every `gh` call is answered by a stand-in; git runs for real."""
import datetime
import json
import shutil
from pathlib import Path

import pytest
from setup import github_steps as gs
from setup import main as setup_main
from setup.first_push import first_push_stages
from setup.spec_review_step import SECRETS as SPEC_SECRETS
from setup.stages import Context, run_stages

import board_setup
from setup_fakes import FakeRun, ScriptedAsk, git, make_starter, write

ROOT = Path(__file__).resolve().parents[2]
REPO = "demo-org/demo"
URL = "https://github.com/demo-org/demo.git"
STARTER_URL = "https://github.com/demo-org/factory-starter.git"
CONFIG = "# settings\nQUEUE_APPROVERS=demo-owner\nBOARD_OWNER=\nBOARD_PROJECT=\n"
STEP = "P11-S1"
TOKEN_LIKE = ("github_pat_", "ghp_", "gho_", "ghs_")
LABEL_NAMES = ["ready-for-factory", "blocked", "from-production", "from-monitor", "from-drift",
               "risk-low", "risk-medium", "risk-high", "routine", "judgment", "spec-first",
               "spec-approved", "in-factory", "needs-person", "factory-hold", "review:none",
               "review:style", "review:defect"]
REPO_INFO = {"name": "demo", "node_id": "R1",
             "owner": {"login": "demo-org", "type": "Organization", "node_id": "O1"}}
NO_PROJECT = {"data": {"repositoryOwner": {"projectsV2": {
    "nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}}}}}
CREATED = {"data": {"createProjectV2": {"projectV2": {"id": "P1", "number": 7,
                                                      "title": "demo"}}}}
LINKED = {"data": {"linkProjectV2ToRepository": {"repository": {"id": "R1"}}}}
OLD_FIELD = {"data": {"node": {"field": {"id": "F1", "options": [{"id": "a", "name": "Todo"}]}}}}
FIVE_FIELD = {"data": {"node": {"field": {"id": "F1", "options": [
    {"id": str(i), "name": name} for i, name in enumerate(board_setup.COLUMNS)]}}}}
NOT_FOUND = "GraphQL: Could not resolve to a Repository with the name '{repo}'.\n"
OPTIONS_SET = {"data": {"updateProjectV2Field": {"projectV2Field": {"id": "F1"}}}}


def project(tmp_path: Path, config: str = CONFIG) -> Path:
    """A starter clone after the local stages: named demo, `origin` still the starter on
    GitHub (with `origin/main` fetched). A project has no step file (issue #333)."""
    root = make_starter(tmp_path)
    write(root / "backend/pyproject.toml", '[project]\nname = "demo-backend"\n')
    write(root / ".factory/config.env", config)
    write(root / "CODEOWNERS", "/factory/ @demo-owner\n")
    write(root / "LICENSE", "All rights reserved. No licence is granted yet.\n")
    for relative in (".github/ISSUE_TEMPLATE/task.md", "factory/scripts/labels.sh"):
        shutil.copyfile(ROOT / relative, write(root / relative))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "The starter's files")
    git(root, "remote", "add", "origin", str(root))
    git(root, "fetch", "-q", "origin")
    git(root, "remote", "set-url", "origin", STARTER_URL)
    return root


def labels_json(names=LABEL_NAMES) -> str:
    return json.dumps([{"name": name} for name in names])


def gh_answers(new: bool = False) -> dict:
    """`new`: the repository is not on GitHub yet; set-up looks before it creates (#404)."""
    answers = {
        ("gh", "api", "user", "-q", ".login"): (0, "demo-owner\n"),
        ("gh", "api", "user/orgs", "-q", ".[].login"): (0, "demo-org\n"),
        ("gh", "config", "get", "git_protocol", "-h", "github.com"): (0, "https\n"),
        ("gh", "repo", "create"): (0, "https://github.com/demo-org/demo\n"),
        ("gh", "repo", "view"): (0, '{"name": "demo"}\n'),
        ("gh", "api", "orgs/demo-org", "-q", ".name"): (0, "Demo Org Inc\n"),
        # #413: off on a new repository until set-up turns it on
        ("gh", "api", f"repos/{REPO}", "-q", ".delete_branch_on_merge"): [(0, "false\n"),
                                                                         (0, "true\n")],
        ("gh", "repo", "edit"): (0, ""),
        ("gh", "api", f"repos/{REPO}", "-q", ".visibility"): (0, "PRIVATE\n"),
        ("gh", "repo", "view", REPO, "--json", "isEmpty"): (0, "true\n"),
        ("gh", "api", f"repos/{REPO}", "-q", ".permissions.admin"): (0, "true\n"),
        ("gh", "repo", "set-default"): (0, ""),
        ("gh", "api", f"repos/{REPO}", "-q", ".owner.type"): (0, "Organization\n"),
        ("gh", "issue", "list"): [(0, "[]"), (0, json.dumps(
            [{"number": 1, "title": "Set up the project"}]))],
        ("gh", "issue", "create"): (0, "https://github.com/demo-org/demo/issues/1\n"),
        ("gh", "issue", "edit"): (0, ""),           # #410: the set-up issue is assigned
        ("gh", "label", "list"): [(0, labels_json(LABEL_NAMES[:3])), (0, labels_json())],
        ("sh",): (0, "17 labels are ready.\n"),
        ("gh", "variable", "set"): (0, ""),
        ("gh", "api", f"repos/{REPO}", "--method", "GET"): (0, json.dumps(REPO_INFO)),
        ("gh", "api", "graphql"): [(0, json.dumps(NO_PROJECT)), (0, json.dumps(CREATED)),
                                   (0, json.dumps(LINKED)), (0, json.dumps(FIVE_FIELD))],
        ("gh", "secret", "set"): (0, ""),
        ("gh", "secret", "list"): (0, "BOARD_TOKEN\t2026-11-04T10:00:00Z\n"),
        # #360: the spec review is on already, so the whole path asks nothing about it.
        ("gh", "variable", "get", "SPEC_REVIEW_ENABLED"): (0, "yes\n"),
        ("gh", "variable", "get", "DRIFT_ENABLED"): (0, "yes\n"),
        ("gh", "secret", "list", "--repo", REPO, "--json"): (0, json.dumps(
            [{"name": name} for name in ("BOARD_TOKEN", *SPEC_SECRETS)])),
    }
    if new:
        answers[("gh", "repo", "view", REPO, "--json", "name")] = [
            (1, NOT_FOUND.format(repo=REPO)), (0, '{"name": "demo"}\n')]
    return answers


def context(root: Path, ask, run, lines: list[str] | None = None, **values) -> Context:
    """A kept history (--keep-history), as these tests were written for."""
    return Context(root=root, ask=ask, run=run, say=(lines if lines is not None else []).append,
                   values={"history": "kept", **values}, log=root.parent / "setup.log")


def stage(title: str):
    return next(one for one in gs.github_stages() if one.title == title)


def commands(run: FakeRun) -> list[str]:
    return [" ".join(call["command"]) for call in run.calls]


def index(run: FakeRun, start: str) -> int:
    return next(i for i, words in enumerate(commands(run)) if words.startswith(start))


def head(root: Path) -> str:
    return git(root, "rev-parse", "HEAD").strip()


# --- 1. the repository

def test_repo_is_created_before_any_remote_changes(tmp_path):
    root = project(tmp_path)
    run = FakeRun(gh_answers(new=True))
    ask = ScriptedAsk([1, True])
    ctx = context(root, ask, run)
    assert run_stages(ctx, [stage("GitHub repository")]) == 0
    ask.finished()
    assert ask.options == ["demo-owner", "demo-org"]
    order = [index(run, "gh repo create demo-org/demo --private"),
             index(run, "git remote rename origin starter"),
             index(run, f"git remote add origin {URL}"),
             index(run, "gh repo set-default demo-org/demo")]
    assert order == sorted(order)
    remotes = git(root, "remote", "-v")
    assert f"origin\t{URL} (fetch)" in remotes
    assert f"starter\t{STARTER_URL} (fetch)" in remotes
    assert ctx.values["repo"] == REPO and ctx.values["owner_type"] == "Organization"


def test_ssh_protocol_gives_an_ssh_url(tmp_path):
    root = project(tmp_path)
    run = FakeRun(gh_answers(new=True))
    run.answers[("gh", "config", "get", "git_protocol", "-h", "github.com")] = (0, "ssh\n")
    ask = ScriptedAsk([1, True])
    assert run_stages(context(root, ask, run), [stage("GitHub repository")]) == 0
    assert git(root, "remote", "get-url", "origin").strip() == "git@github.com:demo-org/demo.git"


def test_a_taken_name_asks_only_the_name_and_changes_nothing_local(tmp_path):
    # #404: the owner is chosen already, so only the name is asked; the name is looked up
    # first, so no `gh repo create` fails and no raw GraphQL error is shown.
    root = project(tmp_path)
    run = FakeRun(gh_answers())
    run.answers[("gh", "repo", "view", REPO, "--json", "name")] = (0, '{"name": "demo"}\n')
    run.answers[("gh", "repo", "view", REPO, "--json", "isEmpty")] = (0, "false\n")
    run.answers[("gh", "repo", "view", "demo-org/demo-shop", "--json", "name")] = [
        (1, NOT_FOUND.format(repo="demo-org/demo-shop")), (0, '{"name": "demo-shop"}\n')]
    run.answers[("gh", "api", "repos/demo-org/demo-shop", "-q", ".owner.type")] = \
        (0, "Organization\n")
    run.answers[("gh", "api", "repos/demo-org/demo-shop", "-q", ".visibility")] = (0, "private\n")
    ask = KeepChecks([1, "demo-shop"])
    lines: list[str] = []
    ctx = context(root, ask, run, lines)
    assert run_stages(ctx, [stage("GitHub repository")]) == 0
    ask.finished()
    assert ask.questions[-1] == gs.OTHER_NAME.format(owner="demo-org")
    assert "owner/name" not in ask.questions[-1]
    check = ask.checks[-1]
    assert check("demo-shop") is None and check("") is None
    assert "owner/name" not in (check("demo-org/demo-shop") or "")
    words = commands(run)
    assert [one for one in words if one.startswith("gh repo create")] == \
        ["gh repo create demo-org/demo-shop --private"]
    assert gs.TAKEN.format(repo=REPO) in lines
    assert not any("GraphQL" in line for line in lines)
    assert git(root, "remote", "get-url", "origin").strip() == \
        "https://github.com/demo-org/demo-shop.git"
    assert ctx.values["repo"] == "demo-org/demo-shop"


class KeepChecks(ScriptedAsk):
    def __init__(self, answers):
        super().__init__(answers)
        self.checks = []

    def text(self, question, default, check=None):
        self.checks.append(check)
        return super().text(question, default, check)


def test_an_existing_empty_repo_can_be_used(tmp_path):
    root = project(tmp_path)
    run = FakeRun(gh_answers())
    run.answers[("gh", "repo", "view", REPO, "--json", "name")] = (0, '{"name": "demo"}\n')
    ask = ScriptedAsk([1, True])
    ctx = context(root, ask, run)
    assert run_stages(ctx, [stage("GitHub repository")]) == 0
    ask.finished()
    assert "already exists and is empty" in ask.questions[-1]
    assert not any(one.startswith("gh repo create") for one in commands(run))
    assert git(root, "remote", "get-url", "origin").strip() == URL
    assert ctx.values["repo"] == REPO


def test_no_to_an_existing_empty_repo_asks_the_name_and_an_empty_line_goes_back(tmp_path):
    # #404: "... already exists and is empty. Use it?" no: the name alone is asked; an empty
    # line goes back to the owner list.
    root = project(tmp_path)
    run = FakeRun(gh_answers())
    run.answers[("gh", "repo", "view", REPO, "--json", "name")] = (0, '{"name": "demo"}\n')
    run.answers[("gh", "repo", "view", "demo-owner/demo", "--json", "name")] = [
        (1, NOT_FOUND.format(repo="demo-owner/demo")), (0, '{"name": "demo"}\n')]
    run.answers[("gh", "api", "repos/demo-owner/demo", "-q", ".owner.type")] = (0, "User\n")
    run.answers[("gh", "api", "repos/demo-owner/demo", "-q", ".visibility")] = (0, "private\n")
    ask = ScriptedAsk([1, False, "", 0])        # demo-org, not that one, back, my account
    ctx = context(root, ask, run)
    assert run_stages(ctx, [stage("GitHub repository")]) == 0
    ask.finished()
    assert ask.questions == ["Who owns the new repository?",
                             f"{REPO} already exists and is empty. Use it?",
                             gs.OTHER_NAME.format(owner="demo-org"),
                             "Who owns the new repository?"]
    assert "gh repo create demo-owner/demo --private" in commands(run)
    assert ctx.values["repo"] == "demo-owner/demo"


def test_the_owner_offered_first_is_the_persons_own_account(tmp_path):
    root = project(tmp_path)
    defaults: list[int] = []

    class Remember(ScriptedAsk):
        def choose(self, question, options, default):
            defaults.append(default)
            return super().choose(question, options, default)
    ask = Remember([0])
    assert gs._choose_owner(context(root, ask, FakeRun(gh_answers()))) == "demo-owner"
    ask.finished()
    assert defaults == [0] and ask.options == ["demo-owner", "demo-org"]


def test_a_stop_between_rename_and_add_resumes_without_creating_again(tmp_path):
    root = project(tmp_path)
    git(root, "remote", "rename", "origin", "starter")
    run = FakeRun(gh_answers())
    ask = ScriptedAsk([REPO])
    ctx = context(root, ask, run)
    assert run_stages(ctx, [stage("GitHub repository")]) == 0
    ask.finished()
    words = commands(run)
    assert not any(one.startswith("gh repo create") for one in words)
    assert not any(one.startswith("git remote rename") for one in words)
    assert f"gh repo view {REPO} --json name" in words
    assert git(root, "remote", "get-url", "origin").strip() == URL
    assert git(root, "remote", "get-url", "starter").strip() == STARTER_URL
    assert ctx.values["repo"] == REPO and ctx.values["owner_type"] == "Organization"


def test_no_to_creating_waits_and_commits_nothing(tmp_path):
    root = project(tmp_path)
    before = head(root)
    run = FakeRun(gh_answers(new=True))
    ask = ScriptedAsk([1, False])
    lines: list[str] = []
    assert run_stages(context(root, ask, run, lines), gs.github_stages()) == 1
    ask.finished()
    assert "Waiting: The GitHub repository is still to do. Run ./factory-setup again when you " \
        "want it." in lines
    assert head(root) == before
    words = commands(run)
    assert not any(one.startswith(("gh repo create", "git commit", "git remote rename"))
                   for one in words)


def test_a_second_run_refills_repo_and_owner_type(tmp_path):
    root = project(tmp_path)
    assert run_stages(context(root, ScriptedAsk([1, True]), FakeRun(gh_answers(new=True))),
                      [stage("GitHub repository")]) == 0
    ask = ScriptedAsk([])
    ctx = context(root, ask, FakeRun(gh_answers()))
    assert run_stages(ctx, [stage("GitHub repository")]) == 0
    assert ctx.values["repo"] == REPO and ctx.values["owner_type"] == "Organization"


def first_push_made(root: Path) -> None:
    """The state after the first push: origin is the new repository, its main holds the first
    commit, which says `Refs #<the set-up issue>` (and no `Step:`, issue #333)."""
    git(root, "remote", "rename", "origin", "starter")
    git(root, "remote", "add", "origin", URL)
    write(root / "mine.txt", "x\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "First", "-m", "Refs #1")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")


def test_the_visibility_is_read_and_kept_lowercase(tmp_path):
    root = project(tmp_path)
    ctx = context(root, ScriptedAsk([1, True]), FakeRun(gh_answers(new=True)))
    assert run_stages(ctx, [stage("GitHub repository")]) == 0
    assert ctx.values["visibility"] == "private"
    again = context(root, ScriptedAsk([]), FakeRun(gh_answers()))
    assert run_stages(again, [stage("GitHub repository")]) == 0
    assert again.values["visibility"] == "private"


def test_an_unknown_visibility_is_left_empty(tmp_path):
    root = project(tmp_path)
    run = FakeRun(gh_answers(new=True))
    run.answers[("gh", "api", f"repos/{REPO}", "-q", ".visibility")] = (1, "boom\n")
    ctx = context(root, ScriptedAsk([1, True]), run)
    assert run_stages(ctx, [stage("GitHub repository")]) == 0
    assert ctx.values["visibility"] == ""


def test_a_used_repository_that_is_not_empty_stops_before_anything_is_written(tmp_path):
    root = project(tmp_path)
    git(root, "remote", "rename", "origin", "starter")
    git(root, "remote", "add", "origin", URL)
    run = FakeRun(gh_answers())
    run.answers[("gh", "repo", "view", REPO, "--json", "isEmpty")] = (0, "false\n")
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines)
    assert run_stages(ctx, gs.github_stages()) == 2
    assert any(line.startswith("Stopped:") and REPO in line and "empty" in line
               and "new, empty repository of yours, then run ./factory-setup again" in line
               for line in lines)
    assert not any(one.startswith(("gh issue create", "gh variable set", "gh secret set",
                                   "gh api graphql", "sh ")) for one in commands(run))


def test_a_used_repository_with_the_first_push_made_is_accepted(tmp_path):
    root = project(tmp_path)
    first_push_made(root)
    run = FakeRun(gh_answers())
    run.answers[("gh", "repo", "view", REPO, "--json", "isEmpty")] = (0, "false\n")
    ctx = context(root, ScriptedAsk([]), run)
    assert run_stages(ctx, [stage("GitHub repository")]) == 0
    assert ctx.values["repo"] == REPO


def test_a_commit_not_yet_pushed_does_not_count_as_the_first_push(tmp_path):
    root = project(tmp_path)
    first_push_made(root)
    git(root, "update-ref", "-d", "refs/remotes/origin/main")
    run = FakeRun(gh_answers())
    run.answers[("gh", "repo", "view", REPO, "--json", "isEmpty")] = (0, "false\n")
    assert run_stages(context(root, ScriptedAsk([]), run), [stage("GitHub repository")]) == 2


def test_a_typed_repository_must_be_empty_and_mine(tmp_path):
    root = project(tmp_path)
    git(root, "remote", "rename", "origin", "starter")
    run = FakeRun(gh_answers())
    run.answers[("gh", "repo", "view", "demo-org/other", "--json", "isEmpty")] = (0, "false\n")
    lines: list[str] = []
    ask = ScriptedAsk(["demo-org/other", REPO])
    ctx = context(root, ask, run, lines)
    assert run_stages(ctx, [stage("GitHub repository")]) == 0
    ask.finished()
    assert any("demo-org/other" in line and "empty" in line for line in lines)
    assert git(root, "remote", "get-url", "origin").strip() == URL


def test_a_typed_repository_with_a_bad_name_asks_again(tmp_path):
    root = project(tmp_path)
    git(root, "remote", "rename", "origin", "starter")
    run = FakeRun(gh_answers())
    lines: list[str] = []
    ask = ScriptedAsk(["demo-org/My_Shop", REPO])
    assert run_stages(context(root, ask, run, lines), [stage("GitHub repository")]) == 0
    ask.finished()
    assert any("My_Shop" in line and "not allowed" in line for line in lines)
    assert not any("My_Shop" in one for one in commands(run))


def test_a_typed_repository_that_does_not_exist_can_be_created(tmp_path):
    root = project(tmp_path)
    git(root, "remote", "rename", "origin", "starter")
    run = FakeRun(gh_answers())
    run.answers[("gh", "repo", "view", REPO, "--json", "name")] = [
        (1, "GraphQL: Could not resolve to a Repository with the name 'demo-org/demo'.\n"),
        (0, '{"name": "demo"}\n')]
    run.answers[("gh", "repo", "view", REPO, "--json", "name")] = [
        (1, NOT_FOUND.format(repo=REPO)), (1, NOT_FOUND.format(repo=REPO)),
        (0, '{"name": "demo"}\n')]
    ask = ScriptedAsk([REPO, True])
    ctx = context(root, ask, run)
    assert run_stages(ctx, [stage("GitHub repository")]) == 0
    ask.finished()
    assert ask.questions[-1] == f"Create {REPO} as a private repository?"
    assert "gh repo create demo-org/demo --private" in commands(run)
    assert git(root, "remote", "get-url", "origin").strip() == URL


def test_a_different_not_found_error_is_not_a_missing_repository(tmp_path):
    root = project(tmp_path)
    git(root, "remote", "rename", "origin", "starter")
    run = FakeRun(gh_answers())
    run.answers[("gh", "repo", "view", "demo-org/nope", "--json", "name")] = \
        (1, "error: token scope not found\n")
    lines: list[str] = []
    ask = ScriptedAsk(["demo-org/nope", REPO])
    assert run_stages(context(root, ask, run, lines), [stage("GitHub repository")]) == 0
    ask.finished()
    assert any("cannot be read" in line for line in lines)
    assert not any("does not exist" in line for line in lines)


def test_no_to_creating_a_typed_repository_asks_for_another(tmp_path):
    root = project(tmp_path)
    git(root, "remote", "rename", "origin", "starter")
    run = FakeRun(gh_answers())
    run.answers[("gh", "repo", "view", "demo-org/nope", "--json", "name")] = \
        (1, "GraphQL: Could not resolve to a Repository with the name 'demo-org/nope'.\n")
    ask = ScriptedAsk(["demo-org/nope", False, REPO])
    assert run_stages(context(root, ask, run), [stage("GitHub repository")]) == 0
    ask.finished()
    assert not any("demo-org/nope" in one for one in commands(run) if "create" in one)


# --- 2. the set-up issue

def test_the_issue_is_made_once(tmp_path):
    root = project(tmp_path)
    run = FakeRun(gh_answers())
    ctx = context(root, ScriptedAsk([]), run, repo=REPO)
    assert run_stages(ctx, [stage("Set-up issue")]) == 0
    assert ctx.values["issue"] == "1"
    again = context(root, ScriptedAsk([]), run, repo=REPO)
    assert run_stages(again, [stage("Set-up issue")]) == 0
    assert again.values["issue"] == "1"
    created = [call for call in run.calls if call["command"][:3] == ["gh", "issue", "create"]]
    assert len(created) == 1
    command = created[0]["command"]
    assert command[command.index("--repo") + 1] == REPO
    assert command[command.index("--title") + 1] == "Set up the project"
    body = command[command.index("--body") + 1]
    template = (ROOT / ".github/ISSUE_TEMPLATE/task.md").read_text()
    for heading in [line for line in template.splitlines() if line.startswith("## ")]:
        assert f"\n{heading}\n" in f"\n{body}"
    # No step and no "Kind of work" text: the label is the only place (issue #333).
    assert "Step" not in body and "Kind of work" not in body


# --- 3. labels

def test_labels_follow_labels_sh(tmp_path):
    root = project(tmp_path)
    assert gs.label_names(root) == LABEL_NAMES
    run = FakeRun(gh_answers())
    ctx = context(root, ScriptedAsk([]), run, repo=REPO)
    assert run_stages(ctx, [stage("Labels")]) == 0
    script = [call for call in run.calls if call["command"][:1] == ["sh"]]
    assert len(script) == 1
    assert script[0]["command"] == ["sh", "factory/scripts/labels.sh"]
    assert script[0]["env"]["GH_REPO"] == REPO
    assert script[0]["env"].get("PATH")         # the whole environment, not only GH_REPO
    # Once every label is there, the stage is done and labels.sh is not run again.
    again = FakeRun(gh_answers())
    again.answers[("gh", "label", "list")] = (0, labels_json())
    assert run_stages(context(root, ScriptedAsk([]), again, repo=REPO), [stage("Labels")]) == 0
    assert not any(call["command"][:1] == ["sh"] for call in again.calls)


# --- issue #395: no macOS CI stage

def test_set_up_has_no_macos_stage_and_never_writes_ci_macos(tmp_path):
    assert not any("macos" in one.title.lower() for one in gs.github_stages())
    _, run, ask, lines, _, code = full_org_run(tmp_path)
    assert code == 0, lines
    ask.finished()
    assert not any("CI_MACOS" in one for one in commands(run))
    assert not any("macOS" in one for one in [*ask.questions, *lines])


# --- every stage

def full_org_run(tmp_path, ask_answers=None):
    root = project(tmp_path)
    run = FakeRun(gh_answers(new=True))
    # #404: owner, create; the owners and the runner are not asked; the board: owner, made
    ask = ScriptedAsk(ask_answers or [1, True, True, "made"])
    lines: list[str] = []
    ctx = context(root, ask, run, lines)
    code = run_stages(ctx, gs.github_stages())
    return root, run, ask, lines, ctx, code


def test_every_gh_call_names_the_repo(tmp_path):
    _, run, ask, lines, _, code = full_org_run(tmp_path)
    assert code == 0, lines
    ask.finished()
    after = run.calls[index(run, "gh repo set-default") + 1:]
    assert any(call["command"][:1] == ["gh"] for call in after)
    for call in after:
        command = call["command"]
        if command[0] == "git":
            continue
        if command[:2] == ["gh", "api"]:
            path = command[2]
            assert path in ("user", "user/orgs", "graphql", "orgs/demo-org") or \
                path == f"repos/{REPO}" or \
                path.startswith(f"repos/{REPO}/"), command
            assert "--repo" not in command
        elif command[:3] == ["gh", "repo", "edit"]:      # #413: it names the repo itself
            assert command[3] == REPO and "--repo" not in command, command
        elif command[0] == "gh":
            assert command.count("--repo") == 1, command
            assert command[command.index("--repo") + 1] == REPO, command
        else:
            assert call["env"] and call["env"].get("GH_REPO") == REPO, command


# --- 4. the board

def test_board_on_an_org_writes_the_two_settings_and_never_handles_the_token(tmp_path, capsys):
    root, run, ask, lines, ctx, code = full_org_run(tmp_path)
    assert code == 0, lines
    ask.finished()
    config = (root / ".factory/config.env").read_text()
    assert "BOARD_OWNER=demo-org\n" in config and "BOARD_PROJECT=7\n" in config
    secret = [call for call in run.calls if call["command"][:3] == ["gh", "secret", "set"]]
    assert len(secret) == 1
    assert secret[0]["command"] == ["gh", "secret", "set", "BOARD_TOKEN", "--repo", REPO]
    assert secret[0]["interactive"] is True and secret[0]["stdin"] is None
    for call in run.calls:
        seen = " ".join(call["command"]) + str(call["stdin"] or "")
        assert not any(mark in seen for mark in TOKEN_LIKE), call
    assert not any(mark in line for line in lines for mark in TOKEN_LIKE)
    screen = "\n".join(lines)
    assert "https://github.com/settings/personal-access-tokens/new" in screen
    assert "board-demo" in screen and "90 days" in screen
    for permission in board_setup.PERMISSIONS[1:]:
        assert permission in screen
    assert ask.questions[-1] == "Make the token and copy it."
    expires = (datetime.date.today() + datetime.timedelta(days=90)).isoformat()
    assert ctx.values["token_expires"] == expires and expires in screen
    # set_up's progress lines go to the log, not the screen.
    assert "made the project" not in capsys.readouterr().out
    assert "made the project 'demo' (number 7)" in ctx.log.read_text()


def test_no_line_names_the_renew_flag_as_something_to_run(tmp_path):
    _, _, _, lines, _, code = full_org_run(tmp_path)
    assert code == 0, lines
    assert not any("--renew-board-token" in line for line in lines)
    screen = "\n".join(lines)
    assert f"gh secret set BOARD_TOKEN --repo {REPO}" in screen


def test_replaced_columns_ask_nothing_about_workflows(tmp_path):
    """The board workflow moves closed issues to Done itself (issue #314, item 14)."""
    root = project(tmp_path)
    run = FakeRun(gh_answers())
    run.answers[("gh", "api", "graphql")] = [
        (0, json.dumps(NO_PROJECT)), (0, json.dumps(CREATED)), (0, json.dumps(LINKED)),
        (0, json.dumps(OLD_FIELD)), (0, json.dumps(OPTIONS_SET))]
    ask = ScriptedAsk([True, "made"])
    lines: list[str] = []
    ctx = context(root, ask, run, lines, repo=REPO, owner_type="Organization")
    assert run_stages(ctx, [stage("Board")]) == 0, lines
    ask.finished()
    assert not any("Workflows" in line or "workflows" in line.lower()
                   for line in [*lines, *ask.questions])


def test_the_token_lines_split_repository_and_organization_permissions(tmp_path):
    _, _, ask, lines, _, code = full_org_run(tmp_path)
    assert code == 0, lines
    assert ("  Repository permissions: Issues: read and write; Pull requests: read and write; "
            "Contents: read; Actions: read; Metadata: read.") in lines
    assert "  Organization permissions (further down the page): Projects: read and write." \
        in lines
    assert ("  If there is no Organization permissions section, the organization does not "
            "allow fine-grained tokens yet: an owner allows them at "
            "https://github.com/organizations/demo-org/settings/personal-access-tokens.") in lines
    assert not any(line.startswith("  Permissions:") for line in lines)


def test_non_owner_is_told_who_must_allow_tokens(tmp_path):
    root = project(tmp_path)
    run = FakeRun(gh_answers())
    ask = ScriptedAsk([False, "asked", "made"])
    lines: list[str] = []
    ctx = context(root, ask, run, lines, repo=REPO, owner_type="Organization")
    assert run_stages(ctx, [stage("Board")]) == 0, lines
    ask.finished()
    assert ask.questions[0] == "Are you an owner of demo-org?"
    screen = "\n".join(lines) + "\n".join(ask.questions)
    assert "https://github.com/organizations/demo-org/settings/personal-access-tokens" in screen
    assert "fine-grained" in screen and "approve" in screen


# --- the path

def test_new_runs_the_github_stages_after_the_local_ones_then_the_first_push(monkeypatch):
    # The real clone: in a project that is set up, --new stops at once (issue #338).
    monkeypatch.setattr(setup_main.state, "set_up_already", lambda root: False)
    seen: list[list[str]] = []
    monkeypatch.setattr(setup_main, "run_stages",
                        lambda ctx, stages: seen.append([one.title for one in stages]) or 0)
    assert setup_main.main(["--new", "demo"], ask=ScriptedAsk([]), run=FakeRun()) == 0
    assert setup_main.main([], ask=ScriptedAsk([0]), run=FakeRun()) == 0
    assert len(seen) == 2
    github = [one.title for one in gs.github_stages()]
    last = [one.title for one in first_push_stages()]
    assert last[-1] == "Summary"
    for titles in seen:
        assert titles[-len(last):] == last
        assert titles[-len(last) - len(github):-len(last)] == github
        assert titles.index("Models") == len(titles) - len(last) - len(github) - 1


# --- what a later run must still know (review fixes from #304)

def test_the_token_expiry_is_read_back_on_a_later_run(tmp_path):
    root, _, ask, lines, ctx, code = full_org_run(tmp_path)
    assert code == 0, lines
    again = context(root, ScriptedAsk([]), FakeRun(gh_answers()), repo=REPO,
                    owner_type="Organization")
    assert run_stages(again, [stage("Board")]) == 0
    assert again.values["token_expires"] == ctx.values["token_expires"]


def remote_added(tmp_path) -> Path:
    """A stop right after `git remote add origin`: `gh repo set-default` never ran."""
    root = project(tmp_path)
    git(root, "remote", "rename", "origin", "starter")
    git(root, "remote", "add", "origin", URL)
    return root


def test_a_stop_before_set_default_is_repaired_on_the_next_run(tmp_path):
    root = remote_added(tmp_path)
    run = FakeRun(gh_answers())
    run.answers[("gh", "repo", "set-default", "--view")] = \
        (1, "no default repository has been set\n")
    assert run_stages(context(root, ScriptedAsk([]), run), [stage("GitHub repository")]) == 0
    assert f"gh repo set-default {REPO}" in commands(run)
    assert not any(one.startswith("gh repo create") for one in commands(run))


def test_set_default_is_left_alone_when_it_is_right(tmp_path):
    root = remote_added(tmp_path)
    run = FakeRun(gh_answers())
    run.answers[("gh", "repo", "set-default", "--view")] = (0, f"{REPO}\n")
    assert run_stages(context(root, ScriptedAsk([]), run), [stage("GitHub repository")]) == 0
    assert f"gh repo set-default {REPO}" not in commands(run)


class LoggingRun(FakeRun):
    """FakeRun that writes every command and its output to the log, as LoggedRun does."""

    def __init__(self, answers: dict, log: Path):
        super().__init__(answers)
        self.log = log

    def __call__(self, command, cwd, **kwargs):
        code, output = super().__call__(command, cwd, **kwargs)
        with self.log.open("a", encoding="utf-8") as handle:
            handle.write(f"$ {' '.join(command)}\n{output}")
        return code, output


def test_a_token_in_the_starter_url_never_reaches_the_log(tmp_path):
    root = project(tmp_path)
    git(root, "remote", "set-url", "origin",
        "https://x-access-token:SECRET@github.com/demo-org/factory-starter.git")
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([1, True]), None, lines)
    ctx.run = LoggingRun(gh_answers(new=True), ctx.log)
    assert run_stages(ctx, [stage("GitHub repository")]) == 0, lines
    assert ctx.log.is_file()
    assert "SECRET" not in ctx.log.read_text()
    assert not any("SECRET" in line for line in lines)


def test_the_set_up_issue_is_assigned_to_the_person(tmp_path):
    # Issue #410: once, right after it is opened, to the person running set-up.
    root = project(tmp_path)
    run = FakeRun(gh_answers())
    ctx = context(root, ScriptedAsk([]), run, repo=REPO)
    assert run_stages(ctx, [stage("Set-up issue")]) == 0
    assert run_stages(context(root, ScriptedAsk([]), run, repo=REPO),
                      [stage("Set-up issue")]) == 0
    assigned = [call["command"] for call in run.calls if "--add-assignee" in call["command"]]
    assert assigned == [["gh", "issue", "edit", "1", "--repo", REPO, "--add-assignee", "@me"]]
    assert index(run, "gh issue create") < index(run, "gh issue edit")


def test_a_failed_assign_of_the_set_up_issue_says_one_line_and_goes_on(tmp_path):
    root = project(tmp_path)
    run = FakeRun({**gh_answers(), ("gh", "issue", "edit"): (1, "cannot assign\n")})
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, repo=REPO)
    assert run_stages(ctx, [stage("Set-up issue")]) == 0
    assert ctx.values["issue"] == "1"
    said = [line for line in lines if "not assigned" in line]
    assert said == ["The set-up issue #1 is not assigned to you (cannot assign); assign it on "
                    "GitHub if you want."]


def test_the_set_up_issue_does_not_call_itself_the_spec():
    """#347 final review M2: every change now has spec files; the set-up issue is not built by
    make next, so it names no spec step."""
    body = gs.issue_body(ROOT, "demo")
    assert "this issue is the spec" not in body.lower()
    assert "## Spec\n\nnone: " in body


def test_a_lookup_that_fails_for_another_reason_stops_instead_of_asking_a_name(tmp_path):
    # #404 review M5: offline or signed out, "Another name for the repository" would not help
    root = project(tmp_path)
    run = FakeRun(gh_answers())
    run.answers[("gh", "repo", "view", REPO, "--json", "name")] = \
        (1, "error connecting to api.github.com\n")
    ask = ScriptedAsk([1])
    lines: list[str] = []
    assert run_stages(context(root, ask, run, lines), [stage("GitHub repository")]) == 2
    ask.finished()
    assert any(line.startswith("Stopped:") and "gh auth status" in line for line in lines)
    assert gs.OTHER_NAME.format(owner="demo-org") not in ask.questions
    assert not any(one.startswith("gh repo create") for one in commands(run))


# --- #413: merged branches are deleted on GitHub -----------------------------------------------

EDIT = ["gh", "repo", "edit", REPO, "--delete-branch-on-merge"]
READ = ("gh", "api", f"repos/{REPO}", "-q", ".delete_branch_on_merge")


def test_a_new_repository_gets_branch_cleanup_on_in_one_line(tmp_path):
    _, run, ask, lines, _, code = full_org_run(tmp_path)
    assert code == 0, lines
    ask.finished()
    assert EDIT in [call["command"] for call in run.calls]
    assert lines.count(gs.BRANCHES_ON) == 1
    assert "Branch clean-up" in [one.title for one in gs.github_stages()]


def test_an_existing_repository_with_it_on_is_left_alone_and_quiet(tmp_path):
    root = project(tmp_path)
    run = FakeRun(gh_answers())
    run.answers[READ] = (0, "true\n")
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), run, lines, repo=REPO),
                      [stage("Branch clean-up")]) == 0
    assert EDIT not in [call["command"] for call in run.calls]
    assert gs.BRANCHES_ON not in lines


def test_an_existing_repository_with_it_off_gets_it_on(tmp_path):
    root = project(tmp_path)
    run = FakeRun(gh_answers())
    run.answers[READ] = (0, "false\n")
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), run, lines, repo=REPO),
                      [stage("Branch clean-up")]) == 0
    assert EDIT in [call["command"] for call in run.calls] and gs.BRANCHES_ON in lines


def test_a_refusal_says_one_line_for_an_admin_and_set_up_goes_on(tmp_path):
    root = project(tmp_path)
    run = FakeRun(gh_answers())
    run.answers[READ] = (0, "false\n")
    run.answers[("gh", "repo", "edit")] = (1, "HTTP 403: Must have admin rights\n")
    lines: list[str] = []
    stages = [stage("Branch clean-up"), stage("Labels")]
    assert run_stages(context(root, ScriptedAsk([]), run, lines, repo=REPO), stages) == 0
    said = [line for line in lines if "delete-branch-on-merge" in line]
    assert said == [gs.BRANCHES_LATER.format(cause=gs.BRANCHES_ADMIN.format(repo=REPO),
                                             repo=REPO)]
    assert "admin" in said[0]
    assert any(call["command"][:1] == ["sh"] for call in run.calls)     # Labels still ran


@pytest.mark.parametrize(("answer", "words"), [
    ("HTTP 403: Must have admin rights to Repository.\n", "needs an admin"),
    ("To get started with GitHub CLI, please run:  gh auth login\n", "gh auth login"),
    ("error connecting to api.github.com\n", "network"),
    ("something else went wrong\n", "something else went wrong"),
])
def test_a_refusal_names_its_real_cause(tmp_path, answer, words):
    """#413 re-review N1: offline, signed out or no admin right: the line says which."""
    root = project(tmp_path)
    run = FakeRun(gh_answers())
    run.answers[READ] = (0, "false\n")
    run.answers[("gh", "repo", "edit")] = (1, answer)
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), run, lines, repo=REPO),
                      [stage("Branch clean-up")]) == 0
    said = [line for line in lines if "delete-branch-on-merge" in line]
    assert len(said) == 1 and words in said[0]
    if words != "needs an admin":
        assert "admin" not in said[0].split(":", 1)[0]
