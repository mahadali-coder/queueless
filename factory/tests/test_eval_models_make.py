"""`make eval-models` hands MODELS and REPEATS to the script as they are, is a declared target, and
its settings are named in the settings guide. `make` runs for real here, with a stand-in in place
of `uv run`, so nothing of the factory starts."""
import re
from pathlib import Path

import pytest

from make_helpers import makefile_text
from test_makefile_values import ODD, expected, run

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ("COMPARE_MODELS", "COMPARE_REPEATS", "COMPARE_CAP_USD")


@pytest.mark.parametrize("value", ODD)
def test_models_and_repeats_reach_the_script_as_they_are(tmp_path, value):
    words = run(tmp_path, "eval-models", MODELS=value, REPEATS=value)
    assert words[words.index("--models") + 1] == expected(value)
    assert words[words.index("--repeats") + 1] == expected(value)


def test_no_values_pass_no_options(tmp_path):
    words = run(tmp_path, "eval-models")
    assert words[-1].endswith("eval_models.py")
    assert "--models" not in words and "--repeats" not in words


def test_eval_models_is_a_declared_target():
    makefile = makefile_text()
    phony = next(line for line in makefile.splitlines() if line.startswith(".PHONY:"))
    assert "eval-models" in phony.split()
    assert "eval-models: export MODELS := $(MODELS)" in makefile
    assert "eval-models: export REPEATS := $(REPEATS)" in makefile


def test_every_setting_is_named_in_the_settings_guide_and_the_settings_file():
    guide = (ROOT / "docs" / "guides" / "the-gate.md").read_text()
    config = (ROOT / ".factory" / "config.env").read_text()
    for name in SETTINGS:
        assert f"`{name}`" in guide, name
        assert re.search(rf"^{name}=", config, re.MULTILINE), name
    assert "make eval-models" in guide
