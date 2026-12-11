"""The usage collector: what the models of a run used, read from the session's record file."""
import json
import os
import time
from pathlib import Path

import cc_hook
import pytest
import yaml

import events
import hook_core
import usage
from gate_helpers import fake_key

COUNTS = ("calls", "input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens")
PRICE = {"input": 3.0, "output": 15.0, "cache_write": 3.75, "cache_write_1h": 6.0,
         "cache_read": 0.3}


def answer(model, mid, i=1, o=2, w=3, r=4, w1h=0, text="fine", blocks=1, side=False):
    """The lines of one answer as Claude Code writes them: one line per block, each line with
    the same message ID and the same counts."""
    counts = {"input_tokens": i, "output_tokens": o, "cache_creation_input_tokens": w,
              "cache_read_input_tokens": r,
              "cache_creation": {"ephemeral_5m_input_tokens": w - w1h,
                                 "ephemeral_1h_input_tokens": w1h}}
    return [{"type": "assistant", "isSidechain": side, "requestId": "req_" + mid,
             "sessionId": "s1", "message": {
                 "model": model, "id": mid, "role": "assistant",
                 "content": [{"type": "text", "text": text}], "usage": dict(counts)}}
            for _ in range(blocks)]


def prompt_line(text):
    return {"type": "user", "sessionId": "s1", "message": {"role": "user", "content": text}}


