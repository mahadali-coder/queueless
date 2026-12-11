"""A run's start, end and human steps: the events the hooks write about a session."""
import json
import os
import re
import stat
import subprocess
from pathlib import Path

import cc_hook
import pytest

import events
import hook_core
import stop_loop
from gate_helpers import fake_key, git

SCRIPTS = Path(hook_core.__file__).resolve().parent


def env(**extra):
    base = {key: value for key, value in os.environ.items()
            if key != hook_core.CONTROL and not key.startswith("FACTORY_")}
    base.update(extra)
    return base


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / "home"
    (folder / ".claude").mkdir(parents=True)
    return folder


def call(repo, home, event, session="s1", **more):
    payload = {"session_id": session, "cwd": str(repo), **more}
    return cc_hook.main([event], json.dumps(payload), env(CLAUDE_PROJECT_DIR=str(repo)), home)


def lines(repo, kind=None):
    found, skipped = events.read_events(repo / ".factory" / "log" / "events.jsonl")
    assert skipped == 0
    return [line for line in found if kind is None or line["event"] == kind]


def full_gate(repo, session, results):
    """Log one full gate run of this session, as check.sh does."""
    for step, result in results.items():
        events.write_event(repo, "check_step", {"mode": "full", "step": step, "result": result,
                                                "duration_ms": 5},
                           {"FACTORY_SESSION_ID": session})


def test_the_hook_knows_the_two_new_events():
    assert hook_core.EVENTS == ("pre", "post", "stop", "start", "prompt", "end")


def test_start_makes_a_run_and_a_second_start_resumes_it(repo, home):
    assert call(repo, home, "start") == 0
    (first,) = lines(repo, "run_started")
    assert re.fullmatch(r"[0-9a-f]{12}", first["run_id"])
    assert first["session_id"] == "s1" and first["data"] == {"resumed": False}
    assert (repo / ".factory" / "log" / "run-s1").read_text().strip() == first["run_id"]
    assert call(repo, home, "start") == 0
    second = lines(repo, "run_started")[1]
    assert second["run_id"] == first["run_id"] and second["data"] == {"resumed": True}
    assert all(events.problems(line) == [] for line in lines(repo))


def test_a_new_session_gets_a_new_run(repo, home):
    call(repo, home, "start", "s1")
    call(repo, home, "start", "s2")
    one, two = lines(repo, "run_started")
    assert one["run_id"] != two["run_id"] and two["data"] == {"resumed": False}


def test_the_run_id_is_read_and_made_by_the_stop_loop_files(repo):
    made = stop_loop.run_id(repo, "s7")
    assert re.fullmatch(r"[0-9a-f]{12}", made)
    assert stop_loop.run_id(repo, "s7") == made == stop_loop.read_run_id(repo, "s7")
    assert stop_loop.read_run_id(repo, "s8") is None
    (repo / ".factory" / "log" / "run-s8").write_text("not a run id\n")
    assert stop_loop.read_run_id(repo, "s8") is None


def test_three_prompts_are_two_human_steps(repo, home):
    call(repo, home, "start")
    for _ in range(3):
        assert call(repo, home, "prompt", prompt="do it") == 0
    found = lines(repo, "human_interaction")
    assert [line["data"] for line in found] == [{"count": 1}, {"count": 2}]
    assert all(line["run_id"] and line["session_id"] == "s1" for line in found)
    assert all(events.problems(line) == [] for line in found)


def test_the_prompt_text_is_never_kept_anywhere(repo, home):
    secret = fake_key()
    text = f"Here is my key {secret}. Also, my child's name is Quokka."
    call(repo, home, "start")
    for _ in range(2):
        call(repo, home, "prompt", prompt=text)
    call(repo, home, "end", reason="other")
    assert lines(repo, "human_interaction") and lines(repo, "run_finished")
    kept = [path for path in (repo / ".factory" / "log").rglob("*") if path.is_file()]
    assert kept
    for path in kept:
        content = path.read_bytes()
        assert secret.encode() not in content and b"Quokka" not in content, path


