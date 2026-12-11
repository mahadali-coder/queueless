"""`make board`: make or find the project, set its five columns, print what to do next
(step P2-S52). GitHub is a fake and the `gh` program is a recording stand-in."""
import board_setup
import new_project as np
from fake_gh import COLUMNS, FakeProjectGh

REPO = "example-org/widgets"
SCOPES = "github.com\n  - Token scopes: 'gist', 'project', 'read:org', 'repo'\n"


class FakeRun:
    def __init__(self, status_text=SCOPES, status_code=0):
        self.commands: list[list[str]] = []
        self.status = (status_code, status_text)

    def __call__(self, command):
        self.commands.append(command)
        if command[:3] == ["gh", "auth", "status"]:
            return self.status
        if command[:3] == ["gh", "repo", "view"]:
            return 0, REPO + "\n"
        raise AssertionError(command)


def go(gh=None, run=None, argv=()):
    return board_setup.main(list(argv), gh or FakeProjectGh(), run or FakeRun())


def test_without_the_project_scope_it_says_the_command_and_stops(capsys):
    gh, run = FakeProjectGh(), FakeRun("  - Token scopes: 'gist', 'read:project', 'repo'\n")
    assert go(gh, run) == 1
    out = capsys.readouterr().out
    assert "gh auth refresh -s project" in out
    assert gh.calls == []
    assert run.commands == [["gh", "auth", "status"]]


def test_it_makes_the_project_with_five_columns_once(capsys):
    gh = FakeProjectGh()
    assert go(gh) == 0
    assert len(gh.projects) == 1
    project = gh.projects[0]
    assert project["title"] == "widgets"
    assert project["options"] == list(COLUMNS)
    assert project["repos"] == [REPO]
    assert len([c for c in gh.writes() if "createProjectV2(" in c[2]]) == 1


def test_a_second_run_changes_nothing(capsys):
    gh = FakeProjectGh()
    go(gh)
    before = len(gh.writes())
    assert go(gh) == 0
    assert len(gh.writes()) == before and len(gh.projects) == 1
    gh = FakeProjectGh()
    gh.make_project("widgets", COLUMNS).update(repos=[REPO])
    assert go(gh) == 0
    assert gh.writes() == []          # an existing board with the five columns is left alone


def test_it_prints_the_two_settings_and_the_secret_needed(capsys):
    go()
    out = capsys.readouterr().out
    assert "BOARD_OWNER=example-org" in out
    assert "BOARD_PROJECT=1" in out
    assert "BOARD_TOKEN" in out
    for word in ("Projects: read and write", "Issues", "Pull requests", "Contents: read",
                 "Actions: read", "Metadata: read"):
        assert word in out
    assert f"gh secret set BOARD_TOKEN --repo {REPO}" in out
    assert "never on the command line" in out
    assert "Workflows" not in out and "Closed issues move to Done" in out


def test_it_prints_the_environment_step_for_a_plan_that_has_environments(capsys):
    # Issue #31: keep the token in an environment only the default branch may use.
    go()
    out = capsys.readouterr().out
    assert f"gh secret set BOARD_TOKEN --env board --repo {REPO}" in out
    assert f"gh variable set BOARD_ENVIRONMENT --repo {REPO}   (type: board)" in out
    assert "GitHub Pro or Team" in out and "docs/guides/issues-and-board.md" in out


def test_it_never_runs_gh_auth_beyond_status():
    run = FakeRun()
    go(run=run)
    go(run=FakeRun("  - Token scopes: 'repo'\n"))
    assert all(c[:2] != ["gh", "auth"] or c == ["gh", "auth", "status"] for c in run.commands)
    assert ["gh", "auth", "status"] in run.commands


def test_without_repo_it_asks_gh_which_repository_this_is():
    run = FakeRun()
    assert go(run=run) == 0
    assert ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"] \
        in run.commands


def test_a_failed_status_change_stops_and_makes_no_other_field(capsys):
    gh = FakeProjectGh(refuse_options=True)
    assert go(gh) == 1
    out = capsys.readouterr().out
    assert "timed out" in out and "run" in out.lower()
    assert not any("createProjectV2Field" in c[2] for c in gh.calls)


def test_the_match_on_the_second_page_is_found():
    gh = FakeProjectGh()
    for i in range(150):
        gh.make_project(f"widgets-{i}", COLUMNS)
    gh.make_project("widgets", COLUMNS).update(repos=[REPO])
    assert go(gh) == 0
    assert len(gh.projects) == 151 and gh.writes() == []


def test_a_title_that_only_partly_matches_is_not_taken():
    gh = FakeProjectGh()
    gh.make_project("widgets-old", COLUMNS)
    assert go(gh) == 0
    assert [p["title"] for p in gh.projects] == ["widgets-old", "widgets"]


def test_a_closed_project_with_the_title_is_reported_not_reused(capsys):
    gh = FakeProjectGh()
    gh.make_project("widgets", COLUMNS).update(closed=True)
    assert go(gh) == 1
    out = capsys.readouterr().out
    assert "closed" in out and "reopen" in out.lower()
    assert gh.writes() == []


