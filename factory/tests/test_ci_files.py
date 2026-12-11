import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

import check

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "factory-check.yml"
# The gate workflow reads issues and pull requests so the facts step can ask which issue a
# pull request names (step P2-S49). Still read only.
READ_FOR_THE_FACTS = {"contents": "read", "issues": "read", "pull-requests": "read"}
SCRIPT = ROOT / "factory" / "scripts" / "protect-main.sh"


def test_the_workflow_can_only_read():
    workflow = yaml.safe_load(WORKFLOW.read_text())
    assert workflow["permissions"] == READ_FOR_THE_FACTS
    assert "factory-check" in workflow["jobs"]["check"]["name"]


def test_every_action_is_pinned_to_a_commit():
    uses = re.findall(r"uses:\s*(\S+)", WORKFLOW.read_text())
    assert uses
    for action in uses:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action), action


def test_a_pull_request_is_judged_by_the_gate_from_main():
    text = WORKFLOW.read_text()
    steps = yaml.safe_load(text)["jobs"]["check"]["steps"]
    gate = next(step for step in steps if step.get("with", {}).get("path") == "gate")
    assert "default_branch" in gate["with"]["ref"]
    run = next(step for step in steps if "check.sh" in step.get("run", ""))
    assert run["working-directory"] == "work"
    assert "../gate/factory/scripts/check.sh --full" in run["run"]
    assert "work/factory/scripts/check.sh" not in text


