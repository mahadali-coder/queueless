"""Step 4 of the installer: the values of a local setup, asked in the terminal.

When .factory/local.env is there and holds what the chosen setup needs, nothing is asked.
When it is missing, the questions are asked and the file is written. When it is there and a
needed value is empty, only that value is asked and added. A key is never asked and never
written. `--yes` answers none of these questions.
"""
from __future__ import annotations

import http.client
import json
import os
import tempfile
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import local_models

FAST_ADDRESS = "LOCAL_FAST_BASE_URL"
GATEWAY_FILE = "GATEWAY_CLAUDE_SETTINGS"
# What a setup needs beyond the address and the two model names.
EXTRA = {"claude-code-local": GATEWAY_FILE, "codex-local": "CODEX_PROFILE"}
QUESTIONS = {
    "LOCAL_BASE_URL": "The address of your model server, for the coding model "
                      "(for example http://localhost:8000/v1): ",
    "LOCAL_CODING_MODEL": "The name of the coding model: ",
    "LOCAL_FAST_MODEL": "The name of the fast model (the same name again, when one model does "
                        "both): ",
    FAST_ADDRESS: "The address of the fast model (Enter: the same address as the coding "
                  "model): ",
    GATEWAY_FILE: "The full path of your own Claude Code settings file for the gateway: ",
    "CODEX_PROFILE": "The name of your profile in your Codex config: ",
}
HEADER = ("# The facts of this machine about local models. Written by ./install.sh.\n"
          "# This file is never committed. Never put a key here: set "
          f"{local_models.KEY_VARIABLE} in the shell.\n"
          f"# What each name means: {local_models.EXAMPLE}\n")
INTRO = ("This setup needs to know your model server. The factory uses two models: one that "
         "writes code, and a fast one for short jobs. One model can do both. On some servers "
         f"each model has its own address. The answers go to {local_models.FILE}, which is "
         "never committed. A key is never asked: do not type one. If your server wants a key, "
         f"set it in the shell: export {local_models.KEY_VARIABLE}=<your key>")
TRIES = 5               # how often one question is asked before the installer gives up
TIME_LIMIT = 5          # seconds to wait for a server's list of models
Models = Callable[[str, str], list[str] | None]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: the key must go to the address the person typed, and to no other."""

    def redirect_request(self, *_args, **_kwargs):
        return None


# No proxy either: a proxy named in the shell would get the key of an http:// address.
OPENER = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}))


@dataclass(frozen=True)
class Outcome:
    ok: bool                            # may the installer go on?
    created: bool = False               # the file was not there, and the installer made it
    warnings: tuple[str, ...] = ()      # each names a setting, never a value
    todo: str = ""                      # when not ok: what the person does next


def needed(key: str) -> list[str]:
    """The values this setup cannot work without."""
    return [*local_models.REQUIRED, *([EXTRA[key]] if key in EXTRA else [])]


def problem(name: str, value: str) -> str | None:
    """Why this answer is refused, in a sentence without the answer. None: it is taken."""
    if name in local_models.ADDRESSES:
        if not value and name != FAST_ADDRESS:
            return f"{name} may not be empty."
        return local_models.address_problem(name, value)
    if not value:
        return f"{name} may not be empty."
    if name == GATEWAY_FILE:
        if not os.path.isabs(value):
            return f"{name} must be a full path, from the top of the disk."
        if not os.path.isfile(value):       # only looked for: the file is never opened
            return f"{name}: there is no file at that path."
    return None


def with_value(text: str, name: str, value: str) -> str:
    """The text of a local file with `name` set. The last line that sets it is changed; with
    none, a line is added. Every other line stays as the person wrote it."""
    lines = text.splitlines()
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index].strip()
        if not line.startswith("#") and line.partition("=")[0].strip() == name and "=" in line:
            lines[index] = f"{name}={value}"
            return "\n".join(lines) + "\n"
    return "".join(f"{line}\n" for line in lines) + f"{name}={value}\n"


def list_models(address: str, key: str) -> list[str] | None:
    """The model names the server at this address lists (`GET <address>/models`).

    None when there is no usable answer (a redirect is none). The key, when the shell has
    one, is sent to that server only, and is never printed or saved.
    """
    if not address.lower().startswith(("http://", "https://")):
        return None
    request = urllib.request.Request(address.rstrip("/") + "/models",
                                     headers={"Authorization": f"Bearer {key}"} if key else {})
    try:
        with OPENER.open(request, timeout=TIME_LIMIT) as response:
            data = json.load(response)
    except (OSError, ValueError, http.client.HTTPException):
        return None
    items = data.get("data") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return None
    return [str(item["id"]) for item in items if isinstance(item, dict) and "id" in item]


def server_warnings(local: local_models.Local, models: Models, environ: Mapping[str, str]
                    ) -> list[str]:
    """Ask each address for its models. A warning names the setting, never its value: a server
    that is down for a minute must not stop a setup."""
    key = environ.get(local_models.KEY_VARIABLE, "")
    fast_address = FAST_ADDRESS if local.fast_base_url else "LOCAL_BASE_URL"
    answers: dict[str, list[str] | None] = {}
    warnings: list[str] = []
    for role, address_name, model_name in (("coding", "LOCAL_BASE_URL", "LOCAL_CODING_MODEL"),
                                           ("fast", fast_address, "LOCAL_FAST_MODEL")):
        address = local.base(role)
        if address not in answers:
            answers[address] = models(address, key)
        listed = answers[address]
        if listed is None:
            warning = (f"{address_name}: the server gave no list of models. Is it running, and "
                       f"does it want a key ({local_models.KEY_VARIABLE})?")
        elif local.model(role) not in listed:
            warning = f"{model_name} is not in the list of models of the server ({address_name})."
        else:
            continue
        if warning not in warnings:
            warnings.append(warning)
    return warnings


def _answer(name: str, ask: Callable[[str], str], out: Callable[[str], object]) -> str | None:
    """One accepted answer. None when the terminal was closed or every try was refused."""
    for _ in range(TRIES):
        try:
            value = ask(QUESTIONS[name]).strip()
        except EOFError:
            return None
        if name == GATEWAY_FILE:
            value = os.path.expanduser(value)
        refused = problem(name, value)
        if refused is None:
            return value
        out(refused)
    return None


def _write(path: Path, text: str) -> None:
    """Put the whole text in place at once: a run that is cut off leaves no half file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # A draft with a new name each time, made by this call: a link planted at a name known
    # beforehand could send what the person typed to another file.
    handle, draft = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".new")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(draft, path)
    except BaseException:
        Path(draft).unlink(missing_ok=True)
        raise


