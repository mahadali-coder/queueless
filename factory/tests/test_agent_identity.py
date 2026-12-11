"""The agent's own GitHub login (issue #340): where its token lives, how an agent session gets
it, and what `make doctor` says. Every token here is an obvious fake; no call reaches GitHub."""
import os
import stat
import subprocess
from pathlib import Path

import pytest

import agent_identity as ai

ROOT = Path(__file__).resolve().parents[2]
AS_AGENT = ROOT / "factory" / "scripts" / "as_agent.sh"
FAKE = "github_pat_FAKE0000000000000000000000"


def project(tmp_path, config="QUEUE_APPROVERS=person-a\nAGENT_LOGIN=agent-bot\n",
            origin="https://github.com/owner-a/repo-a.git"):
    root = tmp_path / "project"
    (root / ".factory").mkdir(parents=True)
    (root / ".factory" / "config.env").write_text(config)
    if origin:
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        subprocess.run(["git", "-C", str(root), "remote", "add", "origin", origin], check=True)
    return root


def home_with_token(tmp_path, token=FAKE):
    home = tmp_path / "home"
    home.mkdir()
    ai.save_token(home, token)
    return home


WRITE = {"admin": False, "maintain": False, "push": True}


class Gh:
    """A stand-in for `gh api user` and `gh api repos/<owner>/<repo>`: it answers as gh would
    with the `--jq` the code asks for, and records the environment it got. `noise` is a gh
    warning line that ends the output (stdout and stderr together, as setup's runner gives)."""

    def __init__(self, code=0, login="agent-bot", perms=WRITE, repo_code=0, noise=""):
        self.code, self.login, self.perms, self.repo_code = code, login, perms, repo_code
        self.noise, self.calls = noise, []

    def __call__(self, command, env):
        self.calls.append((list(command), dict(env)))
        if command[:3] == ["gh", "api", "user"]:
            if self.code:
                return self.code, "HTTP 401: Bad credentials"
            return 0, f"login={self.login}\n{self.noise}"
        assert command[2] == "repos/owner-a/repo-a", command
        if self.repo_code:
            return self.repo_code, "HTTP 404: Not Found"
        words = " ".join(str(self.perms[k]).lower() for k in ("admin", "maintain", "push"))
        return 0, f"perm={words}\n{self.noise}"


# --- the token file -----------------------------------------------------------------------------

def test_save_token_makes_a_private_folder_and_file(tmp_path):
    home = home_with_token(tmp_path)
    path = home / ".config" / "factory" / "agent-token"
    assert path == ai.token_path(home)
    assert path.read_text() == FAKE
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert ai.token_problem(home) is None
    assert ai.read_token(home) == FAKE


def test_save_token_tightens_a_folder_that_was_open(tmp_path):
    home = tmp_path / "home"
    (home / ".config" / "factory").mkdir(parents=True, mode=0o755)
    ai.save_token(home, FAKE)
    assert stat.S_IMODE((home / ".config" / "factory").stat().st_mode) == 0o700


def test_a_token_others_can_read_is_a_problem(tmp_path):
    home = home_with_token(tmp_path)
    ai.token_path(home).chmod(0o644)
    assert "others" in ai.token_problem(home)


def test_a_token_that_is_a_link_is_a_problem(tmp_path):
    home = home_with_token(tmp_path)
    path = ai.token_path(home)
    real = tmp_path / "real"
    real.write_text(FAKE)
    path.unlink()
    path.symlink_to(real)
    assert "link" in ai.token_problem(home)


def test_a_missing_token_is_a_problem(tmp_path):
    assert "no agent token" in ai.token_problem(tmp_path)


@pytest.mark.parametrize("token, ok", [
    (FAKE, True), ("ghp_classic0000", False), ("", False), ("github_pat_a b", False),
])
def test_only_a_fine_grained_token_is_taken(token, ok):
    assert (ai.token_format_problem(token) is None) is ok


# --- which login a token is ---------------------------------------------------------------------

