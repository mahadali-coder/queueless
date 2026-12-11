"""The machine checks: tools, sign-in, permissions, git."""
import os
from pathlib import Path

import pytest
from setup import machine
from setup.stages import Context, Stopped, run_stages

import board_setup
from setup_fakes import FakeRun, ScriptedAsk, make_starter

OK_ALL = "github.com\n  - Logged in to github.com account me (keyring)\n" \
         "  - Active account: true\n  - Token scopes: 'repo', 'workflow', 'project'\n"
OK_REPO = OK_ALL.replace("'repo', 'workflow', 'project'", "'repo'")
STAGES = {stage.title: stage for stage in machine.machine_stages()}


@pytest.fixture(autouse=True)
def lonely_git(monkeypatch, tmp_path):
    """No identity or helper from the machine running the tests."""
    empty = tmp_path / "empty.gitconfig"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(empty))
    # Apple's git also reads a config of its own (credential.helper=osxkeychain) unless this
    # is set (#386).
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def context(root: Path, ask: ScriptedAsk, run: FakeRun) -> tuple[Context, list[str]]:
    said: list[str] = []
    return Context(root=root, ask=ask, run=run, say=said.append, values={},
                   log=root / "x.log"), said


def test_not_signed_in_waits_for_gh_auth_login(tmp_path):
    ask = ScriptedAsk([None])
    # the answers: done(), do(), the check after the wait
    run = FakeRun({("gh", "auth", "status"): [(1, "no"), (1, "no"), (0, OK_ALL)]})
    ctx, _ = context(tmp_path, ask, run)
    stage = STAGES["GitHub sign-in"]
    assert not stage.done(ctx)
    stage.do(ctx)
    assert "gh auth login -s workflow,project" in ask.questions[0]
    assert stage.done(ctx)
    ask.finished()


def test_still_not_signed_in_after_waiting_stops(tmp_path):
    ask = ScriptedAsk([None])
    ctx, _ = context(tmp_path, ask, FakeRun({("gh", "auth", "status"): (1, "no")}))
    with pytest.raises(Stopped, match="still not signed in"):
        STAGES["GitHub sign-in"].do(ctx)
    ask.finished()


def test_GH_TOKEN_without_readable_scopes_stops_with_unset_advice(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "x")
    ask = ScriptedAsk([])
    ctx, _ = context(tmp_path, ask, FakeRun({("gh", "auth", "status"): (0, "Logged in\n")}))
    stage = STAGES["GitHub sign-in"]
    assert not stage.done(ctx)
    with pytest.raises(Stopped, match="unset GH_TOKEN"):
        stage.do(ctx)
    ask.finished()


def test_missing_scopes_runs_one_refresh(tmp_path):
    ask = ScriptedAsk([])
    # the answers: done(), do(), the check after the refresh
    run = FakeRun({("gh", "auth", "status"): [(0, OK_REPO), (0, OK_REPO), (0, OK_ALL)],
                   ("gh", "auth", "refresh"): (0, "")})
    ctx, _ = context(tmp_path, ask, run)
    stage = STAGES["GitHub permissions"]
    assert not stage.done(ctx)
    stage.do(ctx)
    refreshes = [c for c in run.calls if c["command"][:3] == ["gh", "auth", "refresh"]]
    assert len(refreshes) == 1 and refreshes[0]["interactive"] is True
    assert refreshes[0]["command"] == ["gh", "auth", "refresh", "-h", "github.com", "-s",
                                       "workflow,project"]
    ask.finished()


def test_scopes_still_missing_after_refresh_stops(tmp_path):
    run = FakeRun({("gh", "auth", "status"): (0, OK_REPO), ("gh", "auth", "refresh"): (0, "")})
    ctx, _ = context(tmp_path, ScriptedAsk([]), run)
    with pytest.raises(Stopped, match="workflow"):
        STAGES["GitHub permissions"].do(ctx)
    assert len([c for c in run.calls if c["command"][:3] == ["gh", "auth", "refresh"]]) == 1


def test_has_scope_reads_only_the_active_account():
    accounts = """github.com
  ✓ Logged in to github.com account a (keyring)
  - Active account: {first}
  - Token scopes: 'gist', 'read:org', 'repo'

  ✓ Logged in to github.com account b (keyring)
  - Active account: {second}
  - Token scopes: 'project', 'repo'
"""
    assert not board_setup.has_scope(accounts.format(first="true", second="false"), "project")
    assert board_setup.has_scope(accounts.format(first="false", second="true"), "project")
    assert board_setup.has_scope(accounts.format(first="false", second="true"), "repo")
    assert not board_setup.has_scope("  - Token scopes: 'read:project'\n", "project")
    assert board_setup.has_scope("  - Token scopes: 'workflow'\n", "workflow")


