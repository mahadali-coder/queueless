"""The workflow that moves the cards and posts the comments (step P2-S51). Read from the YAML."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / ".github" / "workflows" / "board.yml"
TEXT = PATH.read_text(encoding="utf-8") if PATH.exists() else ""
WORKFLOW = yaml.safe_load(TEXT) if TEXT else {}
TRIGGERS = WORKFLOW.get(True, {})            # PyYAML reads the key `on` as True
JOB = (WORKFLOW.get("jobs") or {}).get("board", {})
STEPS = JOB.get("steps", [])
HANDLE = [step for step in STEPS if "board.py handle" in step.get("run", "")]
NOT_SET_UP = "board: not set up (see docs/guides/issues-and-board.md)"


def test_the_file_exists_with_one_job():
    assert PATH.exists()
    assert list(WORKFLOW["jobs"]) == ["board"]


def test_it_runs_only_on_issues_pull_request_target_and_the_gates_or_starts_workflow_run():
    assert set(TRIGGERS) == {"issues", "pull_request_target", "workflow_run"}
    # A closed issue goes to Done and a reopened one back to work (issue #320).
    assert TRIGGERS["issues"] == {"types": ["opened", "labeled", "closed", "reopened"]}
    assert TRIGGERS["pull_request_target"] == {"types": [
        "opened", "reopened", "ready_for_review", "converted_to_draft", "synchronize", "closed"]}
    # `start` (step P2-S56): a push of a branch other than main; the card goes to In progress.
    assert TRIGGERS["workflow_run"] == {"workflows": ["factory-check", "start"],
                                        "types": ["completed"]}


def test_the_only_checkout_is_main_without_credentials():
    checkouts = [step for step in STEPS if "actions/checkout" in step.get("uses", "")]
    assert len(checkouts) == 1
    with_ = checkouts[0]["with"]
    assert with_["ref"] == "${{ github.event.repository.default_branch }}"
    assert with_["persist-credentials"] is False
    assert with_["path"] == "gate"


def test_no_step_names_the_pull_requests_head():
    for word in ("head.sha", "head.ref", "head_ref", "head_sha", "refs/pull", "/merge",
                 "merge_commit", "head.repo"):
        assert word not in TEXT, word
    assert not re.search(r"\bgit\s+(fetch|checkout|clone|pull)\b", TEXT)


def test_no_step_installs_or_runs_a_package_manager():
    for word in ("pnpm", "npm", "pip", "yarn", "make ", "uv sync", "uv pip", "apt-get install -y"
                 " nodejs"):
        assert word not in TEXT, word
    runs = [step["run"] for step in STEPS if "uv run" in step.get("run", "")]
    assert len(runs) == 1
    assert "uv run --frozen --project gate/factory python gate/factory/scripts/board.py" in runs[0]
    assert "working-directory" not in "".join(str(step) for step in HANDLE if "work" in str(step))


HAS_TOKEN = "${{ secrets.BOARD_TOKEN != '' }}"


def test_the_token_is_only_in_the_handle_step():
    holders = [step for step in STEPS if "BOARD_TOKEN" in str(step.get("env", ""))]
    assert holders == HANDLE and len(HANDLE) == 1
    assert HANDLE[0]["env"]["BOARD_TOKEN"] == "${{ secrets.BOARD_TOKEN }}"
    # The job knows only whether the secret is set, never its value.
    assert JOB["env"] == {"HAS_TOKEN": HAS_TOKEN}
    assert TEXT.count("secrets.") == 2
    assert "secrets" not in str(WORKFLOW.get("env", ""))
    for step in STEPS:
        if step not in HANDLE:
            assert "secrets" not in str(step)


def test_without_the_token_the_job_says_not_set_up_and_installs_nothing():
    (quiet,) = [step for step in STEPS if NOT_SET_UP in step.get("run", "")]
    assert quiet["if"] == "env.HAS_TOKEN != 'true'"
    assert quiet["run"].strip() == f'echo "{NOT_SET_UP}"'
    for step in STEPS:
        if step is not quiet:
            assert step["if"] == "env.HAS_TOKEN == 'true'", step["name"]


def test_permissions_are_minimal():
    assert WORKFLOW["permissions"] == {"contents": "read"}
    assert "permissions" not in JOB
    assert "write" not in TEXT.split("jobs:")[0]


def test_the_uv_install_says_it_matches_the_mutation_workflow():
    assert "mutation.yml" in TEXT


def test_every_action_is_pinned_to_a_commit():
    uses = re.findall(r"uses:\s*(\S+)", TEXT)
    assert uses
    for action in uses:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action), action


def test_it_runs_on_the_repository_machine_in_the_pinned_container():
    assert JOB["runs-on"] == "${{ vars.CI_RUNNER || 'ubuntu-24.04' }}"
    assert JOB["container"] == "ubuntu:24.04"


def test_events_are_queued_per_issue_or_pull_request_and_never_dropped():
    group = WORKFLOW["concurrency"]["group"]
    assert WORKFLOW["concurrency"]["cancel-in-progress"] is False
    assert "github.event.issue.number" in group
    assert "github.event.pull_request.number" in group
    # a gate run: its first pull request, or else its branch
    assert "github.event.workflow_run.pull_requests[0].number" in group
    assert "github.event.workflow_run.head_branch" in group
    assert group.index("pull_request.number") < group.index("workflow_run.head_branch")
    # a branch named `12` must not share the group of issue or pull request 12
    assert group == ("board-${{ github.event.issue.number || github.event.pull_request.number"
                     " || github.event.workflow_run.pull_requests[0].number"
                     " || format('branch-{0}', github.event.workflow_run.head_branch) }}")


def test_without_set_up_the_script_decides_and_the_workflow_does_not_repeat_it():
    # Without the token the job prints the line itself (it is cheaper). Without the project
    # number board.py prints it and exits 0 (tested in test_board.py). No failure is hidden.
    assert TEXT.count(NOT_SET_UP) == 1
    assert "|| true" not in TEXT and "continue-on-error" not in TEXT
    assert "exit 0" not in TEXT
    assert len(HANDLE) == 1 and HANDLE[0]["if"] == "env.HAS_TOKEN == 'true'"


def test_the_settings_come_from_main_and_the_event_file_is_passed_on():
    run = HANDLE[0]["run"]
    assert '--event "$GITHUB_EVENT_PATH"' in run
    assert "gate/.factory/config.env" in run
    assert "BOARD_PROJECT" in run and "BOARD_OWNER" in run


def test_it_is_not_a_required_check():
    guide = (ROOT / "docs" / "guides" / "the-gate.md").read_text(encoding="utf-8")
    script = (ROOT / "factory" / "scripts" / "protect-main.sh").read_text(encoding="utf-8")
    name = WORKFLOW["name"]
    assert name == "board"
    for text in (guide, script):
        assert "board.yml" not in text
        assert not re.search(r"contexts.*\bboard\b", text)
    assert "required_status_checks" not in TEXT


# Issue #31: the token can live in a GitHub environment that only the default branch may use.
# The job names the environment the owner sets in the repository variable BOARD_ENVIRONMENT
# (`board` in the guide); empty, the job has no environment and reads the repository secret.
ENVIRONMENT = "${{ vars.BOARD_ENVIRONMENT }}"


def test_the_job_names_the_environment_of_the_variable():
    assert JOB["environment"] == ENVIRONMENT
    assert f"environment: {ENVIRONMENT}" in TEXT


def test_the_guide_explains_the_environment_and_when_the_limit_stays():
    guide = (ROOT / "docs" / "guides" / "issues-and-board.md").read_text(encoding="utf-8")
    for words in ("gh variable set BOARD_ENVIRONMENT", "gh secret set BOARD_TOKEN --env board",
                  "deployment branch", "GitHub Free", "private"):
        assert words in guide, words
    # On GitHub Free a private repository has no environment secrets: the limit line stays.
    assert "Limit, not fixed here" in guide