def test_options_that_are_not_the_five_are_not_replaced_on_a_board_with_cards(capsys):
    gh = FakeProjectGh()
    gh.make_project("widgets", ("Todo", "Done")).update(items=4, repos=[REPO])
    assert go(gh) == 1
    out = capsys.readouterr().out
    assert "4" in out and "Status" in out and "by hand" in out
    assert gh.writes() == []
    gh.projects[0]["items"] = 0
    assert go(gh) == 0
    assert gh.projects[0]["options"] == list(COLUMNS)


def test_a_new_project_is_never_searched_for_again():
    gh = FakeProjectGh()
    go(gh)
    assert len([c for c in gh.calls if "ProjectsOfOwner" in c[2]]) == 1


def test_a_missing_key_or_bad_json_is_named(capsys):
    gh = FakeProjectGh()
    gh.api = lambda *a, **k: {"name": "widgets"}
    assert go(gh) == 1
    assert "owner" in capsys.readouterr().out
    gh.api = lambda *a, **k: (_ for _ in ()).throw(ValueError("bad json"))
    assert go(gh) == 1
    assert "not understood" in capsys.readouterr().out


def test_with_no_scope_line_it_says_so(capsys):
    gh = FakeProjectGh()
    assert go(gh, FakeRun("github.com\n  - Active account: true\n")) == 1
    out = capsys.readouterr().out
    assert "could not read the sign-in's scopes" in out and "GH_TOKEN" in out
    assert gh.calls == []


def test_a_bad_repo_argument_is_refused(capsys):
    gh = FakeProjectGh()
    assert go(gh, argv=["--repo", "not a repo"]) == 1
    assert gh.calls == []


def test_only_an_http_404_marker_means_not_found():
    import subprocess
    from unittest import mock
    failed = subprocess.CompletedProcess([], 1, "", "gh: Not Found (HTTP 404)")
    odd = subprocess.CompletedProcess([], 1, "", "request 14040 timed out")
    cli = board_setup.GhCli()
    with mock.patch("subprocess.run", return_value=failed):
        try:
            cli.api("x")
        except board_setup.GhError as error:
            assert error.not_found
    with mock.patch("subprocess.run", return_value=odd):
        try:
            cli.api("x")
        except board_setup.GhError as error:
            assert not error.not_found


def test_new_project_empties_board_owner_and_project():
    text = ("# a note\nPROGRESS_FILE=x\n# Board\nBOARD_OWNER=example-org\n"
            "BOARD_PROJECT=3\nOTHER=1\n")
    assert np.empty_board_settings(text) == (
        "# a note\nPROGRESS_FILE=x\n# Board\nBOARD_OWNER=\nBOARD_PROJECT=\nOTHER=1\n")


# Final review.

def test_no_by_hand_step_about_built_in_workflows_is_printed(capsys):
    gh = FakeProjectGh()
    go(gh)
    out = capsys.readouterr().out
    assert "Workflows" not in out and "Item closed" not in out and "BOARD_PROJECT=1" in out
    go(gh)
    assert "Workflows" not in capsys.readouterr().out


def test_permissions_are_split_like_setup_for_an_organization(capsys):
    go()
    out = capsys.readouterr().out
    assert ("  Repository permissions: Issues: read and write; Pull requests: read and write; "
            "Contents: read; Actions: read; Metadata: read.") in out
    assert "  Organization permissions (further down the page): Projects: read and write." in out
    assert ("  If there is no Organization permissions section, the organization does not allow "
            "fine-grained tokens yet: an owner allows them at "
            "https://github.com/organizations/example-org/settings/personal-access-tokens.") in out
    assert "  Permissions:" not in out


def test_a_personal_account_gets_no_token_lines_and_no_org_line(capsys):
    """A fine-grained token cannot reach a person's project (issue #407): no token is asked for;
    the board's URL, the Done workflows and the optional classic token are said instead."""
    go(FakeProjectGh(owner_type="User"))
    out = capsys.readouterr().out
    assert "https://github.com/users/example-org/projects/1" in out
    assert "Item closed and Pull request merged are on" in out
    assert "Organization" not in out and "personal-access-tokens" not in out
    assert "permissions" not in out and "gh secret set" not in out


def test_both_commands_use_the_same_permission_lines():
    from setup import github_steps
    assert github_steps.token_permission_lines("demo-org") == \
        board_setup.permission_lines("demo-org", True)


ACCOUNTS = """github.com
  ✓ Logged in to github.com account first (keyring)
  - Active account: {first}
  - Token scopes: 'gist', 'read:org', 'repo'

  ✓ Logged in to github.com account second (keyring)
  - Active account: {second}
  - Token scopes: 'project', 'repo'
"""


def test_only_the_active_accounts_scopes_count():
    assert not board_setup.has_project_scope(ACCOUNTS.format(first="true", second="false"))
    assert board_setup.has_project_scope(ACCOUNTS.format(first="false", second="true"))
    assert board_setup.has_project_scope(SCOPES)       # one account, no "Active account" line
