"""Fix 2 of `make eval-models`: the frontier run may really run python3 (a command-line rule,
not a settings file), and a run that did not pass says why in one fixed word. Stand-ins only."""
import json

import pytest

import eval_models
import routing
from eval_models import Attempt, Row
from test_eval_models import CHECK, KIND, Stand, make_task, root_with_local, task_of

RULE = "Bash(python3:*)"


# --- the command-line rule --------------------------------------------------------------------

def test_a_command_with_no_rules_is_what_it_was():
    assert routing.frontier_command("p", "sonnet", 0.5) == [
        "claude", "-p", "p", "--model", "sonnet", "--max-budget-usd", "0.50",
        "--output-format", "json", "--permission-mode", "acceptEdits",
        "--no-session-persistence"]
    assert routing.frontier_command("p", "sonnet", 0.5, ()) == routing.frontier_command(
        "p", "sonnet", 0.5)


def test_each_rule_is_its_own_argument_after_allowed_tools():
    command = routing.frontier_command("p", "sonnet", 0.5, (RULE, "Bash(ls:*)"))
    at = command.index("--allowedTools")
    assert command[at + 1:at + 3] == [RULE, "Bash(ls:*)"]
    assert command[:at] == routing.frontier_command("p", "sonnet", 0.5)


def test_a_job_has_no_rules_unless_it_is_given_some(tmp_path):
    assert routing.Job("eval", tmp_path, None, None).allow == ()


def test_run_frontier_passes_the_rules_of_the_job(tmp_path):
    ask = tmp_path / "p.txt"
    ask.write_text("hi")
    seen = []

    class Done:
        returncode, stdout, stderr = 0, "{}", ""

    def run(argv, **kw):
        seen.append(argv)
        return Done()

    job = routing.Job("eval", ask, None, None, model="sonnet", cap_usd=0.5, allow=(RULE,))
    routing.run_frontier(job, tmp_path, {}, run=run)
    assert seen[0][seen[0].index("--allowedTools") + 1] == RULE


def test_the_frontier_eval_job_carries_the_rule_and_no_settings_file_is_written(tmp_path):
    task = make_task(tmp_path, CHECK)
    seen = []
    stand = Stand(edit=lambda root: seen.append(sorted(
        p.name for p in root.rglob("*") if ".git" not in p.parts)))
    eval_models.real_attempt(root_with_local(tmp_path), {}, {"frontier": stand})("sonnet", task)
    assert eval_models.FRONTIER_ALLOW == (RULE,)
    assert stand.jobs[0].allow == (RULE,)
    assert "settings.json" not in seen[0] and ".claude" not in seen[0]
    assert not hasattr(eval_models, "FRONTIER_SETTINGS")


def test_a_local_job_has_no_rules(tmp_path):
    task = make_task(tmp_path, CHECK)
    stand = Stand()
    eval_models.real_attempt(root_with_local(tmp_path), {}, {"local": stand})("coding", task)
    assert stand.jobs[0].allow == ()


# --- the reason word --------------------------------------------------------------------------

def row(reason="", passed=False, model="coding", n=1, ran=True):
    return Row(model, f"t{n}", KIND, False, 1, passed, 1.0, 0, 0, "", None, ran, reason)


@pytest.mark.parametrize("word", ["", "set-up", "runner", "check"])
def test_a_row_takes_the_four_words(word):
    assert row(word).reason == word


@pytest.mark.parametrize("word", ["timed out", "Check", "x", None, "set-up "])
def test_a_row_refuses_any_other_value(word):
    with pytest.raises(ValueError):
        row(word)


def test_the_reason_is_a_field_of_attempt_and_row():
    assert Attempt(False, 1.0, 0, 0, "").reason == ""
    assert "reason" in Row.__dataclass_fields__


def test_a_runner_that_raises_or_fails_is_runner_and_a_failed_check_is_check(tmp_path):
    task = make_task(tmp_path, CHECK)

    def raising(job, root, environ):
        raise routing.RoutingError("no")

    got = eval_models.real_attempt(root_with_local(tmp_path), {}, {"frontier": raising})
    assert got("sonnet", task).reason == "runner"
    bad = Stand(ok=False, error="x")
    got = eval_models.real_attempt(root_with_local(tmp_path), {}, {"local": bad})
    assert got("coding", task).reason == "runner"
    got = eval_models.real_attempt(root_with_local(tmp_path), {}, {"local": Stand()})
    done = got("coding", task)                          # ended fine, the file is still old
    assert done.passed is False and done.reason == "check"
    good = Stand(edit=lambda r: (r / "a.txt").write_text("new\n"))
    done = eval_models.real_attempt(root_with_local(tmp_path), {}, {"local": good})(
        "coding", task)
    assert done.passed and done.reason == ""


def test_a_folder_that_cannot_be_set_up_is_set_up_not_a_crash(tmp_path, monkeypatch):
    task = make_task(tmp_path, CHECK)

    def broken(root, work, local):
        raise eval_models.EvalError("set-up failed: OSError")

    monkeypatch.setattr(eval_models, "_prepare", broken)
    ran = Stand()
    done = eval_models.real_attempt(root_with_local(tmp_path), {}, {"local": ran})(
        "coding", task)
    assert done.passed is False and done.reason == "set-up" and not ran.jobs


def test_run_copies_the_reason_into_the_row_and_not_run_has_none(tmp_path):
    one = task_of(tmp_path, 1)
    found = eval_models.run(["coding"], [one], repeats=1,
                            attempt=lambda m, t: Attempt(False, 1.0, 0, 0, "", None, "check"))
    assert found[0].reason == "check"
    capped = eval_models.run(["sonnet"], [one], repeats=1,
                             attempt=lambda m, t: Attempt(True, 1.0, 0, 0, m, 0.5),
                             run_cap=0.5, total_cap=0.1)
    assert capped[0].reason == "" and not capped[0].ran


# --- what is printed --------------------------------------------------------------------------

def test_the_scorecard_holds_the_reason_counts_and_the_table_the_line():
    rows = [row("set-up", n=1), row("runner", n=2), row("set-up", n=3),
            row("check", model="fast", n=1), row("", True, model="fast", n=2)]
    card = eval_models.scorecard(rows)
    assert card["reasons"]["coding"] == {"runs": 3, "set-up": 2, "runner": 1, "check": 0}
    assert card["reasons"]["fast"] == {"runs": 2, "set-up": 0, "runner": 0, "check": 1}
    text = eval_models.table(card)
    line = ("coding: every run failed before the check; look at the set-up "
            "(for a local role: make ai-tools-local).")
    assert line in text and "fast: every run failed" not in text
    assert json.loads(json.dumps(card))["reasons"] == card["reasons"]


def test_one_run_that_got_to_the_check_means_no_line():
    card = eval_models.scorecard([row("set-up", n=1), row("check", n=2)])
    assert "every run failed" not in eval_models.table(card)


def test_main_prints_not_passed_with_the_reason(project, capsys):
    def attempt(model, task):
        return Attempt(False, 1.0, 0, 0, "", None, "set-up")

    code = eval_models.main(["--models", "coding", "--repeats", "1"], project, {},
                            attempt=attempt, tasks=project / "tasks")
    out = capsys.readouterr().out
    assert code == 0 and "not passed (set-up)" in out
    assert "coding: every run failed before the check" in out
    card = json.loads((project / ".factory" / "reports" / "models-scorecard.json").read_text())
    assert card["reasons"]["coding"]["set-up"] == card["reasons"]["coding"]["runs"]
