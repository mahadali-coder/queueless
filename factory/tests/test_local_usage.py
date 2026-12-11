"""The work done by local models (P4-S11, issue #36): a `model_usage` line per local attempt of
the router, `make usage-local` for a direct Qwen Code run, and the report's local share.
Stand-in runners and files only: no model is called."""
import json

import pytest

import events
import routing
import test_routing
import usage
import weekly_numbers as numbers
from test_makefile_values import ODD, expected, run
from test_numbers import WEEK, ev, figure, sample
from test_routing import PLANTED, ROUTINE, STAND_IN_ID, StandIn, logged, stand_ins, write_input

root = test_routing.root         # the fixture of test_routing.py, used here as it is

LOCAL_SHARE = "Share of work by local models"


class Counted(StandIn):
    """A runner that answers with the token counts it is given."""

    def __init__(self, tokens, failure="", **given):
        super().__init__(**given)
        self.tokens, self.failure = tokens, failure

    def __call__(self, job, where, environ):
        found = super().__call__(job, where, environ)
        return routing.Outcome(found.ok, found.error, found.answered, found.seconds,
                               found.files_touched, dict(self.tokens), found.text,
                               failure=self.failure)


def usage_lines(root):
    return logged(root, "model_usage")


# --- router jobs ---------------------------------------------------------------------------------

def test_a_local_attempt_writes_one_model_usage_line_with_the_role(root):
    local = Counted({"input": 1200, "output": 300}, answered=STAND_IN_ID)
    routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"), root,
                    {"FACTORY_RUN_ID": "r1"}, stand_ins(local=local), gh=ROUTINE)
    [line] = usage_lines(root)
    assert line["data"] == {"model": "fast", "calls": 1, "input_tokens": 1200,
                            "output_tokens": 300, "cost_usd": 0, "estimate": False,
                            "prices_of": "local"}
    assert events.problems(line) == []
    assert line["task_id"] == "7" and line["run_id"] == "r1"
    assert STAND_IN_ID not in (root / ".factory" / "log" / "events.jsonl").read_text()


def test_a_local_attempt_with_no_counts_writes_no_model_usage_line(root):
    local = Counted({}, ok=False, error="refused")
    routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"), root, {},
                    stand_ins(local=local), gh=ROUTINE)
    assert usage_lines(root) == []
    assert [line["event"] for line in logged(root, None)] == ["route_decision"]


def test_a_frontier_attempt_writes_no_local_line(root):
    routing.run_job(routing.Job("planning", write_input(root), "judgment", "7"), root, {},
                    stand_ins(frontier=Counted({"input": 5, "output": 5})), gh=ROUTINE)
    assert usage_lines(root) == []


def test_a_fallback_counts_only_the_local_attempt(root):
    local = Counted({"input": 50, "output": 0}, routing.NO_ANSWER_FAILURE, ok=False,
                    error="refused")
    frontier = Counted({"input": 900, "output": 90})
    routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"), root, {},
                    stand_ins(local=local, frontier=frontier), gh=ROUTINE)
    [line] = usage_lines(root)
    assert (line["data"]["model"], line["data"]["input_tokens"],
            line["data"]["output_tokens"]) == ("fast", 50, 0)


# --- make usage-local ----------------------------------------------------------------------------

def qwen_output(path, used=None, model=STAND_IN_ID):
    """What `qwen -p ... -o json` prints: a list of events, the counts in the `result` one."""
    result = {"type": "result", "is_error": False, "result": f"done {PLANTED}"}
    if used is not None:
        result["usage"] = used
    path.write_text(json.dumps([
        {"type": "system", "subtype": "init", "model": model},
        {"type": "assistant", "message": {"id": "m1", "model": model, "content": []}},
        result]), encoding="utf-8")
    return path


