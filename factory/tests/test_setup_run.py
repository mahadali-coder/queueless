"""LoggedRun's progress option (issue #314): the step lines of a long child reach the screen as
they come, everything goes to the log, and a slow step gets one line every 30 s. The clock is a
stand-in: no test sleeps."""
import sys

from setup.run import LoggedRun

GATE = r"(start|pass|fail) +\S+( \(\d+ ms\))?"


def child(*lines: str) -> list[str]:
    """A child that prints the lines, flushing each one."""
    code = "import sys\nfor line in sys.argv[1:]:\n    print(line, flush=True)\n"
    return [sys.executable, "-c", code, *lines]


class Clock:
    """Each reading is `step` seconds after the last."""

    def __init__(self, step: float):
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


def test_step_lines_reach_the_screen_and_the_dots_do_not(tmp_path):
    screen: list[str] = []
    log = tmp_path / "logs" / "p.log"
    run = LoggedRun(log, say=screen.append, clock=Clock(0.001))
    code, out = run(child("start    lint", "........F...", "pass     lint (6014 ms)",
                          "secret=abc", "fail     test (12 ms)"), tmp_path, show=GATE,
                    label="the gate")
    assert code == 0
    assert screen == ["  start    lint", "  pass     lint (6014 ms)", "  fail     test (12 ms)"]
    text = log.read_text()
    assert "........F..." in text and "secret=abc" in text and "pass     lint" in text
    assert "........F..." in out


def test_a_slow_child_gets_one_line_every_30_seconds(tmp_path):
    screen: list[str] = []
    run = LoggedRun(tmp_path / "p.log", say=screen.append, clock=Clock(31))
    run(child("start    test", ".", ".", "."), tmp_path, show=GATE, label="the gate")
    beats = [line for line in screen if "still running" in line]
    assert beats, screen
    assert all(line.startswith("  still running: test, ") and line.endswith(" s")
               for line in beats), beats
    assert "  still running: test, 0 min 31 s" in beats
    assert "  still running: test, 1 min 2 s" in beats   # 62 s after the step started


def test_the_label_names_the_wait_before_any_step_line(tmp_path):
    screen: list[str] = []
    run = LoggedRun(tmp_path / "p.log", say=screen.append, clock=Clock(31))
    code, _ = run(child(".", "."), tmp_path, label="the first CI run")
    assert code == 0
    assert screen and all(line.startswith("  still running: the first CI run, ")
                          for line in screen), screen


def test_a_quick_child_shows_no_heartbeat(tmp_path):
    screen: list[str] = []
    run = LoggedRun(tmp_path / "p.log", say=screen.append, clock=Clock(0.001))
    run(child(".", "."), tmp_path, show=GATE, label="the gate")
    assert screen == []


def test_the_exit_code_and_stdin_pass_through(tmp_path):
    screen: list[str] = []
    log = tmp_path / "p.log"
    run = LoggedRun(log, say=screen.append, clock=Clock(0.001))
    code, out = run([sys.executable, "-c", "import sys; print(sys.stdin.read()); sys.exit(3)"],
                    tmp_path, stdin="input-value", label="x")
    assert code == 3 and "input-value" in out
    assert log.read_text().startswith(f"$ {sys.executable} -c ")
    assert screen == []


def test_a_missing_program_is_code_127(tmp_path):
    run = LoggedRun(tmp_path / "p.log", say=[].append)
    code, out = run(["no-such-program-here"], tmp_path, label="x")
    assert code == 127 and "cannot run" in out


def test_the_default_screen_is_print(tmp_path, capsys):
    run = LoggedRun(tmp_path / "p.log")
    run(child("pass     lint (1 ms)"), tmp_path, show=GATE)
    assert capsys.readouterr().out == "  pass     lint (1 ms)\n"



# --- #386: the gate's own progress line ---------------------------------------------------------

def test_the_gates_progress_line_updates_in_place_and_the_step_goes_on(tmp_path):
    from setup.first_push import GATE_LINES

    class Say(list):
        def __call__(self, text):
            self.append(text)

        def progress(self, text):
            self.append(("progress", text))

    screen = Say()
    run = LoggedRun(tmp_path / "p.log", say=screen, clock=Clock(0.001))
    run(child("start    test", "running  test (0 min 30 s): pytest at 12%",
              "running  test (1 min 0 s): pytest at 40%", "pass     test (61000 ms)"), tmp_path,
        show=GATE_LINES, label="the gate")
    assert screen == ["  start    test",
                      ("progress", "  running  test (0 min 30 s): pytest at 12%"),
                      ("progress", "  running  test (1 min 0 s): pytest at 40%"),
                      "  pass     test (61000 ms)"]


def test_after_the_gates_progress_line_the_beat_still_names_the_step(tmp_path):
    from setup.first_push import GATE_LINES
    screen: list[str] = []
    run = LoggedRun(tmp_path / "p.log", say=screen.append, clock=Clock(31))
    run(child("start    test", "running  test (0 min 30 s): pytest at 12%", ".", "."), tmp_path,
        show=GATE_LINES, label="the gate")
    beats = [line for line in screen if "still running" in line]
    assert beats and all(line.startswith("  still running: test, ") for line in beats), screen


def test_quiet_returns_the_output_but_does_not_log_it(tmp_path):
    # #404 review M3: `claude auth status` prints the account; only its exit code is needed.
    log = tmp_path / "p.log"
    account = [sys.executable, "-c", "print('demo' + '@example.org')"]
    code, output = LoggedRun(log, say=[].append)(account, tmp_path, quiet=True)
    assert code == 0 and "demo@example.org" in output
    text = log.read_text()
    assert "demo@example.org" not in text and "(output not logged)" in text


def test_a_child_past_its_timeout_ends_with_124(tmp_path):
    log = tmp_path / "p.log"
    slow = [sys.executable, "-c", "import time; time.sleep(30)"]
    assert LoggedRun(log, say=[].append)(slow, tmp_path, timeout=0.5) == (124, "")
    assert "(stopped after 0.5 s)" in log.read_text()
