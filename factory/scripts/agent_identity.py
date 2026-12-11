"""The agent's own GitHub login (issue #340). See docs/guides/agent-identity.md.

The person keeps their own `gh` sign-in. The agent gets a machine user's fine-grained token,
kept outside the repository in ~/.config/factory/agent-token (folder 700, file 600). An agent
session reads it into GH_TOKEN for `gh` and for git pushes over https; nothing here ever
prints it, puts it on a command line or writes it anywhere else. AGENT_LOGIN in
.factory/config.env names that login (a public value). Without it, nothing changes.
"""
from __future__ import annotations

import contextlib
import os
import re
import shlex
import stat
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path

import config_file

TOKEN = Path(".config") / "factory" / "agent-token"
SHOWN = "~/.config/factory/agent-token"
PREFIX = "github_pat_"
GUIDE = "docs/guides/agent-identity.md"
SETUP = "./factory-setup --add agent-identity"
# Variables that would win over GH_TOKEN, or give gh another sign-in, in the agent's commands.
OTHER_TOKENS = ("GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
# git asks gh for the https password; the empty first value drops every other helper (as
# `gh auth setup-git` writes it), so a push never falls back to the person's saved password.
HELPER = "credential.https://github.com.helper"
GIT_LINES = (f"GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0={HELPER} GIT_CONFIG_VALUE_0= "
             f"GIT_CONFIG_KEY_1={HELPER} GIT_CONFIG_VALUE_1='!gh auth git-credential'")
# What GH_TOKEN becomes when the token file cannot be read during a session: gh and git then
# fail (401), never quietly fall back to the person's own sign-in (review minor 3).
UNREADABLE = "agent-token-unreadable"
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")
ORIGIN = re.compile(r"(?:https://(?:[^@/]+@)?github\.com/|git@github\.com:|"
                    r"ssh://git@github\.com/)([\w.-]+)/([\w.-]+?)(?:\.git)?/?")
# gh's `--jq` answers carry a marker, so a warning gh writes beside them is never read as the
# answer (review I2): setup's runner gives stdout and stderr together.
USER_JQ = '"login=" + .login'
PERM_JQ = ('"perm=" + ([.permissions.admin, .permissions.maintain, .permissions.push] '
           '| map(tostring) | join(" "))')
Call = Callable[[list[str], dict[str, str]], tuple[int, str]]


def token_path(home: Path) -> Path:
    return home / TOKEN


def _config(root: Path) -> dict[str, str]:
    return config_file.read_config(root / ".factory" / "config.env")


def agent_login(config: Mapping[str, str]) -> str:
    """AGENT_LOGIN, in lower case (GitHub logins ignore case); "" when not set."""
    return config.get("AGENT_LOGIN", "").strip().lower()


def approvers(config: Mapping[str, str]) -> set[str]:
    return {login.lower() for login in config.get("QUEUE_APPROVERS", "").split()}


def token_problem(home: Path) -> str | None:
    """Why the token file cannot be used, or None. Never reads the token."""
    path = token_path(home)
    try:
        folder = os.lstat(path.parent)
        if stat.S_ISLNK(folder.st_mode) or not stat.S_ISDIR(folder.st_mode):
            return f"~/.config/factory is a link or not a folder: delete it and run {SETUP}"
        info = os.lstat(path)
    except OSError:
        return f"this machine has no agent token ({SHOWN})"
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return f"{SHOWN} is a link or not a plain file: delete it and run {SETUP}"
    if info.st_uid != os.getuid() or folder.st_uid != os.getuid():
        return f"{SHOWN} or its folder belongs to another user: delete it and run {SETUP}"
    if info.st_mode & 0o077 or folder.st_mode & 0o077:
        return (f"{SHOWN} or its folder can be read by others: "
                "chmod 700 ~/.config/factory && chmod 600 " + SHOWN)
    return None


def read_token(home: Path) -> str:
    """The token, read through a handle opened without following a link, and checked on that
    handle (a plain file, the user's own, closed to others), so a file swapped after
    `token_problem` is never read. ValueError when the handle fails a check."""
    fd = os.open(token_path(home), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077):
            raise ValueError(f"{SHOWN} is not a plain file of yours closed to others")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read()
    finally:
        os.close(fd)
    return data.decode("utf-8").strip()


def token_format_problem(token: str) -> str | None:
    if not token.startswith(PREFIX) or len(token) <= len(PREFIX) or any(
            ch.isspace() or not ch.isprintable() for ch in token):
        return (f"that is not a fine-grained token (it starts with {PREFIX}). Make one as "
                f"{GUIDE} says; a classic token can do far more than the agent needs.")
    return None


def save_token(home: Path, token: str) -> Path:
    """Write the token: the folder 700, the file 600, never through a link."""
    path = token_path(home)
    path.parent.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileExistsError):
        os.mkdir(path.parent, 0o700)
    folder = os.lstat(path.parent)
    if stat.S_ISLNK(folder.st_mode) or not stat.S_ISDIR(folder.st_mode):
        raise ValueError("~/.config/factory is a link or not a folder: delete it first")
    if folder.st_uid != os.getuid():
        raise ValueError("~/.config/factory belongs to another user: delete it first")
    os.chmod(path.parent, 0o700)
    new = path.with_name(".agent-token.new")
    with contextlib.suppress(FileNotFoundError):
        os.unlink(new)
    fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, token.encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(new, path)
    return path