NOTICE = "<task-notification>\n<task-id>a1</task-id>\n<status>completed</status>"


@pytest.mark.parametrize("lead", ["", "   ", "\n", " \n\t"])
def test_a_finished_background_helper_is_not_a_person(repo, home, lead):
    # Claude Code sends its own notice as a new turn when a background helper agent ends.
    call(repo, home, "start")
    call(repo, home, "prompt", prompt="do the task")
    assert call(repo, home, "prompt", prompt=lead + NOTICE) == 0
    assert lines(repo, "human_interaction") == []
    assert stop_loop.read_prompts(repo, "s1") == 1
    call(repo, home, "prompt", prompt="now also the tests")       # a person steps in
    assert [line["data"] for line in lines(repo, "human_interaction")] == [{"count": 1}]


def test_a_prompt_that_only_holds_the_tag_later_is_a_persons(repo, home):
    call(repo, home, "start")
    call(repo, home, "prompt", prompt="do the task")
    call(repo, home, "prompt", prompt="Why did I get this? " + NOTICE)
    assert [line["data"] for line in lines(repo, "human_interaction")] == [{"count": 1}]


def test_the_notice_and_a_secret_in_it_are_kept_nowhere(repo, home, tmp_path):
    secret = fake_key()
    trace = tmp_path / "trace.txt"
    call(repo, home, "start")
    payload = {"session_id": "s1", "cwd": str(repo),
               "prompt": f"{NOTICE}\n<result>{secret} Quokka</result>"}
    assert cc_hook.main(["prompt"], json.dumps(payload),
                        env(CLAUDE_PROJECT_DIR=str(repo), FACTORY_COMPAT_TRACE=str(trace)),
                        home) == 0
    call(repo, home, "end", reason="other")
    kept = [path for path in (repo / ".factory" / "log").rglob("*") if path.is_file()]
    for path in [*kept, trace]:
        content = path.read_bytes()
        assert secret.encode() not in content and b"Quokka" not in content
        assert b"task-notification" not in content, path


@pytest.mark.parametrize("results, gate", [
    ({"lint": "pass", "test": "pass"}, "pass"),
    ({"lint": "pass", "test": "fail"}, "fail"),
])
def test_the_end_carries_the_result_of_the_last_full_gate(repo, home, results, gate):
    call(repo, home, "start")
    call(repo, home, "prompt")
    call(repo, home, "prompt")
    full_gate(repo, "s1", {"lint": "fail", "test": "fail"})       # an earlier run of the gate
    full_gate(repo, "s2", {"lint": "fail" if gate == "pass" else "pass"})   # another session
    full_gate(repo, "s1", results)
    assert call(repo, home, "end", reason="other") == 0
    (end,) = lines(repo, "run_finished")
    assert end["data"] == {"end_reason": "other", "gate": gate, "prompts": 2}
    assert end["run_id"] == lines(repo, "run_started")[0]["run_id"]
    assert events.problems(end) == []


def test_an_edit_lint_is_not_a_full_gate(repo, home):
    call(repo, home, "start")
    events.write_event(repo, "check_step", {"mode": "edit", "step": "lint_file",
                                            "result": "fail"}, {"FACTORY_SESSION_ID": "s1"})
    call(repo, home, "end", reason="prompt_input_exit")
    (end,) = lines(repo, "run_finished")
    assert end["data"] == {"end_reason": "prompt_input_exit", "gate": None, "prompts": 0}
    assert "full gate" in end["reason"]
    assert events.problems(end) == []


def test_an_end_reason_that_is_no_label_is_null_with_a_reason(repo, home):
    call(repo, home, "start")
    call(repo, home, "end", reason="no such thing; really " + "x" * 300)
    (end,) = lines(repo, "run_finished")
    assert end["data"]["end_reason"] is None and "end reason" in end["reason"]
    assert "x" * 50 not in json.dumps(end)
    assert events.problems(end) == []


