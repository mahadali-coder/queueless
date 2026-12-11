"""The values a person gives to `make` (FILE, REVIEWER, PROGRESS_RANGE) reach the script as
they are. The shell never reads them as code. `make` runs for real here, but with a stand-in in
place of `uv run`, so nothing of the factory starts."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from make_helpers import copy_makefiles

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(shutil.which("make") is None, reason="make is not installed")
SHOW = "import json, sys; print(json.dumps(sys.argv[1:]))"
ODD = ["plain.md", "has space.md", "it's.md", 'say "hi".md', "a;touch pwned;b.md",
       "`touch pwned`.md", "a$$(touch pwned).md", "a$$HOME.md", "a|b&c>d.md", "-dash.md"]


def run(tmp_path, target, **values):
    """Run the target in a folder of its own, with the real Makefile. `FACTORY_RUN` is a
    program that prints the words it was started with."""
    copy_makefiles(tmp_path)
    (tmp_path / "show.py").write_text(SHOW)
    shown = f"python3 {tmp_path / 'show.py'}"
    done = subprocess.run(
        ["make", "-s", target, f"FACTORY_RUN={shown}", *(f"{k}={v}" for k, v in values.items())],
        cwd=tmp_path, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert not (tmp_path / "pwned").exists()
    return json.loads(done.stdout.splitlines()[-1])


def expected(value):
    return value.replace("$$", "$")        # `$$` is how a person writes one `$` to make


@pytest.mark.parametrize("value", ODD)
def test_file_reaches_cross_check_as_it_is(tmp_path, value):
    words = run(tmp_path, "cross-check", FILE=value)
    assert words[-2:] == ["--file", expected(value)]


@pytest.mark.parametrize("value", ODD)
def test_reviewer_reaches_the_scorecard_as_it_is(tmp_path, value):
    words = run(tmp_path, "eval-checkers", REVIEWER=value)
    assert words[words.index("--reviewer") + 1] == expected(value)


@pytest.mark.parametrize("value", ODD)
def test_progress_range_reaches_the_check_as_it_is(tmp_path, value):
    words = run(tmp_path, "progress-check", PROGRESS_RANGE=value)
    assert words[words.index("--range") + 1] == expected(value)


def test_normal_values_and_no_values_work_as_before(tmp_path):
    assert run(tmp_path, "cross-check", FILE="docs/specs/a.md")[-2:] == [
        "--file", "docs/specs/a.md"]
    assert "--file" not in run(tmp_path, "cross-check")
    assert "--reviewer" not in run(tmp_path, "eval-checkers")
    assert run(tmp_path, "eval-checkers", REVIEWER="codex")[-2:] == ["--reviewer", "codex"]
    assert run(tmp_path, "progress-check")[-2:] == ["--range", "origin/main..HEAD"]
    assert run(tmp_path, "progress-check", PROGRESS_RANGE="a..b")[-2:] == ["--range", "a..b"]