def ensure(root: Path, key: str, *, interactive: bool, ask: Callable[[str], str],
           out: Callable[[str], object], models: Models = list_models,
           environ: Mapping[str, str] | None = None) -> Outcome:
    """Make sure .factory/local.env holds what the setup `key` needs."""
    environ = os.environ if environ is None else environ
    path = root / local_models.FILE
    again = f"./install.sh --setup {key}"
    created = not path.exists()
    if created:
        # A new file: the four values every local setup is asked, then the setup's own one.
        text = HEADER
        wanted = [*local_models.REQUIRED, FAST_ADDRESS, *([EXTRA[key]] if key in EXTRA else [])]
    else:
        try:
            text = path.read_text(encoding="utf-8")
            values = local_models.parse(text)
        except (OSError, ValueError, local_models.LocalError) as error:
            out(str(error) if isinstance(error, local_models.LocalError)
                else f"{local_models.FILE} cannot be read.")
            return Outcome(False, todo=f"Correct {local_models.FILE}, then run: {again}")
        wanted = [name for name in needed(key) if not values.get(name)]
    if wanted and not interactive:
        return Outcome(False, todo=(
            f"There is no terminal to ask in. Copy {local_models.EXAMPLE} to "
            f"{local_models.FILE}, fill it in, then run: {again}"))
    if wanted:
        out(INTRO)
    for name in wanted:
        value = _answer(name, ask, out)
        if value is None:
            out(f"Nothing was written to {local_models.FILE}.")
            return Outcome(False, todo=f"The questions were not all answered. Run: {again}")
        text = with_value(text, name, value)
    try:
        local = local_models.read(text)
    except local_models.LocalError as error:
        out(str(error))
        return Outcome(False, todo=f"Correct {local_models.FILE}, then run: {again}")
    if not wanted:
        return Outcome(True)        # the file is used as it is, and nothing is asked
    _write(path, text)
    out(f"wrote     {local_models.FILE}")
    warnings = server_warnings(local, models, environ)
    for warning in warnings:
        out(f"warning   {warning}")
    return Outcome(True, created=created, warnings=tuple(warnings))
