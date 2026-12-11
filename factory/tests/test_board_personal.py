"""A board on a personal account, with the person's own gh sign-in (issue #407): the Done
workflows read, the card moved to In progress by `make start` / `make next`, and `make board`'s
words for a person. GitHub is a fake; no test calls the real `gh`."""
import subprocess

import pytest

import board
import board_personal
import board_setup
from fake_gh import COLUMNS, FakeGh, FakeProjectGh

REPO = "demo-owner/widgets"


def checkout(tmp_path, config="BOARD_OWNER=demo-owner\nBOARD_PROJECT=3\n",
             origin="https://github.com/demo-owner/widgets.git"):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text("# settings\n" + config)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", origin], check=True)
    return tmp_path


def user_gh(column=None):
    gh = FakeGh(repo=REPO)
    gh.owner_type = "User"
    gh.issue(12, column)
    return gh


# --- the URL and the built-in workflows

def test_the_board_url_of_a_person_and_of_an_organization():
    assert board_personal.project_url("demo-owner", 3) == \
        "https://github.com/users/demo-owner/projects/3"
    assert board_personal.project_url("demo-org", 7, organization=True) == \
        "https://github.com/orgs/demo-org/projects/7"


def test_the_done_workflows_are_read_and_both_on_by_default():
    gh = FakeProjectGh(REPO, owner_type="User")
    assert board_personal.workflows_off(gh, "demo-owner", 1) == []
    assert all(call[0] == "graphql" and "mutation" not in call[2] for call in gh.calls)


def test_a_done_workflow_that_is_off_or_missing_is_named():
    gh = FakeProjectGh(REPO, owner_type="User")
    gh.workflows["Item closed"] = False
    del gh.workflows["Pull request merged"]
    assert board_personal.workflows_off(gh, "demo-owner", 1) == ["Item closed",
                                                                "Pull request merged"]
    line = board_personal.workflow_line("demo-owner", 1, ["Item closed"])
    assert line.count("\n") == 0
    assert "https://github.com/users/demo-owner/projects/1/workflows" in line
    assert "Item closed" in line


def test_the_workflow_line_when_both_are_on_says_done_needs_no_token():
    line = board_personal.workflow_line("demo-owner", 1, [])
    assert "Item closed" in line and "Pull request merged" in line and "token" in line


# --- make board keeps the Done option, so the built-in workflow still points at it

def test_keep_ids_keeps_the_ids_of_same_named_options():
    gh = FakeProjectGh(REPO, owner_type="User")
    done = board_setup.set_up(gh, REPO, keep_ids=True)
    assert done["organization"] is False and done["replaced"] is True
    project = gh.projects[0]
    assert project["options"] == list(COLUMNS)
    # A new project's options were Todo (o0), In Progress (o1), Done (o2).
    assert dict(zip(project["options"], project["ids"], strict=True))["Done"] == "o2"
    assert dict(zip(project["options"], project["ids"], strict=True))["In progress"] == "o1"


def test_without_keep_ids_the_options_are_new_as_before():
    gh = FakeProjectGh()
    board_setup.set_up(gh, "example-org/widgets")
    sent = next(call[3] for call in gh.calls if "updateProjectV2Field(" in call[2])
    assert sent["options"] == board_setup.option_inputs()
    assert all("id" not in one for one in sent["options"])


def test_make_board_on_a_personal_account_asks_for_no_token(capsys):
    class Run:
        def __call__(self, command):
            if command[:3] == ["gh", "auth", "status"]:
                return 0, "  - Token scopes: 'project', 'repo', 'workflow'\n"
            return 0, REPO + "\n"
    gh = FakeProjectGh(REPO, owner_type="User")
    assert board_setup.main([], gh, Run()) == 0
    out = capsys.readouterr().out
    assert "BOARD_OWNER=demo-owner" in out and "BOARD_PROJECT=1" in out
    assert "fine-grained" not in out and "gh secret set" not in out
    assert "https://github.com/users/demo-owner/projects/1" in out
    assert "optional" in out and "classic" in out


# --- make start / make next move the card with the person's sign-in