def test_https_without_a_credential_helper_runs_setup_git(tmp_path):
    root = make_starter(tmp_path)
    run = FakeRun({("gh", "config", "get", "git_protocol"): (0, "https\n"),
                   ("gh", "auth", "setup-git"): (0, "")})
    ctx, _ = context(root, ScriptedAsk([]), run)
    stage = STAGES["git sign-in for pushes"]
    assert not stage.done(ctx)
    stage.do(ctx)
    assert ["gh", "auth", "setup-git"] in [c["command"] for c in run.calls]


def test_ssh_or_an_existing_helper_needs_no_setup_git(tmp_path):
    root = make_starter(tmp_path)
    ssh = FakeRun({("gh", "config", "get", "git_protocol"): (0, "ssh\n")})
    assert STAGES["git sign-in for pushes"].done(context(root, ScriptedAsk([]), ssh)[0])
    run = FakeRun({("gh", "config", "get", "git_protocol"): (0, "https\n")})
    ctx, _ = context(root, ScriptedAsk([]), run)
    run(["git", "config", "--local", "credential.https://github.com.helper", "store"], root)
    assert STAGES["git sign-in for pushes"].done(ctx)


def test_no_git_identity_is_asked_and_set_for_this_repository(tmp_path):
    root = make_starter(tmp_path)
    ask = ScriptedAsk(["Ada Lovelace", "ada@example.com"])
    run = FakeRun()
    ctx, _ = context(root, ask, run)
    stage = STAGES["git identity"]
    assert not stage.done(ctx)
    stage.do(ctx)
    assert stage.done(ctx)
    sets = [c["command"] for c in run.calls if "--get" not in c["command"]
            and c["command"][1:2] == ["config"]]
    assert sets and all("--global" not in command for command in sets)
    assert run(["git", "config", "--local", "user.email"], root)[1].strip() == "ada@example.com"
    ask.finished()


def test_git_identity_email_needs_an_at_sign(tmp_path):
    seen = []

    class Checking(ScriptedAsk):
        def text(self, question, default, check=None):
            if "email" in question:
                seen.append(check("nobody"))
                seen.append(check("a@b.c"))
            return super().text(question, default, check=None)

    root = make_starter(tmp_path)
    ctx, _ = context(root, Checking(["Ada", "a@b.c"]), FakeRun())
    STAGES["git identity"].do(ctx)
    assert seen[0] and seen[1] is None


def test_tools_missing_offers_install_sh(tmp_path):
    ask = ScriptedAsk([True])
    run = FakeRun({("make", "doctor"): [(1, "missing"), (0, "ok")], ("./install.sh",): (0, "")})
    ctx, _ = context(tmp_path, ask, run)
    stage = STAGES["tools"]
    assert not stage.done(ctx)
    stage.do(ctx)
    commands = [(c["command"], c["interactive"]) for c in run.calls]
    assert (["./install.sh"], True) in commands
    assert commands.count((["make", "doctor"], False)) == 2
    ask.finished()


def test_install_sh_gets_the_persons_path_from_before_factory_setup_432(tmp_path, monkeypatch):
    run = FakeRun({("make", "doctor"): (0, "ok"), ("./install.sh",): (0, "")})
    ctx, _ = context(tmp_path, ScriptedAsk([True]), run)
    monkeypatch.setattr(machine, "SHELL_PATH", {"path": "/the/persons/own"})
    STAGES["tools"].do(ctx)
    env = next(call["env"] for call in run.calls if call["command"] == ["./install.sh"])
    assert env["FACTORY_ORIGINAL_PATH"] == "/the/persons/own"
    assert env["HOME"] == os.environ["HOME"]        # the rest is this process's environment


def test_without_a_saved_path_install_sh_gets_the_plain_environment(tmp_path, monkeypatch):
    run = FakeRun({("make", "doctor"): (0, "ok"), ("./install.sh",): (0, "")})
    ctx, _ = context(tmp_path, ScriptedAsk([True]), run)
    monkeypatch.setattr(machine, "SHELL_PATH", {})
    STAGES["tools"].do(ctx)
    assert next(call["env"] for call in run.calls if call["command"] == ["./install.sh"]) is None


