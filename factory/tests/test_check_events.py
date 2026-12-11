"""The gate writes one gate_id for a run: the same on each step, new on the next run."""
import json

import events
import weekly_numbers as numbers
from gate_helpers import run, settings
from test_numbers import WEEK, ev


def read(repo):
    log = repo / ".factory" / "log" / "events.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_one_gate_id_per_run(capsys, repo, tmp_path):
    config = settings(tmp_path)
    run(capsys, repo, config, "--full")
    first = read(repo)
    run(capsys, repo, config, "--full")
    second = read(repo)[len(first):]
    one = {line["data"]["gate_id"] for line in first}
    two = {line["data"]["gate_id"] for line in second}
    assert len(first) > 1 and len(one) == 1 and len(two) == 1 and one != two
    gate_id = next(iter(one))
    assert len(gate_id) == 12 and int(gate_id, 16) >= 0
    for line in first + second:
        assert events.problems(line) == []


def test_old_lines_without_a_gate_id_are_not_known():
    old = ev("check_step", "2026-10-13T10:00:00Z",
             {"mode": "full", "step": "test", "result": "pass", "duration_ms": 1000}, "t1")
    merged = ev("pr_merged", "2026-10-14T10:00:00Z", {"pr": 1, "at": "2026-10-14T10:00:00Z",
                                                       "by_agent": True}, "t1", None, "person")
    assert events.problems(old) == []
    found = numbers.summary([old, merged], WEEK, None, None)
    known = [item for item in found["Efficiency"] if item[0] == "Gate runs not known"]
    assert known and known[0][1] == 1