def token_env(token: str, environ: Mapping[str, str]) -> dict[str, str]:
    env = {name: value for name, value in environ.items() if name not in OTHER_TOKENS}
    env["GH_TOKEN"] = token
    return env


def agent_env(token: str, environ: Mapping[str, str]) -> dict[str, str]:
    """`environ` for one command run as the agent, as as_agent.sh sets it: the token in GH_TOKEN
    (no other token), and git's https password from gh only, never asked on the terminal. It
    goes in the child's environment, never on its command line."""
    env = token_env(token, environ)
    env.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0=HELPER, GIT_CONFIG_VALUE_0="",
               GIT_CONFIG_KEY_1=HELPER, GIT_CONFIG_VALUE_1="!gh auth git-credential",
               GIT_TERMINAL_PROMPT="0")             # a failed helper never asks on the terminal
    return env


def _marked(out: str, marker: str) -> str | None:
    found = [line[len(marker):].strip() for line in out.splitlines() if line.startswith(marker)]
    return found[0] if len(found) == 1 else None


def login_of(token: str, call: Call, environ: Mapping[str, str]) -> str | None:
    """The login the token belongs to (`gh api user`), or None when GitHub refuses it or the
    answer is not a login. The token goes in the child's environment, never on its command
    line."""
    code, out = call(["gh", "api", "user", "--jq", USER_JQ], token_env(token, environ))
    login = _marked(out, "login=") if code == 0 else None
    return login if login and LOGIN.fullmatch(login) else None


