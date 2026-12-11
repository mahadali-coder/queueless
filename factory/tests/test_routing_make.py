"""`make job` and `make routes` hand KIND, INPUT and MARK to the script as they are. `make` runs
for real here, with a stand-in in place of `uv run`, so nothing of the factory starts."""
import pytest

from test_makefile_values import ODD, expected, run


@pytest.mark.parametrize("value", ODD)
def test_kind_input_and_mark_reach_the_job_as_they_are(tmp_path, value):
    words = run(tmp_path, "job", KIND=value, INPUT=value, MARK=value)
    assert words[words.index("--kind") + 1] == expected(value)
    assert words[words.index("--input") + 1] == expected(value)
    assert words[words.index("--mark") + 1] == expected(value)


def test_a_job_with_no_mark_passes_none(tmp_path):
    words = run(tmp_path, "job", KIND="docs", INPUT="a.txt")
    assert words[-5:] == ["job", "--kind", "docs", "--input", "a.txt"]


def test_routes_starts_the_table(tmp_path):
    assert run(tmp_path, "routes")[-1] == "routes"