def test_protect_main_fails_clearly_when_github_refuses(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "gh"
    fake.write_text("#!/bin/sh\necho 'Upgrade to GitHub Pro or make this repository public' >&2\n"
                    "exit 1\n")
    fake.chmod(0o755)
    done = subprocess.run(["/bin/sh", str(SCRIPT)], env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
                          capture_output=True, text=True, check=False)
    assert done.returncode == 1
    assert "not protected" in done.stderr


def test_protect_main_asks_for_the_check_and_includes_administrators(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    seen = tmp_path / "body.json"
    fake = bin_dir / "gh"
    fake.write_text(f'#!/bin/sh\ncat > "{seen}"\n')
    fake.chmod(0o755)
    done = subprocess.run(["/bin/sh", str(SCRIPT)], env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0
    body = yaml.safe_load(seen.read_text())
    assert body["required_status_checks"]["contexts"] == ["factory-check"]
    assert body["enforce_admins"] is True
    assert body["required_pull_request_reviews"]["require_code_owner_reviews"] is True


def test_the_checkouts_leave_no_token_for_the_change_to_read():
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["check"]["steps"]
    checkouts = [step for step in steps if "actions/checkout" in step.get("uses", "")]
    assert len(checkouts) == 2
    for step in checkouts:
        assert step["with"]["persist-credentials"] is False


def _workflow_steps(text=None):
    return yaml.safe_load(text or WORKFLOW.read_text())["jobs"]["check"]["steps"]


def _is_checkout(step):
    return "actions/checkout" in step.get("uses", "")


def _gate_index(steps):
    """The gate step: the first step that runs check.sh. The complete stage follows it."""
    return next(i for i, step in enumerate(steps) if "check.sh" in step.get("run", ""))


def _steps_before_the_gate(steps=None):
    """The steps after the first checkout and before the step that runs the gate."""
    steps = steps or _workflow_steps()
    checkouts = [i for i, step in enumerate(steps) if _is_checkout(step)]
    assert len(checkouts) == 2 and max(checkouts) < _gate_index(steps)
    return steps[min(checkouts) + 1:_gate_index(steps)]


# The one step in the top folder that is allowed. Its text is the only place where a `*` may be.
TRUST = "git config --global --add safe.directory '*'"
# The gate step, line by line. It runs in the folder of the change and starts the gate's code.
GATE_LINES = [
    'if [ "$EVENT" = "pull_request" ]; then',
    '  base="origin/$BASE_REF"',
    'elif [ -n "$BEFORE" ] && git cat-file -e "$BEFORE^{commit}" 2>/dev/null; then',
    '  base="$BEFORE"',
    "else",
    '  base=""',
    "fi",
    'echo "base: ${base:-whole history}"',
    # The complete stage below reads the same base.
    'echo "GATE_BASE=$base" >> "$GITHUB_ENV"',
    # Only a gate that knows --stage gets it (step P7-S14): main may be older than this file.
    'if grep -q -- "--stage" ../gate/factory/scripts/check.py; then',
    '  ../gate/factory/scripts/check.sh --full --stage changed --base "$base"',
    "else",
    '  echo "the gate on main has no stages yet"',
    '  ../gate/factory/scripts/check.sh --full --base "$base"',
    "fi",
]
# The complete stage (step P7-S14): every part plus the global commands that are set. The gate
# itself says when it is not run (COMPLETE_STAGE=nightly on a pull request, or no GATE_PARTS).
COMPLETE_LINES = [
    'if grep -q -- "--stage" ../gate/factory/scripts/check.py; then',
    '  ../gate/factory/scripts/check.sh --full --stage complete --base "$GATE_BASE"',
    "else",
    '  echo "the gate on main has no stages yet"',
    "fi",
]
COMPLETE_KEYS = {"name", "working-directory", "env", "run"}
COMPLETE_ENV = {"EVENT": "${{ github.event_name }}"}
GATE_KEYS = {"name", "working-directory", "env", "run"}
GATE_ENV = {"EVENT": "${{ github.event_name }}", "BASE_REF": "${{ github.base_ref }}",
            "BEFORE": "${{ github.event.before }}"}
# The facts step (step P2-S49): main's board.py, run in the gate's folder with the job's own
# read token, writes which issue the pull request names. It never touches the change. Only this
# step may hold a token, an `if` or an `env` before the gate.
FACTS_LINES = [
    'export PATH="$HOME/.local/bin:$PATH"',
    # main before plan 2f has no board.py, and its check.py no issue_link either.
    "if [ ! -f factory/scripts/board.py ]; then",
    '  echo "issue facts: main has no board.py yet"',
    "  exit 0",
    "fi",
    "uv run --frozen --project factory python factory/scripts/board.py facts"
    ' --event "$GITHUB_EVENT_PATH" --out "$RUNNER_TEMP/issue-facts.json"',
]
# An API error does not stop the job here: issue_link then says the facts file was not made.
FACTS_KEYS = {"name", "if", "continue-on-error", "working-directory", "env", "run"}
FACTS_ENV = {"GH_TOKEN": "${{ github.token }}"}
FACTS_IF = "github.event_name == 'pull_request'"
BEFORE_GATE_KEYS = {"name", "uses", "with", "run", "working-directory"}
REFUSED_IN_RUN = ("work", "..", "*", "?", "${{", "GITHUB_WORKSPACE")
# The steps after the gate: the complete stage (step P7-S14), then the two steps of step P4-S4a,
# and nothing else. Both run when the gate failed.
# The first cleans the change folder's event log with the gate's own copy of the script and
# writes the result to the runner's temporary folder; it ends well whatever happens. The second
# uploads only that file as the artifact `factory-events`, kept 90 days; a failed upload does
# not fail the job either. A re-run of the job replaces the first attempt's artifact
# (step P4-S4b): without `overwrite`, the upload refuses the same name and the re-run's events
# are lost.
EVENTS_FILE = "factory-events.jsonl"
CLEAN_LINES = [
    f'rm -f "$RUNNER_TEMP/{EVENTS_FILE}"',
    'export PATH="$HOME/.local/bin:$PATH"',
    "uv run --frozen --project ../gate/factory python ../gate/factory/scripts/logs_archive.py"
    f' --ci-out "$RUNNER_TEMP/{EVENTS_FILE}" --root . \\',
    '  || echo "logs-ci: the events of this run were not kept."',
]
CLEAN_KEYS = {"name", "if", "working-directory", "run"}
UPLOAD_KEYS = {"name", "if", "continue-on-error", "uses", "with"}
UPLOAD_WITH = {"name": "factory-events", "path": "${{ runner.temp }}/" + EVENTS_FILE,
               "retention-days": 90, "if-no-files-found": "ignore", "overwrite": True}
UPLOAD_ACTION = re.compile(r"actions/upload-artifact@[0-9a-f]{40}")
# Issue #33: when the gate failed, its whole output (check.py writes it in CI) is kept as the
# artifact `gate-output` for a short time. A failed upload does not fail the job.
OUTPUT_KEYS = {"name", "if", "continue-on-error", "uses", "with"}
OUTPUT_WITH = {"name": "gate-output", "path": "${{ runner.temp }}/gate-output.txt",
               "retention-days": 7, "if-no-files-found": "ignore", "overwrite": True}


def _problems_after_the_gate(steps):
    """The steps after the gate must be exactly the complete stage, the clean, upload and
    gate-output steps."""
    after = steps[_gate_index(steps) + 1:]
    if len(after) != 4:
        return [f"{len(after)} steps after the gate, not the complete stage, the clean, upload "
                "and output steps"]
    found = []
    stage, clean, upload, output = after
    if (set(stage) != COMPLETE_KEYS or stage["working-directory"] != "work"
            or stage["env"] != COMPLETE_ENV or stage["run"].splitlines() != COMPLETE_LINES):
        found.append("the complete stage step is not the pinned one")
    if (set(output) != OUTPUT_KEYS or output["if"] != "failure()"
            or output["continue-on-error"] is not True
            or not UPLOAD_ACTION.fullmatch(output["uses"]) or output["with"] != OUTPUT_WITH):
        found.append("the gate-output step is not the pinned one")
    if (set(clean) != CLEAN_KEYS or clean["if"] != "always()"
            or clean["working-directory"] != "work" or clean["run"].splitlines() != CLEAN_LINES):
        found.append("the clean step is not the pinned one")
    if (set(upload) != UPLOAD_KEYS or upload["if"] != "always()"
            or upload["continue-on-error"] is not True
            or not UPLOAD_ACTION.fullmatch(upload["uses"]) or upload["with"] != UPLOAD_WITH):
        found.append("the upload step is not the pinned one")
    return found


# The caches of issue #402, between the checkouts and the gate: the pinned restore and save
# actions, which read and write only folders of the home folder, and the step that reads the
# Playwright version from the gate's lock file. Anything else about them is refused.
CACHE_STEP_KEYS = {"name", "id", "if", "continue-on-error", "uses", "with"}
# Every line of a cache's `path`, each a folder of the home folder (one excluded with `!`):
# nothing of the checkouts, so a restore cannot replace the gate's own code before it runs.
CACHE_PATHS = {"~/.local/bin", "~/.local/share/uv/python", "~/.local/share/pnpm",
               "!~/.local/share/pnpm/store", "~/.cache/uv", "~/.local/share/pnpm/store",
               "~/.cache/ms-playwright"}
PLAYWRIGHT_LINES = [
    "version=$(grep -m 1 -E '^  playwright-core@[0-9.]+:' frontend/pnpm-lock.yaml 2>/dev/null"
    " | cut -d @ -f 2 | tr -d ':' || true)",
    'echo "version=${version:-none}" >> "$GITHUB_OUTPUT"']


def _is_cache_step(step):
    """Is this one of the pinned cache steps (or the version read), and nothing more?"""
    if step.get("id") == "playwright":
        return (set(step) == {"name", "id", "if", "continue-on-error", "working-directory", "run"}
                and step["working-directory"] == "gate" and step["continue-on-error"] is True
                and step["run"].splitlines() == PLAYWRIGHT_LINES)
    uses = step.get("uses", "")
    if not re.fullmatch(r"actions/cache/(restore|save)@55cc8345863c7cc4c66a329aec7e433d2d1c52a9",
                        uses):
        return False
    given = step.get("with", {})
    return (set(step) <= CACHE_STEP_KEYS and step.get("continue-on-error") is True
            and set(given) == {"path", "key"}
            and bool(given["path"].split()) and set(given["path"].split()) <= CACHE_PATHS
            and "work" not in json.dumps(given) and ".." not in json.dumps(given))


def _problems(steps):
    """What lets the change run before the gate, in every step after the first checkout.

    A command that runs in the change's folder runs the change's own code (a package
    script, a .pnpmfile.cjs), as root, with the gate's folder next to it. The same for a
    shell, an environment value or a path that reaches the folder.
    """
    found = []
    for step in _steps_before_the_gate(steps):
        name = step.get("name")
        run = step.get("run", "")
        if "board.py" in run:
            if (set(step) != FACTS_KEYS or step["working-directory"] != "gate"
                    or step["env"] != FACTS_ENV or step["if"] != FACTS_IF
                    or step["continue-on-error"] is not True
                    or run.splitlines() != FACTS_LINES):
                found.append(f"{name}: the facts step is not the pinned one")
            continue
        if _is_cache_step(step):
            continue
        if set(step) - BEFORE_GATE_KEYS:
            found.append(f"{name}: keys {sorted(set(step) - BEFORE_GATE_KEYS)}")
        if "uses" in step and not _is_checkout(step):
            found.append(f"{name}: uses {step['uses']}")
        if step.get("working-directory") not in (None, "gate"):
            found.append(f"{name}: working-directory {step['working-directory']}")
        if step.get("working-directory") is None and "uses" not in step and run != TRUST:
            found.append(f"{name}: a step in the top folder may only be the git setting")
        if run != TRUST:
            found += [f"{name}: run holds {word!r}" for word in REFUSED_IN_RUN if word in run]
    gate = steps[_gate_index(steps)]
    if (set(gate) != GATE_KEYS or gate["working-directory"] != "work"
            or gate["env"] != GATE_ENV or gate["run"].splitlines() != GATE_LINES):
        found.append("the gate step is not the pinned one")
    return found + _problems_after_the_gate(steps)


# What stands above the steps. A `defaults` or an `env` of the job or of the workflow holds for
# every step, the pinned ones too, and a second job is read by none of the checks above. So
# the keys of both levels are pinned, and the values that reach a step.
# PyYAML reads the key `on` as the truth value True.
WORKFLOW_KEYS = {"name", True, "permissions", "env", "jobs"}
WORKFLOW_ENV = {"CI": "1"}
JOB_KEYS = {"name", "runs-on", "container", "env", "steps"}
# One id for both stages of one job, so the weekly report counts them as one gate run.
JOB_ENV = {"FACTORY_GATE_RUN": "${{ github.run_id }}-${{ github.run_attempt }}",
           # The opt-in of the gate-output artifact (issue #33): this workflow uploads it.
           "FACTORY_GATE_OUTPUT": "yes"}
# The machine is a setting of the repository (a variable only an administrator can set), with
# GitHub's own machine when it is empty. The container, which is what the steps see, is fixed.
JOB_RUNS_ON, JOB_CONTAINER = "${{ vars.CI_RUNNER || 'ubuntu-24.04' }}", "ubuntu:24.04"


def _workflow(text=None):
    return yaml.safe_load(text or WORKFLOW.read_text())


def _problems_above_the_steps(workflow):
    """What a key of the workflow or of the job would change for every step at once."""
    found = []
    if set(workflow) != WORKFLOW_KEYS:
        found.append(f"the workflow has other keys: {sorted(map(str, set(workflow)))}")
    if workflow.get("env") != WORKFLOW_ENV:
        found.append(f"the env of the workflow is {workflow.get('env')}")
    jobs = workflow.get("jobs", {})
    if list(jobs) != ["check"]:
        found.append(f"the jobs are {list(jobs)}, not the one job `check`")
    job = jobs.get("check", {})
    if set(job) != JOB_KEYS:
        found.append(f"the job has other keys: {sorted(set(job))}")
    if job.get("env") != JOB_ENV:
        found.append(f"the env of the job is {job.get('env')}")
    if job.get("runs-on") != JOB_RUNS_ON or job.get("container") != JOB_CONTAINER:
        found.append("the job does not run in the pinned container")
    return found


def test_no_step_reaches_the_change_before_the_gate_runs():
    between = _steps_before_the_gate()
    assert between
    assert _problems(_workflow_steps()) == []
    assert _problems_above_the_steps(_workflow()) == []


def _plant_between(steps):
    steps.insert(2, {"name": "x", "run": "cd work && pnpm --dir frontend install"})


def _browser_packages(steps):
    """The step before the gate that installs the browser's system packages."""
    return next(step for step in steps if "playwright install-deps" in step.get("run", ""))


def _plant_cd_up(steps):
    _browser_packages(steps)["run"] += "\n(cd ../wor? && pnpm install)"


def _plant_shell(steps):
    _browser_packages(steps)["shell"] = "bash ../work/x.sh {0}"


def _plant_npm_in_gate(steps):
    gate = steps[_gate_index(steps)]
    gate["run"] = "npm ci --prefix frontend\n" + gate["run"]


def _plant_env(steps):
    _browser_packages(steps)["env"] = {"X": "${{ github.head_ref }}"}


def _plant_cache_from_the_change(steps):
    next(step for step in steps if step.get("id") == "cache-uv")["with"]["key"] += \
        "-${{ hashFiles('work/factory/uv.lock') }}"


def _plant_cache_other_action(steps):
    next(step for step in steps if step.get("id") == "cache-uv")["uses"] = \
        "someone/cache@" + "0" * 40


def _plant_cache_gate_path(steps):
    next(step for step in steps if step.get("id") == "cache-tools")["with"]["path"] += \
        "\n${{ github.workspace }}/gate/factory"


def _plant_cache_gate_folder(steps):
    next(step for step in steps if step.get("id") == "cache-uv")["with"]["path"] += \
        "\n/__w/repo/repo/gate"


def _plant_cache_fall_back(steps):
    next(step for step in steps if step.get("id") == "cache-uv")["with"]["restore-keys"] = \
        "uv-${{ runner.os }}-"


def _plant_cache_run(steps):
    next(step for step in steps if step.get("id") == "playwright")["run"] += "\ncat ../work/x"


def _plant_gate_shell(steps):
    steps[_gate_index(steps)]["shell"] = "bash ../work/x.sh {0}"


def _plant_gate_bash_env(steps):
    steps[_gate_index(steps)]["env"]["BASH_ENV"] = "../work/x.sh"


def _plant_gate_if(steps):
    steps[_gate_index(steps)]["if"] = False


def _plant_gate_continue(steps):
    steps[_gate_index(steps)]["continue-on-error"] = True


def _plant_job_defaults(workflow):
    workflow["jobs"]["check"]["defaults"] = {"run": {"working-directory": "work"}}


def _plant_workflow_defaults(workflow):
    workflow["defaults"] = {"run": {"shell": "bash ../work/x.sh {0}"}}


def _plant_workflow_bash_env(workflow):
    workflow["env"] = {"BASH_ENV": "../work/x.sh"}


def _plant_workflow_env_one_more(workflow):
    workflow["env"]["BASH_ENV"] = "../work/x.sh"


def _plant_job_env(workflow):
    workflow["jobs"]["check"]["env"] = {"CI": "1", "BASH_ENV": "../work/x.sh"}


def _plant_second_job(workflow):
    workflow["jobs"]["first"] = {"runs-on": "ubuntu-24.04", "steps": [{"run": "make test"}]}


def _plant_job_container(workflow):
    workflow["jobs"]["check"]["container"] = {"image": "ubuntu:24.04",
                                              "env": {"BASH_ENV": "../work/x.sh"}}


ABOVE_THE_STEPS = [_plant_job_defaults, _plant_workflow_defaults, _plant_workflow_bash_env,
                   _plant_workflow_env_one_more, _plant_job_env, _plant_second_job,
                   _plant_job_container]


@pytest.mark.parametrize("plant", [_plant_between, _plant_cd_up, _plant_shell,
                                   _plant_npm_in_gate, _plant_env, _plant_gate_shell,
                                   _plant_cache_from_the_change, _plant_cache_other_action,
                                   _plant_cache_run, _plant_cache_gate_path,
                                   _plant_cache_gate_folder, _plant_cache_fall_back,
                                   _plant_gate_bash_env, _plant_gate_if,
                                   _plant_gate_continue, *ABOVE_THE_STEPS])
def test_a_step_that_reaches_the_change_before_the_gate_is_refused(plant):
    workflow = _workflow()
    steps = workflow["jobs"]["check"]["steps"]
    plant(workflow if plant in ABOVE_THE_STEPS else steps)
    assert _problems(steps) or _problems_above_the_steps(workflow)


@pytest.mark.parametrize("plant", ABOVE_THE_STEPS)
def test_the_checks_of_the_steps_alone_do_not_see_what_stands_above_them(plant):
    # Why the keys above the steps are pinned: every such edit leaves the steps as they are.
    workflow = _workflow()
    plant(workflow)
    assert _problems(workflow["jobs"]["check"]["steps"]) == []
    assert _problems_above_the_steps(workflow)


def test_the_facts_step_runs_mains_board_py_with_a_read_token_and_never_the_change():
    steps = _workflow_steps()
    (facts,) = [step for step in steps if "board.py" in step.get("run", "")]
    assert facts["working-directory"] == "gate"
    assert facts["run"].splitlines() == FACTS_LINES
    assert facts["env"] == FACTS_ENV and facts["if"] == FACTS_IF
    assert facts["continue-on-error"] is True
    assert steps.index(facts) < _gate_index(steps)
    assert steps.index(facts) > next(i for i, s in enumerate(steps)
                                     if "make setup" in s.get("run", ""))
    # The token is in that one step only; the gate step gets the file, not the token.
    text = WORKFLOW.read_text()
    assert text.count("github.token") == 1
    gate = steps[_gate_index(steps)]
    assert "GH_TOKEN" not in gate["env"] and "token" not in str(gate["env"]).lower()
    assert "ISSUE_FACTS" not in gate["env"]      # the gate builds the path from $RUNNER_TEMP
    assert "runner.temp" not in text.split("- name: Find the issue")[1].split("- name: Clean")[0]
    assert _problems(steps) == []


def test_a_facts_step_with_the_change_or_a_wider_token_is_refused():
    steps = _workflow_steps()
    (facts,) = [step for step in steps if "board.py" in step.get("run", "")]
    facts["working-directory"] = "work"
    assert _problems(steps)
    facts["working-directory"] = "gate"
    facts["env"] = {"GH_TOKEN": "${{ secrets.BOARD_TOKEN }}"}
    assert _problems(steps)


def test_the_system_packages_of_the_browser_come_from_the_playwright_of_the_gate():
    between = _steps_before_the_gate()
    (packages,) = [step for step in between if "install-deps" in step.get("run", "")]
    assert packages["working-directory"] == "gate"
    assert "pnpm --dir frontend exec playwright install-deps chromium" in packages["run"]
    assert "frontend/package.json" in packages["run"]     # main before it has a frontend
    setup = next(i for i, step in enumerate(between) if "make setup" in step.get("run", ""))
    assert between[setup]["working-directory"] == "gate"
    assert setup < between.index(packages)


def test_the_only_steps_in_the_folder_of_the_change_are_the_gate_and_the_clean_step():
    in_work = [step for step in _workflow_steps() if step.get("working-directory") == "work"]
    assert [step["run"].splitlines() for step in in_work] == [GATE_LINES, COMPLETE_LINES,
                                                               CLEAN_LINES]
    for step in in_work:
        assert "pnpm" not in step["run"] and "playwright" not in step["run"]


# --- the events of the gate are kept as an artifact (step P4-S4a) -------------------------------

def test_the_last_five_steps_are_the_gate_the_complete_stage_the_clean_step_and_the_two_uploads():
    # With the complete stage between the gate and the clean step (step P7-S14): five.
    steps = _workflow_steps()
    assert _gate_index(steps) == len(steps) - 5
    assert _problems_after_the_gate(steps) == []


# --- two stages (step P7-S14) -------------------------------------------------------------------

def test_one_step_computes_the_base_into_gate_base():
    steps = _workflow_steps()
    setting = [step for step in steps if "GITHUB_ENV" in step.get("run", "")]
    assert setting == [steps[_gate_index(steps)]]
    assert 'echo "GATE_BASE=$base" >> "$GITHUB_ENV"' in GATE_LINES


def test_the_job_names_one_gate_run_for_both_stages():
    assert _workflow()["jobs"]["check"]["env"] == JOB_ENV


def test_the_gate_step_passes_the_stage_only_when_mains_gate_knows_it():
    gate = _workflow_steps()[_gate_index(_workflow_steps())]["run"]
    guard = 'if grep -q -- "--stage" ../gate/factory/scripts/check.py; then'
    assert gate.splitlines().index(guard) < gate.splitlines().index(
        '  ../gate/factory/scripts/check.sh --full --stage changed --base "$base"')
    old = gate.split("else", 2)[-1]
    assert "the gate on main has no stages yet" in old
    assert '../gate/factory/scripts/check.sh --full --base "$base"' in old


def test_the_complete_stage_follows_the_gate_with_the_same_guard():
    steps = _workflow_steps()
    stage = steps[_gate_index(steps) + 1]
    assert stage["name"] == "The complete stage"
    assert '--full --stage complete --base "$GATE_BASE"' in stage["run"]
    assert stage["run"].splitlines()[0] == \
        'if grep -q -- "--stage" ../gate/factory/scripts/check.py; then'
    assert "the gate on main has no stages yet" in stage["run"]


def _plant_complete_from_the_change(steps):
    stage = steps[_gate_index(steps) + 1]
    stage["run"] = stage["run"].replace("../gate/factory/scripts/check.sh",
                                        "factory/scripts/check.sh")


def _plant_complete_without_guard(steps):
    steps[_gate_index(steps) + 1]["run"] = \
        '../gate/factory/scripts/check.sh --full --stage complete --base "$GATE_BASE"'


def _plant_complete_env(steps):
    steps[_gate_index(steps) + 1]["env"]["BASH_ENV"] = "../work/x.sh"


@pytest.mark.parametrize("plant", [_plant_complete_from_the_change, _plant_complete_without_guard,
                                   _plant_complete_env])
def test_a_change_of_the_complete_stage_is_refused(plant):
    steps = _workflow_steps()
    plant(steps)
    assert _problems_after_the_gate(steps)


def test_the_clean_step_runs_only_the_gates_copy_and_reads_only_the_change_folders_log():
    clean = _workflow_steps()[-3]
    assert clean["working-directory"] == "work" and "--root . " in clean["run"]
    paths = re.findall(r"(?:\.\./|\$)[\w./{}$-]+", clean["run"])
    for path in paths:
        assert path.startswith(("../gate/", "$RUNNER_TEMP/", "$HOME/", "$PATH")), path
    assert "../gate/factory/scripts/logs_archive.py" in clean["run"]
    assert "${{" not in clean["run"]


def test_the_upload_takes_only_the_cleaned_file_and_is_pinned_to_a_commit_with_its_version():
    upload = _workflow_steps()[-2]
    assert UPLOAD_ACTION.fullmatch(upload["uses"])
    assert upload["with"]["path"] == "${{ runner.temp }}/factory-events.jsonl"
    assert upload["with"]["retention-days"] == 90
    assert upload["with"]["overwrite"] is True
    line = next(text for text in WORKFLOW.read_text().splitlines() if upload["uses"] in text)
    assert re.search(r"# v[0-9]+\.[0-9]+\.[0-9]+$", line), line


def test_both_steps_run_when_the_gate_failed_and_the_job_still_cannot_write():
    workflow = _workflow()
    for step in workflow["jobs"]["check"]["steps"][-3:-1]:
        assert step["if"] == "always()", step["name"]
    assert "permissions" not in workflow["jobs"]["check"]
    assert workflow["permissions"] == READ_FOR_THE_FACTS


def _plant_third_step(steps):
    steps.append({"name": "x", "working-directory": "work", "run": "pnpm install"})


def _plant_clean_from_the_change(steps):
    steps[-3]["run"] = steps[-3]["run"].replace("../gate/factory/scripts", "factory/scripts")


def _plant_clean_other_root(steps):
    steps[-3]["run"] = steps[-3]["run"].replace("--root .", "--root ../gate")


def _plant_clean_without_always(steps):
    del steps[-3]["if"]


def _plant_upload_by_tag(steps):
    steps[-2]["uses"] = "actions/upload-artifact@v7"


def _plant_upload_the_folder(steps):
    steps[-2]["with"]["path"] = "work"


def _plant_upload_longer(steps):
    steps[-2]["with"]["retention-days"] = 400


def _plant_upload_without_always(steps):
    steps[-2]["if"] = "success()"


def _plant_upload_env(steps):
    steps[-2]["env"] = {"X": "1"}


@pytest.mark.parametrize("plant", [_plant_third_step, _plant_clean_from_the_change,
                                   _plant_clean_other_root, _plant_clean_without_always,
                                   _plant_upload_by_tag, _plant_upload_the_folder,
                                   _plant_upload_longer, _plant_upload_without_always,
                                   _plant_upload_env])
def test_a_change_of_the_steps_after_the_gate_is_refused(plant):
    steps = _workflow_steps()
    plant(steps)
    assert _problems_after_the_gate(steps)
    assert _problems(steps)


def test_the_setup_workflow_leaves_the_browser_to_the_installer():
    # ./install.sh as root installs Chromium and its system packages by itself.
    text = (ROOT / ".github" / "workflows" / "setup-check.yml").read_text()
    assert "playwright" not in text


def test_the_setup_workflow_also_runs_when_a_make_control_file_changes():
    # GNU make reads GNUmakefile, then makefile, then Makefile: a pull request that adds
    # either of the first two must run the install check too.
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "setup-check.yml").read_text())
    paths = workflow[True]["pull_request"]["paths"]
    assert {"Makefile", "GNUmakefile", "makefile"} <= set(paths)


MUTATION = ROOT / ".github" / "workflows" / "mutation.yml"


def test_the_mutation_workflow_runs_weekly_or_by_hand_and_can_only_read():
    text = MUTATION.read_text()
    workflow = yaml.safe_load(text)
    triggers = workflow[True]            # YAML reads the key `on` as true
    assert triggers["schedule"] == [{"cron": "0 4 * * 1"}]
    assert "workflow_dispatch" in triggers and "pull_request" not in triggers
    assert workflow["permissions"] == {"contents": "read"}
    steps = workflow["jobs"]["mutation"]["steps"]
    assert any(step.get("run") == "make mutation" for step in steps)
    assert not any("continue-on-error" in step for step in steps
                   if "actions/cache" not in step.get("uses", ""))
    for action in re.findall(r"uses:\s*(\S+)", text):
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action), action
    for step in steps:
        if "actions/checkout" in step.get("uses", ""):
            assert step["with"]["persist-credentials"] is False


WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
RELEASE = ROOT / ".github" / "workflows" / "release.yml"
# The board workflow (step P2-S51): the job token reads contents only. Every call to GitHub
# uses its own token, BOARD_TOKEN. See test_board_workflow.py.
BOARD = ROOT / ".github" / "workflows" / "board.yml"
# The start workflow (step P2-S56): a push to a branch other than main. It runs the branch's own
# copy of its file, so it holds no right, no secret and no checkout, and only ends. board.yml
# runs on its `workflow_run` from main, with the token.
START = ROOT / ".github" / "workflows" / "start.yml"
# The production kit's watch (step P8-S42): no right at the top; its `publish` job alone may
# write, and only issues. See test_watch_workflow.py.
WATCH = ROOT / ".github" / "workflows" / "watch.yml"
# The spec review (issue #347): no right at the top; its `judge` job alone may write, and only
# commit statuses. See the tests at the end of this file.
SPEC_REVIEW_FILE = ROOT / ".github" / "workflows" / "spec-review.yml"
# The weekly drift check (issue #347): no right at the top; its `publish` job alone may write,
# and only issues. See the tests at the end of this file.
SPEC_DRIFT_FILE = ROOT / ".github" / "workflows" / "spec-drift.yml"
# The set-up check (issue #441): its `nightly-issue` job alone may write, and only issues, on
# GitHub's own machine. See test_nightly_issue.py.
SETUP_CHECK = ROOT / ".github" / "workflows" / "setup-check.yml"


def _writes(permissions):
    """The write rights in a `permissions` value ({}, None or a mapping)."""
    return {name: right for name, right in (permissions or {}).items() if right != "read"}


def test_every_action_of_every_workflow_is_pinned_to_a_commit():
    assert RELEASE in WORKFLOWS
    for path in WORKFLOWS:
        for action in re.findall(r"\buses:\s*(\S+)", path.read_text()):
            assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action), (path.name, action)


def test_no_workflow_but_the_release_workflow_can_write():
    for path in WORKFLOWS:
        workflow = yaml.safe_load(path.read_text())
        if path == RELEASE:
            continue
        assert _writes(workflow.get("permissions")) == {}, path.name
        for name, job in workflow["jobs"].items():
            if path in (WATCH, SPEC_DRIFT_FILE) and name == "publish":
                assert _writes(job.get("permissions")) == {"issues": "write"}, (path.name, name)
                continue
            if path == SETUP_CHECK and name == "nightly-issue":
                assert _writes(job.get("permissions")) == {"issues": "write"}, (path.name, name)
                continue
            if path == SPEC_REVIEW_FILE and name == "judge":
                assert _writes(job.get("permissions")) == {"statuses": "write"}, (path.name, name)
                continue
            assert _writes(job.get("permissions")) == {}, (path.name, name)