def test_tools_declined_or_still_missing_stops(tmp_path):
    no = ScriptedAsk([False])
    ctx, _ = context(tmp_path, no, FakeRun({("make", "doctor"): (1, "missing")}))
    with pytest.raises(Stopped):
        STAGES["tools"].do(ctx)
    no.finished()
    yes = ScriptedAsk([True])
    run = FakeRun({("make", "doctor"): (1, "missing"), ("./install.sh",): (0, "")})
    ctx, _ = context(tmp_path, yes, run)
    with pytest.raises(Stopped, match="make doctor"):
        STAGES["tools"].do(ctx)
    yes.finished()


def test_stage_order_and_all_done_runs_nothing(tmp_path):
    assert list(STAGES) == ["tools", "AI tool plugins", "GitHub sign-in", "GitHub permissions",
                            "git sign-in for pushes", "git identity"]
    root = make_starter(tmp_path)
    run = FakeRun({("gh", "auth", "status"): (0, OK_ALL),
                   ("gh", "config", "get", "git_protocol"): (0, "ssh\n"),
                   ("make", "doctor"): (0, "")})
    run(["git", "config", "--local", "user.name", "A"], root)
    run(["git", "config", "--local", "user.email", "a@b.c"], root)
    ctx, _ = context(root, ScriptedAsk([]), run)
    assert run_stages(ctx, machine.machine_stages()) == 0


# --- issue #384: the keychain helper that git's own install brings on macOS ---------------------
# Apple's git and Homebrew's git set credential.helper=osxkeychain in a config file of the
# install. git names where a value comes from: `system` for a system file, `unknown` for the
# file inside Apple's git, and `global`, `local`, `worktree` or `command` for a person's own.

HELPER = ("git", "config", "--show-scope", "--get-urlmatch", "credential.helper")
KEYCHAIN = ("osxkeychain",
            "/Library/Developer/CommandLineTools/usr/libexec/git-core/git-credential-osxkeychain",
            "osxkeychain --quiet")


def sign_in_stage(tmp_path, answer: str, protocol: str = "https"):
    root = make_starter(tmp_path)
    run = FakeRun({("gh", "config", "get", "git_protocol"): (0, protocol + "\n"),
                   HELPER: (0, answer), ("gh", "auth", "setup-git"): (0, "")})
    ctx, said = context(root, ScriptedAsk([]), run)
    return STAGES["git sign-in for pushes"], ctx, run, said


@pytest.mark.parametrize("scope", ["system", "unknown"])
@pytest.mark.parametrize("helper", KEYCHAIN)
def test_the_keychain_helper_of_the_git_install_still_runs_setup_git(tmp_path, scope, helper):
    stage, ctx, run, _ = sign_in_stage(tmp_path, f"{scope}\t{helper}\n")
    assert not stage.done(ctx)
    stage.do(ctx)
    assert ["gh", "auth", "setup-git"] in [c["command"] for c in run.calls]


@pytest.mark.parametrize("scope", ["global", "local", "worktree", "command"])
@pytest.mark.parametrize("helper", KEYCHAIN)
def test_a_keychain_helper_the_person_set_is_their_choice(tmp_path, scope, helper):
    stage, ctx, run, _ = sign_in_stage(tmp_path, f"{scope}\t{helper}\n")
    assert stage.done(ctx)
    assert ["gh", "auth", "setup-git"] not in [c["command"] for c in run.calls]


@pytest.mark.parametrize("scope", ["system", "unknown", "global", "local"])
@pytest.mark.parametrize("helper", [
    "!/opt/homebrew/bin/gh auth git-credential",        # what `gh auth setup-git` writes
    "!/usr/bin/gh auth git-credential",
    "store",
    "cache --timeout=3600",
    "/usr/local/bin/my-osxkeychain-wrapper",            # a person's own helper
])
def test_any_other_helper_needs_no_setup_git(tmp_path, scope, helper):
    stage, ctx, _, _ = sign_in_stage(tmp_path, f"{scope}\t{helper}\n")
    assert stage.done(ctx)


def test_no_helper_at_all_runs_setup_git(tmp_path):
    root = make_starter(tmp_path)
    run = FakeRun({("gh", "config", "get", "git_protocol"): (0, "https\n"), HELPER: (1, ""),
                   ("gh", "auth", "setup-git"): (0, "")})
    ctx, _ = context(root, ScriptedAsk([]), run)
    assert not STAGES["git sign-in for pushes"].done(ctx)


def test_the_keychain_helper_does_not_matter_with_ssh(tmp_path):
    stage, ctx, _, _ = sign_in_stage(tmp_path, "system\tosxkeychain\n", protocol="ssh")
    assert stage.done(ctx)


