"""#422: the set-up check as a person runs it (setup-check.yml, the job `person`). The job itself
takes about 40 minutes and runs on release pull requests and nightly; these tests keep its fake
GitHub (factory/tests/person_setup/) and its workflow lines right on every run."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

import board_setup
from setup_fakes import git

ROOT = Path(__file__).resolve().parents[2]
FAKES = ROOT / "factory" / "tests" / "person_setup"
WORKFLOW = ROOT / ".github" / "workflows" / "setup-check.yml"
IN_THE_STARTER = "github.repository == 'ElevexAISystems/factory-starter'"


@pytest.fixture
def github(tmp_path, monkeypatch):
    """The fake GitHub in a folder of its own, its `gh` first on PATH and its ssh for git."""
    home = tmp_path / "github"
    (home / "repos").mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKES / "fake_github.py"}"'
                                ' "$@"\n')
    (bin_dir / "gh").chmod(0o755)
    monkeypatch.setenv("FAKE_GITHUB", str(home))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GIT_SSH_COMMAND", str(FAKES / "ssh"))
    return home


def gh(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=False,
                          input=stdin)


def test_a_new_repository_is_made_empty_and_the_persons_own(github):
    missing = gh("repo", "view", "dev-0422/shop", "--json", "name")
    assert missing.returncode == 1 and "Could not resolve to a Repository" in missing.stderr
    made = gh("repo", "create", "dev-0422/shop", "--private")
    assert made.stdout == "https://github.com/dev-0422/shop\n"
    empty = gh("repo", "view", "dev-0422/shop", "--json", "isEmpty", "-q", ".isEmpty")
    assert empty.stdout == "true\n"
    assert gh("api", "repos/dev-0422/shop", "-q", ".permissions.admin").stdout == "true\n"
    assert gh("api", "repos/dev-0422/shop", "-q", ".owner.type").stdout == "User\n"
    assert gh("api", "user", "-q", ".login").stdout == "dev-0422\n"
    assert gh("api", "user/orgs", "-q", ".[].login").stdout == ""
    assert (github / "repos/dev-0422/shop.git/HEAD").is_file()


def test_git_reaches_the_bare_repositories_through_the_fake_ssh(github, tmp_path):
    gh("repo", "create", "dev-0422/shop", "--private")
    work = tmp_path / "work"
    git(tmp_path, "init", "-q", "-b", "main", str(work))
    git(work, "commit", "-q", "--allow-empty", "-m", "Start")
    git(work, "push", "-q", "git@github.com:dev-0422/shop.git", "main")
    assert gh("repo", "view", "dev-0422/shop", "--json", "isEmpty", "-q", ".isEmpty").stdout == \
        "false\n"
    sha = git(work, "rev-parse", "HEAD").strip()
    runs = json.loads(gh("run", "list", "--repo", "dev-0422/shop", "--workflow",
                         "factory-check.yml", "--commit", sha, "--json",
                         "databaseId,status,conclusion,url").stdout)
    assert [run["conclusion"] for run in runs] == ["success"]
    gh("repo", "clone", "dev-0422/shop", str(tmp_path / "copy"))
    assert git(tmp_path / "copy", "rev-parse", "HEAD").strip() == sha


def test_the_set_up_issue_labels_variables_and_secrets_are_kept(github):
    gh("repo", "create", "dev-0422/shop", "--private")
    assert gh("issue", "create", "--repo", "dev-0422/shop", "--title", "Set up the project",
              "--body", "text").stdout.endswith("/issues/1\n")
    issues = json.loads(gh("issue", "list", "--repo", "dev-0422/shop", "--state", "all", "--json",
                           "number,title", "--limit", "200").stdout)
    assert issues == [{"number": 1, "title": "Set up the project"}]
    done = subprocess.run(["sh", str(ROOT / "factory/scripts/labels.sh")], capture_output=True,
                          text=True, check=False, env={**os.environ, "GH_REPO": "dev-0422/shop"})
    assert done.returncode == 0, done.stderr
    names = {one["name"] for one in json.loads(gh("label", "list", "--repo", "dev-0422/shop",
                                                  "--json", "name").stdout)}
    assert {"ready-for-factory", "spec-approved"} <= names
    assert gh("variable", "get", "X", "--repo", "dev-0422/shop").returncode == 1
    gh("variable", "set", "X", "--body", "yes", "--repo", "dev-0422/shop")
    assert gh("variable", "get", "X", "--repo", "dev-0422/shop").stdout == "yes\n"
    gh("secret", "set", "S", "--repo", "dev-0422/shop", stdin="never-kept")
    assert gh("secret", "list", "--repo", "dev-0422/shop", "--json", "name").stdout == \
        '[{"name": "S"}]\n'
    assert "never-kept" not in (github / "state.json").read_text()


def test_the_set_up_issue_is_assigned_to_the_person(github):
    gh("repo", "create", "dev-0422/shop", "--private")
    gh("issue", "create", "--repo", "dev-0422/shop", "--title", "Set up the project")
    done = gh("issue", "edit", "1", "--repo", "dev-0422/shop", "--add-assignee", "@me")
    assert done.returncode == 0, done.stderr
    issues = json.loads(gh("issue", "list", "--repo", "dev-0422/shop", "--json",
                           "number,assignees").stdout)
    assert issues == [{"number": 1, "assignees": [{"login": "dev-0422"}]}]
    assert gh("issue", "edit", "9", "--repo", "dev-0422/shop", "--add-assignee",
              "@me").returncode == 1


def test_the_board_of_a_personal_account_is_made_with_the_cli(github):
    gh("repo", "create", "dev-0422/shop", "--private")
    gh("repo", "set-default", "dev-0422/shop")
    made = board_setup.set_up(board_setup.GhCli(), "dev-0422/shop")
    assert made["owner"] == "dev-0422" and made["number"] == 1
    state = json.loads((github / "state.json").read_text())
    assert state["board"]["projects"][0]["repos"] == ["dev-0422/shop"]


def test_a_call_it_does_not_serve_fails_and_is_listed(github):
    done = gh("pr", "create")
    assert done.returncode == 1 and "not served" in done.stderr
    assert (github / "not-served.log").read_text() == "gh pr create\n"
    assert "gh pr create" in (github / "calls.log").read_text()


def test_the_fake_ssh_runs_only_gits_own_commands(github):
    done = subprocess.run([str(FAKES / "ssh"), "git@github.com", "rm -rf /"],
                          capture_output=True, text=True, check=False)
    assert done.returncode == 1 and "not served" in done.stderr


def test_the_person_job_runs_as_a_person_on_release_pull_requests_and_nightly():
    workflow = yaml.safe_load(WORKFLOW.read_text())
    gate = workflow["jobs"]["starter"]
    job = workflow["jobs"]["person"]
    assert job["container"] == "ubuntu:24.04"
    # Not on other pull requests, not on a push to main, and not from a fork (its code would run
    # on the runner).
    assert " ".join(gate["if"].split()) == (
        f"{IN_THE_STARTER} && ( "
        "github.event_name == 'schedule' || github.event_name == 'workflow_dispatch' || "
        "(github.event_name == 'pull_request' && "
        "startsWith(github.event.pull_request.title, 'Release ') && "
        "github.event.pull_request.head.repo.full_name == github.repository) )")
    assert job["needs"] == "starter"
    assert job["if"] == "needs.starter.outputs.is-starter == 'true'"
    assert job["strategy"]["matrix"]["kit"] == ["kit-dropped", "kit-kept"]
    # A second run of the same ref stops the one before: two never hold the runners at once.
    assert job["concurrency"] == {
        "group": "${{ github.workflow }}-person-${{ matrix.kit }}-${{ github.ref }}",
        "cancel-in-progress": True}
    assert "workflow_dispatch" in workflow[True]
    runs = " ".join(step.get("run", "") for step in job["steps"])
    # A person: not root, and an environment of their own, with no CI and no GITHUB_ACTIONS.
    assert "runuser -u person -- env -i HOME=/home/person" in runs
    assert "factory/tests/person_setup/run.sh" in runs
    assert "CI=" not in runs and "GITHUB_ACTIONS=" not in runs
    # The logs also when the job runs out of time, which is after answer.py's own limit.
    logs = next(step for step in job["steps"] if step.get("name") == "Set-up's log and screen")
    assert logs["if"] == "failure() || cancelled()"
    assert "5400" in (FAKES / "run.sh").read_text() and job["timeout-minutes"] * 60 > 5400


def test_no_checkout_of_setup_check_leaves_the_token_on_disk():
    workflow = yaml.safe_load(WORKFLOW.read_text())
    for name, job in workflow["jobs"].items():
        for step in job["steps"]:
            if str(step.get("uses", "")).startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] is False, name


def mark(tmp_path: Path, config: str | None) -> str:
    """The job `starter`'s own lines, run on a checkout whose .factory/config.env is `config`."""
    step = next(step for step in yaml.safe_load(WORKFLOW.read_text())["jobs"]["starter"]["steps"]
                if step.get("id") == "mark")
    folder = tmp_path / "checkout"
    (folder / ".factory").mkdir(parents=True, exist_ok=True)
    if config is not None:
        (folder / ".factory" / "config.env").write_text(config)
    output = tmp_path / "output"
    output.write_text("")
    subprocess.run(["bash", "-e", "-c", step["run"]], cwd=folder, check=True, capture_output=True,
                   env={**os.environ, "GITHUB_OUTPUT": str(output)})
    return output.read_text()


