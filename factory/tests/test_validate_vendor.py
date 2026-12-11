"""CHECKER_VENDOR: the security checker on a setup of another model family (plan 7b, Task 1).

No AI tool starts here: the setups and prompts are the real ones, the drivers are stand-ins.
"""
import json
import shutil
from pathlib import Path

import pytest

import checker_output
import machine_record
import routing
import validate
from review_helpers import REAL, branch, make_factory, passing

BASE = {"BASE_REF": "main", "SPEC_DIR": "docs/specs"}


@pytest.fixture
def factory(tmp_path):
    top = make_factory(tmp_path)
    shutil.copyfile(REAL / "factory" / "routing.yaml", top / "factory" / "routing.yaml")
    return top


@pytest.fixture
def project(repo):
    branch(repo)
    return repo


def prepare(repo, capsys, factory, environ=None, **values):
    code = validate.prepare(repo, {**BASE, **values}, "t1", None, "", passing,
                            {"FACTORY_SETUP": "claude-code"} if environ is None else environ,
                            factory)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def info(repo):
    return json.loads((repo / ".factory/reports/t1-validate/input.json").read_text())


def test_vendor_off_by_default_runs_security_in_session(project, capsys, factory):
    code, out, _ = prepare(project, capsys, factory)
    assert code == 0
    run = next(line for line in out.splitlines() if line.startswith("run:"))
    assert "security" in run.split()
    assert "ask:" not in out and "ask" not in info(project)


def test_vendor_moves_security_to_an_ask_line(project, capsys, factory):
    code, out, _ = prepare(project, capsys, factory, CHECKER_VENDOR="codex")
    assert code == 0
    run = next(line for line in out.splitlines() if line.startswith("run:"))
    assert "security" not in run.split()
    assert "ask: security by codex" in out.splitlines()
    assert info(project)["ask"] == {"security": "codex"}


def test_vendor_of_the_same_family_is_refused(project, capsys, factory):
    code, _, err = prepare(project, capsys, factory, environ={"FACTORY_SETUP": "codex"},
                           CHECKER_VENDOR="codex")
    assert code == 2 and "same family" in err and "CHECKER_VENDOR" in err
    assert not (project / ".factory/reports/t1-validate").exists()


@pytest.mark.parametrize("value, words", [("nope", "is no setup"),
                                          ("opencode", "cannot review (reviews: false)")])
def test_unknown_setup_or_one_that_cannot_review_is_refused(project, capsys, factory, value,
                                                            words):
    code, _, err = prepare(project, capsys, factory, CHECKER_VENDOR=value)
    assert code == 2 and words in err and "CHECKER_VENDOR" in err


def test_vendor_with_a_defaulted_builder_is_refused(project, capsys, factory):
    code, _, err = prepare(project, capsys, factory, environ={}, CHECKER_VENDOR="codex")
    assert code == 2 and "FACTORY_SETUP" in err


@pytest.mark.parametrize("model, code, words", [
    ("openai/some-model", 2, "same family"),
    ("", 2, "OPENCODE_MODEL is empty: the family of opencode-frontier is not known"),
    ("anthropic/some-model", 0, "")])
def test_by_model_builder_of_the_same_provider_is_refused(project, capsys, factory, model, code,
                                                          words):
    found, out, err = prepare(project, capsys, factory,
                              environ={"FACTORY_SETUP": "opencode-frontier"},
                              CHECKER_VENDOR="codex", OPENCODE_MODEL=model)
    assert found == code, err
    assert words in err and "by-model" not in err + out
    if code == 0:
        assert "ask: security by codex" in out.splitlines()


def test_builder_names_its_source(project):
    known = ("claude-code", "codex")
    assert validate.builder(project, {"FACTORY_SETUP": "codex"}, known) == ("codex", "shell")
    assert validate.builder(project, {}, known) == ("claude-code", "default")
    machine_record.save(project, machine_record.Record(("codex",)))
    assert validate.builder(project, {}, known) == ("codex", "record")
    assert validate.first_setup(project, {}, known) == "codex"


