"""validate.sh ask: one checker's question to a setup's read-only reviewer (plan 7b, Task 1).

The "tool" is review_helpers.Tool: nothing is started and nothing leaves the machine.
"""
import dataclasses
import json
import shutil

import pytest

import cross_check
import reviewers
import validate
import validators
from review_helpers import (
    LOCAL_ENV,
    MATERIAL,
    REAL,
    Tool,
    answer,
    branch,
    events,
    finding,
    make_factory,
    on_path,
    passing,
)

BASE = {"BASE_REF": "main", "SPEC_DIR": "docs/specs"}


@pytest.fixture
def factory(tmp_path):
    top = make_factory(tmp_path)
    shutil.copyfile(REAL / "factory" / "routing.yaml", top / "factory" / "routing.yaml")
    return top


@pytest.fixture
def project(repo, factory, capsys):
    branch(repo)
    assert validate.prepare(repo, {**BASE, "CHECKER_VENDOR": "codex"}, "t1", None, "", passing,
                            {"FACTORY_SETUP": "claude-code"}, factory) == 0
    capsys.readouterr()
    return repo


def folder(repo):
    return repo / ".factory/reports/t1-validate"


def ask(repo, factory, capsys, tool, checker="security", setup=None, environ=None, **values):
    code = validate.ask(repo, {**BASE, **values}, "t1", checker, setup,
                        environ if environ is not None else {"FACTORY_SETUP": "claude-code"},
                        factory, start=tool, which=on_path)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def saved(repo, checker="security"):
    return json.loads((folder(repo) / f"{checker}.json").read_text())


def test_ask_saves_the_raw_answer_and_collects(project, factory, capsys):
    said = answer("security", "FAIL", [finding()])
    tool = Tool(security=[said])
    code, out, _ = ask(project, factory, capsys, tool)
    assert code == 0 and tool.asked() == ["security"]
    assert (folder(project) / "security.raw.txt").read_text().strip() == said
    result = saved(project)
    assert result["verdict"] == "FAIL" and result["valid"] is True
    assert "collected security: FAIL" in out


def test_ask_sends_what_cross_check_sends_from_a_clean_copy(project, factory, capsys):
    tool = Tool()
    assert ask(project, factory, capsys, tool)[0] == 0
    call = tool.calls[0]
    prompts = {p.name: p for p in validators.load_all(factory / "factory" / "validators")}
    assert call["prompt"] == (f"{prompts['security'].body.rstrip()}\n\n"
                              f"{cross_check.in_copy(cross_check.MESSAGES['security'])}\n")
    assert set(call["files"]) == {"change.diff", "spec.md"}
    assert call["files"]["change.diff"] == (folder(project) / "change.diff").read_text()
    assert ".git" not in call["top"] and MATERIAL in call["top"]
    assert call["work"] != project and not call["work"].exists()


def test_ask_not_signed_in_saves_not_run_never_pass(project, factory, capsys):
    tool = Tool(signed_in=False)
    code, _, err = ask(project, factory, capsys, tool)
    assert code == 1 and tool.asked() == []
    result = saved(project)
    assert result["verdict"] == "WARN" and result["valid"] is False
    assert "The stand-in is not signed in." in result["problem"]
    assert validate.report(project, "t1", {}) == 0
    report = (project / ".factory/reports/t1-validate.md").read_text()
    row = next(line for line in report.splitlines() if line.startswith("| security |"))
    assert row.startswith("| security | WARN |") and "not signed in" in row


def test_ask_timeout_saves_not_run_never_pass(project, factory, capsys):
    tool = Tool(security=[reviewers.Done(None, "", "")])
    code, _, _ = ask(project, factory, capsys, tool)
    assert code == 1 and tool.asked() == ["security"]       # not asked a second time
    result = saved(project)
    assert result["valid"] is False and "no answer within" in result["problem"]


def test_ask_with_no_usable_answer_is_not_valid(project, factory, capsys):
    tool = Tool(security=["no json here", "still none"])
    code, _, _ = ask(project, factory, capsys, tool)
    assert code == 1 and tool.asked() == ["security", "security"]
    assert saved(project)["valid"] is False


