"""The spending limit and `make budget` (budget.py). Amounts here are made up for the tests."""
import json
import subprocess
from datetime import UTC, datetime

import budget
import events
import run_hooks
from make_helpers import makefile_text
from test_makefile_values import ROOT, run

NOW = datetime(2026, 10, 19, 0, 30, tzinfo=UTC)        # a Monday, 30 minutes after midnight


def usage(ts, cost):
    return {"ts": ts, "event": "model_usage", "task_id": "t", "run_id": "r", "session_id": "s",
            "actor": "agent", "data": {"model": "m", "cost_usd": cost}}


def write_log(root, lines):
    log = root / ".factory" / "log" / "events.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("".join(json.dumps(line) + "\n" for line in lines))


def git_repo(root):
    subprocess.run(["git", "init", "-q", str(root)], check=True)


def test_spent_counts_the_utc_day_and_the_iso_week_across_midnight_and_a_week_change():
    lines = [usage("2026-10-12T10:00:00Z", 5.0),       # the week before
             usage("2026-10-18T23:59:59Z", 1.0),       # Sunday, one second before the new week
             usage("2026-10-19T00:00:00Z", 2.0),       # Monday, in the day and in the week
             usage("2026-10-19T00:10:00Z", 0.5),
             {"ts": "2026-10-19T00:11:00Z", "event": "check_step", "data": {"duration_ms": 1}}]
    got = budget.spent(lines, NOW)
    assert got["day"] == (2.5, 0)
    assert got["week"] == (2.5, 0)
    later = budget.spent(lines, datetime(2026, 10, 18, 23, 59, 59, tzinfo=UTC))
    assert later["day"] == (1.0, 0)
    assert later["week"] == (6.0, 0)         # Sunday is the last day of week 42


def test_a_null_cost_is_counted_as_unknown_and_never_as_zero():
    lines = [usage("2026-10-19T00:05:00Z", None), usage("2026-10-19T00:06:00Z", 1.0),
             usage("2026-10-14T00:06:00Z", None)]
    got = budget.spent(lines, NOW)
    assert got["day"] == (1.0, 1)
    assert got["week"] == (1.0, 1)


def test_lines_with_odd_values_do_not_break_the_sum():
    lines = [usage("not a time", 1.0), usage(5, 1.0), usage("2026-10-19T00:05:00Z", "ten"),
             usage("2026-10-19T00:05:00Z", True), {"event": "model_usage", "data": 3},
             usage("2026-10-19T00:05:00Z", 0.25)]
    assert budget.spent(lines, NOW)["day"][0] == 0.25


def test_limits_read_from_the_mapping_and_the_file_and_empty_means_none(tmp_path):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "config.env").write_text(
        "BUDGET_DAY_USD=0.5\nBUDGET_WEEK_USD=\nRUN_MAX_USD=0.01\n")
    limits, notes = budget.read_limits(tmp_path, {})
    assert limits == budget.Limits(day=0.5, week=None, run=0.01) and notes == []
    limits, _ = budget.read_limits(tmp_path, {"BUDGET_WEEK_USD": "2"})
    assert limits.week == 2.0


def test_a_bad_setting_is_named_and_treated_as_no_limit(tmp_path):
    for bad in ("10$", "-5", "ten", "0", "1e3", "nan", "inf"):
        limits, notes = budget.read_limits(tmp_path, {"BUDGET_DAY_USD": bad})
        assert limits.day is None, bad
        assert len(notes) == 1 and "BUDGET_DAY_USD" in notes[0], bad


def test_over_names_the_first_period_that_is_reached():
    limits = budget.Limits(day=1.0, week=3.0, run=None)
    assert budget.over(limits, {"day": (0.5, 0), "week": (2.0, 0)}) is None
    assert budget.over(limits, {"day": (1.0, 0), "week": (2.0, 0)}) == ("day", 1.0, 1.0)
    assert budget.over(limits, {"day": (0.5, 0), "week": (3.5, 0)}) == ("week", 3.5, 3.0)
    assert budget.over(budget.Limits(None, None, None), {"day": (9.0, 0), "week": (9.0, 0)}) is None


def test_run_args_is_the_tools_flag_or_nothing():
    assert budget.run_args(budget.Limits(None, None, 0.05)) == ["--max-budget-usd", "0.05"]
    assert budget.run_args(budget.Limits(1.0, 2.0, None)) == []


def test_check_lets_the_prompt_through_when_the_log_cannot_be_read(tmp_path):
    (tmp_path / ".factory" / "log" / "events.jsonl").mkdir(parents=True)    # a folder
    refusal, notes = budget.check(tmp_path, {"BUDGET_DAY_USD": "0.01"}, NOW)
    assert refusal is None
    assert len(notes) == 1 and "goes through" in notes[0]


