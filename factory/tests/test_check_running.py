"""Issue #386: with FACTORY_PROGRESS=1 a long step of the full check says how far it is, one
line at most every 30 s, instead of only "still running". The clock is a stand-in: each reading
is some seconds after the last, so no test waits 30 s."""
import re
import sys

import pytest
from setup.first_push import GATE_LINES

import check
from gate_helpers import run, settings

# A child that prints pytest's lines (stdout) and a warning (stderr), for about half a second.
CHILD = (f"{sys.executable} -c \"import sys, time\n"
         "for n in range(1, 11):\n"
         "    print('.' * 8 + f' [{n * 10:3d}%]', flush=True); time.sleep(0.05)\n"
         "print('token=abc', file=sys.stderr)\"")


class Clock:
    def __init__(self, step: float):
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


@pytest.fixture
def fast(monkeypatch):
    """Ticks of 10 ms, and a clock that moves 7 s at each reading."""
    clock = Clock(7)
    monkeypatch.setattr(check, "TICK_SECONDS", 0.01)
    monkeypatch.setattr(check, "CLOCK", clock)
    monkeypatch.setattr(check, "STREAM", [True])
    return clock


def progress_lines(err):
    return [line for line in err.splitlines() if line.startswith("running ")]


def test_a_long_step_says_how_far_it_is_at_most_every_30_seconds(capsys, tmp_path, fast):
    code, _ = check.run_command(CHILD, tmp_path, "test")
    lines = progress_lines(capsys.readouterr().err)
    assert code == 0 and lines
    assert len(lines) <= fast.now // check.PROGRESS_SECONDS
    seconds = [int(m) * 60 + int(s) for m, s in
               (re.search(r"\((\d+) min (\d+) s\)", line).groups() for line in lines)]
    assert all(b - a >= check.PROGRESS_SECONDS for a, b in zip(seconds, seconds[1:], strict=False))
    for line in lines:
        assert re.fullmatch(GATE_LINES, line), line         # set-up shows it
        assert "token" not in line and "...." not in line   # never the output itself


def test_the_answer_is_the_same_as_without_progress(capsys, tmp_path, fast):
    watched = check.run_command(CHILD, tmp_path, "test")
    check.STREAM[0] = False
    plain = check.run_command(CHILD, tmp_path, "test")
    assert watched == plain
    assert plain[1].endswith("token=abc") and "[100%]" in plain[1]


def test_without_progress_nothing_more_is_printed(capsys, tmp_path, monkeypatch):
    monkeypatch.setattr(check, "CLOCK", Clock(100))
    monkeypatch.setattr(check, "STREAM", [False])
    result = check.run_step("test", CHILD, tmp_path)
    assert result.result == "pass"
    assert capsys.readouterr().err == ""


def test_a_failing_step_keeps_its_whole_report(capsys, tmp_path, fast):
    result = check.run_step("test", f"{CHILD}; exit 3", tmp_path)
    assert result.result == "fail" and result.detail.endswith("(exit 3)")
    assert "[100%]" in result.detail and "running " not in result.detail


@pytest.mark.parametrize("lines, said", [
    ([], "running  test (1 min 5 s)"),
    (["a\n", "b\n"], "running  test (1 min 5 s): 2 lines of output"),
    (["..... [ 12%]\n", "..... [ 40%]\n", "warning: x\n"],
     "running  test (1 min 5 s): pytest at 40%"),
])
def test_the_progress_line(lines, said):
    assert check.running_line("test", 65.9, lines) == said


def test_the_full_check_streams_only_with_factory_progress(capsys, repo, tmp_path, monkeypatch):
    monkeypatch.setattr(check, "TICK_SECONDS", 0.01)
    monkeypatch.setattr(check, "CLOCK", Clock(7))
    script = tmp_path / "child.py"      # the settings file holds one line per setting
    script.write_text(CHILD.split('"', 1)[1].rsplit('"', 1)[0])
    config = settings(tmp_path, TEST_CMD=f"{sys.executable} {script}", STEP_RECORD="off")
    monkeypatch.delenv("FACTORY_PROGRESS", raising=False)
    code, out, err = run(capsys, repo, config, "--full", "--base", "")
    assert code == 0 and not progress_lines(err), out + err
    monkeypatch.setenv("FACTORY_PROGRESS", "1")
    code, out, err = run(capsys, repo, config, "--full", "--base", "")
    assert code == 0 and progress_lines(err)
    assert all(line.startswith("running  test (") for line in progress_lines(err))
    # The events log keeps the steps' results only: no progress line goes there.
    logged = "".join(path.read_text() for path in (repo / ".factory" / "log").rglob("*")
                     if path.is_file())
    assert logged and "running " not in logged and "pytest at" not in logged