def test_ask_without_an_ask_line_or_setup_asks_the_builders_own_setup(project, factory, capsys):
    # Issue #435: the default reviewer is the setup that built the change (same family).
    tool = Tool()
    code, out, _ = ask(project, factory, capsys, tool, checker="test")
    assert code == 0 and tool.asked() == ["test"]
    assert "ask: test by `claude-code`" in out and "--setup" in out
    assert saved(project, "test")["valid"] is True


def test_ask_with_a_setup_overrides_the_default(project, factory, capsys, monkeypatch):
    # Issue #435: --setup picks another reviewer, here of another family than the builder.
    chosen = []
    real = reviewers.load

    def spy(setup, *rest):
        chosen.append(setup.key)
        return real(setup, *rest)

    monkeypatch.setattr(reviewers, "load", spy)
    code, out, _ = ask(project, factory, capsys, Tool(), checker="test", setup="codex")
    assert code == 0 and chosen == ["codex"] and "ask: test by `codex`" in out


def test_ask_by_default_on_a_builder_that_cannot_review_exits_2(repo, factory, capsys):
    branch(repo)
    assert validate.prepare(repo, BASE, "t1", None, "", passing,
                            {"FACTORY_SETUP": "codex-local"}, factory) == 0
    capsys.readouterr()
    tool = Tool()
    code, _, err = ask(repo, factory, capsys, tool, checker="test", environ={})
    assert code == 2 and tool.calls == [] and "--setup" in err and "codex-local" in err


def test_ask_by_default_with_an_unknown_builder_exits_2(project, factory, capsys):
    path = folder(project) / "input.json"
    info = json.loads(path.read_text())
    info["builder"] = {"setup": "claude-code", "source": "default"}
    path.write_text(json.dumps(info))
    tool = Tool()
    code, _, err = ask(project, factory, capsys, tool, checker="test")
    assert code == 2 and tool.calls == [] and "not known" in err


def test_ask_whose_read_only_check_fails_is_unanswered_with_the_reason(
        project, factory, capsys, monkeypatch):
    # Issue #435: the reviewer cannot start read-only: nothing is asked, and the report names
    # the reviewer and the reason.
    real = reviewers.load

    def broken(*args):
        return dataclasses.replace(real(*args),
                                   isolated=lambda start, environ: "the sandbox let a write in.")

    monkeypatch.setattr(reviewers, "load", broken)
    tool = Tool()
    code, _, err = ask(project, factory, capsys, tool, checker="test")
    assert code == 1 and tool.asked() == []
    result = saved(project, "test")
    assert result["verdict"] == "WARN" and result["valid"] is False
    assert result["problem"].startswith("unanswered: ")
    assert "`claude-code`" in result["problem"] and "the sandbox let a write in." in \
        result["problem"]
    assert "did not run" in err
    assert validate.report(project, "t1", {}) == 0
    report = (project / ".factory/reports/t1-validate.md").read_text()
    row = next(line for line in report.splitlines() if line.startswith("| test |"))
    assert "unanswered" in row and "`claude-code`" in row


def test_ask_names_an_unknown_setup_with_2(project, factory, capsys):
    tool = Tool()
    code, _, _ = ask(project, factory, capsys, tool, setup="nope")
    assert code == 2 and tool.calls == []


def test_ask_before_prepare_exits_2(repo, factory, capsys):
    branch(repo)
    code, _, err = ask(repo, factory, capsys, Tool())
    assert code == 2 and "prepare" in err


def test_ask_uses_the_tools_own_model_not_second_reviewer_model(project, factory, capsys):
    tool = Tool()
    assert ask(project, factory, capsys, tool, SECOND_REVIEWER="codex",
               SECOND_REVIEWER_MODEL="m-x")[0] == 0
    assert all("m-x" not in part for part in tool.calls[0]["argv"])


