"""The stage runner: skip what is done, stop with a plain line, wait."""
from pathlib import Path

from setup.stages import Context, Stage, Stopped, Waiting, run_stages

from setup_fakes import FakeRun, ScriptedAsk


def context(tmp_path: Path) -> tuple[Context, list[str]]:
    said: list[str] = []
    return Context(root=tmp_path, ask=ScriptedAsk([]), run=FakeRun(), say=said.append,
                   values={}, log=tmp_path / "x.log"), said


def test_run_stages_skips_done_and_stops_on_stopped(tmp_path):
    ctx, said = context(tmp_path)
    calls = []

    def stop(_):
        raise Stopped("the name is taken")

    stages = [Stage("One", lambda c: True, lambda c: calls.append("one")),
              Stage("Two", lambda c: False, stop),
              Stage("Three", lambda c: False, lambda c: calls.append("three"))]
    assert run_stages(ctx, stages) == 2
    assert calls == []
    assert said[0] == "✓ One (already done)"
    assert said[-2:] == ["Stopped: the name is taken",
                         "Run ./factory-setup again to continue from here."]


def test_run_stages_runs_the_rest_and_returns_0(tmp_path):
    ctx, said = context(tmp_path)
    calls = []
    stages = [Stage("One", lambda c: False, lambda c: calls.append("one")),
              Stage("Two", lambda c: False, lambda c: calls.append("two"))]
    assert run_stages(ctx, stages) == 0
    assert calls == ["one", "two"] and "✓ One" in said and "✓ Two" in said


def test_run_stages_waiting_exits_1(tmp_path):
    ctx, said = context(tmp_path)
    calls = []

    def wait(_):
        raise Waiting("the first CI run is still going")

    stages = [Stage("One", lambda c: False, wait),
              Stage("Two", lambda c: False, lambda c: calls.append("two"))]
    assert run_stages(ctx, stages) == 1
    assert calls == [] and any("still going" in line for line in said)
    assert said[-1] == "Run ./factory-setup again to continue from here."


def test_scripted_ask_starts_with_no_options():
    assert ScriptedAsk([]).options == []


def test_the_log_is_private_and_holds_the_command_words_never_stdin(tmp_path):
    from setup.run import LoggedRun

    log = tmp_path / "logs" / "p.log"
    run = LoggedRun(log)
    code, out = run(["cat"], tmp_path, stdin="secret-value")
    assert (code, out) == (0, "secret-value")
    assert log.stat().st_mode & 0o777 == 0o600
    assert log.parent.stat().st_mode & 0o777 == 0o700
    assert "secret-value" in log.read_text() and log.read_text().startswith("$ cat\n")


def test_an_interactive_run_logs_the_command_words_only(tmp_path):
    from setup.run import LoggedRun

    log = tmp_path / "logs" / "p.log"
    code, out = LoggedRun(log)(["true"], tmp_path, stdin="secret-value", interactive=True)
    assert (code, out) == (0, "")
    text = log.read_text()
    assert text == "$ true\n" and "secret-value" not in text
    assert log.stat().st_mode & 0o777 == 0o600


def test_stopped_or_waiting_from_done_is_a_plain_line(tmp_path):
    def stop(_):
        raise Stopped("the reset stopped halfway")

    def wait(_):
        raise Waiting("the CI run is not finished")

    for raiser, code, word in ((stop, 2, "Stopped"), (wait, 1, "Waiting")):
        ctx, said = context(tmp_path)
        assert run_stages(ctx, [Stage("one", raiser, lambda _: None)]) == code
        assert said[0].startswith(f"{word}: ") and "Traceback" not in "".join(said)
        assert "one" not in said


# --- #382: the time of each stage goes to the log, the total to the screen ----------------------

class Clock:
    def __init__(self, step: float):
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


def test_each_stage_s_time_is_logged_and_so_is_the_total(tmp_path):
    ctx, said = context(tmp_path)
    stages = [Stage("One", lambda c: True, lambda c: None),
              Stage("Two", lambda c: False, lambda c: None)]
    assert run_stages(ctx, stages, clock=Clock(20)) == 0
    log = ctx.log.read_text().splitlines()
    assert "set-up time: One: 20.0 s (already done)" in log
    assert "set-up time: Two: 20.0 s (done)" in log
    assert log[-1] == ("Set-up took 1 min 40 s (every stage done). The time of each stage is "
                       f"in {ctx.log}")
    assert said[-1] == "✓ Two"          # a part of set-up says no total; main.py's whole path does


def test_a_stop_logs_the_times_and_ends_with_the_same_lines_as_before(tmp_path):
    ctx, said = context(tmp_path)

    def stop(_):
        raise Stopped("the name is taken")

    assert run_stages(ctx, [Stage("One", lambda c: False, stop)], clock=Clock(1)) == 2
    log = ctx.log.read_text()
    assert "set-up time: One: 1.0 s (stopped)" in log and "Set-up took 0 min 3 s (stopped)" in log
    assert said[-2:] == ["Stopped: the name is taken",
                         "Run ./factory-setup again to continue from here."]
    assert not any(line.startswith("Set-up took") for line in said)


def test_a_log_that_cannot_be_written_never_stops_set_up(tmp_path):
    ctx, said = context(tmp_path)
    ctx.log = tmp_path / "file" / "x.log"
    (tmp_path / "file").write_text("a file, not a folder")
    assert run_stages(ctx, [Stage("One", lambda c: False, lambda c: None)]) == 0
    assert said[-1] == "✓ One"