def test_login_of_gives_the_token_through_the_environment_never_the_command(tmp_path):
    gh = Gh()
    assert ai.login_of(FAKE, gh, {"GITHUB_TOKEN": "other", "PATH": "/bin"}) == "agent-bot"
    ((command, env),) = gh.calls
    assert FAKE not in " ".join(command)
    assert env["GH_TOKEN"] == FAKE and "GITHUB_TOKEN" not in env and env["PATH"] == "/bin"


def test_login_of_a_refused_token_is_none():
    assert ai.login_of(FAKE, Gh(code=1), {}) is None


def test_login_of_takes_only_the_marked_line():
    assert ai.login_of(FAKE, Gh(noise="warning: GH_TOKEN is set\n"), {}) == "agent-bot"
    assert ai.login_of(FAKE, lambda c, e: (0, "warning: no login here\n"), {}) is None
    assert ai.login_of(FAKE, lambda c, e: (0, "login=bad login!\n"), {}) is None


def test_a_token_folder_that_is_a_link_is_refused_and_not_written_through(tmp_path):
    """Review minor 1."""
    home = tmp_path / "home"
    (home / ".config").mkdir(parents=True)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (home / ".config" / "factory").symlink_to(elsewhere)
    with pytest.raises(ValueError, match="link"):
        ai.save_token(home, FAKE)
    assert list(elsewhere.iterdir()) == []
    (elsewhere / "agent-token").write_text(FAKE)
    assert "link" in ai.token_problem(home)


# --- the agent's session ------------------------------------------------------------------------

def test_no_session_lines_without_agent_login(tmp_path):
    home = home_with_token(tmp_path)
    assert ai.session_lines(project(tmp_path, "QUEUE_APPROVERS=person-a\n"), home) == ""


def test_no_session_lines_without_a_token(tmp_path):
    (tmp_path / "home").mkdir()
    assert ai.session_lines(project(tmp_path), tmp_path / "home") == ""


def git_password(tmp_path, home, prefix):
    """What `git credential fill` answers for github.com: the person's own helper comes first
    in their git config, and a fake `gh` answers with GH_TOKEN."""
    (home / ".gitconfig").write_text(
        '[credential]\n\thelper = "!f() { echo username=me; echo password=person; }; f"\n')
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text('#!/bin/sh\n[ "$3" = get ] && printf "username=x\\npassword=%s\\n" "$GH_TOKEN"\n')
    gh.chmod(0o755)
    script = prefix + ("""sh -c 'printf "protocol=https\\nhost=github.com\\n\\n" """
                       "| git credential fill'")
    done = subprocess.run(["sh", "-c", script], capture_output=True, text=True, cwd=tmp_path,
                          env={"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(home),
                               "GIT_TERMINAL_PROMPT": "0"})
    assert done.returncode == 0, done.stderr
    return next(line.split("=", 1)[1] for line in done.stdout.splitlines()
                if line.startswith("password="))


def test_session_lines_hold_no_token_and_give_it_to_gh_and_git_when_run(tmp_path):
    home = home_with_token(tmp_path)
    text = ai.session_lines(project(tmp_path), home)
    assert FAKE not in text
    env_file = tmp_path / "env-file"
    env_file.write_text(text)
    assert git_password(tmp_path, home, "") == "person"          # the person's own terminal
    assert git_password(tmp_path, home, f'. "{env_file}"; exec ') == FAKE