def test_the_watch_is_a_workflow_of_the_kit():
    assert WATCH in WORKFLOWS


def test_every_workflow_but_the_release_workflow_names_its_rights_at_the_top():
    # With no `permissions` key a workflow gets the default rights of the repository,
    # and those may include writing.
    for path in WORKFLOWS:
        workflow = yaml.safe_load(path.read_text())
        assert "permissions" in workflow, path.name
        if path == WORKFLOW:
            assert workflow["permissions"] == READ_FOR_THE_FACTS, path.name
        elif path == BOARD:
            assert workflow["permissions"] == {"contents": "read"}, path.name
        elif path in (START, WATCH, SPEC_REVIEW_FILE, SPEC_DRIFT_FILE):
            assert workflow["permissions"] == {}, path.name
        elif path != RELEASE:
            assert workflow["permissions"] == {"contents": "read"}, path.name


def test_the_release_job_starts_by_hand_or_when_main_s_gate_run_completes():
    workflow = yaml.safe_load(RELEASE.read_text())
    assert workflow[True] == {                                # YAML reads the key `on` as true
        "workflow_dispatch": None,
        "workflow_run": {"workflows": ["factory-check"], "types": ["completed"],
                         "branches": ["main"]}}
    # One group per commit: a newer run must not cancel a pending release run of another commit.
    assert workflow["concurrency"] == {
        "group": "release-${{ github.event.workflow_run.head_sha || github.sha }}",
        "cancel-in-progress": False}


def test_the_release_job_always_runs_on_githubs_machine():
    # The write token never reaches a runner of your own, which also runs pull requests' code;
    # GitHub's machine has gh, so no one installs it for this job.
    job = yaml.safe_load(RELEASE.read_text())["jobs"]["release"]
    assert job["runs-on"] == "ubuntu-24.04"


def test_only_the_release_job_can_write_and_only_contents_with_a_read_of_checks():
    workflow = yaml.safe_load(RELEASE.read_text())
    assert workflow["permissions"] == {}
    assert list(workflow["jobs"]) == ["release"]
    assert workflow["jobs"]["release"]["permissions"] == {"contents": "write", "checks": "read"}


# The job's condition, word for word: by hand on main; or after factory-check, only its run for a
# push to main of this repository (never a pull request, never a fork's branch named main), and
# only where the repository variable FACTORY_RELEASE is `on` (the starter: a project that merges
# a starter release must not tag the starter's version).
RELEASE_IF = (
    "(github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main') || "
    "(github.event_name == 'workflow_run' && vars.FACTORY_RELEASE == 'on' && "
    "github.event.workflow_run.event == 'push' && "
    "github.event.workflow_run.head_branch == 'main' && "
    "github.event.workflow_run.head_repository.full_name == github.repository)")


def test_the_release_job_runs_only_on_main_and_after_the_gate():
    job = yaml.safe_load(RELEASE.read_text())["jobs"]["release"]
    assert " ".join(job["if"].split()) == RELEASE_IF
    assert job["env"] == {"SHA": "${{ github.event.workflow_run.head_sha || github.sha }}"}
    (plan,) = [s for s in job["steps"] if s.get("id") == "plan"]
    assert "python3 factory/scripts/release_plan.py" in plan["run"]
    assert plan["env"]["CONCLUSION"] == "${{ github.event.workflow_run.conclusion }}"
    assert plan["env"]["FACTORY_RELEASE"] == "${{ vars.FACTORY_RELEASE }}"
    (create,) = [s for s in job["steps"] if "gh release create" in s.get("run", "")]
    assert create["if"] == "steps.plan.outputs.release == 'yes'"
    assert create["env"]["VERSION"] == "${{ steps.plan.outputs.version }}"
    assert job["steps"].index(plan) < job["steps"].index(create)
    assert "factory-check" in create["run"] and "check-runs" in create["run"]
    assert create["run"].index("check-runs") < create["run"].index("gh release create")
    assert '--target "$SHA"' in create["run"]
    assert '--notes-file "$RUNNER_TEMP/notes.md"' in create["run"]


def test_the_release_job_pastes_no_value_into_a_shell_line_and_gives_the_token_to_one_step():
    job = yaml.safe_load(RELEASE.read_text())["jobs"]["release"]
    for step in job["steps"]:
        assert "${{" not in step.get("run", ""), step.get("name")
    holders = [s for s in job["steps"] if "GH_TOKEN" in s.get("env", {})]
    assert len(holders) == 1 and "gh release create" in holders[0]["run"]
    assert holders[0]["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert "secrets" not in RELEASE.read_text()


def test_the_release_job_checks_out_without_keeping_the_token_and_checks_the_version_form():
    job = yaml.safe_load(RELEASE.read_text())["jobs"]["release"]
    (checkout,) = [s for s in job["steps"] if "actions/checkout" in s.get("uses", "")]
    assert checkout["with"]["persist-credentials"] is False
    assert checkout["with"]["fetch-depth"] == 0           # the whole history, and origin/main
    assert checkout["with"]["ref"] == "${{ github.event.workflow_run.head_sha || github.sha }}"
    text = RELEASE.read_text()
    assert "already exists" in text


def _release(tmp_path, checks, tag):
    """Runs the step that holds the token, with a stand-in `gh`.

    `checks` is what the server says about the check runs (one line per run: its status
    and its result). `tag` is
    its answer about the tag: "found", "not found" or "error". Returns the exit code, the
    output, and the `gh` calls that were made.
    """
    job = yaml.safe_load(RELEASE.read_text())["jobs"]["release"]
    (step,) = [s for s in job["steps"] if "GH_TOKEN" in s.get("env", {})]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.txt"
    calls.write_text("")
    answers = {"found": "echo '{}'; exit 0",
               "not found": "echo 'gh: Not Found (HTTP 404)' >&2; exit 1",
               "error": "echo 'gh: Server Error (HTTP 502)' >&2; exit 1"}
    (bin_dir / "gh").write_text(f"""#!/bin/sh
echo "$*" >> "{calls}"
case "$*" in
  *check-runs*) printf '%s' "$CHECKS"; exit "$CHECKS_EXIT" ;;
  *git/ref/tags/*) {answers[tag]} ;;
  release\\ create*) exit 0 ;;
esac
exit 9
""")
    (bin_dir / "gh").chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "VERSION": "1.2.3", "GH_TOKEN": "none",
           "GITHUB_REPOSITORY": "owner/name", "SHA": "a" * 40,
           "RUNNER_TEMP": str(tmp_path), "CHECKS": "".join(f"{c}\n" for c in checks),
           "CHECKS_EXIT": "1" if checks == ["gh failed"] else "0"}
    # GitHub runs a `run` of this runner with bash, and stops at the first failing command.
    done = subprocess.run(["/bin/bash", "-e", "-o", "pipefail", "-c", step["run"]], env=env,
                          capture_output=True, text=True, check=False)
    return done.returncode, done.stdout + done.stderr, calls.read_text().splitlines()


OK = "completed success"


def _created(calls):
    return [call for call in calls if call.startswith("release create")]


def test_the_release_is_made_when_every_check_run_ended_in_success(tmp_path):
    # Two runs of factory-check on one commit (a pull request and a push), both green.
    code, _, calls = _release(tmp_path, [OK, OK], "not found")
    assert code == 0
    (create,) = _created(calls)
    assert create.startswith("release create v1.2.3 --target " + "a" * 40)
    assert calls.index(create) == len(calls) - 1          # nothing comes after it


def test_one_check_run_in_success_is_enough(tmp_path):
    code, _, calls = _release(tmp_path, [OK], "not found")
    assert code == 0 and len(_created(calls)) == 1


@pytest.mark.parametrize("checks", [
    [], ["completed failure"], [OK, "completed failure"], ["completed failure", OK],
    [OK, "in_progress null"], [OK, "queued null"], [OK, "completed cancelled"],
    ["completed successful"], ["success"], ["gh failed"]])
def test_no_release_without_a_check_or_with_one_that_is_not_success(tmp_path, checks):
    code, text, calls = _release(tmp_path, checks, "not found")
    assert code != 0 and _created(calls) == []
    assert "factory-check" in text or checks == ["gh failed"]


def test_the_server_is_asked_about_the_tag_and_an_existing_tag_stops_the_release(tmp_path):
    code, text, calls = _release(tmp_path, [OK], "found")
    assert code != 0 and _created(calls) == []
    assert "already exists" in text
    assert any("repos/owner/name/git/ref/tags/v1.2.3" in call for call in calls)
    assert "git tag" not in RELEASE.read_text()            # local tags are not the answer


def test_a_failed_question_about_the_tag_stops_the_release(tmp_path):
    # Only "not found" means go on. Any other failure is not an answer.
    code, text, calls = _release(tmp_path, [OK], "error")
    assert code != 0 and _created(calls) == []
    assert "HTTP 502" in text


# --- what the release job releases (issue #406): factory/scripts/release_plan.py ---------------

PLAN = ROOT / "factory" / "scripts" / "release_plan.py"
FACTORY_LOG = "# Factory layer changelog\n\n## Unreleased\n\n"


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def _commit(repo, files, subject="change"):
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", subject)
    return _git(repo, "rev-parse", "HEAD")


def _released(version, product=True):
    """The files of a starter release `version`, with the record written for them."""
    files = {"factory/VERSION": f"{version}\n",
             "factory/CHANGELOG.md": FACTORY_LOG + f"## {version} - 2026-11-17\n\n- Factory.\n",
             "CHANGELOG.md": "# Changelog\n\n## Unreleased\n\n"
             + (f"## {version} - 2026-11-17\n\n- Product.\n" if product else "")}
    return files


@pytest.fixture
def starter_repo(tmp_path):
    """A starter on main at 1.0.9, released, with origin/main where HEAD is."""
    repo = tmp_path / "starter"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.org")
    _git(repo, "config", "user.name", "Dev")
    _commit(repo, {**_released("1.0.9"), "factory/scripts/a.py": "x = 1\n"})
    _record(repo)
    return repo


def _record(repo):
    import release_tree
    assert release_tree.write(repo)[0] == 0
    sha = _commit(repo, {}, "record")
    _git(repo, "update-ref", "refs/remotes/origin/main", sha)
    return sha


def _release_commit(repo, version="1.0.10", product=True):
    _commit(repo, _released(version, product), f"Release {version}")
    return _record(repo)


def _plan(repo, sha, event="workflow_run", conclusion="success", factory="on"):
    out = repo.parent / "out.txt"
    notes = repo.parent / "notes.md"
    out.write_text("")
    done = subprocess.run(
        ["python3", str(PLAN), "--root", str(repo), "--event", event, f"--sha={sha}",
         "--conclusion", conclusion, "--factory", factory, "--notes", str(notes),
         "--output", str(out)], capture_output=True, text=True, check=False)
    given = dict(line.split("=", 1) for line in out.read_text().splitlines())
    return done.returncode, (done.stdout + done.stderr).strip(), given, \
        notes.read_text() if notes.exists() else None