def test_set_up_says_that_git_now_signs_in_through_gh(tmp_path):
    stage, ctx, _, said = sign_in_stage(tmp_path, "system\tosxkeychain\n")
    stage.do(ctx)
    assert said == ["git now signs in to github.com through gh (`gh auth setup-git` wrote "
                    "that to ~/.gitconfig)."]


def test_a_failed_setup_git_says_nothing_of_the_kind(tmp_path):
    root = make_starter(tmp_path)
    run = FakeRun({("gh", "auth", "setup-git"): (1, "no")})
    ctx, said = context(root, ScriptedAsk([]), run)
    with pytest.raises(Stopped):
        STAGES["git sign-in for pushes"].do(ctx)
    assert said == []


def test_real_git_names_the_scope_of_a_helper(tmp_path):
    # The real answer of git, not a scripted one: a helper in this repository's own config.
    root = make_starter(tmp_path)
    run = FakeRun({("gh", "config", "get", "git_protocol"): (0, "https\n")})
    ctx, _ = context(root, ScriptedAsk([]), run)
    run(["git", "config", "--local", "credential.https://github.com.helper", "osxkeychain"], root)
    code, text = run([*HELPER, "https://github.com"], root)
    assert (code, text.strip()) == (0, "local\tosxkeychain")
    assert STAGES["git sign-in for pushes"].done(ctx)


def test_tools_missing_installs_the_persons_ai_tool(tmp_path, monkeypatch):
    # #383: AI_TOOL names a tool no recorded setup installed: plain ./install.sh would install
    # Claude Code, so the question and the command name the tool's setup
    monkeypatch.delenv("FACTORY_LOCAL_ENV", raising=False)
    (tmp_path / "factory" / "ai-tools").mkdir(parents=True)
    real = Path(__file__).resolve().parents[2] / "factory" / "ai-tools" / "setups.yaml"
    (tmp_path / "factory" / "ai-tools" / "setups.yaml").write_text(real.read_text())
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "local.env").write_text("AI_TOOL=codex\n")
    ask = ScriptedAsk([True])
    run = FakeRun({("make", "doctor"): [(0, "ok")], ("./install.sh",): (0, "")})
    ctx, _ = context(tmp_path, ask, run)
    STAGES["tools"].do(ctx)
    assert "./install.sh --setup codex" in ask.questions[0]
    assert "Claude" not in ask.questions[0]
    commands = [(call["command"], call["interactive"]) for call in run.calls]
    assert (["./install.sh", "--setup", "codex"], True) in commands


# --- issue #396: one install of gh, one sign-in ------------------------------------------------

def test_the_tools_stage_comes_before_the_github_sign_in():
    titles = [stage.title for stage in machine.machine_stages()]
    assert titles.index("tools") < titles.index("GitHub sign-in") < titles.index(
        "GitHub permissions")


def test_a_fresh_machine_gets_one_sign_in_with_the_scopes_and_no_refresh(tmp_path, monkeypatch):
    """gh signed out: one `gh auth login` line, with `-s workflow,project`; the person signs in
    with it, so the sign-in has every scope and no `gh auth refresh` runs."""
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    ask = ScriptedAsk([None])
    status = [(1, "You are not logged into any GitHub hosts.\n")] * 2 + [(0, OK_ALL)] * 10
    run = FakeRun({("gh", "auth", "status"): status, ("make", "doctor"): (0, ""),
                   ("gh", "config", "get", "git_protocol"): (0, "ssh\n")})
    ctx, said = context(tmp_path, ask, run)
    stages = [one for one in machine.machine_stages() if one.title != "git identity"]
    assert run_stages(ctx, stages) == 0, said
    ask.finished()
    screen = [*ask.questions, *said]
    logins = [line for text in screen for line in text.splitlines() if "gh auth login" in line]
    assert len(logins) == 1 and "gh auth login -s workflow,project" in logins[0]
    assert not any(c["command"][:3] == ["gh", "auth", "refresh"] for c in run.calls)
    assert not any("more permissions" in line for line in said)
    # The tools were checked before the sign-in.
    commands = [c["command"][:2] for c in run.calls]
    assert commands.index(["make", "doctor"]) < commands.index(["gh", "auth"])


def test_a_sign_in_with_every_scope_runs_no_refresh(tmp_path):
    run = FakeRun({("gh", "auth", "status"): (0, OK_ALL)})
    ctx, _ = context(tmp_path, ScriptedAsk([]), run)
    stage = STAGES["GitHub permissions"]
    assert stage.done(ctx)
    assert run_stages(ctx, [stage]) == 0
    assert not any(c["command"][:3] == ["gh", "auth", "refresh"] for c in run.calls)