def origin_repo(root: Path) -> str | None:
    """`owner/name` of the GitHub repository origin points to; None for anything else."""
    try:
        done = subprocess.run(["git", "-C", str(root), "remote", "get-url", "origin"],
                              capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    found = ORIGIN.fullmatch(done.stdout.strip()) if done.returncode == 0 else None
    return f"{found.group(1)}/{found.group(2)}" if found else None


def access_problem(token: str, repo: str, call: Call, environ: Mapping[str, str]) -> str | None:
    """Review C2: what the token's login may do in the repository. It must reach it and push,
    and hold no more than Write (no Maintain, no Admin). None when that is so."""
    code, out = call(["gh", "api", f"repos/{repo}", "--jq", PERM_JQ], token_env(token, environ))
    words = (_marked(out, "perm=") or "").split() if code == 0 else []
    if len(words) != 3:
        return (f"the agent token cannot reach {repo}. The agent's account must be a member of "
                f"the organization with Write on the repository: see {GUIDE}, step 1")
    admin, maintain, push = (word == "true" for word in words)
    if admin or maintain:
        return (f"the agent's login has more than Write on {repo} (Maintain or Admin). Give it "
                "the role Write only")
    if not push:
        return (f"the agent's login cannot push to {repo}. Give it the role Write on the "
                "repository")
    return None


def token_check(token: str, login: str, repo: str | None, call: Call,
                environ: Mapping[str, str]) -> str | None:
    """Everything a saved or pasted token must pass, as one problem, or None. Without a
    GitHub origin (`repo` None) the repository's permissions are not checked."""
    who = login_of(token, call, environ)
    if who is None:
        return ("GitHub did not accept the agent token (`gh api user` failed); it may have "
                "expired. Make a new one as the agent's account")
    if who.lower() != login:
        return (f"the agent token belongs to {who}, not to AGENT_LOGIN ({login}). Make it while "
                "signed in as the agent's account")
    return access_problem(token, repo, call, environ) if repo else None


def run_gh(command: list[str], env: dict[str, str]) -> tuple[int, str]:
    try:
        done = subprocess.run(command, env=env, capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    return done.returncode, done.stdout


def session_lines(root: Path, home: Path) -> str:
    """The lines for Claude Code's CLAUDE_ENV_FILE, run before each shell command of the
    session: they read the token from its file at that moment. The token itself is never in
    them. When the file cannot be read then, GH_TOKEN is a value GitHub refuses, never empty
    (an empty one would give the person's own sign-in). "" when AGENT_LOGIN is not set or the
    token file is not usable at the start."""
    if not agent_login(_config(root)) or token_problem(home) is not None:
        return ""
    path = shlex.quote(str(token_path(home)))
    return (f"# The agent's own GitHub login (AGENT_LOGIN; {GUIDE}). The token stays in its file.\n"
            f"GH_TOKEN=$(cat {path} 2>/dev/null) && [ -n \"$GH_TOKEN\" ] && [ ! -L {path} ] "
            f"|| GH_TOKEN={UNREADABLE}; export GH_TOKEN; unset {' '.join(OTHER_TOKENS)}; "
            f"export {GIT_LINES}\n")


def session_note(root: Path, home: Path) -> str:
    """What the agent is told at the start of a session that uses its own login (review I3).
    No network call and nothing secret: the hook cannot know yet whether the token works."""
    login = agent_login(_config(root))
    if not session_lines(root, home):
        return ""
    return (f"This session uses the agent's own GitHub login ({login}) for gh and git push. If "
            "GitHub answers 401 or Bad credentials, the agent's token is refused or expired: "
            f"stop and ask the person to run `make doctor`, then `{SETUP}` in their own "
            "terminal. Do not try another sign-in.")


def _origin_is_ssh(root: Path) -> bool:
    try:
        done = subprocess.run(["git", "-C", str(root), "remote", "get-url", "origin"],
                              capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    url = done.stdout.strip()
    return done.returncode == 0 and (url.startswith("ssh://") or url.startswith("git@"))


def doctor_report(root: Path, home: Path, environ: Mapping[str, str], call: Call = run_gh,
                  *, ci: bool = False) -> tuple[list[str], bool]:
    """What `make doctor` says about the agent's identity, and whether that is a failure."""
    config = _config(root)
    login = agent_login(config)
    if not login:
        return [f"\nagent identity: not set up (optional). The agent works with your own GitHub "
                f"login. See {GUIDE}."], False
    if login in approvers(config):
        return [f"\nagent identity: FAIL: AGENT_LOGIN ({login}) is also in QUEUE_APPROVERS. "
                "The agent's login must never approve: remove it from QUEUE_APPROVERS in "
                ".factory/config.env (the queue already ignores it)."], True
    if ci:
        return [], False
    if not os.path.lexists(token_path(home)):
        return [f"\nagent identity: AGENT_LOGIN is {login}, but this machine has no agent token "
                f"({SHOWN}): agent sessions here use your own login. Run {SETUP}."], False
    problem = token_problem(home)
    if problem:
        return [f"\nagent identity: FAIL: {problem}."], True
    try:
        token = read_token(home)
    except (OSError, ValueError):
        return [f"\nagent identity: FAIL: {SHOWN} could not be read. Run {SETUP}."], True
    repo = origin_repo(root)
    problem = token_check(token, login, repo, call, environ)
    if problem:
        return [f"\nagent identity: FAIL: {problem}. Then run {SETUP} (see {GUIDE})."], True
    lines = [f"\nagent identity: set up; agent sessions use {login}."]
    if repo is None:
        lines.append("note: origin is not a GitHub address, so the agent's access to the "
                     "repository was not checked.")
    elif _origin_is_ssh(root):
        lines.append("note: origin is an ssh address, so an agent's `git push` uses your ssh key, "
                     f"not the agent's token. Use an https address (see {GUIDE}).")
    return lines, False