def _notes_of(repo, version, *extra):
    done = subprocess.run(["python3", str(PLAN), "--root", str(repo), "--notes-of", version,
                           *extra], capture_output=True, text=True, check=False)
    return done.returncode, done.stdout, done.stderr.strip()


def test_the_notes_command_of_the_guide_prints_what_the_release_job_builds(starter_repo):
    sha = _release_commit(starter_repo)
    _, _, _, built = _plan(starter_repo, sha)
    code, out, err = _notes_of(starter_repo, "1.0.10", "--factory", "on", f"--sha={sha}")
    assert code == 0, err
    assert out == built == "## Product\n\n- Product.\n\n## Factory\n\n- Factory.\n"
    assert _notes_of(starter_repo, "1.0.10", "--factory", "on")[1] == built    # HEAD by default


def test_the_notes_command_gives_a_project_the_product_section_alone(starter_repo):
    _release_commit(starter_repo)
    code, out, _ = _notes_of(starter_repo, "1.0.10")
    assert code == 0 and out == "- Product.\n"


def test_the_notes_command_says_in_one_line_when_a_section_is_missing(starter_repo):
    code, out, err = _notes_of(starter_repo, "9.9.9", "--factory", "on")
    assert code == 1 and out == ""
    assert err == "release: factory/CHANGELOG.md of HEAD has no section 9.9.9: no release"


def test_a_green_merge_that_changes_the_version_is_released_with_both_sections(starter_repo):
    sha = _release_commit(starter_repo)
    code, line, given, notes = _plan(starter_repo, sha)
    assert code == 0, line
    assert given == {"release": "yes", "version": "1.0.10"}
    assert notes == "## Product\n\n- Product.\n\n## Factory\n\n- Factory.\n"
    assert line == f"release: v1.0.10 on {sha[:12]}: factory-check is green and the record fits"


def test_a_release_with_no_product_change_says_so_under_product(starter_repo):
    sha = _release_commit(starter_repo, product=False)
    code, line, given, notes = _plan(starter_repo, sha)
    assert code == 0, line
    assert notes == "## Product\n\nNo change.\n\n## Factory\n\n- Factory.\n"


def test_a_commit_that_does_not_change_the_version_releases_nothing_and_says_so(starter_repo):
    sha = _commit(starter_repo, {"docs.md": "x\n"})
    _git(starter_repo, "update-ref", "refs/remotes/origin/main", sha)
    code, line, given, _ = _plan(starter_repo, sha)
    assert code == 0 and given == {"release": "no"}
    assert line == f"release: {sha[:12]} does not change factory/VERSION: nothing to release"


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out", "", "skipped"])
def test_a_red_or_missing_gate_run_means_no_tag_and_one_line(starter_repo, conclusion):
    sha = _release_commit(starter_repo)
    code, line, given, _ = _plan(starter_repo, sha, conclusion=conclusion)
    assert code == 1 and given.get("release") != "yes"
    assert line == (f"release: factory-check on {sha[:12]} ended in {conclusion or 'nothing'}: "
                    "no tag")


def test_a_record_that_no_longer_fits_means_no_tag(starter_repo):
    # main moved before the merge: a control file changed after the record was written.
    base = _git(starter_repo, "rev-parse", "HEAD")
    _git(starter_repo, "checkout", "-q", "-b", "release-1.0.10")
    _release_commit(starter_repo)
    _git(starter_repo, "checkout", "-q", "main")
    assert _git(starter_repo, "rev-parse", "HEAD") == base
    _commit(starter_repo, {"factory/scripts/a.py": "x = 2\n"})
    _git(starter_repo, "merge", "-q", "--no-ff", "-m", "Merge release-1.0.10", "release-1.0.10")
    sha = _git(starter_repo, "rev-parse", "HEAD")
    _git(starter_repo, "update-ref", "refs/remotes/origin/main", sha)
    code, line, given, _ = _plan(starter_repo, sha, event="workflow_dispatch")
    assert code == 1 and given.get("release") != "yes"
    assert "does not fit" in line and "docs/guides/releasing.md" in line
    assert len(line.splitlines()) == 1


def test_a_commit_not_on_main_is_never_released(starter_repo):
    _git(starter_repo, "switch", "-q", "-c", "other")
    sha = _release_commit(starter_repo)
    _git(starter_repo, "update-ref", "refs/remotes/origin/main", "main")
    code, line, given, _ = _plan(starter_repo, sha)
    assert code == 1 and given.get("release") != "yes"
    assert line == f"release: {sha[:12]} is not on main: no release"


def test_a_rebase_merge_ends_with_the_record_and_a_record_written_again_releases(starter_repo):
    # The record's own commit changes only factory/RELEASE_TREE (the fixture's last commit).
    sha = _release_commit(starter_repo)
    assert _git(starter_repo, "show", "--name-only", "--format=", sha) == "factory/RELEASE_TREE"
    code, line, given, _ = _plan(starter_repo, sha)
    assert code == 0 and given["release"] == "yes", line


def test_a_version_tagged_already_is_not_released_again_after_a_merge(starter_repo):
    sha = _release_commit(starter_repo)
    _git(starter_repo, "tag", "v1.0.10", sha)
    code, line, given, _ = _plan(starter_repo, sha)
    assert code == 0 and given == {"release": "no"}
    assert line == "release: v1.0.10 is released already: nothing to release"


def test_a_merge_releases_nothing_without_factory_release_on(starter_repo):
    sha = _release_commit(starter_repo)
    code, line, given, _ = _plan(starter_repo, sha, factory="")
    assert code == 0 and given == {"release": "no"}
    assert "FACTORY_RELEASE" in line


def test_by_hand_the_release_commit_is_released_again(starter_repo):
    # workflow_dispatch: a re-run, for example after a red run was run again and passed.
    sha = _release_commit(starter_repo)
    code, line, given, _ = _plan(starter_repo, sha, event="workflow_dispatch", conclusion="")
    assert code == 0, line
    assert given == {"release": "yes", "version": "1.0.10"}


def test_by_hand_a_later_commit_on_main_is_never_released_as_the_version(starter_repo):
    # main moved past the release commit: a run by hand on main's HEAD must not tag the
    # version on a commit that is not the release, nor silently pick the earlier commit.
    _release_commit(starter_repo)
    later = _commit(starter_repo, {"docs.md": "x\n"})
    _git(starter_repo, "update-ref", "refs/remotes/origin/main", later)
    code, line, given, _ = _plan(starter_repo, later, event="workflow_dispatch", conclusion="")
    assert code == 1 and given == {"release": "no"}
    assert line.startswith(f"release: {later[:12]} (main's HEAD) does not change factory/VERSION")


def test_by_hand_in_a_project_the_product_changelog_names_the_version(starter_repo):
    sha = _commit(starter_repo, {"CHANGELOG.md": "# Changelog\n\n## Unreleased\n\n"
                                 "## 2.3.0 - 2026-11-17\n\n- Ours.\n"})
    _git(starter_repo, "update-ref", "refs/remotes/origin/main", sha)
    code, line, given, notes = _plan(starter_repo, sha, event="workflow_dispatch",
                                     conclusion="", factory="")
    assert code == 0, line
    assert given == {"release": "yes", "version": "2.3.0"} and notes == "- Ours.\n"


@pytest.mark.parametrize("sha", ["", "abc", "a" * 39, "-" + "a" * 39, "A" * 40])
def test_a_commit_id_that_is_not_one_is_refused(starter_repo, sha):
    code, line, given, _ = _plan(starter_repo, sha)
    assert code == 1 and given.get("release") != "yes"


# the machine that runs CI is a setting (step P4-S0c)

def test_every_linux_job_takes_its_machine_from_the_repository_variable():
    folder = ROOT / ".github" / "workflows"
    seen = 0
    for file in sorted(folder.glob("*.yml")):
        for name, job in yaml.safe_load(file.read_text())["jobs"].items():
            machine = job["runs-on"]
            if "macos" in machine:
                continue        # a Linux runner cannot stand in for a Mac
            if file.name == "release.yml":
                continue        # the write token: always GitHub's machine (see below)
            if file.name == "setup-check.yml" and name == "nightly-issue":
                assert machine == "ubuntu-24.04"     # the issue-writing token, issue #441
                continue
            assert machine == JOB_RUNS_ON, f"{file.name}: job {name} runs on {machine}"
            seen += 1
    assert seen >= 5


def test_the_gate_guide_says_how_to_use_a_runner_of_your_own_and_what_it_risks():
    guide = (ROOT / "docs" / "guides" / "the-gate.md").read_text()
    part = guide.split("### A runner of your own", 1)[1].split("\n## ", 1)[0]
    for words in ("CI_RUNNER", "repository variable", "Docker", "private",
                  "code of a pull request"):
        assert words in part, words


RUNNER_GUIDE = ROOT / "docs" / "guides" / "ci-runner.md"


def test_the_gate_guide_points_to_the_runner_guide():
    guide = (ROOT / "docs" / "guides" / "the-gate.md").read_text()
    part = guide.split("### A runner of your own", 1)[1].split("\n## ", 1)[0]
    assert "docs/guides/ci-runner.md" in part


def test_the_runner_guide_covers_every_step_that_failed_for_us():
    guide = RUNNER_GUIDE.read_text()
    for words in ("New self-hosted runner",             # the first runner: GitHub's own page
                  "usermod -aG docker",                 # the runner's user may use Docker
                  "svc.sh install", "svc.sh start",     # it keeps running after the terminal closes
                  "ACTIONS_RUNNER_HOOK_JOB_STARTED",    # empty the folders before every job
                  "_github_home",                       # ...and the shared home folder
                  "default-network-opts",               # packet size in the runner's networks
                  "CI_RUNNER", "self-hosted"):
        assert words in guide, words


def test_the_runner_guide_says_how_to_add_a_second_runner():
    part = RUNNER_GUIDE.read_text().split("\n## 5. More runners on the same machine\n", 1)[1]
    part = part.split("\n## ", 1)[0]
    for words in ("--name", "A runner exists with the same name", "its own folder",
                  "svc.sh install"):
        assert words in part, words


def test_the_runner_guide_names_no_machine_or_repository_of_ours():
    guide = RUNNER_GUIDE.read_text()
    assert "<owner>/<repository>" in guide
    assert "github.com/Elevex" not in guide


def test_the_macos_job_is_off_unless_ci_macos_turns_it_on():
    job = yaml.safe_load((ROOT / ".github/workflows/setup-check.yml").read_text())["jobs"]["macos"]
    assert job["runs-on"] == "macos-14"
    assert job["timeout-minutes"] == 60
    # #395: off unless CI_MACOS is `release` (release pull request only) or `on` (also main and
    # nightly). No variable, `off` or any other value: off.
    assert " ".join(job["if"].split()) == (
        "(vars.CI_MACOS == 'on' || vars.CI_MACOS == 'release') && ( "
        "(github.event_name == 'pull_request' && "
        "startsWith(github.event.pull_request.title, 'Release ')) || "
        "(github.event_name != 'pull_request' && vars.CI_MACOS == 'on') )")