def test_ask_on_a_local_setup_uses_the_coding_role(project, factory, capsys, monkeypatch):
    (project / ".factory").mkdir(exist_ok=True)
    (project / ".factory/local.env").write_text(LOCAL_ENV)
    chosen = []
    real = reviewers.load

    def spy(setup, model, *rest):
        chosen.append(model)
        return real(setup, model, *rest)

    monkeypatch.setattr(reviewers, "load", spy)
    assert ask(project, factory, capsys, Tool(), setup="qwen-code",
               SECOND_REVIEWER_MODEL="fast")[0] == 0
    assert chosen == [reviewers.DEFAULT_ROLE]


def test_event_holds_no_model_name(project, factory, capsys):
    assert ask(project, factory, capsys, Tool(), SECOND_REVIEWER_MODEL="m-x")[0] == 0
    assert validate.report(project, "t1", {"FACTORY_SETUP": "claude-code"}, factory) == 0
    found = events(project, "validate_result")
    assert found and "m-x" not in json.dumps(found)
    assert found[-1]["data"]["asked"] == {"security": reviewers.DIFFERENT}


@pytest.mark.parametrize("fails", [False, True])
def test_the_read_only_check_runs_before_the_copy_and_any_question_on_the_ask_line(
        project, factory, capsys, monkeypatch, fails):
    # Review of a5ddde7: for a checker on the `ask:` line (CHECKER_VENDOR), `isolated` runs
    # before the clean copy is made and before the reviewer is asked anything.
    order = []
    real_load, real_copy = reviewers.load, cross_check.clean_copy

    def isolated(start, environ):
        order.append("isolated")
        return "no sandbox." if fails else None

    def load(*args):
        return dataclasses.replace(real_load(*args), isolated=isolated)

    def clean_copy(root):
        order.append("copy")
        return real_copy(root)

    class Spy(Tool):
        def __call__(self, argv, cwd, env, limit):
            if argv[:3] != ["stand-in", "login", "status"]:
                order.append("asked")
            return super().__call__(argv, cwd, env, limit)

    monkeypatch.setattr(reviewers, "load", load)
    monkeypatch.setattr(cross_check, "clean_copy", clean_copy)
    code, _, _ = ask(project, factory, capsys, Spy())       # security: ask line, by codex
    if fails:
        assert code == 1 and order == ["isolated"]
        assert saved(project)["problem"].startswith("unanswered: the reviewer `codex`")
    else:
        assert code == 0 and order == ["isolated", "copy", "asked"]


def test_ask_with_a_setup_of_the_builders_family_exits_2_for_checker_vendor(
        project, factory, capsys):
    # security is on the `ask:` line (CHECKER_VENDOR): the family rule stays for it.
    tool = Tool()
    code, _, err = ask(project, factory, capsys, tool, setup="claude-code")
    assert code == 2 and tool.calls == [] and "same family" in err


def test_ask_with_a_setup_of_the_builders_family_is_taken_off_the_ask_line(
        project, factory, capsys):
    # Issue #435: off the `ask:` line, the same family is a choice the person may make.
    tool = Tool()
    code, out, _ = ask(project, factory, capsys, tool, checker="test", setup="claude-code")
    assert code == 0 and tool.asked() == ["test"] and "by `claude-code`" in out


def test_ask_with_a_pass_for_another_checker_is_not_valid(project, factory, capsys):
    tool = Tool(security=[answer("test"), answer("test")])
    code, _, _ = ask(project, factory, capsys, tool)
    assert code == 1 and saved(project)["valid"] is False


def test_ask_uses_the_builder_prepare_saved_not_the_shell(project, factory, capsys):
    # Re-review of 63b3b1c: prepare ran as FACTORY_SETUP=claude-code with no record; the
    # shell of `ask` names no setup, or another one. The builder prepare saw decides.
    assert json.loads((folder(project) / "input.json").read_text())["builder"] == {
        "setup": "claude-code", "source": "shell"}
    assert ask(project, factory, capsys, Tool(), environ={})[0] == 0
    assert ask(project, factory, capsys, Tool(), environ={"FACTORY_SETUP": "codex"})[0] == 0


@pytest.mark.parametrize("saved", [None, {"setup": "claude-code", "source": "default"},
                                   {"setup": "nope", "source": "shell"}, "claude-code"])
