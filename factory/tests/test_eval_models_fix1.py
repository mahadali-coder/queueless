"""Fix 1 of `make eval-models`: a cap for the whole run, the frontier model may run the tests,
local files go only to local runs, the unit-test tasks are fair. Stand-ins only."""
import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

import eval_models
import routing
from eval_models import Attempt, Row
from gate_helpers import EVAL_RULE_WHY, eval_tools_in_settings
from test_eval_models import (
    CHECK,
    KIND,
    STAND_IN_ID,
    Stand,
    make_task,
    root_with_local,
    stand_in,
    task_of,
)

FACTORY = Path(__file__).resolve().parents[1]
ROOT = FACTORY.parent
SUITES = FACTORY / "tests" / "suites"
MODELS = FACTORY / "evals" / "models"


# --- the cap of the whole run ---------------------------------------------------------------------

def spend(model, task):
    return Attempt(True, 1.0, 10, 5, model, 0.4 if model == "sonnet" else None)


def test_a_frontier_run_that_could_pass_the_total_cap_is_not_started(tmp_path):
    started = []

    def attempt(model, task):
        started.append(model)
        return spend(model, task)

    tasks = [task_of(tmp_path, n) for n in range(2)]
    found = eval_models.run(["coding", "sonnet"], tasks, repeats=2, attempt=attempt,
                            run_cap=0.5, total_cap=1.0)
    sonnet = [row for row in found if row.model == "sonnet"]
    assert [row.ran for row in sonnet] == [True, True, False, False]   # 0.4, 0.8, then 0.8+0.5>1
    assert started.count("sonnet") == 2
    assert all(row.ran for row in found if row.model == "coding")       # local runs cost nothing
    assert not sonnet[2].passed and sonnet[2].cost_usd is None


def test_a_run_with_no_known_cost_counts_as_a_whole_cap(tmp_path):
    seen = []

    def attempt(model, task):
        seen.append(model)
        return Attempt(True, 1.0, 1, 1, model, None)

    tasks = [task_of(tmp_path, n) for n in range(3)]
    found = eval_models.run(["sonnet"], tasks, repeats=1, attempt=attempt, run_cap=0.5,
                            total_cap=1.0)
    assert len(seen) == 2 and [row.ran for row in found] == [True, True, False]


def test_a_total_exactly_at_the_cap_still_runs(tmp_path):
    found = eval_models.run(["sonnet"], [task_of(tmp_path, 1)], repeats=2,
                            attempt=lambda m, t: Attempt(True, 1.0, 1, 1, m, 0.5),
                            run_cap=0.5, total_cap=1.0)
    assert [row.ran for row in found] == [True, True]


def test_the_scorecard_is_incomplete_when_a_run_was_not_started(tmp_path):
    tasks = [task_of(tmp_path, n) for n in range(2)]
    found = eval_models.run(["coding", "sonnet"], tasks, repeats=2, attempt=spend, run_cap=0.5,
                            total_cap=1.0)
    card = eval_models.scorecard(found)
    assert card["complete"] is False
    assert card["not_run"] == {"sonnet": 2}
    assert card["kinds"][KIND]["models"]["sonnet"]["runs"] == 2    # not-run rows do not count
    assert "not run (total cap)" in eval_models.table(card)
    assert eval_models.scorecard(found[:4])["complete"] is True
    assert eval_models.scorecard(found[:4])["not_run"] == {}


def test_the_cost_of_a_frontier_model_is_the_real_cost_when_it_is_known():
    real = [Row("sonnet", "t0", KIND, False, 1, True, 1.0, 1000, 500, "sonnet", 0.0123)]
    card = eval_models.scorecard(real, prices={"claude-sonnet-5-5": {
        "input": 2.0, "output": 10.0, "cache_write": 2.5, "cache_read": 0.1}})
    assert card["kinds"][KIND]["models"]["sonnet"]["cost_usd"] == 0.0123


def test_main_prints_the_per_run_cap_and_the_worst_case_total(project, capsys):
    eval_models.main(["--models", "coding,sonnet", "--repeats", "2"], project, {},
                     attempt=stand_in, tasks=project / "tasks")
    first = capsys.readouterr().out.splitlines()[0]
    assert "$0.50" in first and "$2.00" in first and "worst case" in first
    assert "$15.00" in first                                   # the total cap


def test_main_stops_starting_frontier_runs_at_the_total_cap(project, capsys):
    code = eval_models.main(["--models", "coding,sonnet", "--repeats", "2"], project,
                            {"COMPARE_TOTAL_CAP_USD": "0.50"}, attempt=stand_in,
                            tasks=project / "tasks")
    out = capsys.readouterr().out
    card = json.loads((project / ".factory" / "reports" / "models-scorecard.json").read_text())
    assert code == 0 and card["complete"] is False and card["not_run"] == {"sonnet": 3}
    assert "not run (total cap)" in out and "incomplete" in out.lower()


@pytest.mark.parametrize("value", ["x", "0", "-1", "nan", "inf", STAND_IN_ID])
def test_a_bad_total_cap_is_refused_without_showing_it(project, capsys, value):
    code = eval_models.main([], project, {"COMPARE_TOTAL_CAP_USD": value}, attempt=stand_in,
                            tasks=project / "tasks")
    err = capsys.readouterr().err
    assert code == 2 and STAND_IN_ID not in err and "COMPARE_TOTAL_CAP_USD" in err


