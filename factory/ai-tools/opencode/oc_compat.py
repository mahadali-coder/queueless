"""make compat TOOL=opencode: the smoke test, with OpenCode on the local coding model.

OpenCode gets the guard only, so the smoke test runs one session. The prompt goes on
standard input: `opencode run` was seen to hang when the message on the command line held a
word that starts with a dash.

For `make trial`, OpenCode's own output names no model and no output cap. It gives the
session's ID and the token counts of each step (with the reasoning tokens). `opencode export
<session>` prints the saved session, and each answer in it names the model OpenCode asked
for. With one model per server (the trial's identity rule) that is the same proof as Qwen
Code's model field: not a measure of what the server ran. An output cap is shown nowhere,
so that part of the limits check stays `not tried`.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

import oc_generate

import acceptance
import compat_core
import local_models
import trial

ROOT = Path(__file__).resolve().parents[3]
PROVIDER = "local"
READ_ONLY = ("write", "edit", "bash", "task", "apply_patch", "webfetch", "websearch")
SESSION = re.compile(r"ses_[A-Za-z0-9]+")     # what OpenCode names a session
# The skill tool loads a skill by its name (P7-S5 probe, b); the checkers then run in the
# session as the read-only agents of .opencode/agents/, and the `ask:` lines too.
VALIDATE_PROMPT = ("Load the skill `validate` with the skill tool and follow its steps for the "
                   "change on this branch.")


def command(prompt: str) -> list[str]:
    return ["opencode", "run", "--format", "json", "--auto"]


def environment(environ: Mapping[str, str], trace: Path, work: Path) -> dict[str, str]:
    env = compat_core.scratch_home(environ, trace, work, keep=(local_models.KEY_VARIABLE,))
    if not env.get(local_models.KEY_VARIABLE):
        env[local_models.KEY_VARIABLE] = "none"
    return env


def set_up(root: Path, clone: Path, work: Path) -> None:
    (work / compat_core.HOME_FOLDER).mkdir(parents=True, exist_ok=True)
    # Always the local mode: this is the setup `opencode`. OPENCODE_MODEL is for
    # `opencode-frontier` (oc_frontier_compat.py).
    mode = oc_generate.Local(local_models.load(root))
    for name, content in oc_generate.render(clone, mode).items():
        path = clone / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


class ExportError(ValueError):
    """OpenCode's saved session could not be read. The text never holds a model name."""


def command_for(prompt: str, model: str) -> list[str]:
    return [*command(prompt), "-m", f"{PROVIDER}/{model}"]


def _json_lines(output: str) -> list[dict[str, object]] | None:
    found = []
    for line in output.splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            return None
        if not isinstance(item, dict):
            return None
        found.append(item)
    return found or None


