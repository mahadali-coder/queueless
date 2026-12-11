"""Qwen Code adapter: the reviewer driver. Qwen Code reads a change or a document on a local
model and answers.

`--approval-mode plan` is Qwen Code's own read-only mode: it analyses, and does not change a
file or run a command. The session starts in the folder it is given (a copy of the
repository), with a home folder of its own beside it (Qwen Code keeps a long-term memory in the
home folder; a review must not read the person's). Its settings file is written into the
folder from .factory/local.env: the model server and the model, and no hook. It takes the
place of a settings file the copy may hold. So the stop loop of the project does not run after
a review.

From the person's shell the session gets what a program needs to start, and LOCAL_API_KEY. No
other key and no other address reaches it. The factory never reads that key.

The flags were read from `qwen --help` of Qwen Code 0.25.0. The core (cross_check.py) starts
the command; this file starts nothing.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

import qc_generate

import compat_core
import local_models
import reviewers
from setups import Setup

KEY = "qwen-code"
READ_ONLY = ("--approval-mode", "plan")
HOME_FOLDER = "home"            # beside the work folder, not in it
CHECK_SERVER = (f"check that your model server is up, and set {local_models.KEY_VARIABLE} in "
                "the shell if it wants a key")


def command(call: reviewers.Call) -> list[str]:
    # `-p` is the form our smoke test ran on this version. The help names it deprecated in
    # favour of a prompt without a flag; that form was not run by us.
    return ["qwen", "-p", call.prompt, *READ_ONLY, "-o", "json"]


def settings(local: local_models.Local, role: str) -> dict[str, object]:
    """The settings of one review session: the machine's model server, the model of the role,
    and no hook."""
    made = qc_generate.settings(local)
    made.pop("hooks", None)
    made["model"] = {"name": local.model(role)}
    return made


def environment(environ: Mapping[str, str], call: reviewers.Call) -> dict[str, str]:
    real = Path(environ.get("HOME") or Path.home())
    env = {name: value for name, value in environ.items()
           if name in compat_core.PASSED_ON or name.startswith(compat_core.PASSED_ON_STARTS)}
    env["HOME"] = str(call.work.parent / HOME_FOLDER)
    env["PATH"] = f"{real / '.local' / 'bin'}:{environ.get('PATH', '')}".rstrip(":")
    # A local server with no key still wants a word.
    env[local_models.KEY_VARIABLE] = environ.get(local_models.KEY_VARIABLE) or "none"
    return env


def read_answer(call: reviewers.Call, done: reviewers.Done) -> str:
    """The model's last message. Qwen Code prints JSON around it; the shape was not seen by us
    in a review, so three shapes are read, and anything else is handed on as it is."""
    try:
        data = json.loads(done.out)
    except ValueError:
        return done.out
    if isinstance(data, list):
        results = [item for item in data
                   if isinstance(item, dict) and item.get("type") == "result"]
        data = results[-1] if results else None
    if isinstance(data, dict):
        for name in ("result", "response"):
            if isinstance(data.get(name), str):
                return data[name]
        if "verdict" in data:
            return done.out         # the answer itself, with nothing around it
    return done.out


def reviewer(setup: Setup, model: str, root: Path,
             environ: Mapping[str, str]) -> reviewers.Reviewer:
    if setup.key != KEY:
        raise reviewers.Broken(f"the Qwen Code reviewer driver serves the setup `{KEY}`, not "
                               f"`{setup.key}`.")
    try:
        local = local_models.load(root)
    except local_models.LocalError as error:
        raise reviewers.NotReady(str(error)) from error

    def set_up(call: reviewers.Call) -> None:
        (call.work.parent / HOME_FOLDER).mkdir(parents=True, exist_ok=True)
        reviewers.write_own(call.work / ".qwen" / "settings.json",
                            json.dumps(settings(local, model), indent=2) + "\n")

    return reviewers.Reviewer(key=setup.key, label=setup.tool, binary="qwen",
                              sign_in=CHECK_SERVER, command=command, read_answer=read_answer,
                              environment=environment, set_up=set_up)