@pytest.mark.parametrize("config", ["STEP_RECORD=on\nFACTORY_CHANGELOG_RULE=required\n",
                                    'FACTORY_CHANGELOG_RULE="Required"\n'])
def test_the_starters_mark_runs_the_person_job(tmp_path, config):
    assert mark(tmp_path, config) == "is-starter=true\n"


@pytest.mark.starter_only     # a project's own config.env has the line empty
def test_the_starter_itself_runs_the_person_job(tmp_path):
    assert mark(tmp_path, (ROOT / ".factory" / "config.env").read_text()) == "is-starter=true\n"


@pytest.mark.parametrize("config", [
    # A project: set-up, make new-project and the installer leave the line empty.
    "STEP_RECORD=off\nFACTORY_CHANGELOG_RULE=\n",
    "# FACTORY_CHANGELOG_RULE=required\n",
    "FACTORY_CHANGELOG_RULE=required\nFACTORY_CHANGELOG_RULE=\n",
    "STEP_RECORD=on\n",
    None,
])
def test_a_project_skips_the_person_job(tmp_path, config):
    assert mark(tmp_path, config) == "is-starter=false\n"


def test_an_older_projects_mark_skips_by_the_repository_name(tmp_path):
    """Set-up 1.0.0 to 1.0.9 left FACTORY_CHANGELOG_RULE=required in its projects, and a kept
    history merges this workflow from a release. The mark reads true there, so the gate's first
    condition, the starter's repository name, is what skips it: both must hold, and `person`
    needs the gate (a skipped gate skips it)."""
    older = "STEP_RECORD=off\nFACTORY_CHANGELOG_RULE=required\n"
    assert mark(tmp_path, older) == "is-starter=true\n"
    gate = yaml.safe_load(WORKFLOW.read_text())["jobs"]["starter"]["if"]
    first, rest = " ".join(gate.split()).split(" && ", 1)
    assert first == IN_THE_STARTER
    assert rest.startswith("( ") and rest.endswith(" )")     # the events, grouped