def _dict(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def _tokens(holder: dict[str, object]) -> dict[str, object]:
    return _dict(holder.get("tokens"))


def _thought(tokens: dict[str, object]) -> bool:
    reasoning = tokens.get("reasoning")
    return isinstance(reasoning, int) and not isinstance(reasoning, bool) and reasoning > 0


def answers(output: str) -> compat_core.Answers:
    """`opencode run --format json` prints one JSON object per line. Each `step_finish` has
    the step's token counts; the model is not named. The session's ID is in every line, and
    the `task` tool line names the session of a helper agent."""
    events = _json_lines(output)
    if events is None:
        return compat_core.Answers(readable=False)
    session, helpers, calls, text, error, unread = "", [], [], "", "", ""
    for event in events:
        part = _dict(event.get("part"))
        found = str(event.get("sessionID") or "")
        if found and not SESSION.fullmatch(found):
            unread = "a session ID of an unexpected shape was not used"
        elif not session:
            session = found
        if event.get("type") == "step_finish":
            calls.append({"thinking": _thought(_tokens(part)), "helper": False})
        elif event.get("type") == "text":
            text = str(part.get("text") or "")
        elif event.get("type") == "error":
            error = "OpenCode reported an error"    # its text can name a model or an address
        elif event.get("type") == "tool_use" and part.get("tool") == "task":
            child = _dict(_dict(part.get("state")).get("metadata")).get("sessionId")
            if child and SESSION.fullmatch(str(child)):
                helpers.append(str(child))
            elif child:
                unread = "a session ID of an unexpected shape was not used"
    return compat_core.Answers(calls=tuple(calls), text=text, error=error, session=session,
                               unread=unread, helpers=tuple(dict.fromkeys(helpers)))


def export_calls(session: str, run: Callable[[list[str]], subprocess.CompletedProcess[str]]
                 ) -> list[dict[str, object]]:
    """One call per answer in the saved session, with the model OpenCode asked for."""
    try:
        done = run(["opencode", "export", session])
    except subprocess.TimeoutExpired as error:
        raise ExportError("opencode export did not finish in time") from error
    if done.returncode != 0:
        raise ExportError(f"opencode export exited with code {done.returncode}")
    start = done.stdout.find("{")       # a line before the JSON says which session it is
    try:
        saved = json.loads(done.stdout[start:]) if start >= 0 else None
    except ValueError:
        saved = None
    messages = saved.get("messages") if isinstance(saved, dict) else None
    if not isinstance(messages, list):
        raise ExportError("opencode export did not print a saved session")
    calls: list[dict[str, object]] = []
    for message in messages:
        info = message.get("info") if isinstance(message, dict) else None
        if isinstance(info, dict) and info.get("role") == "assistant" and info.get("modelID"):
            calls.append({"answered": str(info["modelID"]), "thinking": _thought(_tokens(info)),
                          "helper": False})
    if not calls:
        raise ExportError("the saved session holds no answer")
    return calls


def helper(clone: Path, model: str) -> None:
    """The helper agent of `make trial`: its own model, tools that only read. The model is
    named with its provider, found in the clone's opencode.json."""
    provider = PROVIDER
    try:
        listed = json.loads((clone / "opencode.json").read_text(encoding="utf-8"))["provider"]
        provider = next((name for name, item in listed.items()
                         if model in item.get("models", {})), provider)
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    path = clone / ".opencode" / "agent" / f"{compat_core.HELPER_AGENT}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "---\ndescription: Answers one short question.\nmode: subagent\n"
        f"model: {provider}/{model}\ntools:\n"
        + "".join(f"  {tool}: false\n" for tool in READ_ONLY) +
        f"---\n\n{compat_core.HELPER_TEXT}\n", encoding="utf-8")


def version_label(output: str) -> str:
    return "OpenCode " + (output.strip().split() or ["version not known"])[-1]


DRIVER = compat_core.Driver(
    key="opencode", label="OpenCode", binary="opencode", command=command,
    environment=environment, version_label=version_label, set_up=set_up, prompt_on_stdin=True,
    offers=frozenset({"write"}), settings="opencode.json",
    first_line=compat_core.LOCAL_FIRST_LINE, ask=command_for, answers=answers, helper=helper,
    export=export_calls, validate_prompt=VALIDATE_PROMPT)


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None,
         which: Callable[[str], object] = shutil.which, root: Path = ROOT) -> int:
    try:
        local = local_models.load(root)
    except local_models.LocalError as error:
        print(f"compat: {error}", file=sys.stderr)
        return 2
    if acceptance.wanted(argv):
        return acceptance.main(DRIVER, environ, which, root)
    is_trial, task = trial.wanted(argv)
    if is_trial:
        return trial.main(DRIVER, plan(local, environ), environ, which, root, only=task)
    return compat_core.main(DRIVER, environ, which, root)


def plan(local: local_models.Local, environ: Mapping[str, str] | None) -> trial.Plan:
    """The tasks ask for the coding model, the helper agent for the fast one. Which model
    answered is read from the saved session (`export_calls`)."""
    models = {role: local.model(role) for role in local_models.ROLES}
    return trial.Plan(
        model=models["coding"], helper=models["fast"], helper_main=models["coding"],
        expected={model: model for model in models.values()},
        names=trial.local_names(local), thinking=trial.thinking(local, models),
        served=lambda: trial.served(local, os.environ if environ is None else environ))


if __name__ == "__main__":
    sys.exit(main())