def test_an_end_with_no_start_has_no_run_and_says_why(repo, home, capsys):
    assert call(repo, home, "end", reason="other") == 0
    (end,) = lines(repo, "run_finished")
    assert end["run_id"] is None and "run_id" in end["reason"]
    assert events.problems(end) == []
    assert capsys.readouterr().out == ""


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write any folder")
@pytest.mark.parametrize("event", ["start", "prompt", "end"])
def test_a_log_folder_that_cannot_be_written_never_fails_the_hook(repo, home, event, capsys):
    assert event in hook_core.EVENTS
    log = repo / ".factory" / "log"
    log.mkdir(parents=True)
    log.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        assert call(repo, home, event, reason="other") == 0
    finally:
        log.chmod(0o755)
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err and captured.out == ""
    assert not (log / "events.jsonl").exists()


def test_an_error_inside_a_new_hook_never_fails_it(repo, home, monkeypatch, capsys):
    def broken(*args, **kwargs):
        raise RuntimeError("boom")
    monkeypatch.setattr(stop_loop, "run_id", broken)
    monkeypatch.setattr(stop_loop, "read_run_id", broken)
    for event in ("start", "prompt", "end"):
        assert call(repo, home, event) == 0
    assert "Traceback" not in capsys.readouterr().err


def ids_gate(tmp_path):
    """A check.sh that logs one check_step line the way check.sh does, with its environment."""
    scripts = tmp_path / "gate-scripts"
    scripts.mkdir()
    body = ("#!/bin/sh\n"
            f'PYTHONPATH="{SCRIPTS}" exec python3 -c "import events, os, pathlib, sys; '
            "events.write_event(pathlib.Path('.'), 'check_step', {'mode': sys.argv[1], "
            "'step': 'lint', 'result': 'pass', 'duration_ms': 1}, os.environ)\" \"$1\"\n")
    (scripts / "check.sh").write_text(body)
    (scripts / "check.sh").chmod(0o755)
    return scripts


def test_the_gate_runs_of_post_and_stop_carry_the_three_ids(repo, home, tmp_path):
    git(repo, "checkout", "-q", "-b", "task-42")
    call(repo, home, "start")
    (run,) = {line["run_id"] for line in lines(repo, "run_started")}
    scripts = ids_gate(tmp_path)
    (repo / "a.py").write_text("x = 1\n")
    payload = {"tool_name": "Write", "tool_input": {"file_path": str(repo / "a.py")},
               "session_id": "s1"}
    cc_hook.post(payload, repo, env(),
                 lambda root, environ, file: hook_core.run_edit(root, environ, file, scripts))
    cc_hook.stop({"session_id": "s1"}, repo, env(),
                 lambda root, environ: hook_core.run_gate(root, environ, scripts))
    steps = lines(repo, "check_step")
    assert [line["data"]["mode"] for line in steps] == ["--edit", "--quick"]
    for line in steps:
        assert (line["task_id"], line["run_id"], line["session_id"]) == ("task-42", run, "s1")


def test_the_environment_of_the_gate_holds_the_run_and_the_task(repo):
    git(repo, "checkout", "-q", "-b", "task-7")
    run = stop_loop.run_id(repo, "s1")
    found = hook_core.agent_env({"session_id": "s1"}, repo, env(FACTORY_RUN_ID="from-shell"))
    assert found["FACTORY_RUN_ID"] == run and found["FACTORY_TASK_ID"] == "task-7"
    assert found["FACTORY_SESSION_ID"] == "s1"
    found = hook_core.agent_env({"session_id": "s9"}, repo, env(FACTORY_RUN_ID="from-shell"))
    assert "FACTORY_RUN_ID" not in found       # a run is made by the start hook, nothing else


@pytest.mark.parametrize("event", ["start", "pre", "post", "stop", "prompt", "end"])
def test_the_hook_script_that_cannot_run_uv_never_blocks(tmp_path, event):
    """With no `uv`, hook.sh cannot start: the exit code is not 2, so nothing is blocked."""
    here = Path(cc_hook.__file__).resolve().parent
    done = subprocess.run(["/bin/sh", str(here / "hook.sh"), event], input="{}",
                          capture_output=True, text=True, check=False,
                          env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
    assert done.returncode not in (0, 2) and done.stdout == ""