def test_usage_local_writes_one_line_from_the_qwen_output(tmp_path, capsys):
    path = qwen_output(tmp_path / "out.json", {"input_tokens": 21741, "output_tokens": 21,
                                               "cache_read_input_tokens": 0,
                                               "total_tokens": 21762})
    code = usage.main(["local", "--role", "coding", "--file", str(path)], tmp_path,
                      {"FACTORY_TASK_ID": "36"})
    assert code == 0
    [line] = events.read_events(tmp_path / ".factory" / "log" / "events.jsonl")[0]
    assert line["event"] == "model_usage" and line["task_id"] == "36"
    assert line["data"] == {"model": "coding", "calls": 1, "input_tokens": 21741,
                            "output_tokens": 21, "cost_usd": 0, "estimate": False,
                            "prices_of": "local"}
    assert events.problems(line) == []
    said = capsys.readouterr()
    raw = (tmp_path / ".factory" / "log" / "events.jsonl").read_text()
    for text in (raw, said.out, said.err):
        assert STAND_IN_ID not in text and PLANTED not in text


@pytest.mark.parametrize("role", ["opus", "sonnet", "", STAND_IN_ID, "coding,fast"])
def test_usage_local_refuses_a_role_that_is_not_local(tmp_path, capsys, role):
    path = qwen_output(tmp_path / "out.json", {"input_tokens": 1, "output_tokens": 1})
    assert usage.main(["local", "--role", role, "--file", str(path)], tmp_path, {}) == 2
    said = capsys.readouterr()
    assert said.out == "" and len(said.err.strip().splitlines()) == 1
    assert "coding" in said.err and "fast" in said.err
    assert STAND_IN_ID not in said.err
    assert not (tmp_path / ".factory" / "log" / "events.jsonl").exists()


@pytest.mark.parametrize("name", ["missing.json", "folder"])
def test_usage_local_refuses_a_file_it_cannot_read(tmp_path, capsys, name):
    (tmp_path / "folder").mkdir()
    assert usage.main(["local", "--role", "fast", "--file", str(tmp_path / name)], tmp_path,
                      {}) == 2
    said = capsys.readouterr()
    assert said.out == "" and len(said.err.strip().splitlines()) == 1
    assert not (tmp_path / ".factory" / "log" / "events.jsonl").exists()


@pytest.mark.parametrize("text", ["not json", "[]", '{"usage": "many"}', '[{"type": "result"}]'])
def test_usage_local_writes_nothing_when_no_counts_came_back(tmp_path, capsys, text):
    path = tmp_path / "out.json"
    path.write_text(text, encoding="utf-8")
    assert usage.main(["local", "--role", "fast", "--file", str(path)], tmp_path, {}) == 1
    said = capsys.readouterr()
    assert len(said.err.strip().splitlines()) == 1
    assert not (tmp_path / ".factory" / "log" / "events.jsonl").exists()


@pytest.mark.parametrize("value", ODD)
def test_role_and_file_reach_usage_local_as_they_are(tmp_path, value):
    words = run(tmp_path, "usage-local", ROLE=value, FILE=value)
    assert words[-3:] == ["local", f"--role={expected(value)}", f"--file={expected(value)}"]


@pytest.mark.parametrize("role", ["-dash", "--file", "-h"])
def test_a_role_that_starts_with_a_dash_gets_the_one_plain_line(tmp_path, capsys, role):
    path = qwen_output(tmp_path / "out.json", {"input_tokens": 1, "output_tokens": 1})
    assert usage.main(["local", f"--role={role}", f"--file={path}"], tmp_path, {}) == 2
    said = capsys.readouterr()
    assert said.out == "" and said.err == "usage-local: ROLE must be one of: coding, fast.\n"


# --- the report ----------------------------------------------------------------------------------

def local(ts, role, tokens, task="t1", run_id="r1"):
    data = {"model": role, "calls": 1, "input_tokens": tokens[0], "output_tokens": tokens[1],
            "cost_usd": 0, "estimate": False, "prices_of": "local"}
    return ev("model_usage", ts, data, task, run_id)


def efficiency(lines, path=None):
    return numbers.summary(lines, WEEK, path, None)


