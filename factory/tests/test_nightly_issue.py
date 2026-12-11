"""#441: a failed nightly run of setup-check (`linux` or `person`) opens one starter issue. The
job `nightly-issue` runs only on the schedule or by hand, only in the starter (the test the job
`person` uses), on GitHub's own machine, with `issues: write` as its only write right, and with
no checkout. Its step runs here with a fake `gh`."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "setup-check.yml"
TITLE = "The nightly set-up check failed"


def _workflow():
    return yaml.safe_load(WORKFLOW.read_text())


def _job():
    return _workflow()["jobs"]["nightly-issue"]


def test_the_job_runs_only_after_a_failed_scheduled_or_manual_run_in_the_starter():
    job = _job()
    assert job["needs"] == ["starter", "linux", "person"]
    assert " ".join(job["if"].split()) == (
        "always() && "
        "github.repository == 'ElevexAISystems/factory-starter' && "
        "needs.starter.outputs.is-starter == 'true' && "
        "(github.event_name == 'schedule' || github.event_name == 'workflow_dispatch') && "
        "(needs.linux.result == 'failure' || needs.linux.result == 'cancelled' || "
        "needs.person.result == 'failure' || needs.person.result == 'cancelled')")
    # The same test the job `person` reads: the job `starter`'s mark.
    assert _workflow()["jobs"]["person"]["if"] == "needs.starter.outputs.is-starter == 'true'"


def test_the_job_alone_writes_and_only_issues():
    workflow = _workflow()
    assert workflow["permissions"] == {"contents": "read"}
    assert _job()["permissions"] == {"issues": "write", "actions": "read"}
    for name, job in workflow["jobs"].items():
        if name != "nightly-issue":
            assert "permissions" not in job, name


def test_the_job_runs_on_githubs_machine_with_no_code_of_the_repository():
    job = _job()
    assert job["runs-on"] == "ubuntu-24.04"
    assert "container" not in job
    assert all("uses" not in step for step in job["steps"])      # no checkout, no action
    # Two runs at once must not both create the issue.
    assert job["concurrency"] == {"group": "${{ github.workflow }}-nightly-issue",
                                  "cancel-in-progress": False}


def test_every_value_reaches_the_step_through_env():
    for step in _job()["steps"]:
        assert "${{" not in step["run"], step.get("name")
    env = _job()["steps"][0]["env"]
    assert env["GITHUB_TOKEN"] == "${{ github.token }}"
    assert env["LINUX_RESULT"] == "${{ needs.linux.result }}"
    assert env["PERSON_RESULT"] == "${{ needs.person.result }}"


FAKE_GH = '''
import os, sys
args = sys.argv[1:]
with open(os.environ["GH_LOG"], "a") as log:
    log.write(" ".join(args) + "\\n")
if args[:2] == ["issue", "list"]:
    sys.stdout.write(os.environ.get("OPEN_ISSUES", ""))
elif args[0] == "api":
    if os.environ.get("API_FAILS"):
        sys.exit(1)
    if os.environ.get("API_JSON"):          # the real jq on the API's answer, as gh --jq does
        import subprocess
        jq = args[args.index("--jq") + 1]
        sys.stdout.write(subprocess.run(["jq", "-r", jq], input=os.environ["API_JSON"],
                                        capture_output=True, text=True, check=True).stdout)
    else:
        sys.stdout.write(os.environ.get("FAILED_JOBS", ""))
elif args[:2] in (["issue", "create"], ["issue", "comment"]):
    body = args[args.index("--body-file") + 1]
    with open(os.environ["GH_BODY"], "w") as out:
        out.write(open(body).read())
'''


def run_step(tmp_path: Path, open_issues: str = "", failed_jobs: str = "",
             linux: str = "success", person: str = "failure", api_fails: str = "",
             api_json: str = ""):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "fake_gh.py").write_text(FAKE_GH)
    gh = bin_dir / "gh"
    gh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{bin_dir / "fake_gh.py"}" "$@"\n')
    gh.chmod(0o755)
    step = _job()["steps"][0]
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path),
           "GH_LOG": str(tmp_path / "calls.log"), "GH_BODY": str(tmp_path / "body.md"),
           "OPEN_ISSUES": open_issues, "FAILED_JOBS": failed_jobs, "API_FAILS": api_fails,
           "API_JSON": api_json,
           "GITHUB_TOKEN": "t", "REPO": "owner/starter",
           "RUN_URL": "https://github.com/owner/starter/actions/runs/7", "RUN_ID": "7",
           "RUN_ATTEMPT": "1", "EVENT": "schedule",
           "LINUX_RESULT": linux, "PERSON_RESULT": person}
    done = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=tmp_path, env=env,
                          capture_output=True, text=True, check=False)
    log = tmp_path / "calls.log"
    calls = log.read_text().splitlines() if log.exists() else []
    body = (tmp_path / "body.md").read_text() if (tmp_path / "body.md").exists() else ""
    return done, calls, body


def test_no_open_issue_opens_one_that_links_the_run_and_names_the_failed_jobs(tmp_path):
    failed = "- A person's set-up, kit-kept: failure (step: Set-up as the person)\n"
    done, calls, body = run_step(tmp_path, failed_jobs=failed)
    assert done.returncode == 0, done.stderr
    made = [c for c in calls if c.startswith("issue create")]
    assert len(made) == 1 and not any(c.startswith("issue comment") for c in calls)
    assert f"--title {TITLE}" in made[0] and "-R owner/starter" in made[0]
    assert "https://github.com/owner/starter/actions/runs/7" in body
    assert "person: failure" in body and "linux: success" in body
    assert "kit-kept: failure (step: Set-up as the person)" in body
    assert any(c.startswith("api ") and "repos/owner/starter/actions/runs/7/attempts/1/jobs" in c
               for c in calls)


def test_an_open_issue_of_the_same_title_gets_a_comment_and_no_second_issue(tmp_path):
    done, calls, body = run_step(tmp_path, linux="failure", person="success",
                                 open_issues=f"12\tSomething else\n58\t{TITLE}\n")
    assert done.returncode == 0, done.stderr
    assert not any(c.startswith("issue create") for c in calls)
    assert [c.split(" -R")[0] for c in calls if c.startswith("issue comment")] == [
        "issue comment 58"]
    assert "linux: failure" in body and "actions/runs/7" in body


@pytest.mark.parametrize("other", [f"{TITLE} again", f"Re: {TITLE}", TITLE.lower()])
def test_only_the_exact_title_counts_as_the_open_issue(tmp_path, other):
    done, calls, _ = run_step(tmp_path, open_issues=f"9\t{other}\n")
    assert done.returncode == 0, done.stderr
    assert sum(c.startswith("issue create") for c in calls) == 1
    assert not any(c.startswith("issue comment") for c in calls)


def test_a_failed_list_of_the_jobs_still_opens_the_issue(tmp_path):
    done, calls, body = run_step(tmp_path, api_fails="yes")
    assert done.returncode == 0, done.stderr
    assert sum(c.startswith("issue create") for c in calls) == 1
    assert "person: failure" in body and "could not list" in body


def test_a_failed_issue_list_fails_the_job_rather_than_open_a_second_issue(tmp_path):
    """Without the list it cannot know that no issue is open: it stops red, and creates nothing."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text('#!/bin/sh\necho "$*" >> "$GH_LOG"\n'
                  'case "$1 $2" in "issue list") exit 1;; esac\nexit 0\n')
    gh.chmod(0o755)
    step = _job()["steps"][0]
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path),
           "GH_LOG": str(tmp_path / "calls.log"), "GITHUB_TOKEN": "t", "REPO": "o/s",
           "RUN_URL": "u", "RUN_ID": "7", "RUN_ATTEMPT": "1", "EVENT": "schedule",
           "LINUX_RESULT": "failure", "PERSON_RESULT": "success"}
    done = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=tmp_path, env=env,
                          capture_output=True, text=True, check=False)
    calls = (tmp_path / "calls.log").read_text()
    assert done.returncode != 0 and "issue create" not in calls


def test_the_release_guide_says_it():
    guide = " ".join((ROOT / "docs" / "guides" / "releasing.md").read_text().split())
    for words in ("`nightly-issue`", f"`{TITLE}`", "links the run", "adds a comment",
                  "never on a pull request or in a fork", "`ubuntu-24.04`, never `CI_RUNNER`",
                  "issue #441"):
        assert words in guide, words


@pytest.mark.skipif(shutil.which("jq") is None, reason="needs jq, as gh --jq has")
def test_every_job_and_step_name_is_a_code_span_that_can_mention_no_one(tmp_path):
    answer = {"jobs": [
        {"name": "x @someone", "conclusion": "failure",
         "steps": [{"name": "Set-up `@team` here", "conclusion": "failure"},
                   {"name": "fine @other", "conclusion": "success"}]},
        {"name": "Linux", "conclusion": "success", "steps": []},
        {"name": "nightly-issue", "conclusion": None, "steps": []}]}
    done, _, body = run_step(tmp_path, api_json=json.dumps(answer))
    assert done.returncode == 0, done.stderr
    assert "- `x @someone`: failure (step: `Set-up @team here`)" in body
    assert "@other" not in body and "Linux`" not in body
