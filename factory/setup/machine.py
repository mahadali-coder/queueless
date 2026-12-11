"""The machine checks: the tools (make doctor: the person's AI tool too, #383), then the GitHub
sign-in and permissions, and git. The tools come first: on a fresh machine gh is one of them,
and the sign-in cannot be checked before gh is there (#396)."""
from __future__ import annotations

import os
import shutil

import ai_plugins
import ai_tool
import board_setup
from setup.stages import Context, Stage, Stopped

NEEDED_SCOPES = ["repo", "workflow", "project"]
HOST = "github.com"
# One sign-in with every scope set-up needs, so no `gh auth refresh` (a second browser
# approval) follows on a fresh machine (#396). `repo` is one of gh's own default scopes. The
# README and docs/guides/setup.md give the same command.
LOGIN = "gh auth login -s workflow,project"
# ./factory-setup puts ~/.local/bin in front of PATH, and hands over the person's PATH from
# before that as FACTORY_ORIGINAL_PATH. It is taken out of this process's environment, so no
# child sees it, and given to ./install.sh only: the installer reads it to know whether a new
# terminal finds the AI tools there (#432). {"path": <PATH>}, or empty without the wrapper.
ORIGINAL_PATH = "FACTORY_ORIGINAL_PATH"
SHELL_PATH: dict[str, str] = {}


def keep_shell_path(environ) -> None:
    saved = environ.pop(ORIGINAL_PATH, None)
    if saved is not None:
        SHELL_PATH["path"] = saved


def installer_env() -> dict[str, str] | None:
    """The environment for every place set-up starts ./install.sh (the tools stage and the
    harness install of the models stage, review M1): this process's, plus the person's PATH
    from before ./factory-setup. None (this process's own) without the wrapper."""
    if "path" not in SHELL_PATH:
        return None
    return {**os.environ, ORIGINAL_PATH: SHELL_PATH["path"]}


def _status(ctx: Context) -> tuple[int, str]:
    return ctx.run(["gh", "auth", "status"], ctx.root)


def _scopes_readable(text: str) -> bool:
    return any("scopes" in line.lower() for line in text.splitlines())


def _signed_in(ctx: Context) -> bool:
    code, text = _status(ctx)
    return code == 0 and _scopes_readable(text)


def _sign_in(ctx: Context) -> None:
    code, text = _status(ctx)
    if code != 0:
        ctx.ask.wait("You are not signed in to GitHub. In another terminal run:\n"
                     f"  {LOGIN}")
        code, text = _status(ctx)
        if code != 0:
            raise Stopped(f"still not signed in to GitHub. Run `{LOGIN}`, then run this again.")
    if not _scopes_readable(text):
        if os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"):
            raise Stopped("GH_TOKEN is set and its permissions cannot be read. Run "
                          "`unset GH_TOKEN` (and `unset GITHUB_TOKEN`), then run this again.")
        raise Stopped(f"the GitHub sign-in's permissions cannot be read. Run `{LOGIN}` "
                      "again, then run this again.")


def _missing(ctx: Context) -> list[str]:
    _, text = _status(ctx)
    return [scope for scope in NEEDED_SCOPES if not board_setup.has_scope(text, scope)]


def _permissions(ctx: Context) -> None:
    """Only for a sign-in made without `-s workflow,project` (an older one): it gets the
    scopes it lacks. A sign-in made with LOGIN has them, and nothing runs."""
    missing = _missing(ctx)
    if not missing:
        return
    ctx.say(f"The GitHub sign-in needs more permissions: {', '.join(missing)}. A browser "
            "page will open to allow them.")
    ctx.run(["gh", "auth", "refresh", "-h", HOST, "-s", ",".join(missing)], ctx.root,
            interactive=True)
    still = _missing(ctx)
    if still:
        raise Stopped(f"the GitHub sign-in still lacks: {', '.join(still)}. Run "
                      f"`gh auth refresh -h {HOST} -s {','.join(still)}`, then run this again.")


def _https(ctx: Context) -> bool:
    code, text = ctx.run(["gh", "config", "get", "git_protocol"], ctx.root)
    return code == 0 and text.strip() == "https"


def _has_helper(ctx: Context) -> bool:
    """A credential helper for GitHub that someone chose. On macOS git's own install (Apple's,
    Homebrew's) brings the keychain helper `osxkeychain`: with that one alone a push asks the
    keychain, not `gh`, so it does not count (#384). git names where a value comes from: a
    keychain helper from `system` or `unknown` (the file inside Apple's git) is the install's;
    one from `global`, `local`, `worktree` or `command` is the person's choice and counts."""
    code, text = ctx.run(["git", "config", "--show-scope", "--get-urlmatch",
                          "credential.helper", f"https://{HOST}"], ctx.root)
    scope, _, helper = text.strip().partition("\t")
    program = (helper.split() or [""])[0].rsplit("/", 1)[-1]
    if code != 0 or not program:
        return False
    keychain = program in ("osxkeychain", "git-credential-osxkeychain")
    return not (keychain and scope in ("system", "unknown"))