def test_the_card_goes_to_in_progress_with_no_secret(tmp_path, monkeypatch):
    monkeypatch.delenv("BOARD_TOKEN", raising=False)
    gh = user_gh("Ready")
    assert board_personal.card_started(checkout(tmp_path), 12, gh=gh) == "moved"
    assert gh.status[12] == "In progress"


def test_an_issue_with_no_card_is_added_then_moved(tmp_path):
    gh = user_gh()
    assert board_personal.card_started(checkout(tmp_path), 12, gh=gh) == "moved"
    assert gh.status[12] == "In progress"
    assert any("addProjectV2ItemById" in call[2] for call in gh.calls)


@pytest.mark.parametrize("column", ["In progress", "Review", "Done"])
def test_a_card_past_ready_is_left_alone(tmp_path, column):
    gh = user_gh(column)
    assert board_personal.card_started(checkout(tmp_path), 12, gh=gh) == "left"
    assert gh.writes() == []


def test_an_organization_board_is_left_to_ci(tmp_path):
    gh = user_gh("Ready")
    gh.owner_type = "Organization"
    assert board_personal.card_started(checkout(tmp_path), 12, gh=gh) == "none"
    assert gh.writes() == [] and len(gh.calls) == 1


def test_no_board_settings_asks_github_nothing(tmp_path):
    gh = user_gh("Ready")
    root = checkout(tmp_path, config="BOARD_OWNER=\nBOARD_PROJECT=\n")
    assert board_personal.card_started(root, 12, gh=gh) == "none"
    assert gh.calls == []


def test_an_origin_that_is_not_github_asks_nothing(tmp_path):
    gh = user_gh("Ready")
    root = checkout(tmp_path, origin="/some/folder/origin.git")
    assert board_personal.card_started(root, 12, gh=gh) == "none"
    assert gh.calls == []


def test_a_github_error_prints_one_line_and_never_raises(tmp_path, capsys):
    class Broken(FakeGh):
        def graphql(self, query, variables):
            if "OwnerKind" in query:
                return {"repositoryOwner": {"__typename": "User"}}
            raise board.GhError("gh answered with an error: HTTP 502")
    assert board_personal.card_started(checkout(tmp_path), 12, gh=Broken(REPO)) == "failed"
    err = capsys.readouterr().err
    assert err.count("\n") == 1
    assert "#12" in err and "In progress" in err and "HTTP 502" in err


def test_the_card_command_says_one_line_and_always_ends_with_0(tmp_path, capsys):
    gh = user_gh("Backlog")
    root = checkout(tmp_path)
    assert board_personal.main(["card", "--issue=12", "--repo", str(root)], gh=gh) == 0
    assert capsys.readouterr().out == \
        "board: the card of #12 is In progress (moved with your own gh sign-in).\n"
    assert board_personal.main(["card", "--issue=12", "--repo", str(root)], gh=gh) == 0
    assert capsys.readouterr().out == ""              # already In progress: nothing to say
    assert board_personal.main(["card", "--issue=x", "--repo", str(root)], gh=gh) == 0


@pytest.mark.parametrize("problem", [board.GhError("cannot run gh (OSError)"), KeyError("x"),
                                     AttributeError("x")])
def test_an_unreadable_owner_kind_moves_nothing_and_says_nothing(tmp_path, capsys, problem):
    """Offline, signed out or rate-limited: an organization's board (CI moves its cards) must
    behave as before, so no line, no hand-move advice and no write (review I1)."""
    class Unreadable(FakeGh):
        def graphql(self, query, variables):
            self.calls.append(("graphql", "POST", query, variables))
            if "OwnerKind" in query:
                raise problem
            raise AssertionError("asked more than the owner's kind")
    gh = Unreadable(REPO)
    root = checkout(tmp_path, config="BOARD_OWNER=demo-org\nBOARD_PROJECT=5\n")
    assert board_personal.card_started(root, 12, gh=gh) == "none"
    assert capsys.readouterr().err == "" and gh.writes() == []
    assert board_personal.main(["card", "--issue=12", "--repo", str(root)], gh=gh) == 0
    assert capsys.readouterr() == ("", "")


def test_the_cli_gh_waits_less_than_the_default():
    assert board_personal.CardGh.TIMEOUT < board_setup.GhCli.TIMEOUT
