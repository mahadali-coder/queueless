"""#455: the Codex model and reasoning level. Set-up offers them from fakes of
~/.codex/models_cache.json and ~/.codex/config.toml, writes CODEX_MODEL and CODEX_EFFORT into
.factory/local.env, and make doctor shows them. No Codex runs."""
import json
from pathlib import Path

import pytest
from setup import models_step as ms
from setup.stages import run_stages

import codex_model
import doctor
from setup_fakes import ScriptedAsk
from test_setup_models import context, local_env, project, write

ALL = ["low", "medium", "high", "xhigh", "max", "ultra"]
CACHE = {"models": [
    {"slug": "gpt-6.1-terra", "display_name": "GPT-6.1 Terra", "visibility": "list",
     "supported_reasoning_levels": [{"effort": level} for level in ALL]},
    {"slug": "gpt-reserve", "display_name": "GPT-Reserve", "visibility": "hide",
     "supported_reasoning_levels": [{"effort": "high"}]},
    {"slug": "gpt-6.1-sol", "display_name": "GPT-6.1-Sol", "visibility": "list",
     "supported_reasoning_levels": [{"effort": level} for level in ALL]},
    {"slug": "gpt-mini", "display_name": "GPT Mini", "visibility": "list",
     "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}]},
]}
CONFIG = 'model = "gpt-6.1-sol"\nmodel_reasoning_effort = "low"\n[other]\nkey = "x"\n'
CODEX = [0, 1]          # frontier, the Codex harness (signed in: FakeRun answers the check)
REVIEW = [0]            # the spec review in CI


@pytest.fixture(autouse=True)
def no_codex_home(monkeypatch):
    monkeypatch.delenv("CODEX_HOME", raising=False)
    # Every AI tool counts as installed, so no install question comes: CI has none on PATH.
    monkeypatch.setattr(ms, "which", lambda program: f"/usr/bin/{program}")


def codex_folder(tmp_path: Path, cache=CACHE, config=CONFIG) -> Path:
    """The fake ~/.codex of run_models's home (context(): root.parent / "home")."""
    folder = tmp_path / "home" / ".codex"
    folder.mkdir(parents=True, exist_ok=True)
    if cache is not None:
        (folder / "models_cache.json").write_text(
            cache if isinstance(cache, str) else json.dumps(cache), encoding="utf-8")
    if config is not None:
        (folder / "config.toml").write_text(config, encoding="utf-8")
    return folder


def asked(monkeypatch, tmp_path, answers, terminal=True):
    monkeypatch.setattr(ms, "terminal", lambda: terminal)
    root = project(tmp_path)
    ask = ScriptedAsk(answers)
    lines: list[str] = []
    ctx = context(root, ask, None, lines)
    assert run_stages(ctx, [ms.models_stage(again=True)]) == 0, lines
    ask.finished()
    return root, ask, lines


# --- the model list and the levels --------------------------------------------------------------


def test_only_listed_models_in_the_caches_order(tmp_path):
    models = codex_model.listed(codex_folder(tmp_path))
    assert [model.slug for model in models] == ["gpt-6.1-terra", "gpt-6.1-sol", "gpt-mini"]
    assert models[0].name == "GPT-6.1 Terra"


def test_the_current_model_comes_first(tmp_path):
    folder = codex_folder(tmp_path)
    assert codex_model.current(folder) == ("gpt-6.1-sol", "low")
    ordered = codex_model.ordered(codex_model.listed(folder), "gpt-6.1-sol")
    assert [model.slug for model in ordered] == ["gpt-6.1-sol", "gpt-6.1-terra", "gpt-mini"]


def test_only_the_known_levels_a_model_supports(tmp_path):
    models = {model.slug: model for model in codex_model.listed(codex_folder(tmp_path))}
    assert models["gpt-6.1-sol"].efforts == ("low", "medium", "high", "xhigh")
    assert models["gpt-mini"].efforts == ("low", "medium")


@pytest.mark.parametrize("cache", [None, "{not json", '{"models": 3}', "[]"])
def test_no_cache_or_a_broken_one_is_no_list(tmp_path, cache):
    assert codex_model.listed(codex_folder(tmp_path, cache=cache)) is None


@pytest.mark.parametrize("config", [None, "model = [broken", "model = 3\n"])
def test_a_config_not_read_is_no_current_model(tmp_path, config):
    assert codex_model.current(codex_folder(tmp_path, config=config)) == ("", "")


def test_the_settings_and_their_defaults():
    assert codex_model.settings({}) == ("", "high", [])
    assert codex_model.settings({"CODEX_MODEL": "gpt-6", "CODEX_EFFORT": "low"}) == \
        ("gpt-6", "low", [])
    assert codex_model.settings({"CODEX_MODEL": "-m", "CODEX_EFFORT": "max"}) == \
        ("", "high", [codex_model.BAD_MODEL, codex_model.BAD_EFFORT])


# --- set-up ---------------------------------------------------------------------------------------


def test_set_up_asks_the_model_then_the_level_and_writes_them(tmp_path, monkeypatch):
    codex_folder(tmp_path)
    root, ask, lines = asked(monkeypatch, tmp_path, [*CODEX, 1, 3, *REVIEW])
    at = ask.questions.index(ms.CODEX_MODEL_QUESTION)
    assert ask.questions[at + 1] == ms.CODEX_EFFORT_QUESTION
    text = local_env(root)
    assert "CODEX_MODEL=gpt-6.1-terra\n" in text and "CODEX_EFFORT=xhigh\n" in text
    assert ms.CODEX_LINE.format(what="gpt-6.1-terra, reasoning xhigh",
                                where=codex_model.WHERE) in lines


def test_the_defaults_are_the_current_model_and_high(tmp_path, monkeypatch):
    codex_folder(tmp_path)
    seen = {}

    class Recording:
        def __init__(self, answers):
            self.inner = ScriptedAsk(answers)

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def choose(self, question, options, default):
            seen[question] = (list(options), default)
            return self.inner.choose(question, options, default)

    monkeypatch.setattr(ms, "terminal", lambda: True)
    root = project(tmp_path)
    ask = Recording([*CODEX, 0, 2, *REVIEW])
    assert run_stages(context(root, ask), [ms.models_stage(again=True)]) == 0
    options, default = seen[ms.CODEX_MODEL_QUESTION]
    assert options == ["GPT-6.1-Sol (gpt-6.1-sol)", "GPT-6.1 Terra (gpt-6.1-terra)",
                       "GPT Mini (gpt-mini)"] and default == 0
    assert seen[ms.CODEX_EFFORT_QUESTION] == (["low", "medium", "high", "xhigh"], 2)


def test_a_model_with_fewer_levels_offers_only_those(tmp_path, monkeypatch):
    codex_folder(tmp_path)
    root, ask, _ = asked(monkeypatch, tmp_path, [*CODEX, 2, 0, *REVIEW])    # GPT Mini, low
    assert "CODEX_MODEL=gpt-mini\n" in local_env(root)
    assert "CODEX_EFFORT=low\n" in local_env(root)


def test_a_rerun_keeps_the_saved_values_as_the_defaults(tmp_path, monkeypatch):
    codex_folder(tmp_path)
    monkeypatch.setattr(ms, "terminal", lambda: False)      # no terminal: the defaults
    root = project(tmp_path)
    write(root / ".factory/local.env", "AI_TOOL=codex\nCODEX_MODEL=gpt-6.1-terra\n"
          "CODEX_EFFORT=medium\nLOCAL_FAMILY=mine\n")
    ask = ScriptedAsk([*CODEX, *REVIEW])
    assert run_stages(context(root, ask), [ms.models_stage(again=True)]) == 0
    ask.finished()
    text = local_env(root)
    assert text.count("CODEX_MODEL=") == 1 and "CODEX_MODEL=gpt-6.1-terra\n" in text
    assert text.count("CODEX_EFFORT=") == 1 and "CODEX_EFFORT=medium\n" in text
    assert "LOCAL_FAMILY=mine\n" in text


def test_no_cache_skips_the_model_question_and_still_asks_the_level(tmp_path, monkeypatch):
    codex_folder(tmp_path, cache=None)
    root, ask, lines = asked(monkeypatch, tmp_path, [*CODEX, 1, *REVIEW])
    assert ms.CODEX_MODEL_QUESTION not in ask.questions
    assert ms.CODEX_EFFORT_QUESTION in ask.questions
    assert "CODEX_MODEL=\n" in local_env(root) and "CODEX_EFFORT=medium\n" in local_env(root)
    assert any("your Codex default, reasoning medium" in line for line in lines)


def test_no_terminal_takes_the_defaults(tmp_path, monkeypatch):
    codex_folder(tmp_path)
    root, ask, _ = asked(monkeypatch, tmp_path, [*CODEX, *REVIEW], terminal=False)
    assert ms.CODEX_MODEL_QUESTION not in ask.questions
    assert "CODEX_MODEL=gpt-6.1-sol\n" in local_env(root)
    assert "CODEX_EFFORT=high\n" in local_env(root)


def test_claude_code_gets_no_codex_question(tmp_path, monkeypatch):
    codex_folder(tmp_path)
    root, ask, _ = asked(monkeypatch, tmp_path, [0, 0, *REVIEW])        # frontier, Claude Code
    assert ms.CODEX_MODEL_QUESTION not in ask.questions
    assert ms.CODEX_EFFORT_QUESTION not in ask.questions
    assert "CODEX_" not in local_env(root)


def test_the_auth_file_is_never_read(tmp_path, monkeypatch):
    folder = codex_folder(tmp_path)
    (folder / "auth.json").write_text("{}", encoding="utf-8")
    opened: list[str] = []
    real = Path.read_text

    def spy(self, *args, **kwargs):
        opened.append(self.name)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", spy)
    asked(monkeypatch, tmp_path, [*CODEX, 0, 2, *REVIEW])
    assert "auth.json" not in opened


# --- make doctor ----------------------------------------------------------------------------------


def test_doctor_shows_the_codex_model_and_level(tmp_path):
    write(tmp_path / ".factory/local.env",
          "AI_TOOL=codex\nCODEX_MODEL=gpt-6.1-sol\nCODEX_EFFORT=xhigh\n")
    lines = doctor.codex_model_lines(tmp_path, which=lambda name: "/usr/bin/codex")
    assert any(line.startswith("codex model: gpt-6.1-sol, reasoning xhigh") for line in lines)


def test_doctor_says_default_and_high_with_nothing_saved(tmp_path):
    write(tmp_path / ".factory/local.env", "AI_TOOL=codex\n")
    lines = doctor.codex_model_lines(tmp_path, which=lambda name: "/usr/bin/codex")
    assert any(line.startswith("codex model: default, reasoning high") for line in lines)


def test_doctor_has_no_codex_row_when_claude_code_is_the_tool(tmp_path):
    write(tmp_path / ".factory/local.env", "AI_TOOL=claude-code\n")
    assert doctor.codex_model_lines(tmp_path, which=lambda name: "/usr/bin/codex") == []


def test_doctor_has_no_codex_row_without_codex(tmp_path):
    assert doctor.codex_model_lines(tmp_path, which=lambda name: None) == []