def test_the_total_cap_comes_from_the_settings_file(project, capsys):
    (project / ".factory" / "config.env").write_text("COMPARE_TOTAL_CAP_USD=1\n")
    eval_models.main(["--models", "sonnet", "--repeats", "1"], project, {}, attempt=stand_in,
                     tasks=project / "tasks")
    assert "$1.00" in capsys.readouterr().out.splitlines()[0]


# --- the real cost: Claude Code's own figure, else the tokens ------------------------------------

class Done:
    def __init__(self, out):
        self.returncode, self.stdout, self.stderr = 0, out, ""


def frontier_outcome(tmp_path, data):
    root = tmp_path / "r"
    root.mkdir(exist_ok=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    prompt = tmp_path / "p.txt"
    prompt.write_text("x")
    job = routing.Job("small-feature", prompt, None, None, level="T3", model="sonnet",
                      cap_usd=0.5)
    out = json.dumps({"result": "done", "modelUsage": {"claude-x-sonnet-9": {}}, **data})
    return routing.run_frontier(job, root, {}, run=lambda argv, **kw: Done(out))


def test_the_frontier_runner_reports_total_cost_usd(tmp_path):
    outcome = frontier_outcome(tmp_path, {"total_cost_usd": 0.0421,
                                          "usage": {"input_tokens": 5, "output_tokens": 2}})
    assert outcome.cost_usd == 0.0421


def test_without_total_cost_usd_the_estimate_counts_cache_tokens(tmp_path):
    usage = {"input_tokens": 1000, "output_tokens": 500, "cache_creation_input_tokens": 2000,
             "cache_read_input_tokens": 10000}
    outcome = frontier_outcome(tmp_path, {"usage": usage})
    # sonnet: 1000 x 2 + 500 x 10 + 2000 x 2.5 + 10000 x 0.1 = 13000 per million
    assert outcome.cost_usd == 0.013


def test_a_cost_that_cannot_be_known_is_none(tmp_path):
    assert frontier_outcome(tmp_path, {}).cost_usd is None


# --- what goes into each throwaway folder ---------------------------------------------------------

def listing(box):
    def edit(root):
        box.append(sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                          if ".git/" not in p.as_posix() + "/" and p.is_file()))
        box.append(root)
    return edit


def test_a_frontier_folder_may_run_python_and_holds_no_local_file(tmp_path):
    task = make_task(tmp_path, CHECK)
    seen = []
    stand = Stand(edit=listing(seen))
    attempt = eval_models.real_attempt(root_with_local(tmp_path), {}, {"frontier": stand})
    attempt("sonnet", task)
    files, root = seen
    assert not any(name.startswith(".qwen") or name == ".factory/local.env" for name in files)
    assert stand.jobs[0].allow == ("Bash(python3:*)",)     # a command-line rule, not a file


def test_a_local_folder_has_the_local_files_and_no_claude_settings(tmp_path):
    task = make_task(tmp_path, CHECK)
    seen = []
    eval_models.real_attempt(root_with_local(tmp_path), {}, {"local": Stand(edit=listing(seen))})(
        "coding", task)
    files = seen[0]
    assert ".qwen/settings.json" in files and ".factory/local.env" in files
    assert not any(name.startswith(".claude") for name in files)


def test_a_runner_that_raises_records_the_time_it_took(tmp_path):
    def raising(job, root, environ):
        time.sleep(0.2)
        raise routing.RoutingError("no")

    task = make_task(tmp_path, CHECK)
    done = eval_models.real_attempt(root_with_local(tmp_path), {}, {"frontier": raising})(
        "sonnet", task)
    assert done.passed is False and done.seconds >= 0.2


# --- the unit-test tasks are fair -----------------------------------------------------------------

@pytest.mark.parametrize("number, test_file", [(1, "test_slugs.py"), (2, "test_limits.py"),
                                               (3, "test_tally.py"), (4, "test_texts.py")])
def test_a_plausible_suite_written_from_the_instruction_passes_its_task(tmp_path, number,
                                                                        test_file):
    task = MODELS / f"unit-test-{number}"
    folder = tmp_path / "work"
    shutil.copytree(task / "start", folder)
    shutil.copy(SUITES / f"unit_test_{number}.py", folder / test_file)
    done = subprocess.run(["sh", str(task / "check.sh")], cwd=folder, capture_output=True,
                          text=True, check=False)
    assert done.returncode == 0, done.stdout


def test_the_instructions_name_what_every_wrong_version_needs():
    text = (MODELS / "unit-test-4" / "task.yaml").read_text()
    assert "a text of digits that is not a palindrome" in text
    assert "a fill that is empty, and one with two characters" in text
    assert "one of each" in (MODELS / "unit-test-3" / "task.yaml").read_text()


# --- guide and settings ---------------------------------------------------------------------------

def test_the_total_cap_is_a_setting_with_a_comment_and_the_guides_say_the_limits():
    config = (ROOT / ".factory" / "config.env").read_text().splitlines()
    at = config.index("COMPARE_TOTAL_CAP_USD=15")
    assert config[at - 1].startswith("# ")
    assert eval_tools_in_settings("\n".join(config)) == [], EVAL_RULE_WHY
    gate = (ROOT / "docs" / "guides" / "the-gate.md").read_text()
    assert "`COMPARE_TOTAL_CAP_USD`" in gate
    guide = (ROOT / "docs" / "guides" / "local-models.md").read_text()
    # P5-S9a: a T3 job follows the repository's own permission settings; the eval passes a
    # command-line rule, not a settings file.
    assert "Whether a T3 job of `make job` can run the tests is not verified" in guide
    assert "--allowedTools Bash(python3:*)" in guide
    assert "`.claude/settings.json` that allows" not in guide
    assert "hooks" in guide and "not verified" in guide.lower()