def macos_runs(event: str, title: str = "", setting: str = "") -> bool:
    """The macOS job's `if`, worked out by hand for one event (the rule the test above pins).
    GitHub compares strings without case, so `ON` counts as `on`."""
    setting = setting.lower()
    if setting not in ("on", "release"):
        return False
    if event == "pull_request":
        return title.startswith("Release ")
    return setting == "on"


@pytest.mark.parametrize(("event", "title", "setting", "runs"), [
    # No variable: off everywhere (#395).
    ("push", "", "", False), ("schedule", "", "", False),
    ("pull_request", "Release 1.0.10", "", False),
    # `off` and any other value: off.
    ("pull_request", "Release 1.0.10", "off", False), ("push", "", "off", False),
    ("push", "", "yes", False), ("pull_request", "Release 1.0.10", "true", False),
    # `release`: the release pull request only.
    ("pull_request", "Release 1.0.10", "release", True),
    ("pull_request", "Fix the installer", "release", False),
    ("push", "", "release", False), ("schedule", "", "release", False),
    # `on`: main, nightly and the release pull request.
    ("push", "", "on", True), ("schedule", "", "on", True),
    ("pull_request", "Release 1.0.10", "on", True),
    ("pull_request", "Fix the installer", "on", False),
])
def test_when_the_macos_job_runs(event, title, setting, runs):
    assert macos_runs(event, title, setting) is runs


def test_a_release_pull_request_starts_the_setup_check():
    # A release changes factory/VERSION, so that path starts the workflow on its pull request.
    text = (ROOT / ".github/workflows/setup-check.yml").read_text()
    paths = yaml.safe_load(text)[True]["pull_request"]["paths"]
    assert "factory/VERSION" in paths
    guide = (ROOT / "docs" / "guides" / "releasing.md").read_text()
    assert "`Release x.y.z`" in guide and "macOS" in guide


def test_the_guides_and_the_status_say_what_the_macos_switch_costs():
    gate = (ROOT / "docs" / "guides" / "the-gate.md").read_text()
    part = gate.split("### A runner of your own", 1)[1].split("\n## ", 1)[0]
    assert "`CI_MACOS`" in part and "`off`" in part
    assert "`CI_MACOS`" in RUNNER_GUIDE.read_text()
    row = next(line for line in (ROOT / "docs" / "STATUS.md").read_text().splitlines()
               if line.startswith("| 9 |"))
    assert "`CI_MACOS`" in row and "macOS is not checked" in row


def test_the_guides_say_the_macos_job_is_off_by_default_and_the_starter_turns_it_on():
    """#395: every guide that names the switch says it is off unless turned on, and how the
    starter turns it on; none tells a project to switch it off."""
    guides = ROOT / "docs" / "guides"
    for page in (guides / "what-runs-where.md", guides / "ci-runner.md",
                 guides / "the-gate.md", ROOT / "docs" / "STATUS.md",
                 ROOT / "docs" / "designs" / "factory-setup.md"):
        text = page.read_text()
        assert "off by default" in text or "No variable (the default)" in text, page
        assert "CI_MACOS=release" in text or "sets `release`" in text \
            or "`CI_MACOS` with the value `release`" in text, page
        assert "`CI_MACOS=off`" not in text, page
    assert "macOS CI job" not in (guides / "setup.md").read_text()


# --- the start workflow (step P2-S56) -----------------------------------------------------------

def test_the_start_workflow_runs_on_a_push_to_any_branch_but_main():
    workflow = yaml.safe_load(START.read_text())
    assert workflow["name"] == "start"           # board.yml names it in `workflow_run`
    assert workflow[True] == {"push": {"branches-ignore": ["main"]}}


def test_the_start_workflow_holds_no_right_no_secret_and_reads_nothing():
    text = START.read_text()
    workflow = yaml.safe_load(text)
    assert set(workflow) == {"name", True, "permissions", "jobs"}
    assert workflow["permissions"] == {}
    assert list(workflow["jobs"]) == ["start"]
    job = workflow["jobs"]["start"]
    assert set(job) == {"name", "runs-on", "steps"}
    assert job["runs-on"] == JOB_RUNS_ON
    for word in ("secrets", "token", "uses:", "checkout", "permissions: write", "write"):
        assert word not in text.lower().split("jobs:")[1], word
    assert "secrets." not in text and "github.token" not in text


def test_the_start_workflow_has_one_step_that_only_ends():
    (step,) = yaml.safe_load(START.read_text())["jobs"]["start"]["steps"]
    assert set(step) == {"name", "env", "run"}
    # The branch name reaches the shell as a value, never pasted into the line.
    assert step["env"] == {"BRANCH": "${{ github.ref_name }}"}
    assert "${{" not in step["run"]
    assert step["run"].strip() == 'echo "start: $BRANCH"'


# --- the whole output of a failed gate is kept as an artifact (issue #33) ----------------------

def test_the_gate_output_is_uploaded_only_when_the_job_failed_and_kept_a_week():
    output = _workflow_steps()[-1]
    assert output["if"] == "failure()" and output["continue-on-error"] is True
    assert UPLOAD_ACTION.fullmatch(output["uses"])
    assert output["with"] == OUTPUT_WITH
    assert output["with"]["path"].endswith("/" + check.GATE_OUTPUT_FILE)


def test_a_change_of_the_gate_output_step_is_refused():
    steps = _workflow_steps()
    steps[-1]["if"] = "always()"
    assert _problems_after_the_gate(steps)
    steps = _workflow_steps()
    steps[-1]["with"]["path"] = "work"
    assert _problems_after_the_gate(steps)


# --- the nightly complete stage (step P7-S14) --------------------------------------------------

NIGHTLY = ROOT / ".github" / "workflows" / "factory-nightly.yml"


def _nightly():
    return yaml.safe_load(NIGHTLY.read_text())


def test_the_nightly_runs_on_a_schedule_or_by_hand_and_can_only_read():
    workflow = _nightly()
    assert set(workflow[True]) == {"schedule", "workflow_dispatch"}
    (cron,) = workflow[True]["schedule"]
    assert len(cron["cron"].split()) == 5 and cron["cron"].split()[2:] == ["*", "*", "*"]
    assert workflow["permissions"] == {"contents": "read"}
    (job,) = workflow["jobs"].values()
    assert job["env"]["EVENT"] == "schedule"
    assert job["env"]["FACTORY_GATE_RUN"] == JOB_ENV["FACTORY_GATE_RUN"]
    assert "secrets." not in NIGHTLY.read_text()


def test_the_nightly_runs_only_when_the_settings_ask_for_it():
    (job,) = _nightly()["jobs"].values()
    steps = job["steps"]
    due = next(step for step in steps if step.get("id") == "due")
    # The gate's own reader decides (issue #331); test_check_factory_tests.py runs the step.
    assert "python3 factory/scripts/nightly_due.py .factory/config.env" in due["run"]
    after = steps[steps.index(due) + 1:]
    assert after
    for step in after:
        if step["name"] in ("Clean the gate's events", "Keep the gate's events"):
            continue
        due_if = "steps.due.outputs.run == 'yes'"
        assert step["if"] == due_if or step["if"].startswith(f"{due_if} && "), step["name"]


def test_the_nightly_runs_the_complete_stage_on_main_with_base_head():
    (job,) = _nightly()["jobs"].values()
    (gate,) = [step for step in job["steps"] if "check.sh" in step.get("run", "")]
    assert "--full --stage complete --base HEAD" in gate["run"]
    assert gate["working-directory"] == "work"
    assert "each pull request already scanned its own history" in NIGHTLY.read_text()


def test_the_nightly_keeps_its_events_as_the_check_does():
    (job,) = _nightly()["jobs"].values()
    clean, upload = job["steps"][-2:]
    check_clean, check_upload = _workflow_steps()[-3:-1]
    assert clean == check_clean
    assert upload == check_upload


def test_only_a_workflow_that_uploads_the_gate_output_asks_for_it():
    # check.py names the artifact `gate-output` only when FACTORY_GATE_OUTPUT is set, so every
    # workflow or template that sets it must carry the upload step (issue #33).
    folders = [ROOT / ".github" / "workflows", ROOT / "factory" / "install-templates"]
    asking = []
    for folder in folders:
        for path in sorted(folder.glob("*.yml")):
            if "FACTORY_GATE_OUTPUT" not in path.read_text():
                continue
            asking.append(path.name)
            steps = [step for job in yaml.safe_load(path.read_text())["jobs"].values()
                     for step in job["steps"]]
            assert any(step.get("with", {}).get("name") == "gate-output" for step in steps), path
    assert asking == ["factory-check.yml"]


# --- the spec review (issue #347) ----------------------------------------------------------------

SPEC_REVIEW = ".github/workflows/spec-review.yml"
MODEL_SECRETS = ("CHECKER_MODEL_URL", "CHECKER_MODEL_NAME", "CHECKER_MODEL_KEY")


def load_workflow(path):
    return yaml.safe_load((ROOT / path).read_text())


def all_uses_pinned(path):
    uses = re.findall(r"\buses:\s*(\S+)", (ROOT / path).read_text())
    return bool(uses) and all(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action) for action in uses)


def _spec_steps(job):
    return load_workflow(SPEC_REVIEW)["jobs"][job]["steps"]


def test_spec_review_jobs_split_rights():
    wf = load_workflow(".github/workflows/spec-review.yml")
    assert wf["permissions"] == {}
    assert wf["jobs"]["read"]["permissions"] == {"contents": "read"}
    assert "statuses" in wf["jobs"]["judge"]["permissions"]
    assert "CHECKER_MODEL_KEY" not in json.dumps(wf["jobs"]["judge"])


def test_spec_review_actions_pinned():
    assert all_uses_pinned(".github/workflows/spec-review.yml")


def test_spec_review_off_by_default():
    assert "vars.SPEC_REVIEW_ENABLED == 'yes'" in (ROOT / SPEC_REVIEW).read_text()


def test_spec_review_triggers_and_both_jobs_need_the_switch():
    wf = load_workflow(SPEC_REVIEW)
    assert wf[True] == {"pull_request": {"types": ["opened", "synchronize", "reopened"]},
                        "issue_comment": {"types": ["created"]}}
    for job in wf["jobs"].values():
        assert "vars.SPEC_REVIEW_ENABLED == 'yes'" in job["if"]
    assert "github.event_name == 'pull_request'" in wf["jobs"]["read"]["if"]
    assert "github.event.issue.pull_request" in wf["jobs"]["judge"]["if"]
    assert wf["jobs"]["judge"]["needs"] == ["read"]
    assert "!cancelled()" in wf["jobs"]["judge"]["if"]
    assert "github.event.pull_request.number || github.event.issue.number" in \
        wf["concurrency"]["group"]


def test_spec_review_judge_rights_and_no_model_secret():
    judge = load_workflow(SPEC_REVIEW)["jobs"]["judge"]
    assert judge["permissions"] == {"contents": "read", "statuses": "write",
                                    "pull-requests": "read", "actions": "read"}
    assert "secrets." not in json.dumps(judge)