def write_record(path, lines, mode="w"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open(mode, encoding="utf-8") as out:
        for line in lines:
            out.write((line if isinstance(line, str) else json.dumps(line)) + "\n")
    return path


@pytest.fixture
def prices(tmp_path, monkeypatch):
    path = tmp_path / "prices.yaml"
    path.write_text(yaml.safe_dump({
        "read_on": "2026-10-14", "page": "https://example.org/pricing",
        "models": {"model-a": PRICE, "model-b": {**PRICE, "input": 1.0}}}), encoding="utf-8")
    monkeypatch.setattr(usage, "PRICES", path)
    return path


def logged(root, kind="model_usage"):
    found, skipped = events.read_events(root / ".factory" / "log" / "events.jsonl")
    assert skipped == 0
    return [line for line in found if line["event"] == kind]


ENV = {"FACTORY_RUN_ID": "abcdef123456", "FACTORY_SESSION_ID": "s1", "FACTORY_TASK_ID": "t1",
       "FACTORY_ACTOR": "agent"}


# --- reading the record

def test_two_models_with_several_answers_each_are_summed_exactly(tmp_path):
    record = write_record(tmp_path / "s1.jsonl", [
        prompt_line("start"),
        *answer("model-a", "m1", 10, 20, 30, 40, blocks=3),
        *answer("model-b", "m2", 1, 2, 3, 4),
        *answer("model-a", "m3", 5, 6, 7, 8, w1h=7, blocks=2),
        *answer("model-b", "m4", 100, 200, 300, 400),
    ])
    assert usage.read_record(record) == {
        "model-a": {"calls": 2, "input_tokens": 15, "output_tokens": 26,
                    "cache_write_tokens": 37, "cache_read_tokens": 48,
                    "cache_write_1h_tokens": 7},
        "model-b": {"calls": 2, "input_tokens": 101, "output_tokens": 202,
                    "cache_write_tokens": 303, "cache_read_tokens": 404,
                    "cache_write_1h_tokens": 0},
    }


def test_lines_that_are_not_answers_or_not_json_are_skipped(tmp_path):
    no_counts = answer("model-a", "m2")[0]
    del no_counts["message"]["usage"]
    record = write_record(tmp_path / "s1.jsonl", [
        "this is not json {", "[1, 2]",
        '{"usage": ' + "[" * 100_000 + "]" * 100_000 + "}",      # nested too deep
        '"a string"', prompt_line("a question"),
        {"type": "cost-state", "modelUsage": {"model-a": {"inputTokens": 999}}},
        no_counts, *answer("model-a", "m1", 1, 2, 3, 4), b"\xff\xfe".decode("latin-1"),
        *answer("<synthetic>", "m9", 0, 0, 0, 0),
    ])
    assert usage.read_record(record) == {"model-a": {
        "calls": 1, "input_tokens": 1, "output_tokens": 2, "cache_write_tokens": 3,
        "cache_read_tokens": 4, "cache_write_1h_tokens": 0}}


def test_a_count_that_one_answer_lacks_is_left_out_not_guessed(tmp_path):
    lacking = answer("model-a", "m2", 1, 2, 3, 4)[0]
    del lacking["message"]["usage"]["output_tokens"]
    lacking["message"]["usage"]["cache_read_input_tokens"] = "many"
    record = write_record(tmp_path / "s1.jsonl", [*answer("model-a", "m1", 1, 2, 3, 4), lacking])
    sums = usage.read_record(record)
    assert sums == {"model-a": {"calls": 2, "input_tokens": 2, "cache_write_tokens": 6,
                                "cache_write_1h_tokens": 0}}


def test_a_model_name_that_is_not_a_short_label_is_not_copied(tmp_path, prices):
    record = write_record(tmp_path / "s1.jsonl", answer("my secret plan " + "x" * 300, "m1"))
    assert usage.collect(tmp_path, record, ENV) == 1
    (line,) = logged(tmp_path)
    assert line["data"]["model"] is None and line["data"]["calls"] == 1
    assert "secret" not in json.dumps(line) and "model" in line["reason"]
    assert events.problems(line) == []


@pytest.mark.parametrize("make", ["missing", "folder", "over"])
def test_a_record_that_cannot_be_read_gives_none(tmp_path, make):
    record = tmp_path / "s1.jsonl"
    if make == "folder":
        record.mkdir()
    if make == "over":
        write_record(record, answer("model-a", "m1") * 5)
    assert usage.read_record(record, limit_bytes=100) is None


# --- the cost

@pytest.mark.parametrize("counts, price, cost", [
    ({"input_tokens": 1000, "output_tokens": 2000, "cache_write_tokens": 0,
      "cache_read_tokens": 0}, PRICE, 0.033),
    ({"input_tokens": 0, "output_tokens": 0, "cache_write_tokens": 1_000_000,
      "cache_read_tokens": 1_000_000}, PRICE, 4.05),
    ({"input_tokens": 0, "output_tokens": 0, "cache_write_tokens": 1_000_000,
      "cache_write_1h_tokens": 400_000, "cache_read_tokens": 0}, PRICE, 4.65),
    ({"input_tokens": 12345, "output_tokens": 0, "cache_write_tokens": 0,
      "cache_read_tokens": 0}, PRICE, 0.037),
    ({"input_tokens": 1000, "output_tokens": 2000, "cache_write_tokens": 0,
      "cache_read_tokens": 0}, None, None),
    ({"input_tokens": 1000, "cache_write_tokens": 0, "cache_read_tokens": 0}, PRICE, None),
    ({"input_tokens": 0, "output_tokens": 0, "cache_write_tokens": 10,
      "cache_write_1h_tokens": 10, "cache_read_tokens": 0},
     {key: value for key, value in PRICE.items() if key != "cache_write_1h"}, None),
])
def test_the_cost_is_the_counts_times_the_price_per_million(counts, price, cost):
    assert usage.cost(counts, price) == cost


def test_the_price_file_of_the_starter_has_the_models_the_checkers_use():
    found = usage.prices(usage.PRICES)
    for model in ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"):
        assert set(found[model]) == {"input", "output", "cache_write", "cache_write_1h",
                                     "cache_read"}
        assert all(value > 0 for value in found[model].values())
    raw = yaml.safe_load(usage.PRICES.read_text(encoding="utf-8"))
    assert raw["page"].startswith("https://") and usage.read_on(usage.PRICES) == raw["read_on"]


def test_a_price_file_that_is_missing_or_broken_gives_no_prices(tmp_path):
    assert usage.prices(tmp_path / "none.yaml") == {}
    (tmp_path / "bad.yaml").write_text("models: [1, 2\n", encoding="utf-8")
    assert usage.prices(tmp_path / "bad.yaml") == {}
    (tmp_path / "part.yaml").write_text(yaml.safe_dump(
        {"models": {"m": {"input": 1}, "n": {**PRICE, "output": "cheap"}, "o": PRICE}}),
        encoding="utf-8")
    assert list(usage.prices(tmp_path / "part.yaml")) == ["o"]


# --- collecting: the events

def test_collect_writes_one_good_event_per_model_with_a_cost(tmp_path, prices):
    record = write_record(tmp_path / "s1.jsonl", [
        *answer("model-a", "m1", 1000, 2000, 0, 0, blocks=2),
        *answer("model-b", "m2", 1000, 0, 0, 0)])
    assert usage.collect(tmp_path, record, ENV) == 2
    a, b = sorted(logged(tmp_path), key=lambda line: line["data"]["model"])
    assert a["data"] == {"model": "model-a", "calls": 1, "input_tokens": 1000,
                         "output_tokens": 2000, "cache_write_tokens": 0,
                         "cache_read_tokens": 0, "cost_usd": 0.033, "estimate": True,
                         "prices_of": "2026-10-14"}
    assert b["data"]["cost_usd"] == 0.001
    for line in (a, b):
        assert events.problems(line) == [] and "reason" not in line
        assert (line["run_id"], line["session_id"]) == ("abcdef123456", "s1")


def none_case(tmp_path, monkeypatch, case):
    if case == "no path":
        return None
    record = tmp_path / "s1.jsonl"
    if case == "over the limit":
        write_record(record, answer("model-a", "m1") * 5)
        monkeypatch.setattr(usage, "LIMIT", 100)
    return record


@pytest.mark.parametrize("case", ["no path", "no such file", "over the limit"])
def test_without_a_record_one_event_says_so_with_nulls(tmp_path, prices, monkeypatch, case):
    record = none_case(tmp_path, monkeypatch, case)
    assert usage.collect(tmp_path, record, ENV) == 1
    (line,) = logged(tmp_path)
    data = line["data"]
    assert data["model"] is None and data["cost_usd"] is None and data["estimate"] is True
    assert all(data[key] is None for key in COUNTS)
    assert line["reason"] and events.problems(line) == []


def test_a_model_with_no_price_has_a_null_cost_and_says_why(tmp_path, prices):
    record = write_record(tmp_path / "s1.jsonl", answer("model-z", "m1", 1, 2, 3, 4))
    usage.collect(tmp_path, record, ENV)
    (line,) = logged(tmp_path)
    assert line["data"]["cost_usd"] is None and line["data"]["prices_of"] is None
    assert line["data"]["calls"] == 1 and "model-z" in line["reason"]
    assert "price" in line["reason"] and events.problems(line) == []


def test_a_count_that_is_unknown_is_null_and_so_is_the_cost(tmp_path, prices):
    lacking = answer("model-a", "m1")[0]
    del lacking["message"]["usage"]["output_tokens"]
    usage.collect(tmp_path, write_record(tmp_path / "s1.jsonl", [lacking]), ENV)
    (line,) = logged(tmp_path)
    assert line["data"]["output_tokens"] is None and line["data"]["cost_usd"] is None
    assert "output_tokens" in line["reason"] and events.problems(line) == []


def test_cache_writes_with_no_hour_split_give_no_cost(tmp_path, prices):
    # The main session writes caches for an hour, which cost more. A record that does not say
    # which writes were for an hour cannot be priced: no cost, never the cheaper guess.
    no_split = answer("model-a", "m1", 1000, 2000, 1_000_000, 0)[0]
    del no_split["message"]["usage"]["cache_creation"]
    usage.collect(tmp_path, write_record(tmp_path / "s1.jsonl", [no_split]), ENV)
    (line,) = logged(tmp_path)
    assert line["data"]["cache_write_tokens"] == 1_000_000 and line["data"]["calls"] == 1
    assert line["data"]["cost_usd"] is None and line["data"]["prices_of"] == "2026-10-14"
    assert "cache writes" in line["reason"] and "hour" in line["reason"]
    assert "cache_write_1h" not in line["reason"]          # only keys that are in the event
    assert events.problems(line) == []


def test_no_cache_writes_and_no_hour_split_still_give_a_cost(tmp_path, prices):
    no_split = answer("model-a", "m1", 1000, 2000, 0, 0)[0]
    del no_split["message"]["usage"]["cache_creation"]
    usage.collect(tmp_path, write_record(tmp_path / "s1.jsonl", [no_split]), ENV)
    (line,) = logged(tmp_path)
    assert line["data"]["cost_usd"] == 0.033 and "reason" not in line


def test_no_unknown_is_ever_written_as_zero(tmp_path, prices, monkeypatch):
    lacking = answer("model-a", "m1")[0]
    del lacking["message"]["usage"]["cache_read_input_tokens"]
    record = write_record(tmp_path / "s1.jsonl", [lacking, *answer("model-z", "m2", 0, 0, 0, 0)])
    usage.collect(tmp_path, record, ENV)
    usage.collect(tmp_path, None, ENV)
    for line in logged(tmp_path):
        for key, value in line["data"].items():
            if value is None:
                assert key in line["reason"] or "record" in line["reason"]
        assert line["data"]["cost_usd"] != 0 or line["data"]["model"] == "model-z"
    unpriced = [line for line in logged(tmp_path) if line["data"]["model"] == "model-z"]
    assert unpriced[0]["data"]["cost_usd"] is None      # counted zero tokens, but no price


def test_no_text_of_a_prompt_or_an_answer_reaches_any_file(tmp_path, prices):
    secret = fake_key()
    sentence = "My neighbour Quokka lives at the old mill."
    record = write_record(tmp_path / "rec" / "s1.jsonl", [
        prompt_line(f"{sentence} Use {secret}."),
        *answer("model-a", "m1", text=f"I will use {secret}. {sentence}", blocks=2)])
    write_record(tmp_path / "rec" / "s1" / "subagents" / "agent-1.jsonl",
                 answer("model-a", "m7", text=sentence, side=True))
    assert usage.collect(tmp_path, record, ENV) == 1
    kept = [path for path in (tmp_path / ".factory").rglob("*") if path.is_file()]
    assert kept
    for path in kept:
        content = path.read_bytes()
        assert secret.encode() not in content and b"Quokka" not in content, path


# --- helper agents and resumed sessions

def test_the_answers_of_helper_agents_are_counted_from_their_own_files(tmp_path, prices):
    record = write_record(tmp_path / "rec" / "s1.jsonl", answer("model-a", "m1", 1, 1, 1, 1))
    write_record(tmp_path / "rec" / "s1" / "subagents" / "agent-x.jsonl",
                 answer("model-a", "m2", 10, 10, 10, 10, side=True) +
                 answer("model-b", "m3", 5, 5, 5, 5, side=True))
    (tmp_path / "rec" / "s1" / "subagents" / "agent-x.meta.json").write_text("{}")
    assert usage.collect(tmp_path, record, ENV) == 2
    by_model = {line["data"]["model"]: line["data"] for line in logged(tmp_path)}
    assert by_model["model-a"]["calls"] == 2 and by_model["model-a"]["input_tokens"] == 11
    assert by_model["model-b"]["calls"] == 1


def totals(root):
    found = {}
    for line in logged(root):
        sums = found.setdefault(line["data"]["model"], dict.fromkeys(COUNTS, 0))
        for key in COUNTS:
            sums[key] += line["data"][key]
    return found


def test_a_resumed_session_counts_each_answer_once(tmp_path, prices):
    record = write_record(tmp_path / "rec" / "s1.jsonl", [
        prompt_line("one"), *answer("model-a", "m1", 1, 2, 3, 4, blocks=2)])
    assert usage.collect(tmp_path, record, ENV) == 1          # the first `claude -p` ends
    write_record(record, [prompt_line("two"), *answer("model-a", "m2", 10, 20, 30, 40),
                          *answer("model-b", "m3", 5, 5, 5, 5)], mode="a")
    write_record(tmp_path / "rec" / "s1" / "subagents" / "agent-y.jsonl",
                 answer("model-a", "m4", 100, 100, 100, 100, side=True))
    assert usage.collect(tmp_path, record, ENV) == 2          # the resumed one ends
    assert usage.collect(tmp_path, record, ENV) == 0          # an end with nothing new
    assert totals(tmp_path) == {
        "model-a": {"calls": 3, "input_tokens": 111, "output_tokens": 122,
                    "cache_write_tokens": 133, "cache_read_tokens": 144},
        "model-b": {"calls": 1, "input_tokens": 5, "output_tokens": 5,
                    "cache_write_tokens": 5, "cache_read_tokens": 5}}
    # What was already counted is kept by adding lines, never by rewriting one.
    kept = (tmp_path / ".factory" / "log" / "usage-s1").read_text(encoding="utf-8")
    assert len(kept.splitlines()) >= 3


def test_a_half_written_last_line_is_counted_at_the_next_end(tmp_path, prices):
    whole = json.dumps(answer("model-a", "m2", 7, 7, 7, 7)[0])
    record = write_record(tmp_path / "s1.jsonl", answer("model-a", "m1", 1, 1, 1, 1))
    with record.open("a", encoding="utf-8") as out:
        out.write(whole[:40])
    usage.collect(tmp_path, record, ENV)
    with record.open("a", encoding="utf-8") as out:
        out.write(whole[40:] + "\n")
    usage.collect(tmp_path, record, ENV)
    assert totals(tmp_path)["model-a"]["input_tokens"] == 8


def test_every_event_of_collect_is_good_and_an_estimate(tmp_path, prices, monkeypatch):
    lacking = answer("model-a", "m5")[0]
    del lacking["message"]["usage"]["input_tokens"]
    record = write_record(tmp_path / "s1.jsonl", [
        *answer("model-a", "m1"), *answer("model-z", "m2"), lacking])
    usage.collect(tmp_path, record, ENV)
    usage.collect(tmp_path, None, {})
    usage.collect(tmp_path, tmp_path / "nothing.jsonl", ENV)
    found = logged(tmp_path)
    assert len(found) == 4
    for line in found:
        assert events.problems(line) == [] and line["data"]["estimate"] is True


def test_a_big_record_is_read_well_inside_the_hooks_time(tmp_path):
    one = "".join(json.dumps(line) + "\n" for line in
                  answer("model-a", "m", text="word " * 400, blocks=1))
    lines = []
    for number in range(50_000_000 // len(one) + 1):
        lines.append(one.replace('"m"', f'"m{number}"'))
    record = tmp_path / "big.jsonl"
    record.write_text("".join(lines), encoding="utf-8")
    assert record.stat().st_size >= 50_000_000
    started = time.monotonic()
    sums = usage.read_record(record)
    assert time.monotonic() - started < 10
    assert sums["model-a"]["calls"] == len(lines)


# --- the end hook

def call(repo, home, event, **more):
    env = {key: value for key, value in os.environ.items()
           if key != hook_core.CONTROL and not key.startswith("FACTORY_")}
    env["CLAUDE_PROJECT_DIR"] = str(repo)
    payload = {"session_id": "s1", "cwd": str(repo), **more}
    return cc_hook.main([event], json.dumps(payload), env, home)


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / "home"
    (folder / ".claude").mkdir(parents=True)
    return folder


def test_the_end_hook_writes_the_usage_before_the_end_of_the_run(repo, home, tmp_path, prices):
    record = write_record(tmp_path / "rec" / "s1.jsonl", answer("model-a", "m1", 1000, 2000, 0, 0))
    call(repo, home, "start")
    assert call(repo, home, "end", reason="other", transcript_path=str(record)) == 0
    found, _ = events.read_events(repo / ".factory" / "log" / "events.jsonl")
    kinds = [line["event"] for line in found]
    assert kinds == ["run_started", "model_usage", "run_finished"]
    run = found[0]["run_id"]
    assert found[1]["run_id"] == run and found[1]["data"]["cost_usd"] == 0.033


@pytest.mark.parametrize("given", [None, 7, "", "relative/path.jsonl", "folder"])
def test_the_end_hook_exits_0_whatever_the_record_is(repo, home, tmp_path, prices, given):
    if given == "folder":
        given = str(tmp_path)
    more = {} if given is None else {"transcript_path": given}
    assert call(repo, home, "end", reason="other", **more) == 0
    (line,) = [line for line in events.read_events(
        repo / ".factory" / "log" / "events.jsonl")[0] if line["event"] == "model_usage"]
    assert line["data"]["model"] is None and events.problems(line) == []


def test_a_collector_that_breaks_still_lets_the_run_end_be_written(repo, home, monkeypatch):
    def broken(*_):
        raise RuntimeError("boom")
    monkeypatch.setattr(usage, "collect", broken)
    assert call(repo, home, "end", reason="other", transcript_path="/x.jsonl") == 0
    kinds = [line["event"] for line in events.read_events(
        repo / ".factory" / "log" / "events.jsonl")[0]]
    assert kinds == ["run_finished"]


def test_the_guide_says_what_the_cost_is_and_is_not():
    text = (Path(__file__).resolve().parents[2] / "docs" / "guides" / "events.md").read_text(
        encoding="utf-8")
    for words in ("factory/ai-tools/prices.yaml", "estimate", "not the bill",
                  "usage-<session>", "subagents"):
        assert words in text, words
