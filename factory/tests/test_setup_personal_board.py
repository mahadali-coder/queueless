"""`./factory-setup --new`, the Board stage on a personal account (issue #407): the board is
made with the person's own gh sign-in and no token is asked for or stored. Every `gh` call is
answered by a stand-in: `gh api` by a FakeProjectGh behind the person's gh (RunGh)."""
import json

from setup.stages import run_stages

import board_setup
from fake_gh import FakeProjectGh
from setup_fakes import FakeRun, ScriptedAsk
from test_setup_github import CONFIG, TOKEN_LIKE, context, gh_answers, project, stage

PERSONAL = "demo-owner/demo"


class ProjectRun(FakeRun):
    """FakeRun with a person's projects behind `gh api` (issue #407): the requests go through
    RunGh, the person's own gh, to a FakeProjectGh."""

    def __init__(self, answers, gh: FakeProjectGh):
        super().__init__(answers)
        self.gh = gh

    def __call__(self, command, cwd, **kwargs):
        if command[:3] == ["gh", "api", "graphql"]:
            self.calls.append({"command": list(command), "cwd": cwd, "env": None,
                               "stdin": kwargs.get("stdin"), "interactive": False,
                               "show": None, "label": None})
            body = json.loads(kwargs["stdin"])
            return 0, json.dumps({"data": self.gh.graphql(body["query"], body["variables"])})
        if command[:3] == ["gh", "api", f"repos/{PERSONAL}"] and "--method" in command:
            self.calls.append({"command": list(command), "cwd": cwd, "env": None, "stdin": None,
                               "interactive": False, "show": None, "label": None})
            return 0, json.dumps(self.gh.api(f"repos/{PERSONAL}"))
        return super().__call__(command, cwd, **kwargs)


def personal_run(tmp_path, config=CONFIG, gh=None):
    gh = gh or FakeProjectGh(PERSONAL, owner_type="User")
    root = project(tmp_path, config)
    run = ProjectRun(gh_answers(), gh)
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, repo=PERSONAL, owner_type="User",
                  issue="1")
    return root, run, gh, lines, ctx


def test_a_personal_account_gets_a_board_made_with_the_persons_sign_in(tmp_path, monkeypatch):
    monkeypatch.delenv("BOARD_TOKEN", raising=False)
    root, run, gh, lines, ctx = personal_run(tmp_path)
    assert run_stages(ctx, [stage("Board")]) == 0, lines
    config = (root / ".factory/config.env").read_text()
    assert "BOARD_OWNER=demo-owner\n" in config and "BOARD_PROJECT=1\n" in config
    assert len(gh.projects) == 1 and gh.projects[0]["repos"] == [PERSONAL]
    assert gh.projects[0]["options"] == list(board_setup.COLUMNS)
    # The set-up issue's card is on the board, In progress.
    assert gh.cards == {1: "In progress"}
    # One line gives the URL.
    url = "https://github.com/users/demo-owner/projects/1"
    assert len([line for line in lines if url in line]) == 1
    # The Done workflows were read; both are on.
    assert any("Item closed and Pull request merged are on" in line for line in lines)
    # No token: nothing asked, no secret read or stored, no token-like text.
    assert not any(call["command"][:2] == ["gh", "secret"] for call in run.calls)
    for call in run.calls:
        seen = " ".join(call["command"]) + str(call["stdin"] or "")
        assert not any(mark in seen for mark in TOKEN_LIKE), call
    # Every call to GitHub is the person's own gh.
    assert all(call["command"][0] in ("gh", "git") for call in run.calls)
    screen = "\n".join(lines)
    assert "optional" in screen and "classic" in screen and "fine-grained" not in screen


def test_a_second_run_of_the_personal_board_is_done(tmp_path):
    root, run, gh, lines, ctx = personal_run(tmp_path)
    assert run_stages(ctx, [stage("Board")]) == 0, lines
    before = len(run.calls)
    assert run_stages(ctx, [stage("Board")]) == 0
    assert "✓ Board (already done)" in lines
    assert not any(call["command"][:3] == ["gh", "api", "graphql"]
                   for call in run.calls[before:])


def test_a_done_workflow_that_is_off_is_named_with_the_one_click(tmp_path):
    gh = FakeProjectGh(PERSONAL, owner_type="User")
    gh.workflows["Item closed"] = False
    _, _, _, lines, ctx = personal_run(tmp_path, gh=gh)
    assert run_stages(ctx, [stage("Board")]) == 0, lines
    assert ("  Turn on Item closed at https://github.com/users/demo-owner/projects/1/workflows "
            "(Edit, then Save and turn on workflow): closed issues then go to Done.") in lines


def test_a_personal_account_replaces_the_starter_board_settings(tmp_path):
    root, _, gh, lines, ctx = personal_run(
        tmp_path, CONFIG.replace("BOARD_OWNER=", "BOARD_OWNER=ElevexAISystems")
        .replace("BOARD_PROJECT=", "BOARD_PROJECT=5"))
    assert not stage("Board").done(ctx)
    assert run_stages(ctx, [stage("Board")]) == 0, lines
    config = (root / ".factory/config.env").read_text()
    assert "BOARD_OWNER=demo-owner\n" in config and "BOARD_PROJECT=1\n" in config
    assert "ElevexAISystems" not in config


def test_a_card_that_cannot_be_added_says_one_line_and_the_board_stays(tmp_path):
    class NoCards(FakeProjectGh):
        def graphql(self, query, variables):
            if "addProjectV2ItemById" in query:
                raise board_setup.GhError("gh answered with an error: HTTP 502")
            return super().graphql(query, variables)
    root, _, _, lines, ctx = personal_run(tmp_path, gh=NoCards(PERSONAL, owner_type="User"))
    assert run_stages(ctx, [stage("Board")]) == 0, lines
    assert "BOARD_PROJECT=1\n" in (root / ".factory/config.env").read_text()
    assert len([line for line in lines if "#1" in line and "HTTP 502" in line]) == 1


def test_a_personal_board_that_cannot_be_made_stops_with_the_reason(tmp_path):
    class Refuses(FakeProjectGh):
        def graphql(self, query, variables):
            if "createProjectV2(" in query:
                raise board_setup.GhError("gh answered with an error: INSUFFICIENT_SCOPES")
            return super().graphql(query, variables)
    root, _, _, lines, ctx = personal_run(tmp_path, gh=Refuses(PERSONAL, owner_type="User"))
    assert run_stages(ctx, [stage("Board")]) == 2
    assert any("INSUFFICIENT_SCOPES" in line for line in lines)
    assert "BOARD_PROJECT=\n" in (root / ".factory/config.env").read_text()


def test_a_malformed_workflows_answer_is_one_line_and_the_stage_ends(tmp_path):
    """Review M3: an answer of the wrong shape (a list where a dict was expected) is one line,
    as a GitHub error is, and never stops the stage after the board is written."""
    class Odd(FakeProjectGh):
        def graphql(self, query, variables):
            if "ProjectWorkflows" in query:
                return {"repositoryOwner": {"projectV2": ["odd"]}}
            return super().graphql(query, variables)
    root, _, _, lines, ctx = personal_run(tmp_path, gh=Odd(PERSONAL, owner_type="User"))
    assert run_stages(ctx, [stage("Board")]) == 0, lines
    assert len([line for line in lines if "workflows could not be read" in line]) == 1