def test_the_local_share_is_local_tokens_over_all_tokens():
    # The sample's lines: input plus output 150 + 700 + 300 = 1150. Local: 1000 + 500 + 200.
    lines = [*sample(), local("2026-10-14T10:00:00Z", "coding", (800, 200)),
             local("2026-10-14T11:00:00Z", "fast", (400, 100)),
             local("2026-10-15T11:00:00Z", "coding", (150, 50)),
             local("2026-10-01T11:00:00Z", "coding", (99999, 1))]      # another week
    found = efficiency(lines)
    name, value, unit = figure(found, "Efficiency", LOCAL_SHARE)
    assert value == round(100 * 1700 / (1150 + 1700), 1)
    assert "%" in unit


def test_local_lines_do_not_change_the_cost_figures(tmp_path):
    def cost_figures(lines):
        return [f for f in efficiency(lines)["Efficiency"] if f[0].startswith("Cost")]
    before = cost_figures(sample())
    after = cost_figures([*sample(), local("2026-10-14T10:00:00Z", "coding", (800, 200), "t2"),
                          local("2026-10-13T10:00:00Z", "fast", (800, 200), "t1")])
    assert after == before and before


def test_local_lines_do_not_make_an_unknown_cost_known():
    unpriced = []
    for line in sample():
        if line["event"] == "model_usage":
            line = {**line, "data": {**line["data"], "cost_usd": None}, "reason": "no price"}
        unpriced.append(line)
    found = efficiency([*unpriced, local("2026-10-14T10:00:00Z", "coding", (800, 200), "t2")])
    assert figure(found, "Efficiency", "Cost per delivered task")[1] == numbers.NOT_MEASURED
    assert figure(found, "Efficiency", "Cost, all models")[1] == numbers.NOT_MEASURED
    assert not [f for f in found["Efficiency"] if f[0] == "Cost by model: coding"]


def test_local_lines_do_not_change_the_bill_check(tmp_path):
    costs = tmp_path / "costs.yaml"
    costs.write_text("months:\n  2026-09: {bill_usd: 2}\n")
    unpriced = ev("model_usage", "2026-09-10T10:00:00Z", {
        "model": "claude-sonnet-5-5", "calls": 1, "input_tokens": 1, "output_tokens": 1,
        "cache_write_tokens": 0, "cache_read_tokens": 0, "cost_usd": None, "estimate": True,
        "prices_of": None}, reason="no price")
    for base in ([], [unpriced]):
        before = numbers.bill_check(base, costs, "2026-09")
        after = numbers.bill_check([*base, local("2026-09-14T10:00:00Z", "fast", (800, 200))],
                                   costs, "2026-09")
        assert after == before


def test_only_local_lines_keep_the_cost_not_measured():
    found = efficiency([local("2026-10-14T10:00:00Z", "fast", (10, 5))])
    assert figure(found, "Efficiency", LOCAL_SHARE)[1] == 100.0
    assert figure(found, "Efficiency", "Cost by model")[1] == numbers.NO_DATA


def test_the_share_by_model_says_it_counts_all_four_token_kinds():
    name, value, unit = figure(efficiency(sample()), "Efficiency",
                               "Share of work by model: claude-sonnet-5-5")
    assert unit == "% of tokens (all four kinds: input, output, cache write, cache read)"


def test_no_local_line_keeps_the_old_wording():
    name, value, reason = figure(efficiency(sample()), "Efficiency", LOCAL_SHARE)
    assert value == numbers.NOT_MEASURED
    assert reason == "the tools that run local models write no model_usage line"


# --- the guides ----------------------------------------------------------------------------------

def test_the_guides_say_where_the_local_numbers_come_from():
    root = routing.ROOT
    guide = (root / "docs" / "guides" / "events.md").read_text(encoding="utf-8")
    part = guide[guide.index("## The work of local models"):]
    part = part[:part.index("\n## ", 5)]
    for words in ("routing.py", "make usage-local", "`cost_usd` 0", "no API price",
                  "infrastructure cost", "SessionEnd"):
        assert words in part, words
    for words in ("all four token kinds", "input plus output only",
                  "not passed to `make usage-local`", "cache-read tokens",
                  "OpenCode and Codex", "counted twice"):
        assert words in part, words
    setup = (root / "docs" / "guides" / "choosing-a-setup.md").read_text(encoding="utf-8")
    assert "make usage-local ROLE=coding FILE=out.json" in setup
