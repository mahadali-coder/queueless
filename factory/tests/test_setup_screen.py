"""#360: the set-up screen. A blank line and a marked title before each stage that runs, the
stage's lines indented, one progress line that updates in place on a terminal."""
import io

from setup.ask import TerminalAsk
from setup.screen import Screen
from setup.stages import Context, Stage, Stopped, run_stages

from setup_fakes import FakeRun, ScriptedAsk


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def screen(tty: bool = False) -> tuple[Screen, io.StringIO, Clock]:
    out, clock = io.StringIO(), Clock()
    return Screen(out=out, tty=tty, clock=clock), out, clock


def test_a_stage_that_runs_gets_a_blank_line_a_title_and_indented_lines():
    shown, out, _ = screen()
    shown("✓ Tools (already done)")
    shown.stage("Project name")
    shown("The project's name: demo")
    shown.done("✓ Project name")
    shown("✓ Owners (already done)")
    assert out.getvalue().splitlines() == [
        "✓ Tools (already done)",
        "",
        "── Project name ──",
        "  The project's name: demo",
        "✓ Project name",
        "✓ Owners (already done)",
    ]


def test_every_line_of_a_message_is_indented_and_blank_lines_stay_blank():
    shown, out, _ = screen()
    shown.stage("Runner")
    shown("one\n\n  two")
    assert out.getvalue().splitlines()[-3:] == ["  one", "", "    two"]


def test_an_outcome_stands_apart_and_is_not_indented():
    shown, out, _ = screen()
    shown.stage("Runner")
    shown.outcome("Waiting: the runner is not online.")
    shown.outcome("Run ./factory-setup again to continue from here.")
    assert out.getvalue().splitlines()[-3:] == [
        "", "Waiting: the runner is not online.",
        "Run ./factory-setup again to continue from here."]


def test_progress_updates_one_line_in_place_on_a_terminal():
    shown, out, _ = screen(tty=True)
    shown.stage("First push")
    shown.progress("still running: test, 0 min 30 s")
    shown.progress("still running: test, 1 min 0 s")
    shown("start    lint")
    text = out.getvalue()
    assert "\r\x1b[K  still running: test, 0 min 30 s" in text
    assert "\r\x1b[K  still running: test, 1 min 0 s" in text
    # The next ordinary line ends the progress line first, so it never runs into it.
    assert text.endswith("1 min 0 s\n  start    lint\n")


def test_progress_off_a_terminal_is_a_new_line_at_most_once_a_minute():
    shown, out, clock = screen(tty=False)
    for seconds in (30, 60, 90, 120, 150):
        clock.now = seconds
        shown.progress(f"still running: test, {seconds} s")
    lines = [line for line in out.getvalue().splitlines() if "still running" in line]
    assert lines == ["still running: test, 30 s", "still running: test, 90 s",
                     "still running: test, 150 s"]


def test_run_stages_uses_the_screen_and_a_plain_say_still_works(tmp_path):
    shown, out, _ = screen()
    ctx = Context(root=tmp_path, ask=ScriptedAsk([]), run=FakeRun(), say=shown, values={},
                  log=tmp_path / "x.log")

    def stop(c: Context) -> None:
        c.say("looking")
        raise Stopped("the name is taken")

    assert run_stages(ctx, [Stage("One", lambda c: True, lambda c: None),
                            Stage("Two", lambda c: False, stop)]) == 2
    assert out.getvalue().splitlines() == [
        "✓ One (already done)", "", "── Two ──", "  looking", "",
        "Stopped: the name is taken", "Run ./factory-setup again to continue from here."]


def test_questions_take_the_screens_margin(monkeypatch):
    shown, out, _ = screen()
    asked: list[str] = []
    answers = iter(["", "2"])
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or next(answers))
    monkeypatch.setattr("builtins.print", lambda *a, **k: out.write(" ".join(map(str, a)) + "\n"))
    ask = TerminalAsk(margin=lambda: shown.margin)
    shown.stage("Licence")
    assert ask.yes("Go on?", True) is True
    assert ask.choose("Which?", ["one", "two"], 0) == 1
    # #404: lowercase y/n, and the default said in words, as for a numbered list
    assert asked == ["  Go on? [y/n, Enter = y] ", "  Number [1-2, Enter = 1]: "]
    assert "  Which?\n    1. one\n    2. two\n" in out.getvalue()


def test_a_no_default_is_said_in_words_and_line_editing_is_loaded(monkeypatch):
    asked: list[str] = []
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or "")
    assert TerminalAsk().yes("Go on?", False) is False
    assert asked == ["Go on? [y/n, Enter = n] "]
    # #404: arrow keys edit the line instead of printing ^[[C (readline is loaded)
    import importlib.util
    import sys
    if importlib.util.find_spec("readline") is not None:
        assert "readline" in sys.modules