def test_check_with_no_limit_reads_nothing_and_says_nothing(tmp_path):
    assert budget.check(tmp_path, {}, NOW) == (None, [])


def test_a_missing_log_is_no_spending_not_a_problem(tmp_path):
    assert budget.check(tmp_path, {"BUDGET_DAY_USD": "0.01"}, NOW) == (None, [])


def test_the_refusal_line_names_the_period_the_amounts_and_make_budget(tmp_path):
    write_log(tmp_path, [usage("2026-10-19T00:05:00Z", 0.02)])
    line, _ = budget.check(tmp_path, {"BUDGET_DAY_USD": "0.01"}, NOW)
    assert "day" in line and "0.02" in line and "0.01" in line and "make budget" in line
    assert "\n" not in line and "money charged" not in line


def test_the_refusal_line_on_a_subscription_never_calls_it_money_spent(tmp_path):
    write_log(tmp_path, [usage("2026-10-19T00:05:00Z", 0.02)])
    line, _ = budget.check(tmp_path, {"BUDGET_DAY_USD": "0.01", "BILLING": "subscription"}, NOW)
    assert "API-equivalent cost; on a subscription this is not money charged" in line
    assert "spent" not in line.lower() and "allowance" in line


def test_the_prompt_hook_refuses_over_the_limit_and_writes_one_event(tmp_path):
    git_repo(tmp_path)
    write_log(tmp_path, [usage(datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), 0.02)])
    code, out, err = run_hooks.prompt({"session_id": "s1", "prompt": "greeting"}, tmp_path,
                                      {"BUDGET_DAY_USD": "0.01"})
    assert code == 2 and out == "" and "day" in err and "make budget" in err
    assert len(err.strip().splitlines()) == 1
    found = [x for x in events.read_events(tmp_path / ".factory" / "log" / "events.jsonl")[0]
             if x["event"] == "budget_refused"]
    assert len(found) == 1
    assert found[0]["data"] == {"period": "day", "spent_usd": 0.02, "limit_usd": 0.01}
    assert events.problems(found[0]) == []
    assert "greeting" not in json.dumps(found[0])


def test_the_prompt_hook_under_the_limit_or_with_none_lets_it_through_without_an_event(tmp_path):
    git_repo(tmp_path)
    write_log(tmp_path, [usage(datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), 0.02)])
    for env in ({"BUDGET_DAY_USD": "0.5"}, {}):
        assert run_hooks.prompt({"session_id": "s1", "prompt": "hi"}, tmp_path, env) == (0, "", "")
    kinds = [x["event"] for x in events.read_events(
        tmp_path / ".factory" / "log" / "events.jsonl")[0]]
    assert "budget_refused" not in kinds


def test_a_crash_in_the_check_never_blocks_the_prompt(tmp_path, monkeypatch):
    git_repo(tmp_path)

    def boom(*args, **kwargs):
        raise RuntimeError("secret detail")
    monkeypatch.setattr(budget, "evaluate", boom)
    code, out, err = run_hooks.prompt({"session_id": "s1", "prompt": "hi"}, tmp_path,
                                      {"BUDGET_DAY_USD": "0.01"})
    assert code == 0 and out == ""
    assert len(err.strip().splitlines()) == 1 and "goes through" in err
    assert "secret detail" not in err


def test_a_bad_setting_gives_one_line_and_the_prompt_goes_through(tmp_path):
    git_repo(tmp_path)
    code, _, err = run_hooks.prompt({"session_id": "s1", "prompt": "hi"}, tmp_path,
                                    {"BUDGET_DAY_USD": "10$"})
    assert code == 0 and "BUDGET_DAY_USD" in err and len(err.strip().splitlines()) == 1


def test_make_budget_with_no_limits_says_no_limit_set_for_each_period(tmp_path, capsys):
    assert budget.main(tmp_path, {}, NOW) == 0
    out = capsys.readouterr().out.splitlines()
    assert len([x for x in out if "no limit set" in x]) == 3     # day, week, run
    assert any(x.startswith("day") for x in out) and any(x.startswith("week") for x in out)


def test_make_budget_shows_usage_limit_and_unknown_costs(tmp_path, capsys):
    write_log(tmp_path, [usage("2026-10-19T00:05:00Z", 0.02),
                         usage("2026-10-19T00:06:00Z", None)])
    budget.main(tmp_path, {"BUDGET_DAY_USD": "0.01", "BUDGET_WEEK_USD": "1"}, NOW)
    out = capsys.readouterr().out
    day = next(x for x in out.splitlines() if x.startswith("day"))
    assert "0.02" in day and "0.01" in day and "unknown costs: 1" in day and "estimate" in day
    assert "no limit set" in next(x for x in out.splitlines() if x.startswith("run"))


