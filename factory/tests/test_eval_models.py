"""`make eval-models`: the scorecard, the thresholds at their edges, the runs. Stand-in
attempts and stand-in runners only: no model is called and nothing is spent."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import eval_models
import routing
from eval_models import Attempt, Row

PLANTED = "zebracorn" + "quill"                       # a word that is in no file of the starter
STAND_IN_ID = "vendor-" + "x9" + "/secret-model-" + "7b"   # looks like a private model ID
HOST = ".".join(["10", "1", "2", "3"])
SERVER = "http://" + HOST + ":9000/v1"
KIND = "unit-test"
PRICES = {"claude-sonnet-5-5": {"input": 2.0, "output": 10.0, "cache_write": 2.5,
                                "cache_read": 0.1}}


def rows(model, results, kind=KIND, repeat_of=None, held=()):
    """Stand-in rows. results: (task id, passed, seconds) per run; the repeat counts up."""
    seen: dict[str, int] = {}
    found = []
    for task, passed, seconds in results:
        seen[task] = seen.get(task, 0) + 1
        found.append(Row(model, task, kind, task in held, seen[task], passed, seconds, 0, 0, model))
    return found


def grid(model, failing_all=(), failing_runs=0, seconds=10.0, tasks=5, repeats=2, kind=KIND):
    """tasks x repeats runs; the tasks in failing_all fail every repeat; then `failing_runs`
    more single runs fail (each of a task that passes on its other repeat)."""
    results = []
    left = failing_runs
    for number in range(tasks):
        task = f"t{number}"
        for repeat in range(repeats):
            passed = task not in failing_all
            if passed and left and repeat == 0:
                passed, left = False, left - 1
            results.append((task, passed, seconds))
    return rows(model, results, kind)


def verdict(card, model, kind=KIND):
    return card["kinds"][kind]["models"][model]["thresholds"]


# --- the three thresholds, at their edges ------------------------------------------------------

def test_exactly_ninety_percent_of_the_baseline_keeps_the_kind():
    card = eval_models.scorecard(grid("sonnet") + grid("coding", failing_runs=1))
    assert card["kinds"][KIND]["models"]["coding"]["success_rate"] == 0.9
    assert verdict(card, "coding")["success_rate"] is True
    assert verdict(card, "coding")["keeps_kind"] is True


def test_just_below_ninety_percent_misses_the_rate():
    card = eval_models.scorecard(grid("sonnet") + grid("coding", failing_runs=2))
    assert verdict(card, "coding")["success_rate"] is False
    assert verdict(card, "coding")["keeps_kind"] is False
    assert verdict(card, "coding")["missed"] == ["success rate"]


def test_the_rate_is_compared_with_the_baseline_not_with_one_hundred_percent():
    baseline = grid("sonnet", failing_runs=2)       # 80%
    model = grid("coding", failing_runs=2)          # 80% is 100% of the baseline's
    assert verdict(eval_models.scorecard(baseline + model), "coding")["success_rate"] is True


def test_one_task_failing_all_repeats_misses_the_second_threshold():
    # Both fail the same task, so the rate is as good as the baseline's: only the task rule fails.
    card = eval_models.scorecard(grid("sonnet", failing_all=("t0",), tasks=4, repeats=3)
                                 + grid("coding", failing_all=("t0",), tasks=4, repeats=3))
    cell = card["kinds"][KIND]["models"]["coding"]
    assert cell["tasks_failing_all"] == ["t0"]
    assert verdict(card, "coding")["success_rate"] is True
    assert verdict(card, "coding")["no_task_fails_all"] is False
    assert verdict(card, "coding")["missed"] == ["a task fails on all repeats"]


def test_a_task_that_fails_twice_and_passes_once_is_not_failing_all():
    results = [("t0", False, 1.0), ("t0", False, 1.0), ("t0", True, 1.0)]
    card = eval_models.scorecard(rows("coding", results) + rows("sonnet", results))
    assert card["kinds"][KIND]["models"]["coding"]["tasks_failing_all"] == []
    assert verdict(card, "coding")["no_task_fails_all"] is True


def test_exactly_twice_the_median_time_is_allowed():
    card = eval_models.scorecard(grid("sonnet", seconds=10.0) + grid("coding", seconds=20.0))
    assert card["kinds"][KIND]["models"]["coding"]["median_seconds"] == 20.0
    assert verdict(card, "coding")["median_time"] is True


def test_a_little_over_twice_the_median_time_misses_the_third_threshold():
    card = eval_models.scorecard(grid("sonnet", seconds=10.0) + grid("coding", seconds=20.1))
    assert verdict(card, "coding")["median_time"] is False
    assert verdict(card, "coding")["missed"] == ["median time"]


def test_the_median_is_the_middle_run_not_the_mean():
    slow_once = rows("coding", [("t0", True, 1.0), ("t1", True, 2.0), ("t2", True, 300.0)])
    card = eval_models.scorecard(slow_once + rows("sonnet", [("t0", True, 1.0), ("t1", True, 1.0),
                                                              ("t2", True, 1.0)]))
    assert card["kinds"][KIND]["models"]["coding"]["median_seconds"] == 2.0
    assert verdict(card, "coding")["median_time"] is True


def test_a_model_that_misses_all_three_lists_all_three():
    bad = grid("coding", failing_all=("t0", "t1"), seconds=99.0)
    card = eval_models.scorecard(grid("sonnet") + bad)
    assert verdict(card, "coding")["missed"] == [
        "success rate", "a task fails on all repeats", "median time"]


def test_thresholds_are_per_kind():
    card = eval_models.scorecard(
        grid("sonnet", kind="unit-test") + grid("coding", kind="unit-test")
        + grid("sonnet", kind="commit-message") + grid("coding", kind="commit-message",
                                                        failing_all=("t0", "t1", "t2")))
    assert verdict(card, "coding", "unit-test")["keeps_kind"] is True
    assert verdict(card, "coding", "commit-message")["keeps_kind"] is False


def test_the_baseline_is_not_judged_and_a_missing_baseline_gives_no_verdict():
    card = eval_models.scorecard(grid("sonnet") + grid("coding"))
    assert verdict(card, "sonnet") == {"baseline": True}
    alone = eval_models.scorecard(grid("coding"))
    assert verdict(alone, "coding")["keeps_kind"] is None
    assert "no runs of the baseline" in verdict(alone, "coding")["note"]


def test_another_baseline_can_be_named():
    card = eval_models.scorecard(grid("coding") + grid("fast", failing_runs=3), baseline="coding")
    assert card["baseline"] == "coding"
    assert verdict(card, "fast")["success_rate"] is False


# --- held-out tasks: counted and listed apart ---------------------------------------------------

def test_held_out_tasks_are_counted_and_listed_apart():
    held = ("t4",)
    found = grid("sonnet") + grid("coding", failing_all=("t4",))
    found = [Row(**{**row.__dict__, "held_out": row.task in held}) for row in found]
    card = eval_models.scorecard(found)
    assert card["held_out"]["count"] == 1
    assert card["held_out"]["tasks"] == ["t4"]
    assert card["held_out"]["success_rate"] == {"coding": 0.0, "sonnet": 1.0}
    assert card["tasks"]["count"] == 5


# --- cost and the data rule ---------------------------------------------------------------------

def test_cost_is_an_estimate_from_the_price_list_and_local_models_have_none():
    sonnet = [Row("sonnet", "t0", KIND, False, 1, True, 5.0, 1000, 500, "sonnet")]
    local = [Row("coding", "t0", KIND, False, 1, True, 5.0, 1000, 500, "coding")]
    card = eval_models.scorecard(sonnet + local, prices=PRICES, price_day="2026-10-14")
    assert card["kinds"][KIND]["models"]["sonnet"]["cost_usd"] == 0.007
    assert card["kinds"][KIND]["models"]["coding"]["cost_usd"] is None
    assert card["cost"]["estimate"] is True
    assert card["cost"]["prices_read_on"] == "2026-10-14"
    assert "not the bill" in card["cost"]["note"]
    assert "estimate" in eval_models.table(card)


def test_a_model_with_no_price_has_no_cost_never_a_guess():
    found = [Row("haiku", "t0", KIND, False, 1, True, 5.0, 1000, 500, "haiku")]
    card = eval_models.scorecard(found, prices=PRICES)
    assert card["kinds"][KIND]["models"]["haiku"]["cost_usd"] is None


def test_the_report_names_roles_and_aliases_and_never_a_private_id():
    found = [Row(STAND_IN_ID, "t0", KIND, False, 1, True, 5.0, 1, 1, STAND_IN_ID)]
    found += grid("coding") + grid("sonnet")
    card = eval_models.scorecard(found)
    text = json.dumps(card) + eval_models.table(card)
    assert STAND_IN_ID not in text
    assert "another model" in text
    assert "coding" in text and "sonnet" in text


# --- run() ---------------------------------------------------------------------------------------

def task_of(tmp_path, number, kind=KIND):
    folder = tmp_path / f"task{number}"
    folder.mkdir()
    return eval_models.Task(f"t{number}", kind, f"do {PLANTED}", number % 2 == 0, folder)


def test_run_makes_every_model_task_repeat_pair_once(tmp_path):
    seen = []

    def attempt(model, task):
        seen.append((model, task.id))
        return Attempt(True, 1.5, 10, 5, model)

    tasks = [task_of(tmp_path, n) for n in range(2)]
    found = eval_models.run(["coding", "sonnet"], tasks, repeats=3, attempt=attempt)
    assert len(found) == 12 == len(seen)
    assert sorted(set(row.repeat for row in found)) == [1, 2, 3]
    assert {(row.model, row.task) for row in found} == {
        (m, t) for m in ("coding", "sonnet") for t in ("t0", "t1")}
    assert next(row for row in found if row.task == "t0").held_out is True
    assert all(row.seconds == 1.5 and row.input_tokens == 10 for row in found)


def test_run_asks_for_three_repeats_by_default(tmp_path):
    count = []
    eval_models.run(["fast"], [task_of(tmp_path, 1)], attempt=lambda m, t: count.append(1)
                    or Attempt(False, 0.0, 0, 0, ""))
    assert len(count) == 3


def test_a_row_has_no_field_that_can_hold_text():
    assert set(Row.__dataclass_fields__) == {
        "model", "task", "kind", "held_out", "repeat", "passed", "seconds", "input_tokens",
        "output_tokens", "answered", "cost_usd", "ran", "reason"}


# --- real_attempt: the throwaway folder, the runners and the score -------------------------------

def make_task(tmp_path, check, start=None, instruction="Fix it."):
    folder = tmp_path / "task"
    (folder / "start").mkdir(parents=True)
    for name, text in (start or {"a.txt": "old\n"}).items():
        (folder / "start" / name).write_text(text)
    (folder / "check.sh").write_text(check)
    return eval_models.Task("demo", KIND, instruction, False, folder)


def root_with_local(tmp_path):
    root = tmp_path / "root"
    (root / ".qwen").mkdir(parents=True, exist_ok=True)
    (root / ".qwen" / "settings.json").write_text("{}")
    (root / ".factory").mkdir(exist_ok=True)
    (root / ".factory" / "local.env").write_text("LOCAL_BASE_URL=" + SERVER + "\n")
    return root


class Stand:
    """A stand-in runner: it records the job, the folder it works in, and edits the folder."""
    def __init__(self, edit=None, **outcome):
        self.jobs, self.roots, self.edit, self.outcome = [], [], edit, outcome

    def __call__(self, job, root, environ):
        self.jobs.append(job)
        self.roots.append(root)
        if self.edit:
            self.edit(root)
        return routing.Outcome(**{"ok": True, "error": "", "answered": job.model,
                                  "seconds": 2.0, "files_touched": 1,
                                  "tokens": {"input": 7, "output": 3}, **self.outcome})


CHECK = "grep -q new a.txt\n"


def test_the_score_is_the_tasks_check_on_the_folder_the_model_worked_in(tmp_path):
    task = make_task(tmp_path, CHECK)
    local = Stand(edit=lambda root: (root / "a.txt").write_text("new\n"))
    attempt = eval_models.real_attempt(root_with_local(tmp_path), {}, {"local": local})
    done = attempt("coding", task)
    assert done == Attempt(True, done.seconds, 7, 3, "coding")
    assert (task.folder / "start" / "a.txt").read_text() == "old\n"
    assert not local.roots[0].exists()                  # the folder is thrown away
    assert attempt("coding", task).passed is True


def test_no_edit_is_a_failed_run_and_a_failed_runner_is_a_failed_run(tmp_path):
    task = make_task(tmp_path, CHECK)
    attempt = eval_models.real_attempt(root_with_local(tmp_path), {}, {"local": Stand()})
    assert attempt("fast", task).passed is False
    broken = Stand(edit=lambda root: (root / "a.txt").write_text("new\n"), ok=False,
                   error="timed out " + STAND_IN_ID)
    attempt = eval_models.real_attempt(root_with_local(tmp_path), {}, {"local": broken})
    assert attempt("fast", task).passed is False


def test_a_runner_that_raises_is_a_failed_run_not_a_crash(tmp_path):
    def raising(job, root, environ):
        raise routing.RoutingError("no")

    task = make_task(tmp_path, CHECK)
    attempt = eval_models.real_attempt(root_with_local(tmp_path), {}, {"frontier": raising})
    assert attempt("sonnet", task).passed is False


def test_a_writing_task_takes_the_answer_text_when_the_model_wrote_no_file(tmp_path):
    check = 'grep -q "^Add the thing" answer.txt\n'
    task = make_task(tmp_path, check)
    said = Stand(text="Add the thing\n")
    attempt = eval_models.real_attempt(root_with_local(tmp_path), {}, {"local": said})
    assert attempt("fast", task).passed is True


def test_a_file_the_model_wrote_is_not_replaced_by_its_answer_text(tmp_path):
    check = 'grep -q "^Add the thing" answer.txt\n'
    task = make_task(tmp_path, check)
    wrote = Stand(edit=lambda root: (root / "answer.txt").write_text("Add the thing\n"),
                  text="Done.")
    attempt = eval_models.real_attempt(root_with_local(tmp_path), {}, {"local": wrote})
    assert attempt("fast", task).passed is True


def test_roles_run_locally_with_no_cap_and_aliases_on_the_frontier_with_a_cap(tmp_path):
    task = make_task(tmp_path, CHECK)
    local, frontier = Stand(), Stand()
    attempt = eval_models.real_attempt(root_with_local(tmp_path), {},
                                       {"local": local, "frontier": frontier})
    attempt("coding", task)
    attempt("sonnet", task)
    assert [job.model for job in local.jobs] == ["coding"]
    assert [job.model for job in frontier.jobs] == ["sonnet"]
    assert local.jobs[0].cap_usd == 0.0
    assert frontier.jobs[0].cap_usd == eval_models.CAP_USD == 0.5
    prompt = frontier.jobs[0].input_path
    assert prompt.name == "prompt.txt" and not prompt.exists()   # gone with the folder


def test_the_cap_comes_from_the_setting(tmp_path):
    task = make_task(tmp_path, CHECK)
    frontier = Stand()
    attempt = eval_models.real_attempt(root_with_local(tmp_path), {"COMPARE_CAP_USD": "0.25"},
                                       {"frontier": frontier})
    attempt("sonnet", task)
    assert frontier.jobs[0].cap_usd == 0.25


def test_the_real_frontier_runner_always_gets_the_budget_flag(tmp_path):
    calls = []

    def fake(argv, **options):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    task = make_task(tmp_path, CHECK)
    runner = lambda job, root, environ: routing.run_frontier(job, root, environ, run=fake)  # noqa: E731
    attempt = eval_models.real_attempt(root_with_local(tmp_path), {}, {"frontier": runner})
    assert attempt("sonnet", task).passed is False
    assert calls and "--max-budget-usd" in calls[0]
    assert calls[0][calls[0].index("--max-budget-usd") + 1] == "0.50"


def test_an_unknown_model_is_refused_without_showing_it(tmp_path):
    task = make_task(tmp_path, CHECK)
    attempt = eval_models.real_attempt(root_with_local(tmp_path), {}, {})
    with pytest.raises(eval_models.EvalError) as error:
        attempt(STAND_IN_ID, task)
    assert STAND_IN_ID not in str(error.value)


def test_no_prompt_answer_or_id_reaches_the_rows_or_the_report(tmp_path):
    task = make_task(tmp_path, CHECK, instruction=f"Do {PLANTED} now.")
    local = Stand(edit=lambda root: (root / "a.txt").write_text("new\n"),
                  text=f"{PLANTED} answer", answered=STAND_IN_ID, error=PLANTED + STAND_IN_ID)
    attempt = eval_models.real_attempt(root_with_local(tmp_path), {}, {"local": local})
    found = eval_models.run(["coding"], [task], repeats=2, attempt=attempt)
    card = eval_models.scorecard(found)
    everything = json.dumps([row.__dict__ for row in found]) + json.dumps(card) \
        + eval_models.table(card)
    assert PLANTED not in everything and STAND_IN_ID not in everything


# --- main ---------------------------------------------------------------------------------------

def stand_in(model, task):
    return Attempt(model != "coding", 4.0 if model == "sonnet" else 6.0, 100, 50, model)


def go(project, argv, environ=None, capsys=None):
    code = eval_models.main(argv, project, environ or {}, attempt=stand_in,
                            tasks=project / "tasks")
    return code, capsys.readouterr()


def test_main_writes_the_scorecard_and_prints_a_table(project, capsys):
    code, out = go(project, ["--models", "coding,fast,sonnet", "--repeats", "2"], capsys=capsys)
    assert code == 0
    written = json.loads((project / ".factory" / "reports" / "models-scorecard.json").read_text())
    assert written["models"] == ["coding", "fast", "sonnet"]
    assert written["baseline"] == "sonnet" and written["repeats"] == 2
    assert written["kinds"][KIND]["models"]["coding"]["thresholds"]["keeps_kind"] is False
    assert written["kinds"][KIND]["models"]["fast"]["thresholds"]["keeps_kind"] is True
    for word in ("coding", "fast", "sonnet", KIND, "estimate", "held out"):
        assert word in out.out
    assert PLANTED not in out.out and PLANTED not in json.dumps(written)


def test_main_reads_models_and_repeats_from_the_environment_then_the_settings(project, capsys):
    (project / ".factory" / "config.env").write_text("COMPARE_MODELS=fast\nCOMPARE_REPEATS=1\n")
    go(project, [], capsys=capsys)
    card = json.loads((project / ".factory" / "reports" / "models-scorecard.json").read_text())
    assert card["models"] == ["fast"] and card["repeats"] == 1
    go(project, [], {"MODELS": "coding,sonnet", "REPEATS": "2"}, capsys)
    card = json.loads((project / ".factory" / "reports" / "models-scorecard.json").read_text())
    assert card["models"] == ["coding", "sonnet"] and card["repeats"] == 2


def test_main_defaults_are_the_three_models_and_three_repeats(project, capsys):
    go(project, [], capsys=capsys)
    card = json.loads((project / ".factory" / "reports" / "models-scorecard.json").read_text())
    assert card["models"] == ["coding", "fast", "sonnet"] and card["repeats"] == 3


@pytest.mark.parametrize("argv", [["--models", STAND_IN_ID], ["--models", "coding,,fast"],
                                  ["--repeats", "0"], ["--repeats", "x"], ["--repeats", "11"]])
def test_main_refuses_a_wrong_model_or_repeat_with_one_line(project, capsys, argv):
    code, out = go(project, argv, capsys=capsys)
    assert code == 2
    assert STAND_IN_ID not in out.err and len(out.err.strip().splitlines()) == 1
    assert not (project / ".factory" / "reports").exists()


def test_main_says_before_it_runs_what_it_will_spend(project, capsys):
    _, out = go(project, ["--models", "coding,sonnet", "--repeats", "2"], capsys=capsys)
    first = out.out.splitlines()[0]
    assert "2 models" in first and "2 tasks" in first and "2 repeats" in first
    assert "0.50" in first


def test_a_bad_cap_setting_is_refused_without_showing_it(project, capsys):
    code, out = go(project, [], {"COMPARE_CAP_USD": STAND_IN_ID}, capsys)
    assert code == 2 and STAND_IN_ID not in out.err


def test_the_reports_folder_is_not_committed():
    ignored = (Path(__file__).resolve().parents[2] / ".gitignore").read_text().splitlines()
    assert ".factory/reports/" in ignored


def test_the_module_matches_the_spec_values():
    assert eval_models.BASELINE == "sonnet" and eval_models.REPEATS == 3
    assert eval_models.KINDS == ("commit-message", "pr-summary", "unit-test", "single-file-fix",
                                 "small-feature")
    assert eval_models.RATE_SHARE == (9, 10) and eval_models.TIME_FACTOR == 2
    assert re.fullmatch(r"\d+\.\d+", f"{eval_models.CAP_USD}")
    assert shutil.which("sh")


# --- final-review fixes (P5-S9a) ----------------------------------------------------------------

@pytest.mark.parametrize(("run_max", "shown"), [("0.20", "0.20"), ("5", "0.50")])
def test_main_spends_no_more_than_run_max_usd_on_one_run(project, capsys, run_max, shown):
    """Plan 4b's rule: the lower of RUN_MAX_USD and the comparison's own cap."""
    (project / ".factory" / "config.env").write_text(f"RUN_MAX_USD={run_max}\n")
    eval_models.main(["--models", "sonnet", "--repeats", "1"], project, {}, attempt=stand_in,
                     tasks=project / "tasks")
    first = capsys.readouterr().out.splitlines()[0]
    assert f"stops above ${shown}" in first


def test_the_real_attempt_gets_the_lower_run_max_usd(tmp_path):
    calls = []

    def fake(argv, **options):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    root = root_with_local(tmp_path)
    (root / ".factory" / "config.env").write_text("RUN_MAX_USD=0.20\n")
    task = make_task(tmp_path, CHECK)
    runner = lambda job, work, environ: routing.run_frontier(job, work, environ, run=fake)  # noqa: E731
    eval_models.real_attempt(root, {}, {"frontier": runner})("sonnet", task)
    assert calls[0][calls[0].index("--max-budget-usd") + 1] == "0.20"


def test_the_cost_note_says_the_frontier_figure_counts_the_cache():
    note = eval_models.COST_NOTE
    assert "Claude Code's own figure" in note and "cache" in note
    assert "is not counted" not in note and "not the bill" in note


# --- model and effort pairs (P5-S13) -------------------------------------------------------------

@pytest.mark.parametrize(("name", "pair"), [("sonnet@low", ("sonnet", "low")),
                                            ("fast@off", ("fast", "off")),
                                            ("fast@medium", ("fast", "medium")),
                                            ("coding", ("coding", ""))])
def test_split_accepts_the_allowed_pairs_only(name, pair):
    assert eval_models.split(name) == pair
    assert eval_models.label(name) == name


@pytest.mark.parametrize("name", ["sonnet@off", "fast@on", "gpt@low", "sonnet@", "@low",
                                  "sonnet@low@high", "sonnet@HIGH", STAND_IN_ID + "@low",
                                  "fast@" + STAND_IN_ID])
def test_split_refuses_anything_else_without_showing_it(name):
    with pytest.raises(eval_models.EvalError) as error:
        eval_models.split(name)
    assert STAND_IN_ID not in str(error.value) and "gpt" not in str(error.value)
    assert eval_models.label(name) == eval_models.OTHER


def test_a_repeated_pair_runs_once(tmp_path):
    """Review Focus 5: `--models sonnet@low,sonnet@low` runs once, one cell."""
    assert eval_models.parse_models("coding@off,fast@off,sonnet@low,sonnet@low,fast@off") == [
        "coding@off", "fast@off", "sonnet@low"]
    seen = []

    def attempt(model, task):
        seen.append(model)
        return Attempt(True, 1.0, 0, 0, "sonnet")

    models = eval_models.parse_models("sonnet@low,sonnet@low")
    found = eval_models.run(models, [task_of(tmp_path, 1)], repeats=2, attempt=attempt)
    assert seen == ["sonnet@low", "sonnet@low"]
    card = eval_models.scorecard(found, "sonnet@low")
    assert list(card["kinds"][KIND]["models"]) == ["sonnet@low"]


def test_real_attempt_passes_the_effort_to_the_runner(tmp_path):
    task = make_task(tmp_path, CHECK)
    local, frontier = Stand(), Stand()
    attempt = eval_models.real_attempt(root_with_local(tmp_path), {},
                                       {"local": local, "frontier": frontier})
    attempt("sonnet@low", task)
    attempt("fast@off", task)
    attempt("sonnet", task)
    assert [(job.model, job.effort) for job in frontier.jobs] == [("sonnet", "low"),
                                                                  ("sonnet", "")]
    assert [(job.model, job.effort) for job in local.jobs] == [("fast", "off")]
    assert frontier.jobs[0].cap_usd == 0.5 and local.jobs[0].cap_usd == 0.0


def test_real_attempt_sends_a_local_effort(tmp_path):
    task = make_task(tmp_path, CHECK)
    local = Stand()
    eval_models.real_attempt(root_with_local(tmp_path), {}, {"local": local})(
        "coding@medium", task)
    assert (local.jobs[0].model, local.jobs[0].effort) == ("coding", "medium")


def test_the_scorecard_compares_to_the_named_baseline():
    card = eval_models.scorecard(grid("sonnet@high", seconds=10.0)
                                 + grid("sonnet@low", seconds=21.0), "sonnet@high")
    assert card["baseline"] == "sonnet@high"
    assert verdict(card, "sonnet@high") == {"baseline": True}
    assert verdict(card, "sonnet@low")["missed"] == ["median time"]
    assert "sonnet@low" in eval_models.table(card)


def test_main_takes_the_baseline_from_the_setting(project, capsys):
    code, out = go(project, ["--models", "sonnet@low,sonnet@high", "--repeats", "1"],
                   {"COMPARE_BASELINE": "sonnet@high"}, capsys)
    assert code == 0
    card = json.loads((project / ".factory" / "reports" / "models-scorecard.json").read_text())
    assert card["baseline"] == "sonnet@high"
    assert card["models"] == ["sonnet@low", "sonnet@high"]
    assert card["kinds"][KIND]["models"]["sonnet@high"]["thresholds"] == {"baseline": True}
    assert "keeps_kind" in card["kinds"][KIND]["models"]["sonnet@low"]["thresholds"]
    (project / ".factory" / "config.env").write_text("COMPARE_BASELINE=sonnet@low\n")
    go(project, ["--models", "sonnet@low,sonnet@high", "--repeats", "1"], capsys=capsys)
    card = json.loads((project / ".factory" / "reports" / "models-scorecard.json").read_text())
    assert card["baseline"] == "sonnet@low"


@pytest.mark.parametrize("baseline", ["sonnet@high", "opus", STAND_IN_ID])
def test_a_baseline_not_in_the_run_is_refused_before_any_run_starts(project, capsys, baseline):
    started = []

    def attempt(model, task):
        started.append(model)
        return stand_in(model, task)

    code = eval_models.main(["--models", "sonnet@low,fast@off", "--repeats", "1"], project,
                            {"COMPARE_BASELINE": baseline}, attempt=attempt,
                            tasks=project / "tasks")
    out = capsys.readouterr()
    assert code == 2 and started == [] and out.out == ""
    assert "COMPARE_BASELINE" in out.err and STAND_IN_ID not in out.err
    assert len(out.err.strip().splitlines()) == 1
    with pytest.raises(eval_models.EvalError):
        eval_models.baseline_of({"COMPARE_BASELINE": baseline}, ["sonnet@low", "fast@off"])


def test_the_worst_case_counts_each_frontier_pair_as_its_own_model():
    assert eval_models.worst_case(["sonnet@low", "sonnet@high", "fast@off", "coding"], 2, 3,
                                  0.5) == 2 * 2 * 3 * 0.5


def test_a_pair_is_priced_as_its_model():
    cost = eval_models.scorecard(grid("sonnet@low") + grid("sonnet"), "sonnet", PRICES)
    low = cost["kinds"][KIND]["models"]["sonnet@low"]
    assert low["cost_usd"] == cost["kinds"][KIND]["models"]["sonnet"]["cost_usd"]


def test_the_baseline_is_a_setting_with_a_comment():
    config = (Path(__file__).resolve().parents[2] / ".factory" / "config.env").read_text()
    lines = config.splitlines()
    at = lines.index("COMPARE_BASELINE=sonnet")
    assert lines[at - 1].startswith("# ")
    assert "COMPARE_BASELINE" in eval_models.SETTINGS


def test_the_default_baseline_may_be_left_out_as_before(project, capsys):
    """A run of local models alone still works: no verdicts, as before 5c."""
    code, _ = go(project, ["--models", "fast@off", "--repeats", "1"], capsys=capsys)
    assert code == 0
    card = json.loads((project / ".factory" / "reports" / "models-scorecard.json").read_text())
    assert card["baseline"] == "sonnet"
    assert card["kinds"][KIND]["models"]["fast@off"]["thresholds"]["keeps_kind"] is None


# --- fix round 1 (P5-S13) ------------------------------------------------------------------------

@pytest.mark.parametrize("environ", [{}, {"COMPARE_BASELINE": "sonnet"}])
def test_a_frontier_run_without_its_baseline_is_refused_before_any_run(project, capsys,
                                                                       environ):
    """The default baseline may be left out only by a run of local models alone: a frontier run
    without it would spend money and give no verdicts."""
    started = []

    def attempt(model, task):
        started.append(model)
        return stand_in(model, task)

    code = eval_models.main(["--models", "fast@off,sonnet@low,sonnet@high", "--repeats", "1"],
                            project, environ, attempt=attempt, tasks=project / "tasks")
    out = capsys.readouterr()
    assert code == 2 and started == [] and out.out == ""
    assert "COMPARE_BASELINE" in out.err and len(out.err.strip().splitlines()) == 1
    assert not (project / ".factory" / "reports").exists()


def test_a_local_only_run_with_the_default_baseline_still_starts(project, capsys):
    started = []

    def attempt(model, task):
        started.append(model)
        return stand_in(model, task)

    code = eval_models.main(["--models", "fast@off,coding", "--repeats", "1"], project, {},
                            attempt=attempt, tasks=project / "tasks")
    assert code == 0 and started


def test_the_scorecard_names_its_baseline_through_label():
    card = eval_models.scorecard(grid("sonnet"), STAND_IN_ID)
    assert card["baseline"] == eval_models.OTHER