def _push_done(ctx: Context) -> bool:
    return not _https(ctx) or _has_helper(ctx)


def _push_do(ctx: Context) -> None:
    code, _ = ctx.run(["gh", "auth", "setup-git"], ctx.root)
    if code != 0:
        raise Stopped(f"git could not be set to push with your GitHub sign-in. See {ctx.log}.")
    ctx.say(f"git now signs in to {HOST} through gh (`gh auth setup-git` wrote that to "
            "~/.gitconfig).")


def _git_value(ctx: Context, key: str) -> str:
    code, text = ctx.run(["git", "config", "--get", key], ctx.root)
    return text.strip() if code == 0 else ""


def _identity_done(ctx: Context) -> bool:
    return bool(_git_value(ctx, "user.name") and _git_value(ctx, "user.email"))


def _email_problem(answer: str) -> str | None:
    return None if "@" in answer.strip("@ ") and " " not in answer else \
        "An email address has an @ in it, like ada@example.com."


def _name_problem(answer: str) -> str | None:
    return None if answer.strip() else "Please type your name."


def _identity_do(ctx: Context) -> None:
    if not _git_value(ctx, "user.name"):
        name = ctx.ask.text("Your name, for the commits you make", None, _name_problem)
        ctx.run(["git", "config", "--local", "user.name", name.strip()], ctx.root)
    if not _git_value(ctx, "user.email"):
        email = ctx.ask.text("Your email, for the commits you make", None, _email_problem)
        ctx.run(["git", "config", "--local", "user.email", email.strip()], ctx.root)
    if not _identity_done(ctx):
        raise Stopped("git still has no name or email for this folder.")


def _tools_done(ctx: Context) -> bool:
    return ctx.run(["make", "doctor"], ctx.root)[0] == 0


def _install(ctx: Context) -> list[str]:
    """./install.sh, with --setup when AI_TOOL names a tool no recorded setup installed (#383):
    plain ./install.sh takes the recorded setup, else Claude Code's."""
    key = ai_tool.install_setup(ctx.root)
    return ["./install.sh", "--setup", key] if key else ["./install.sh"]


def _tools_do(ctx: Context) -> None:
    command = " ".join(_install(ctx))
    if not ctx.ask.yes(f"Some tools are missing. Install them now with {command}?", True):
        raise Stopped(f"the tools are missing. Run {command}, then run this again.")
    ctx.run(_install(ctx), ctx.root, interactive=True, env=installer_env())
    if not _tools_done(ctx):
        raise Stopped(f"`make doctor` still finds a missing tool. See {ctx.log}, fix it, "
                      "then run this again.")


# How the plugins stage looks a program up on PATH. A test sets its own.
which = shutil.which


# The list calls of one set-up run, made in the stage's check and reused by its work (#453).
_LISTS: dict[str, ai_plugins.Lists] = {}


def _plugins_lists() -> ai_plugins.Lists:
    return _LISTS.setdefault("run", ai_plugins.lists(os.environ))


def _plugins_done(ctx: Context) -> bool:
    _LISTS.clear()
    return not ai_plugins.missing(_plugins_lists(), which, os.environ)


def _plugins_do(ctx: Context) -> None:
    """Best effort (#453): a plugin that does not install is one line with its command, and
    set-up goes on. The next run tries it again. The tools run with no input and a time limit
    (ai_plugins.runner)."""
    left = ai_plugins.install_missing(_plugins_lists(), which, os.environ, ctx.say)
    if left:
        ctx.say("Set-up goes on without them. See \"AI tool plugins\" in "
                "docs/guides/ai-tool-setup.md.")


def machine_stages() -> list[Stage]:
    """The tools first (#396): ./install.sh installs gh when it is missing or too old, so the
    GitHub sign-in is checked only once gh is there. The tools stage needs nothing of the
    stages after it: `make doctor` and ./install.sh do not need a GitHub sign-in. The AI tool
    plugins come right after the tools (#453)."""
    return [
        Stage("tools", _tools_done, _tools_do),
        Stage("AI tool plugins", _plugins_done, _plugins_do),
        Stage("GitHub sign-in", _signed_in, _sign_in),
        Stage("GitHub permissions", lambda ctx: not _missing(ctx), _permissions),
        Stage("git sign-in for pushes", _push_done, _push_do),
        Stage("git identity", _identity_done, _identity_do),
    ]