def test_not_run_default_reason_is_unchanged():
    result = checker_output.not_run("spec")
    assert (result.verdict, result.problem, result.valid) == ("WARN", "this checker did not run",
                                                              False)
    other = checker_output.not_run("security", "the vendor did not answer")
    assert (other.verdict, other.problem, other.valid) == ("WARN", "the vendor did not answer",
                                                           False)


def test_routes_show_the_checker_vendor_line(tmp_path):
    table = routing.load(REAL / "factory" / "routing.yaml")
    assert table.checker_vendor == ("CHECKER_VENDOR", ("security-check",))
    off = routing.vendor_line(table, "")
    assert off == "security-check: in session (CHECKER_VENDOR empty)"
    on = routing.vendor_line(table, "codex", "a relation")
    assert on == "security-check: by codex (a relation)"


def test_routing_file_without_the_vendor_line_still_loads(tmp_path):
    text = (REAL / "factory" / "routing.yaml").read_text()
    kept = "\n".join(line for line in text.splitlines() if not line.startswith("checker_vendor"))
    path = tmp_path / "routing.yaml"
    path.write_text(kept + "\n")
    assert routing.load(path).checker_vendor == ("", ())


def test_skill_names_the_ask_command():
    text = (REAL / ".claude/skills/validate/SKILL.md").read_text()
    assert "validate.sh ask <checker>" in text


def test_both_config_files_name_the_setting_off():
    for path in (REAL / ".factory/config.env", REAL / "factory/install-templates/config.env"):
        lines = Path(path).read_text().splitlines()
        assert "CHECKER_VENDOR=" in lines, path


def test_local_builder_from_the_record_with_a_local_vendor_is_refused(project, capsys, factory):
    machine_record.save(project, machine_record.Record(("claude-code-local",)))
    code, _, err = prepare(project, capsys, factory, environ={}, CHECKER_VENDOR="qwen-code")
    assert code == 2 and "same family" in err and "claude-code-local" in err


def test_local_setups_with_no_local_env_are_one_family(project, capsys, factory):
    code, _, err = prepare(project, capsys, factory, environ={"FACTORY_SETUP": "qwen-code"},
                           CHECKER_VENDOR="claude-code-local")
    assert code == 2 and "same family" in err


def test_a_named_setup_that_is_unknown_is_refused_when_the_vendor_is_set(project, capsys,
                                                                         factory):
    machine_record.save(project, machine_record.Record(("claude-code",)))
    code, _, err = prepare(project, capsys, factory, environ={"FACTORY_SETUP": "claude-cod"},
                           CHECKER_VENDOR="codex")
    assert code == 2 and "FACTORY_SETUP" in err


def test_the_skill_does_not_default_to_a_fixed_setup():
    text = (REAL / ".claude/skills/validate/SKILL.md").read_text()
    assert ":-" not in text
    # The Codex section names its builder on purpose (plan 7b, rule F): the person runs
    # `prepare` in their own shell, whose FACTORY_SETUP may name another setup.
    head, codex = text.split("## In Codex\n", 1)
    codex, rest = codex.split("\n## ", 1)       # the Codex section alone, then what follows
    rest = head + rest
    assert "FACTORY_SETUP=" not in rest.replace("FACTORY_SETUP=<", "")
    assert codex.count("FACTORY_SETUP=") == 2
    assert codex.count("FACTORY_SETUP=codex ") == codex.count("FACTORY_SETUP=codex-local`") == 1
    assert "FACTORY_SETUP" in text and "./install.sh --setup" in text


def test_skill_step_3_is_for_the_run_list_only():
    text = (REAL / "factory/validators/validate.md").read_text()
    step = next(line for line in text.splitlines() if line.startswith("3. "))
    assert "`run:`" in step