def test_ask_without_a_usable_saved_builder_exits_2(project, factory, capsys, saved):
    path = folder(project) / "input.json"
    info = json.loads(path.read_text())
    info.pop("builder", None)
    if saved is not None:
        info["builder"] = saved
    path.write_text(json.dumps(info))
    tool = Tool()
    code, _, err = ask(project, factory, capsys, tool)
    assert code == 2 and tool.calls == [] and "not known" in err


def test_ask_with_a_null_saved_builder_exits_2_even_when_the_shell_names_a_setup(
        project, factory, capsys):
    # Issue #100: `"builder": null` must fail closed like a missing builder, not read the shell.
    path = folder(project) / "input.json"
    info = json.loads(path.read_text())
    info["builder"] = None
    path.write_text(json.dumps(info))
    tool = Tool()
    code, _, err = ask(project, factory, capsys, tool, environ={"FACTORY_SETUP": "codex"})
    assert code == 2 and tool.calls == [] and "not known" in err


def test_a_codex_local_builder_with_a_local_family_vendor_is_refused(repo, factory, capsys):
    # Plan 7b, Task 2 review I1: the Codex section's `FACTORY_SETUP=codex-local` prepare line
    # records the local builder, so a CHECKER_VENDOR of the local family is refused.
    branch(repo)
    assert validate.prepare(repo, BASE, "t1", None, "", passing,
                            {"FACTORY_SETUP": "codex-local"}, factory) == 0
    capsys.readouterr()
    assert json.loads((folder(repo) / "input.json").read_text())["builder"]["setup"] == \
        "codex-local"
    path = folder(repo) / "input.json"
    info = json.loads(path.read_text())
    info["ask"] = {"security": "codex"}
    path.write_text(json.dumps(info))
    for setup in ("qwen-code", "claude-code-local"):
        tool = Tool()
        code, _, err = ask(repo, factory, capsys, tool, setup=setup, environ={})
        assert code == 2 and tool.calls == [] and "same family" in err, setup


def ask_architecture(repo, factory, capsys, rules, content=None):
    branch(repo)
    if content is not None:
        (repo / rules).write_bytes(content)
    settings = {**BASE, "CHECKER_VENDOR": "codex", "ARCHITECTURE_RULES": rules}
    assert validate.prepare(repo, settings, "t1", None, "", passing,
                            {"FACTORY_SETUP": "claude-code"}, factory) == 0
    capsys.readouterr()
    tool = Tool()
    code, out, err = ask(repo, factory, capsys, tool, checker="architecture", setup="codex",
                         ARCHITECTURE_RULES=rules)
    return code, out, err, tool


def test_ask_architecture_with_an_empty_rules_setting_is_a_valid_warn_as_in_cross_check(
        repo, factory, capsys):
    """Issue #151: with ARCHITECTURE_RULES empty, `ask architecture` saves what cross-check
    gives, and what the architecture prompt asks for in the session: WARN, valid, one low
    finding "no architecture rules". No tool is asked."""
    code, out, _, tool = ask_architecture(repo, factory, capsys, "")
    assert code == 0 and tool.calls == []
    result = saved(repo, "architecture")
    assert (result["verdict"], result["problem"], result["valid"]) == \
        ("WARN", cross_check.NO_RULES, True)
    assert [(item["severity"], item["issue"]) for item in result["findings"]] == \
        [("low", "no architecture rules")]
    assert cross_check.NO_RULES in out


@pytest.mark.parametrize("problem", ["missing", "not text"])
def test_ask_architecture_with_a_named_rules_file_it_cannot_read_did_not_run(
        repo, factory, capsys, problem):
    """Review of #281, point 3: a file that is named but missing or unreadable is not "no
    rules": the checker did not run, and the result is not valid."""
    name = "docs/guides/team-rules.md"
    content = b"\xff\xfe rules\n" if problem == "not text" else None
    code, _, err, tool = ask_architecture(repo, factory, capsys, name, content)
    assert code == 1 and tool.calls == []
    result = saved(repo, "architecture")
    assert result["verdict"] == "WARN" and result["valid"] is False
    assert name in result["problem"]
    assert ("does not exist" if problem == "missing" else "cannot be read") in result["problem"]
    assert "did not run" in err
