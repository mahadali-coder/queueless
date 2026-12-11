"""The run events of the hooks (run_hooks.py): the last gate is read from the end of the log."""
import json
from pathlib import Path

import events
import hook_core
import run_hooks

MEGABYTE = 1024 * 1024


def step(session="s1", name="lint", result="pass", mode="full"):
    return json.dumps({"ts": "2026-10-14T12:00:00Z", "event": "check_step", "task_id": "t",
                       "run_id": "r", "session_id": session, "actor": "agent",
                       "data": {"mode": mode, "step": name, "result": result,
                                "duration_ms": 1}}) + "\n"


FILLER = step("other", "x" * 150)


def big_log(root, before_gate, after_gate):
    """A log of about 5 MB of other sessions' lines, with the gate lines placed in it."""
    log = root / ".factory" / "log" / "events.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    gate = step("s1", "lint", "fail") + step("s1", "test")
    log.write_text(FILLER * before_gate + gate + FILLER * after_gate)
    return log


def test_a_gate_line_near_the_end_of_a_five_megabyte_log_is_found(tmp_path):
    log = big_log(tmp_path, before_gate=14000, after_gate=100)
    assert log.stat().st_size > 4 * MEGABYTE
    assert run_hooks.last_gate(tmp_path, "s1") == "fail"


def test_a_gate_line_far_before_the_end_is_not_found_and_the_reason_says_so(tmp_path):
    log = big_log(tmp_path, before_gate=100, after_gate=14000)
    assert log.stat().st_size > 4 * MEGABYTE
    assert run_hooks.last_gate(tmp_path, "s1") is None
    assert run_hooks.gate_reason(tmp_path, "s1") == (
        "No full gate of this session in the last 1 MB of the log")


def test_a_small_log_without_a_gate_says_no_gate_ran(tmp_path):
    (tmp_path / ".factory" / "log").mkdir(parents=True)
    (tmp_path / ".factory" / "log" / "events.jsonl").write_text(step("s2"))
    assert run_hooks.last_gate(tmp_path, "s1") is None
    assert run_hooks.gate_reason(tmp_path, "s1") == "No full gate ran in this session"


def test_the_end_hook_gives_that_reason_in_its_line(tmp_path):
    import subprocess
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    big_log(tmp_path, before_gate=100, after_gate=14000)
    code, _, _ = run_hooks.end({"session_id": "s1", "reason": "other"}, tmp_path, {})
    assert code == 0
    last = events.read_events(tmp_path / ".factory" / "log" / "events.jsonl")[0][-1]
    assert last["event"] == "run_finished" and last["data"]["gate"] is None
    assert "last 1 MB of the log" in last["reason"]


def test_hook_core_gives_the_run_events_away_and_stays_short():
    lines = Path(hook_core.__file__).read_text().count("\n")
    assert lines < 360         # #334: the guard's "ask" for the approval labels
    for name in ("start", "prompt", "end", "last_gate", "give_ids"):
        assert callable(getattr(run_hooks, name))