def test_spec_review_model_secrets_only_in_the_one_read_step():
    text = (ROOT / SPEC_REVIEW).read_text()
    assert sorted(re.findall(r"secrets\.(\w+)", text)) == sorted(MODEL_SECRETS)
    holders = [step for step in _spec_steps("read") if "secrets." in json.dumps(step)]
    assert len(holders) == 1
    (step,) = holders
    assert {key for key, value in step["env"].items() if "secrets." in value} == set(MODEL_SECRETS)
    assert "secrets." not in step["run"] and "spec_review_read.py" in step["run"]
    for name in MODEL_SECRETS:
        assert f"${name}" not in step["run"] and "${" + name not in step["run"], name


def test_spec_review_checkouts_keep_no_token_and_the_change_is_never_run():
    read = load_workflow(SPEC_REVIEW)["jobs"]["read"]
    for job in ("read", "judge"):
        checkouts = [s for s in _spec_steps(job) if "actions/checkout" in s.get("uses", "")]
        assert checkouts, job
        for step in checkouts:
            assert step["with"]["persist-credentials"] is False, (job, step["name"])
    work = next(s for s in read["steps"] if s.get("with", {}).get("path") == "work")
    assert work["with"]["ref"] == "${{ github.event.pull_request.head.sha }}"
    assert work["with"]["fetch-depth"] == 0           # the base commit too, for base...head
    for job in ("read", "judge"):
        gate = next(s for s in _spec_steps(job) if s.get("with", {}).get("path") == "gate")
        assert gate["with"]["ref"] == "${{ github.event.repository.default_branch }}"
    for step in read["steps"]:
        run = step.get("run", "")
        assert step.get("working-directory", "") != "work", step["name"]
        assert "uv sync" not in run and "make " not in run and "work/" not in run.replace(
            "../work", ""), step["name"]
        assert "bootstrap" not in run, step["name"]
    (reading,) = [s for s in read["steps"] if "spec_review_read.py" in s.get("run", "")]
    assert reading["working-directory"] == "gate"
    assert ("uv run --frozen --project factory python factory/scripts/spec_review_read.py"
            in reading["run"])
    assert "--root ../work" in reading["run"]


def test_spec_review_read_skips_a_fork():
    read = load_workflow(SPEC_REVIEW)["jobs"]["read"]
    assert "github.event.pull_request.head.repo.full_name == github.repository" in read["if"]
    judge = "\n".join(s.get("run", "") for s in _spec_steps("judge"))
    assert "--fork" in judge


def test_spec_review_no_event_text_in_a_shell_line():
    wf = load_workflow(SPEC_REVIEW)
    for name, job in wf["jobs"].items():
        for step in job["steps"]:
            run = step.get("run", "")
            assert "github.event." not in run and "${{" not in run, (name, step.get("name"))


def test_spec_review_artifact_is_named_by_the_head_and_the_judge_reads_it():
    (upload,) = [s for s in _spec_steps("read") if "upload-artifact" in s.get("uses", "")]
    assert upload["with"]["name"] == ("spec-review-${{ github.event.pull_request.number }}-"
                                      "${{ github.event.pull_request.head.sha }}")
    downloads = [s for s in _spec_steps("judge") if "download-artifact" in s.get("uses", "")]
    assert len(downloads) == 2
    for step in downloads:
        assert step["with"]["name"] == ("spec-review-${{ steps.pr.outputs.pr }}-"
                                        "${{ steps.pr.outputs.head }}")
        assert step.get("continue-on-error") is True
    assert any(step["with"].get("run-id") for step in downloads)


def test_spec_review_judge_runs_mains_scripts_with_python3_and_posts_the_status():
    runs = "\n".join(s.get("run", "") for s in _spec_steps("judge"))
    assert "python3 gate/factory/scripts/spec_review_judge.py" in runs
    assert "--config gate/.factory/config.env" in runs
    assert '--summary "$GITHUB_STEP_SUMMARY"' in runs
    assert "uv " not in runs and "../work" not in runs and "work/" not in runs.replace(
        "workflows/", "")
    assert 'repos/$GITHUB_REPOSITORY/statuses/$HEAD' in runs
    assert "issues/$PR/comments" in runs
    assert "actions/runs?event=pull_request&head_sha=$HEAD" in runs
    assert "trusted-run" in runs
    assert "factory/spec-review" in (ROOT / "factory/scripts/spec_review_ci.py").read_text()


def test_spec_review_template_is_the_workflow_and_the_installer_places_it():
    import install_repo
    template = ROOT / "factory" / "install-templates" / "spec-review.yml"
    assert template.read_bytes() == (ROOT / SPEC_REVIEW).read_bytes()
    assert install_repo.SPEC_REVIEW == SPEC_REVIEW
    paths = {wanted.path: wanted for wanted in install_repo.common_part(ROOT, ROOT, "@x").files}
    assert paths[SPEC_REVIEW].kind == "generated"
    assert paths[SPEC_REVIEW].content == template.read_bytes()


def _spec_step(job, name):
    return next(step for step in _spec_steps(job) if step["name"] == name)


def test_spec_review_read_binds_the_review_to_the_pr_and_its_base():
    # Fix round 1, C1.
    (step,) = [s for s in _spec_steps("read") if "spec_review_read.py" in s.get("run", "")]
    assert step["env"]["PR"] == "${{ github.event.pull_request.number }}"
    assert step["env"]["BASE_REF"] == "${{ github.event.pull_request.base.ref }}"
    assert '--pr "$PR" --base-ref "$BASE_REF"' in step["run"]
    assert "*[!0-9]*" in step["run"]                 # the number is digits only
    judge = _spec_step("judge", "Judge and post the status")["run"]
    assert '--pr "$PR" --base-ref "$BASE_REF"' in judge
    pr = _spec_step("judge", "The pull request")
    assert pr["env"]["EVENT_BASE_REF"] == "${{ github.event.pull_request.base.ref }}"
    assert ".base.ref" in pr["run"] and 'echo "pr=$PR"' in pr["run"]


def test_spec_review_head_is_checked_as_one_line_of_40_hex():
    # Fix round 1, M2: grep -x matched any one line of a several-line value.
    run = _spec_step("judge", "The pull request")["run"]
    assert "grep" not in run
    assert "*[!0-9a-f]*" in run and '"${#head}" -ne 40' in run


def test_spec_review_judge_reads_the_current_description():
    # Final review I2: a `No spec change:` line added by editing the description counts.
    run = _spec_step("judge", "Judge and post the status")["run"]
    assert ('gh api "repos/$GITHUB_REPOSITORY/pulls/$PR" --jq \'.body // ""\' '
            '> "$tmp/pr-body.txt"') in run
    assert '--pr-body-file "$tmp/pr-body.txt"' in run
    assert run.index("pr-body.txt") < run.index("spec_review_judge.py")


def test_spec_review_comment_judge_compares_the_heads_workflow_with_mains():
    # Fix round 1, I1.
    run = _spec_step("judge", "Judge and post the status")["run"]
    assert "contents/.github/workflows/spec-review.yml?ref=$HEAD" in run
    assert "cmp -s" in run and "gate/.github/workflows/spec-review.yml" in run
    assert "--workflow-edited" in run


def test_spec_review_pushed_at_counts_only_this_prs_pull_request_runs():
    # Fix round 1, I3; round 2: tied to this PR into the default branch.
    run = _spec_step("judge", "Judge and post the status")["run"]
    assert "actions/runs?event=pull_request&head_sha=$HEAD" in run
    assert ('pushed-at "$tmp/head-runs.json" --head "$HEAD" --pr "$PR" '
            '--default-branch "$DEFAULT_BRANCH"') in run


def test_spec_review_a_fork_prs_own_run_posts_nothing():
    # Fix round 1, M4: its token is read-only; the comment judge posts.
    run = _spec_step("judge", "Judge and post the status")["run"]
    skip = run.index('[ "$FORK" = "yes" ] && [ "$EVENT" = "pull_request" ]')
    assert skip < run.index("statuses/$HEAD")


def test_spec_review_a_broken_judge_posts_failure():
    # Fix round 1, I2: a step that failed leaves a failure, never no status.
    last = _spec_steps("judge")[-1]
    assert last["if"].startswith("failure() && steps.pr.outputs.head != ''")
    assert "steps.pr.outputs.fork != 'yes'" in last["if"]
    assert "statuses/$HEAD" in last["run"] and "state=failure" in last["run"]
    assert "context=factory/spec-review" in last["run"]
    assert "the spec review judge failed" in last["run"]
    assert "target_url=" in last["run"] and "actions/runs/$GITHUB_RUN_ID" in last["run"]
    assert "python3" not in last["run"]


MAIN_ONLY = "github.event.pull_request.base.ref == github.event.repository.default_branch"


def test_spec_review_runs_on_a_push_only_for_a_pr_into_the_default_branch():
    # Fix round 2, C1a: a PR into a crafted base never posts on the shared head.
    jobs = load_workflow(SPEC_REVIEW)["jobs"]
    assert MAIN_ONLY in jobs["read"]["if"]
    judge_if = jobs["judge"]["if"]
    assert f"(github.event_name == 'pull_request' && {MAIN_ONLY})" in judge_if


def test_spec_review_comment_judge_stops_for_a_pr_into_another_branch():
    # Fix round 2, C1a: comment path.
    pr = _spec_step("judge", "The pull request")
    assert pr["env"]["DEFAULT_BRANCH"] == "${{ github.event.repository.default_branch }}"
    run = pr["run"]
    stop = run.index('if [ "$base_ref" != "$DEFAULT_BRANCH" ]; then')
    assert 'echo "skip=yes"' in run[stop:] and "exit 0" in run[stop:]
    assert stop < run.index('echo "head=$head"')
    for step in _spec_steps("judge")[3:]:
        if step["name"] != "A broken judge posts failure":
            assert "steps.pr.outputs.skip != 'yes'" in step["if"], step["name"]


def test_spec_review_comment_judge_ties_the_run_to_this_pr_or_fails():
    # Fix round 2, C1b.
    run_step = _spec_step("judge", "The run of the review")
    assert run_step["env"]["DEFAULT_BRANCH"] == "${{ github.event.repository.default_branch }}"
    assert ('--pr "$PR" --default-branch "$DEFAULT_BRANCH"' in run_step["run"])
    assert '"$id" = "untied"' in run_step["run"] and "from=untied" in run_step["run"]
    judge = _spec_step("judge", "Judge and post the status")["run"]
    assert '[ "$FROM" = "untied" ]' in judge and "--untied" in judge


# --- the weekly drift check (issue #347) ----------------------------------------------------------

SPEC_DRIFT = ".github/workflows/spec-drift.yml"
# Final review M6: the default branch by its name, whatever it is. A scheduled run is always on
# it (its event names no repository); a run by hand must be started on it.
DRIFT_GUARD = ("(github.event_name == 'schedule' || github.ref == format('refs/heads/{0}', "
               "github.event.repository.default_branch)) && vars.DRIFT_ENABLED == 'yes'")
UBUNTU = ("ubuntu:24.04@sha256:68ee22004a9109b44973313b02ff7b1de250f1de0f5ecb628d73f579aaff33ac")


def _drift_steps(job):
    return load_workflow(SPEC_DRIFT)["jobs"][job]["steps"]


