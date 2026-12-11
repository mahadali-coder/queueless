"""Codex adapter: the reviewer driver. Codex reads a change or a document and answers.

`codex exec` runs Codex without a person. `--sandbox read-only` is Codex's own read-only mode:
a command the model runs cannot write a file. `--ignore-user-config` leaves the person's
~/.codex/config.toml out, so the model and the reasoning level are passed here (#455): the
model the setup names, else CODEX_MODEL of .factory/local.env, and CODEX_EFFORT (else high).
Codex runs as the person, with the person's own sign-in (`codex login`), as it does by hand.
The factory hands it no key and sees none.

Before `validate.sh ask` asks, `isolated` checks that the read-only sandbox starts and refuses
a write (issue #435).

The flags were read from `codex exec --help` and `codex sandbox --help` of Codex 0.163.0. The
core (cross_check.py, validate.py) starts the commands; this file starts nothing.
"""
from __future__ import annotations

import tempfile
from collections.abc import Mapping
from pathlib import Path

import codex_model
import local_models
import reviewers
from setups import Setup

KEY = "codex"
READ_ONLY = ("--sandbox", "read-only")
NO_USER_CONFIG = "--ignore-user-config"     # Codex 0.163+: ~/.codex/config.toml is not read
SANDBOX = ("codex", "sandbox", "-P", ":read-only")   # the built-in read-only profile
SANDBOX_LIMIT = 30          # seconds for one `codex sandbox` run
SIGN_IN = "codex login"
NOT_SIGNED_IN = "Codex is not signed in, or did not say so in time."
STATUS_LIMIT = 30           # seconds for `codex login status`


def command(call: reviewers.Call, model: str, effort: str = codex_model.DEFAULT_EFFORT
            ) -> list[str]:
    argv = ["codex", "exec", *READ_ONLY, NO_USER_CONFIG,
            "--skip-git-repo-check",        # the folder has no .git: it is a copy, or less
            "--ephemeral",                  # no session file is kept
            "--color", "never",
            "-C", str(call.work),
            "-o", str(call.answer_file)]    # Codex writes its last message here itself
    if model and codex_model.good_model(model):
        argv += ["-m", model]
    return [*argv, *codex_model.effort_args(effort), call.prompt]


def local_settings(root: Path, environ: Mapping[str, str]) -> tuple[str, str]:
    """(CODEX_MODEL, CODEX_EFFORT) of .factory/local.env, as make next reads them. A file that
    cannot be read, or a value not used: Codex's default model and high."""
    try:
        local = local_models.read_values(root, environ)
    except local_models.LocalError:
        local = {}
    model, effort, _ = codex_model.settings(local)
    return model, effort


def read_answer(call: reviewers.Call, done: reviewers.Done) -> str:
    """The last message of the session. What Codex printed on the way is not the answer."""
    try:
        return call.answer_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def ready(start: reviewers.Start, environ: Mapping[str, str]) -> str | None:
    """Codex says itself whether it is signed in. The factory never opens the sign-in file."""
    done = start(["codex", "login", "status"], Path(tempfile.gettempdir()), environ,
                 STATUS_LIMIT)
    return None if done.code == 0 else NOT_SIGNED_IN


def isolated(start: reviewers.Start, environ: Mapping[str, str]) -> str | None:
    """None when Codex's read-only sandbox starts and refuses a write; else why not.

    Two runs of `codex sandbox` in a throwaway folder: `true` must end well (the sandbox
    starts), and `touch` must fail and leave no file (the write is refused). No model is asked.
    """
    with tempfile.TemporaryDirectory(prefix="factory-sandbox-") as name:
        folder = Path(name)
        probe = folder / "probe.txt"
        base = [*SANDBOX, "-C", str(folder), "--"]
        done = start([*base, "true"], folder, environ, SANDBOX_LIMIT)
        if done.code != 0:
            how = "in time" if done.code is None else f"(exit {done.code})"
            return f"the read-only sandbox did not start {how}; codex sandbox needs Codex 0.163+."
        done = start([*base, "touch", str(probe)], folder, environ, SANDBOX_LIMIT)
        if done.code in (0, None) or probe.exists():     # None: no answer in time
            return "the read-only sandbox let a write through."
    return None


def reviewer(setup: Setup, model: str, root: Path,
             environ: Mapping[str, str]) -> reviewers.Reviewer:
    if setup.key != KEY:
        raise reviewers.Broken(f"the Codex reviewer driver serves the setup `{KEY}`, not "
                               f"`{setup.key}`.")
    saved, effort = local_settings(root, environ)
    chosen = model or saved
    return reviewers.Reviewer(key=setup.key, label=setup.tool, binary="codex", sign_in=SIGN_IN,
                              command=lambda call: command(call, chosen, effort),
                              read_answer=read_answer, ready=ready, isolated=isolated)