def test_a_project_made_by_set_up_reads_as_a_project(tmp_path):
    """The same edit set-up's reset makes (new_project.project_changelog_rule)."""
    import new_project
    text = new_project.project_changelog_rule((ROOT / ".factory" / "config.env").read_text())
    assert mark(tmp_path, text) == "is-starter=false\n"


def test_the_driver_refuses_ci_and_a_real_gh():
    text = (FAKES / "run.sh").read_text()
    assert 'if [ -n "${CI+set}" ] || [ -n "${GITHUB_ACTIONS+set}" ]; then' in text
    assert "is a real gh; this check replaces it" in text
    # Through the first make check, the first push, and the stamp of a second push.
    assert "./factory-setup --new $name" in text and "full check not run" in text
    done = subprocess.run(["sh", str(FAKES / "run.sh"), "/nonexistent"], capture_output=True,
                          text=True, check=False, env={**os.environ, "CI": "1"})
    assert done.returncode == 1 and "CI or GITHUB_ACTIONS is set" in done.stderr


def answered(tmp_path, script: str, *options: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(FAKES / "answer.py"), *options,
                           str(tmp_path / "screen"), "30", "sh", "-c", script],
                          capture_output=True, text=True, check=False)


SUDO_AND_KIT = ('printf "progress 1%%"; sleep 2; '
                'printf "\\nInstall these with sudo? [y/n, Enter = n] "; read a; '
                'printf "  Will you deploy this app to a server you run? (the Docker, deploy and '
                'monitori\\nng files) [y/n, Enter = n] "; read k; '
                'printf "  Number [1-3, Enter = 1]: "; read b; '
                'printf "  Create dev/x as a private repository? [y/n, Enter = y] "; read c; '
                'echo "a=$a k=[$k] b=[$b] c=[$c]"; exit 4')


def test_the_answers_are_y_to_sudo_and_the_default_to_the_rest(tmp_path):
    """A person who presses Enter, but says y to sudo (an empty machine needs its packages);
    a progress line gets nothing; the production kit question is asked over two lines."""
    done = answered(tmp_path, SUDO_AND_KIT)
    assert done.returncode == 4, done.stdout
    assert "a=y k=[] b=[] c=[]" in done.stdout
    assert (tmp_path / "screen").read_text().count("[answer.py answers:") == 4


def test_the_kit_kept_run_says_y_to_the_kit(tmp_path):
    done = answered(tmp_path, SUDO_AND_KIT, "--keep-kit")
    assert "a=y k=[y] b=[] c=[]" in done.stdout


def test_a_known_phrase_earlier_on_the_screen_does_not_answer_a_new_question(tmp_path):
    """Only the question at the end of the screen counts, not a known phrase printed before."""
    script = ('printf "Install these with sudo? was asked before.\\nsome output\\n'
              'Wipe the disk? [y/n, Enter = n] "; read a; exit 0')
    done = answered(tmp_path, script)
    assert done.returncode == 126


def test_a_y_n_question_it_does_not_know_stops_the_run(tmp_path):
    """A new yes/no question is looked at by a person before the job answers it."""
    done = answered(tmp_path, 'printf "Delete everything? [y/n, Enter = y] "; read a; exit 0')
    assert done.returncode == 126
    assert "a yes/no question answer.py does not know" in done.stdout


def test_the_answers_stop_a_run_past_its_time(tmp_path):
    done = subprocess.run([sys.executable, str(FAKES / "answer.py"), str(tmp_path / "screen"), "1",
                           "sleep", "30"], capture_output=True, text=True, check=False)
    assert done.returncode == 124
