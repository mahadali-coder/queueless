"""`./factory-setup --add agent-identity` (issue #340): the agent's own GitHub login. Every `gh`
call is answered by a stand-in, and every token is an obvious fake."""
import stat
from pathlib import Path

import pytest
from setup import agent_identity_step as step
from setup import main as setup_main
from setup.ask import TerminalAsk
from setup.stages import Context, run_stages

import agent_identity
from setup_fakes import FakeRun, ScriptedAsk

FAKE = "github_pat_FAKE0000000000000000000000"
WHOAMI = ("gh", "api", "user")
REPO = "owner-a/repo-a"
PERMS = ("gh", "api", f"repos/{REPO}")
WRITE = (0, "perm=false false true\n")


def gh(user=(0, "login=agent-bot\n"), perms=WRITE):
    return FakeRun({WHOAMI: user, PERMS: perms})
CONFIG = "# settings\nQUEUE_APPROVERS=person-a\nAGENT_LOGIN={login}\nQUEUE_RISKS=risk-low\n"


def context(tmp_path, ask, run, login="", config=None, lines=None):
    root = tmp_path / "project"
    (root / ".factory").mkdir(parents=True)
    (root / ".factory" / "config.env").write_text(config or CONFIG.format(login=login))
    home = tmp_path / "home"
    home.mkdir()
    ctx = Context(root=root, ask=ask, run=run, say=(lines if lines is not None else []).append,
                  values={"home": str(home), "repo": REPO}, log=tmp_path / "setup.log")
    return ctx, home


def said(lines):
    return "\n".join(lines)


def test_the_flag_runs_the_stage(monkeypatch):
    seen = []
    monkeypatch.setattr(setup_main, "run_stages", lambda ctx, stages: seen.extend(stages) or 0)
    assert setup_main.main(["--add", "agent-identity"], ask=ScriptedAsk([]), run=FakeRun()) == 0
    assert [one.title for one in seen] == [step.TITLE]


def test_a_new_identity_asks_the_login_then_the_token_and_saves_both(tmp_path):
    ask = ScriptedAsk(["Agent-Bot", FAKE])
    run = gh()
    lines = []
    ctx, home = context(tmp_path, ask, run, lines=lines)
    assert run_stages(ctx, [step.stage()]) == 0
    ask.finished()
    config = (ctx.root / ".factory" / "config.env").read_text()
    assert "AGENT_LOGIN=agent-bot\n" in config and "QUEUE_APPROVERS=person-a\n" in config
    assert agent_identity.read_token(home) == FAKE
    assert stat.S_IMODE(agent_identity.token_path(home).stat().st_mode) == 0o600
    assert len(run.calls) == 2
    for call in run.calls:
        assert FAKE not in " ".join(call["command"]) and call["env"]["GH_TOKEN"] == FAKE
        assert call["stdin"] is None
    assert FAKE not in said(lines) and FAKE not in "".join(ask.questions)
    assert "pull request" in said(lines)          # config.env is committed by a pull request


def test_the_steps_on_github_are_shown_before_the_login_is_asked(tmp_path):
    lines = []
    ctx, _ = context(tmp_path, ScriptedAsk(["agent-bot", FAKE]),
                     gh(), lines=lines)
    run_stages(ctx, [step.stage()])
    text = said(lines)
    for words in ("machine user", "Write", "Contents", "Pull requests", "Issues",
                  "Administration", "agent-identity.md"):
        assert words in text


def test_a_set_login_is_not_asked_again(tmp_path):
    ask = ScriptedAsk([FAKE])
    ctx, home = context(tmp_path, ask, gh(), login="agent-bot")
    assert run_stages(ctx, [step.stage()]) == 0
    ask.finished()
    assert agent_identity.read_token(home) == FAKE


def test_a_login_that_is_an_approver_stops_and_saves_nothing(tmp_path):
    lines = []
    ctx, home = context(tmp_path, ScriptedAsk(["Person-A"]), FakeRun(), lines=lines)
    assert run_stages(ctx, [step.stage()]) == 2
    assert "QUEUE_APPROVERS" in said(lines)
    assert "AGENT_LOGIN=\n" in (ctx.root / ".factory" / "config.env").read_text()
    assert not agent_identity.token_path(home).exists()


def test_an_agent_login_already_in_approvers_stops(tmp_path):
    config = "QUEUE_APPROVERS=person-a agent-bot\nAGENT_LOGIN=agent-bot\n"
    ctx, _ = context(tmp_path, ScriptedAsk([]), FakeRun(), config=config)
    assert run_stages(ctx, [step.stage()]) == 2