def test_session_lines_work_from_a_home_with_a_space_and_a_quote(tmp_path):
    """Review minor 8."""
    home = tmp_path / "my home's"
    home.mkdir()
    ai.save_token(home, FAKE)
    env_file = tmp_path / "env-file"
    env_file.write_text(ai.session_lines(project(tmp_path), home))
    done = subprocess.run(["sh", "-c", '. "$1"; [ "$GH_TOKEN" = "$2" ]', "sh", str(env_file), FAKE],
                          capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
    assert done.returncode == 0, done.stderr


def test_session_lines_fail_closed_when_the_token_goes_away(tmp_path):
    """Review minor 3: a token file removed during the session never gives an empty GH_TOKEN
    (gh would then quietly use the person's own sign-in)."""
    home = home_with_token(tmp_path)
    env_file = tmp_path / "env-file"
    env_file.write_text(ai.session_lines(project(tmp_path), home))
    ai.token_path(home).unlink()
    done = subprocess.run(["sh", "-c", '. "$1"; printf %s "$GH_TOKEN"', "sh", str(env_file)],
                          capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
    assert done.returncode == 0 and done.stdout == ai.UNREADABLE and done.stderr == ""


def test_the_session_note_names_the_login_and_the_way_out_without_a_secret(tmp_path):
    """Review I3: a refused or expired token in a session points to doctor and setup."""
    home = home_with_token(tmp_path)
    note = ai.session_note(project(tmp_path), home)
    assert "agent-bot" in note and "make doctor" in note and ai.SETUP in note
    assert FAKE not in note
    assert ai.session_note(project(tmp_path / "x", "AGENT_LOGIN=\n"), home) == ""


# --- factory/scripts/as_agent.sh (Codex, OpenCode, Qwen Code: started by a person) -------------

def test_as_agent_starts_the_command_with_the_agent_token_and_prints_nothing(tmp_path):
    home = home_with_token(tmp_path)
    done = subprocess.run([str(AS_AGENT), "sh", "-c", f'[ "$GH_TOKEN" = "{FAKE}" ]'],
                          capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], "HOME": str(home)})
    assert done.returncode == 0, done.stderr
    assert done.stdout == "" and done.stderr == ""
    assert git_password(tmp_path, home, f'"{AS_AGENT}" ') == FAKE


def test_as_agent_without_a_token_starts_nothing(tmp_path):
    (tmp_path / "home").mkdir()
    marker = tmp_path / "ran"
    done = subprocess.run([str(AS_AGENT), "touch", str(marker)], capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], "HOME": str(tmp_path / "home")})
    assert done.returncode == 2 and not marker.exists()
    assert "./factory-setup --add agent-identity" in done.stderr


def test_as_agent_refuses_a_token_others_can_read(tmp_path):
    home = home_with_token(tmp_path)
    ai.token_path(home).chmod(0o644)
    done = subprocess.run([str(AS_AGENT), "true"], capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], "HOME": str(home)})
    assert done.returncode == 2 and FAKE not in done.stderr + done.stdout


# --- make doctor --------------------------------------------------------------------------------

def report(tmp_path, config=None, home=None, gh=None, ci=False):
    root = project(tmp_path, config) if config is not None else project(tmp_path)
    if home is None:
        home = tmp_path / "home"
        home.mkdir(exist_ok=True)
    return ai.doctor_report(root, home, {}, gh or Gh(), ci=ci)


def test_doctor_says_not_set_up_and_names_the_guide(tmp_path):
    lines, failed = report(tmp_path, "QUEUE_APPROVERS=person-a\nAGENT_LOGIN=\n")
    assert not failed
    assert "not set up" in "".join(lines) and "docs/guides/agent-identity.md" in "".join(lines)


def test_doctor_fails_loudly_when_the_agent_is_an_approver(tmp_path):
    lines, failed = report(tmp_path, "QUEUE_APPROVERS=person-a Agent-Bot\nAGENT_LOGIN=agent-bot\n",
                           ci=True)
    assert failed
    assert "QUEUE_APPROVERS" in "".join(lines) and "agent-bot" in "".join(lines)


def test_doctor_names_a_missing_token_without_failing(tmp_path):
    lines, failed = report(tmp_path)
    assert not failed and "./factory-setup --add agent-identity" in "".join(lines)