def test_make_budget_on_a_subscription_uses_the_report_wording(tmp_path, capsys):
    budget.main(tmp_path, {"BILLING": "subscription"}, NOW)
    out = capsys.readouterr().out
    assert "API-equivalent cost; on a subscription this is not money charged" in out
    assert "spent" not in out.lower()


def test_make_budget_hands_its_values_over_and_is_phony(tmp_path):
    words = run(tmp_path, "budget", BUDGET_DAY_USD="0.01", RUN_MAX_USD="0.02")
    assert words[-1].endswith("budget.py")
    makefile = makefile_text()
    for name in ("BUDGET_DAY_USD", "BUDGET_WEEK_USD", "RUN_MAX_USD"):
        assert f"budget: export {name} := $({name})" in makefile
    assert " budget " in makefile.split(".PHONY:")[1].splitlines()[0] + " "


def test_the_starter_ships_the_three_settings_empty_and_the_guide_names_them():
    config = (ROOT / ".factory" / "config.env").read_text().splitlines()
    for name in ("BUDGET_DAY_USD", "BUDGET_WEEK_USD", "RUN_MAX_USD"):
        assert f"{name}=" in config
    guide = (ROOT / "docs" / "guides" / "the-gate.md").read_text()
    events_guide = (ROOT / "docs" / "guides" / "events.md").read_text()
    for name in ("BUDGET_DAY_USD", "BUDGET_WEEK_USD", "RUN_MAX_USD"):
        assert name in guide
    assert "make budget" in events_guide and "budget_refused" in events_guide
    assert "not verified (needs a person's interactive session)" in events_guide


def test_the_log_is_read_back_only_to_the_start_of_the_week(tmp_path, monkeypatch):
    old = [usage("2026-09-01T10:00:00Z", 9.0)] * 3000
    new = [usage("2026-10-19T00:05:00Z", 0.25), usage("2026-10-19T00:06:00Z", 0.5)]
    write_log(tmp_path, [*old, *new])
    log = tmp_path / ".factory" / "log" / "events.jsonl"
    assert log.stat().st_size > 400_000
    monkeypatch.setattr(budget, "CHUNK", 4096)
    parsed = []
    real = json.loads
    monkeypatch.setattr(budget.json, "loads", lambda text: parsed.append(1) or real(text))
    lines = budget._read(tmp_path, NOW)
    assert budget.spent(lines, NOW)["week"] == (0.75, 0)
    assert len(lines) < 200          # a few chunks, not the 3000 old lines
    assert len(parsed) < 250         # not one parse for each of the 3000 old lines


def test_a_log_that_is_all_this_week_is_read_whole(tmp_path, monkeypatch):
    write_log(tmp_path, [usage("2026-10-19T00:05:00Z", 0.1)] * 200)
    monkeypatch.setattr(budget, "CHUNK", 1000)
    assert budget.spent(budget._read(tmp_path, NOW), NOW)["day"][0] == 20.0


def test_run_args_pass_the_settings_own_text_and_huge_numbers_are_refused(tmp_path):
    limits, _ = budget.read_limits(tmp_path, {"RUN_MAX_USD": "3"})
    assert budget.run_args(limits) == ["--max-budget-usd", "3"]
    limits, _ = budget.read_limits(tmp_path, {"RUN_MAX_USD": "0.10"})
    assert budget.run_args(limits) == ["--max-budget-usd", "0.10"]
    huge = "9" * 400
    limits, notes = budget.read_limits(tmp_path, {"BUDGET_DAY_USD": huge, "RUN_MAX_USD": huge})
    assert limits.day is None and limits.run is None and len(notes) == 2


def test_a_bad_billing_value_is_named_in_one_line_by_make_budget_and_the_hook(tmp_path, capsys):
    budget.main(tmp_path, {"BILLING": "monthly"}, NOW)
    assert "BILLING is 'monthly'" in capsys.readouterr().err
    _, notes = budget.evaluate(tmp_path, {"BILLING": "monthly", "BUDGET_DAY_USD": "5"}, NOW)
    assert sum("BILLING is 'monthly'" in note for note in notes) == 1


def test_importing_the_hooks_does_not_load_the_report_modules():
    import sys
    code = ("import sys; sys.path.insert(0, 'factory/scripts'); import run_hooks; "
            "print([m for m in ('budget', 'weekly_numbers', 'report') if m in sys.modules])")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                         check=True).stdout
    assert out.strip() == "[]"
