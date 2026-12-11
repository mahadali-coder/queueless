import csv
import json
import re
import shutil
import subprocess
from pathlib import Path

import cc_compat
import cc_eval_runner
import cc_generate
import pytest

import compat_core
import validators
from make_helpers import makefile_text

ROOT = Path(__file__).resolve().parents[2]
TOKENS = {"inputTokens": 5, "outputTokens": 100, "cacheReadInputTokens": 0,
          "cacheCreationInputTokens": 0, "costUSD": 0.01}


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "root"
    (folder / "factory" / "ai-tools").mkdir(parents=True)
    shutil.copy(ROOT / cc_generate.RECORD, folder / cc_generate.RECORD)
    shutil.copytree(ROOT / "factory" / "validators", folder / "factory" / "validators")
    assert cc_generate.main([], folder) == 0
    return folder


def cases(root, tmp_path, change=None):
    prompts = {p.name: p.body for p in validators.load_all(root / "factory" / "validators")}
    rows = [{"row_id": f"case-{n}|{name}|1", "checker": name, "prompt": prompts[name],
             "input": f"## Change\n+line {n}\n"} for n, name in enumerate(validators.NAMES)]
    if change:
        rows[0]["prompt"] = change
    path = tmp_path / "cases.csv"
    with open(path, "w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]), quoting=csv.QUOTE_ALL)
        writer.writeheader()
        writer.writerows(rows)
    return {"EVAL_CASES": str(path), "EVAL_ANSWERS": str(tmp_path / "answers.jsonl")}


def test_the_runner_asks_each_agent_once_and_writes_one_answer_per_row(root, tmp_path, capsys):
    calls = []

    def ask(work, agent, text):
        calls.append((agent, text, sorted(p.name for p in (work / ".claude" / "agents").iterdir()),
                      [p.name for p in work.iterdir()]))
        return '{"validator": "x"}', 0.01, {"claude-opus-5-5": TOKENS}

    environ = cases(root, tmp_path)
    assert cc_eval_runner.main(environ, ask, root) == 0
    assert [call[0] for call in calls] == [f"{name}-checker" for name in validators.NAMES]
    assert calls[0][1] == "## Change\n+line 0\n"      # the case only; the agent has the prompt
    assert len(calls[0][2]) == 5 and calls[0][3] == [".claude"]
    lines = [json.loads(line) for line in open(environ["EVAL_ANSWERS"], encoding="utf-8")]
    assert [line["row_id"] for line in lines] == [f"case-{n}|{name}|1"
                                                  for n, name in enumerate(validators.NAMES)]
    assert lines[0]["output"] == '{"validator": "x"}'
    assert "5 calls" in capsys.readouterr().err


def test_the_runner_refuses_a_prompt_that_is_not_the_one_in_the_agent_file(root, tmp_path, capsys):
    def never(work, agent, text):
        raise AssertionError("no call may be made")

    assert cc_eval_runner.main(cases(root, tmp_path, change="a weakened prompt"), never, root) == 2
    assert "make ai-tools" in capsys.readouterr().err


def test_three_empty_answers_in_a_row_stop_the_run(root, tmp_path, capsys):
    calls = []

    def ask(work, agent, text):
        calls.append(agent)
        return "", None, {}

    assert cc_eval_runner.main(cases(root, tmp_path), ask, root) == 2
    assert len(calls) == 3
    assert "three calls in a row gave no answer" in capsys.readouterr().err


def test_without_the_two_file_names_the_runner_says_how_to_run_it(root, capsys):
    assert cc_eval_runner.main({}, None, root) == 2
    assert "make eval-checkers-claude" in capsys.readouterr().err


def test_the_make_target_sets_the_runner_and_is_in_no_workflow():
    makefile = makefile_text()
    assert re.search(r"^eval-checkers-claude:\n\t@EVAL_RUNNER_CMD=.*cc_eval_runner\.py", makefile,
                     re.M)
    for workflow in (ROOT / ".github" / "workflows").glob("*.yml"):
        assert "eval-checkers-claude" not in workflow.read_text(), workflow.name


def fake_run(stdout, code=0, seen=None):
    def run(command, **kwargs):
        if seen is not None:
            seen.append((command, kwargs))
        return subprocess.CompletedProcess(command, code, stdout, "")
    return run


def test_a_code_fence_around_the_answer_is_removed(tmp_path):
    answer = '{"validator": "test", "verdict": "PASS", "findings": []}'
    fenced = "```json\n" + answer + "\n```"
    out = json.dumps({"result": fenced, "total_cost_usd": 0.05})
    assert cc_eval_runner.ask_claude(tmp_path, "test-checker", "text", fake_run(out)) == (
        answer, 0.05, {})
    assert cc_eval_runner.strip_fence("```\nplain\n```\n") == "plain"
    assert cc_eval_runner.strip_fence("no fence {}") == "no fence {}"
    assert cc_eval_runner.strip_fence("```json\n{}\n``` and more") == "```json\n{}\n``` and more"


def test_the_call_has_a_budget_the_agent_and_no_hooks(tmp_path):
    seen = []
    out = json.dumps({"result": "{}", "total_cost_usd": 0.01})
    cc_eval_runner.ask_claude(tmp_path, "spec-checker", "the case", fake_run(out, seen=seen))
    command, kwargs = seen[0]
    assert command[:5] == ["claude", "-p", "the case", "--agent", "spec-checker"]
    assert command[command.index("--max-budget-usd") + 1] == cc_eval_runner.BUDGET
    assert "disableAllHooks" in command[command.index("--settings") + 1]
    assert kwargs["cwd"] == tmp_path


@pytest.mark.parametrize("stdout, code", [("not json", 0), ("[1]", 0), ('{"result": "x"}', 1)])
def test_a_failed_call_is_an_empty_answer(tmp_path, stdout, code):
    assert cc_eval_runner.ask_claude(tmp_path, "spec-checker", "t", fake_run(stdout, code)
                                     )[0] == ""


def test_a_missing_claude_is_an_empty_answer(tmp_path):
    def run(command, **kwargs):
        raise FileNotFoundError("claude")

    assert cc_eval_runner.ask_claude(tmp_path, "spec-checker", "t", run) == ("", None, {})


def test_the_cost_is_read_by_the_one_parser_of_the_compat_test(tmp_path):
    out = json.dumps({"result": "x", "total_cost_usd": True})
    assert cc_eval_runner.ask_claude(tmp_path, "spec-checker", "t", fake_run(out)) == (
        "x", None, {})


def test_the_models_of_one_call_come_with_their_token_counts_and_nothing_else(tmp_path):
    usage = {"claude-opus-5-5": {**TOKENS, "contextWindow": 1000000, "provider": "x"},
             "claude-fable-5-1": {"inputTokens": 3, "outputTokens": 9, "costUSD": 0.001}}
    out = json.dumps({"result": "{}", "total_cost_usd": 0.01, "modelUsage": usage})
    _, _, models = cc_eval_runner.ask_claude(tmp_path, "spec-checker", "t", fake_run(out))
    assert models == {"claude-opus-5-5": TOKENS,
                      "claude-fable-5-1": {"inputTokens": 3, "outputTokens": 9, "costUSD": 0.001}}


def test_every_row_gets_its_models_in_a_side_file_and_the_run_prints_a_summary(
        root, tmp_path, capsys):
    side_call = {"claude-fable-5-1": {"inputTokens": 3, "outputTokens": 9, "costUSD": 0.001}}
    results = iter([
        ('{"a": 1}', 0.01, {"claude-opus-5-5": TOKENS}),
        ('{"b": 2}', 0.01, {"claude-opus-5-5": TOKENS, **side_call}),    # two models in one row
        ('{"c": 3}', 0.01, {"claude-sonnet-5-5": TOKENS}),
        ('{"d": 4}', 0.01, {"claude-sonnet-5-5": TOKENS}),
        ('{"e": 5}', 0.01, {"claude-opus-5-5": TOKENS}),
    ])
    environ = cases(root, tmp_path)
    assert cc_eval_runner.main(environ, lambda w, a, t: next(results), root) == 0
    side = Path(environ["EVAL_ANSWERS"]).with_suffix(".models.jsonl")
    lines = [json.loads(line) for line in side.read_text(encoding="utf-8").splitlines()]
    assert [line["row_id"] for line in lines] == [f"case-{n}|{name}|1"
                                                  for n, name in enumerate(validators.NAMES)]
    assert lines[1]["checker"] == "security"
    assert set(lines[1]["models"]) == {"claude-opus-5-5", "claude-fable-5-1"}
    assert set(lines[0]) == {"row_id", "checker", "models"}      # no prompt, no answer text
    assert '{"a"' not in side.read_text(encoding="utf-8")
    err = capsys.readouterr().err
    assert "models per checker" in err
    assert "security: claude-opus-5-5 1 rows, 100 output tokens; claude-fable-5-1 1 rows, " \
        "9 output tokens" in err
    assert "test: claude-sonnet-5-5 1 rows, 100 output tokens" in err


def test_the_command_and_the_reading_of_the_answer_can_be_used_without_a_call(tmp_path):
    seen = []
    out = json.dumps({"result": "```json\n{}\n```", "total_cost_usd": 0.01})
    cc_eval_runner.ask_claude(tmp_path, "spec-checker", "the case", fake_run(out, seen=seen))
    assert seen[0][0] == cc_eval_runner.command("spec-checker", "the case")
    assert cc_eval_runner.read_answer(out) == ("{}", 0.01, {})
    assert cc_eval_runner.read_answer("not json") == ("", None, {})
    other = cc_eval_runner.command("spec-checker", "t", settings="/a/settings.json", budget="2")
    assert other[other.index("--settings") + 1] == "/a/settings.json"
    assert other[other.index("--max-budget-usd") + 1] == "2"
    assert "disableAllHooks" not in " ".join(other)


def test_a_call_stopped_by_the_run_budget_keeps_its_cost_and_says_so(tmp_path, capsys):
    out = json.dumps({"subtype": "error_max_budget_usd", "total_cost_usd": 0.11,
                      "is_error": True})
    assert cc_eval_runner.ask_claude(tmp_path, "spec-checker", "t", fake_run(out, 1)) == (
        "", 0.11, {})
    assert "stopped by the run budget" in capsys.readouterr().err


def test_compat_names_a_budget_stop_in_its_note():
    out = json.dumps({"subtype": "error_max_budget_usd", "total_cost_usd": 0.11})
    done = subprocess.CompletedProcess([], 1, out, "")
    driver = cc_compat.DRIVER
    result = compat_core.session(driver, Path("."), "p", {}, Path("t"), Path("."),
                                 lambda *a, **k: done)
    assert result["note"] == "stopped by the run budget" and result["cost"] == 0.11
    assert result["ended"] is False