def test_doctor_checks_the_token_against_agent_login_and_never_prints_it(tmp_path):
    home = home_with_token(tmp_path)
    gh = Gh()
    lines, failed = report(tmp_path, home=home, gh=gh)
    assert not failed and "agent-bot" in "".join(lines) and FAKE not in "".join(lines)
    assert gh.calls[0][1]["GH_TOKEN"] == FAKE


@pytest.mark.parametrize("gh, words", [(Gh(login="someone-else"), "someone-else"),
                                       (Gh(code=1), "did not accept")])
def test_doctor_fails_on_a_token_of_another_login_or_one_that_does_not_work(tmp_path, gh, words):
    home = home_with_token(tmp_path)
    lines, failed = report(tmp_path, home=home, gh=gh)
    assert failed and words in "".join(lines) and FAKE not in "".join(lines)


def test_doctor_fails_on_a_token_others_can_read(tmp_path):
    home = home_with_token(tmp_path)
    ai.token_path(home).chmod(0o640)
    gh = Gh()
    _, failed = report(tmp_path, home=home, gh=gh)
    assert failed and gh.calls == []


def test_doctor_in_ci_reads_no_token(tmp_path):
    home = home_with_token(tmp_path)
    gh = Gh()
    lines, failed = report(tmp_path, home=home, gh=gh, ci=True)
    assert not failed and gh.calls == []


def test_doctor_notes_that_an_ssh_origin_pushes_with_the_persons_key(tmp_path):
    home = home_with_token(tmp_path)
    root = project(tmp_path, origin="git@github.com:owner-a/repo-a.git")
    lines, failed = ai.doctor_report(root, home, {}, Gh())
    assert not failed and "ssh" in "".join(lines)


@pytest.mark.parametrize("gh, words", [
    (Gh(repo_code=1), "cannot reach owner-a/repo-a"),
    (Gh(perms={**WRITE, "push": False}), "cannot push"),
    (Gh(perms={**WRITE, "admin": True}), "more than Write"),
    (Gh(perms={**WRITE, "maintain": True}), "more than Write"),
])
def test_doctor_fails_when_the_token_cannot_write_or_can_do_more(tmp_path, gh, words):
    """Review C2: `gh api user` works for any token; the repository's permissions say whether
    the agent can work there, with no more than Write."""
    home = home_with_token(tmp_path)
    lines, failed = report(tmp_path, home=home, gh=gh)
    assert failed and words in "".join(lines) and FAKE not in "".join(lines)
    assert all(env["GH_TOKEN"] == FAKE and FAKE not in " ".join(cmd) for cmd, env in gh.calls)


def test_doctor_reads_the_login_and_permissions_past_a_gh_warning(tmp_path):
    """Review I2: a warning line after the answer is not taken for the login."""
    home = home_with_token(tmp_path)
    lines, failed = report(tmp_path, home=home, gh=Gh(noise="warning: something from gh\n"))
    assert not failed, lines


def test_doctor_without_a_github_origin_notes_that_access_was_not_checked(tmp_path):
    home = home_with_token(tmp_path)
    root = project(tmp_path, origin="")
    lines, failed = ai.doctor_report(root, home, {}, Gh())
    assert not failed and "not checked" in "".join(lines)


def test_doctor_names_an_unreadable_token_without_a_traceback(tmp_path):
    """Review minor 4."""
    home = home_with_token(tmp_path)
    ai.token_path(home).write_bytes(b"\xff\xfe")
    lines, failed = report(tmp_path, home=home)
    assert failed and "could not be read" in "".join(lines)


def test_as_agent_refuses_a_token_folder_that_is_a_link(tmp_path):
    """Review minor 1 and 2, for the script."""
    home = tmp_path / "home"
    (home / ".config").mkdir(parents=True)
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    (real / "agent-token").write_text(FAKE)
    (real / "agent-token").chmod(0o600)
    (home / ".config" / "factory").symlink_to(real)
    done = subprocess.run([str(AS_AGENT), "true"], capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], "HOME": str(home)})
    assert done.returncode == 2 and FAKE not in done.stderr + done.stdout