@pytest.mark.parametrize("answer", ["ghp_classic0000", ""])
def test_a_token_that_is_not_fine_grained_stops_before_any_call(tmp_path, answer):
    run = FakeRun()
    ctx, home = context(tmp_path, ScriptedAsk([answer]), run, login="agent-bot")
    assert run_stages(ctx, [step.stage()]) == 2
    assert run.calls == [] and not agent_identity.token_path(home).exists()


@pytest.mark.parametrize("run, words", [
    (gh(user=(0, "login=person-a\n")), "person-a"),
    (gh(user=(1, "HTTP 401")), "did not accept"),
    (gh(user=(0, "warning: only a warning\n")), "did not accept"),
    (gh(perms=(1, "HTTP 404: Not Found")), "cannot reach owner-a/repo-a"),
    (gh(perms=(0, "perm=false false false\n")), "cannot push"),
    (gh(perms=(0, "perm=true false true\n")), "more than Write"),
    (gh(perms=(0, "perm=false true true\n")), "more than Write"),
])
def test_a_token_of_another_login_refused_or_without_write_is_not_saved(tmp_path, run, words):
    lines = []
    ctx, home = context(tmp_path, ScriptedAsk([FAKE]), run, login="agent-bot", lines=lines)
    assert run_stages(ctx, [step.stage()]) == 2
    assert words in said(lines) and FAKE not in said(lines)
    assert not agent_identity.token_path(home).exists()


def test_done_when_the_saved_token_is_the_agent_login(tmp_path):
    ask = ScriptedAsk([])
    ctx, home = context(tmp_path, ask, gh(), login="agent-bot")
    agent_identity.save_token(home, FAKE)
    assert run_stages(ctx, [step.stage()]) == 0
    assert ask.questions == []


def test_the_terminal_asks_for_the_token_without_echo(monkeypatch):
    seen = []
    monkeypatch.setattr("getpass.getpass", lambda prompt: seen.append(prompt) or f" {FAKE} ")
    assert TerminalAsk().secret("The token") == FAKE
    assert seen and seen[0].startswith("The token")


def test_the_config_without_an_agent_login_line_gets_one(tmp_path):
    ctx, _ = context(tmp_path, ScriptedAsk(["agent-bot", FAKE]),
                     gh(), config="QUEUE_APPROVERS=person-a\n")
    assert run_stages(ctx, [step.stage()]) == 0
    assert "AGENT_LOGIN=agent-bot" in (ctx.root / ".factory" / "config.env").read_text()


def test_the_setup_guide_names_the_part():
    text = (Path(__file__).resolve().parents[2] / "docs" / "guides" / "setup.md").read_text()
    assert "--add agent-identity" in text


def test_a_gh_warning_after_the_login_is_not_read_as_the_login(tmp_path):
    """Review I2: setup's runner gives stdout and stderr together."""
    ctx, home = context(tmp_path, ScriptedAsk([FAKE]),
                        gh(user=(0, "login=agent-bot\nwarning: a notice from gh\n")),
                        login="agent-bot")
    assert run_stages(ctx, [step.stage()]) == 0
    assert agent_identity.read_token(home) == FAKE


def test_a_known_login_says_whose_token_to_paste(tmp_path):
    """Review I3: a second machine, or a re-run after the token expired."""
    lines = []
    ctx, _ = context(tmp_path, ScriptedAsk([FAKE]), gh(), login="agent-bot", lines=lines)
    assert run_stages(ctx, [step.stage()]) == 0
    assert "token of agent-bot" in said(lines) and "agent-identity.md" in said(lines)


def test_an_expired_saved_token_is_asked_again_and_replaced(tmp_path):
    """Review minor 8: the re-run the guide promises when the token expires."""
    new = "github_pat_FAKE1111111111111111111111"
    run = FakeRun({WHOAMI: [(1, "HTTP 401"), (0, "login=agent-bot\n")], PERMS: WRITE})
    ask = ScriptedAsk([new])
    ctx, home = context(tmp_path, ask, run, login="agent-bot")
    agent_identity.save_token(home, FAKE)
    assert run_stages(ctx, [step.stage()]) == 0
    ask.finished()
    assert agent_identity.read_token(home) == new


def test_without_a_github_origin_setup_stops_before_asking_the_token(tmp_path):
    ask = ScriptedAsk([])
    ctx, home = context(tmp_path, ask, FakeRun(), login="agent-bot")
    del ctx.values["repo"]
    assert run_stages(ctx, [step.stage()]) == 2
    assert ask.questions == [] and not agent_identity.token_path(home).exists()