def test_spec_drift_is_weekly_or_by_hand():
    wf = load_workflow(SPEC_DRIFT)
    assert wf[True] == {"schedule": [{"cron": "23 4 * * 1"}], "workflow_dispatch": None}
    assert "pull_request" not in (ROOT / SPEC_DRIFT).read_text()


def test_spec_drift_jobs_split_rights():
    wf = load_workflow(SPEC_DRIFT)
    assert wf["permissions"] == {}
    assert list(wf["jobs"]) == ["read", "publish"]
    assert wf["jobs"]["read"]["permissions"] == {"contents": "read"}
    assert wf["jobs"]["publish"]["permissions"] == {"issues": "write", "contents": "read"}
    assert wf["jobs"]["publish"]["needs"] == ["read"]


def test_spec_drift_actions_pinned_and_the_container_by_digest():
    assert all_uses_pinned(SPEC_DRIFT)
    for job in load_workflow(SPEC_DRIFT)["jobs"].values():
        assert job["container"] == UBUNTU
        assert job["runs-on"] == "${{ vars.CI_RUNNER || 'ubuntu-24.04' }}"


def test_spec_drift_off_by_default_and_only_on_main():
    jobs = load_workflow(SPEC_DRIFT)["jobs"]
    assert jobs["read"]["if"] == DRIFT_GUARD
    assert jobs["publish"]["if"] == ("${{ !cancelled() && " + DRIFT_GUARD
                                     + " && needs.read.result == 'success' }}")


def test_spec_drift_model_secrets_only_in_the_one_read_step():
    text = (ROOT / SPEC_DRIFT).read_text()
    assert sorted(re.findall(r"secrets\.(\w+)", text)) == sorted(MODEL_SECRETS)
    holders = [step for step in _drift_steps("read") if "secrets." in json.dumps(step)]
    assert len(holders) == 1
    (step,) = holders
    assert {key for key, value in step["env"].items() if "secrets." in value} == set(MODEL_SECRETS)
    for name in MODEL_SECRETS:
        assert f"${name}" not in step["run"] and "${" + name not in step["run"], name
    assert ("uv run --frozen --project factory python factory/scripts/spec_review_read.py "
            "--whole-main --out findings.json") in step["run"]


def test_spec_drift_publish_holds_no_secret_and_runs_plain_python3():
    publish = load_workflow(SPEC_DRIFT)["jobs"]["publish"]
    assert "secrets." not in json.dumps(publish)
    runs = "\n".join(step.get("run", "") for step in publish["steps"])
    assert "python3 factory/scripts/drift_publish.py findings.json" in runs
    assert "uv " not in runs and " gh " not in runs
    (download,) = [s for s in publish["steps"] if "download-artifact" in s.get("uses", "")]
    (upload,) = [s for s in _drift_steps("read") if "upload-artifact" in s.get("uses", "")]
    assert download["with"]["name"] == upload["with"]["name"]
    assert "run-id" not in download["with"]       # only this run's own findings


def test_spec_drift_checkouts_keep_no_token():
    for job in ("read", "publish"):
        checkouts = [s for s in _drift_steps(job) if "actions/checkout" in s.get("uses", "")]
        assert len(checkouts) == 1, job
        assert checkouts[0]["with"] == {"persist-credentials": False}, job


def test_spec_drift_no_event_text_in_a_shell_line():
    text = (ROOT / SPEC_DRIFT).read_text()
    assert "refs/heads/main" not in text
    jobs = load_workflow(SPEC_DRIFT)["jobs"]
    assert all("github.event." not in json.dumps({k: v for k, v in job.items() if k != "if"})
               for job in jobs.values())
    for name, job in load_workflow(SPEC_DRIFT)["jobs"].items():
        for step in job["steps"]:
            assert "${{" not in step.get("run", ""), (name, step.get("name"))


def test_spec_drift_template_is_the_workflow_and_the_installer_places_it():
    import install_repo
    template = ROOT / "factory" / "install-templates" / "spec-drift.yml"
    assert template.read_bytes() == (ROOT / SPEC_DRIFT).read_bytes()
    assert install_repo.SPEC_DRIFT == SPEC_DRIFT
    paths = {wanted.path: wanted for wanted in install_repo.common_part(ROOT, ROOT, "@x").files}
    assert paths[SPEC_DRIFT].kind == "generated"
    assert paths[SPEC_DRIFT].content == template.read_bytes()


def test_the_drift_label_is_made_by_labels_sh():
    text = (ROOT / "factory" / "scripts" / "labels.sh").read_text()
    assert re.search(r"^label from-drift ", text, re.M)


# --- caches on GitHub's own runners (issue #402) -------------------------------------------------

CACHE_SHA = "55cc8345863c7cc4c66a329aec7e433d2d1c52a9"
# The workflows that run `make setup`. The installer's copies, for a repository that has only the
# factory, cache the tools and the Python packages (no frontend, no browser).
FULL_CACHES = [ROOT / ".github/workflows/factory-check.yml",
               ROOT / ".github/workflows/factory-nightly.yml",
               ROOT / "factory/install-templates/factory-check.yml",
               ROOT / "factory/install-templates/factory-nightly.yml"]
# Each cache: its folders, and what its key names (the gate's own files, from main on a pull
# request). The tools and the browser have exact keys only.
# Each cache: every line of its path, and what its key names (the gate's own files, from main
# on a pull request). Every key is exact, with no `restore-keys`: a miss starts from an empty
# folder, so an entry holds what one set-up downloaded and does not grow (review M4).
CACHE_FOLLOWS = {
    "tools": (["~/.local/bin", "~/.local/share/uv/python", "~/.local/share/pnpm",
               "!~/.local/share/pnpm/store"], ["hashFiles('gate/factory/tools.yaml')"]),
    "uv": (["~/.cache/uv"], ["'gate/factory/uv.lock'", "'gate/backend/uv.lock'"]),
    "pnpm": (["~/.local/share/pnpm/store"], ["hashFiles('gate/frontend/pnpm-lock.yaml')"]),
    "browser": (["~/.cache/ms-playwright"], ["steps.playwright.outputs.version"]),
}
_ids = {"ids": lambda p: f"{p.parent.name}/{p.name}"}


def _all_steps(path):
    return [step for job in yaml.safe_load(path.read_text())["jobs"].values()
            for step in job["steps"]]


def _cache_steps(path, kind):
    return [step for step in _all_steps(path)
            if step.get("uses", "").startswith(f"actions/cache/{kind}@")]


@pytest.mark.parametrize("path", FULL_CACHES, **_ids)
def test_each_cache_key_names_the_files_it_follows(path):
    restores = {step["id"].removeprefix("cache-"): step for step in _cache_steps(path, "restore")}
    saves = _cache_steps(path, "save")
    wanted = ["tools", "uv"] if "install-templates" in str(path) else list(CACHE_FOLLOWS)
    assert sorted(restores) == sorted(wanted) and len(saves) == len(restores)
    for name in wanted:
        paths, names = CACHE_FOLLOWS[name]
        restore = restores[name]
        assert restore["with"]["path"].split() == paths, name   # every line of the path
        for part in names:
            assert part in restore["with"]["key"], (name, part)
        assert "work/" not in json.dumps(restore)          # the change chooses no cache
        assert set(restore["with"]) == {"path", "key"}, name   # exact keys only
        (save,) = [s for s in saves if f"steps.cache-{name}.outputs.cache-hit" in s["if"]]
        assert save["with"] == {"path": restore["with"]["path"], "key": restore["with"]["key"]}


@pytest.mark.parametrize("path", FULL_CACHES, **_ids)
def test_caches_run_only_on_githubs_runners_and_never_fail_the_job(path):
    steps = _all_steps(path)
    setup = next(i for i, step in enumerate(steps) if "make setup" in step.get("run", ""))
    change = next((i for i, step in enumerate(steps)
                   if "../gate/factory/scripts/check.sh" in step.get("run", "")),
                  len(steps))
    text = path.read_text()
    for kind in ("restore", "save"):
        for step in _cache_steps(path, kind):
            assert step["uses"] == f"actions/cache/{kind}@{CACHE_SHA}"
            assert f"uses: {step['uses']} # v6.1.0" in text
            assert "vars.CI_RUNNER == ''" in step["if"], step["name"]
            assert step["continue-on-error"] is True, step["name"]
            where = steps.index(step)
            if kind == "restore":
                assert where < setup, step["name"]
            else:
                # Saved after the gate's set-up and before any code of the change runs, and
                # never from a pull request: a change cannot fill a later gate's tools.
                assert setup < where < change, step["name"]
                assert "github.event_name != 'pull_request'" in step["if"], step["name"]
    assert "actions/cache@" not in text                    # no save at the end of the job


def test_the_mutation_job_caches_the_python_packages_by_their_lock_files():
    path = ROOT / ".github/workflows/mutation.yml"
    (uv,) = [step for step in _all_steps(path) if "actions/cache" in step.get("uses", "")]
    assert uv["uses"] == f"actions/cache@{CACHE_SHA}"
    assert uv["if"] == "vars.CI_RUNNER == ''" and uv["continue-on-error"] is True
    assert set(uv["with"]) == {"path", "key"} and uv["with"]["path"] == "~/.cache/uv"
    assert "hashFiles('factory/uv.lock', 'backend/uv.lock')" in uv["with"]["key"]


def test_only_the_gate_workflows_and_mutation_use_a_cache():
    """A cache hit skips the tools' checksums: only main's own set-up may write a cache. A new
    workflow on main that saved after running a change's code would poison every later gate,
    so each new user of a cache must be looked at (docs/guides/the-gate.md, "Caches")."""
    users = sorted(path.name for path in (ROOT / ".github/workflows").glob("*.yml")
                   if "actions/cache" in path.read_text())
    assert users == ["factory-check.yml", "factory-nightly.yml", "mutation.yml"]
    templates = sorted(path.name for path in (ROOT / "factory/install-templates").glob("*.yml")
                       if "actions/cache" in path.read_text())
    assert templates == ["factory-check.yml", "factory-nightly.yml"]


def test_the_setup_check_proves_an_empty_machine_so_it_caches_nothing():
    assert "actions/cache" not in (ROOT / ".github/workflows/setup-check.yml").read_text()


@pytest.mark.parametrize("lock, expected", [
    ("lockfileVersion: '9.0'\npackages:\n\n  playwright-core@1.63.0:\n    resolution: {}\n"
     "  playwright@1.63.0:\n", "1.63.0"),
    (None, "none"), ("packages:\n  react@19.3.0:\n", "none")])
def test_the_playwright_version_is_read_from_the_lock_file(tmp_path, lock, expected):
    (read,) = [step for step in _all_steps(WORKFLOW) if step.get("id") == "playwright"]
    assert read["working-directory"] == "gate"
    (tmp_path / "frontend").mkdir()
    if lock is not None:
        (tmp_path / "frontend" / "pnpm-lock.yaml").write_text(lock)
    out = tmp_path / "out"
    subprocess.run(["/bin/bash", "-e", "-o", "pipefail", "-c", read["run"]], cwd=tmp_path,
                   env={"PATH": "/usr/bin:/bin", "GITHUB_OUTPUT": str(out)}, check=True)
    assert out.read_text() == f"version={expected}\n"
