"""make compat TOOL=qwen-code: the smoke test, with Qwen Code on the local coding model.

It starts Qwen Code for real, in throwaway copies, with its own home folder: Qwen Code keeps
a long-term memory there, and a test must not read the person's. The session gets the model
server named in .factory/local.env, and from the person's shell only LOCAL_API_KEY and what
a program needs to start (see compat_core.scratch_home).
"""
from __future__ import annotations

import dataclasses
import json
import os
import shutil
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import cast

import qc_generate

import acceptance
import compat_core
import local_models
import trial

ROOT = Path(__file__).resolve().parents[3]


def command(prompt: str, model: str | None = None) -> list[str]:
    return ["qwen", "-p", prompt, "-o", "json", "--yolo", *(["-m", model] if model else [])]


def answers(output: str) -> compat_core.Answers:
    """`qwen -o json` prints a list of events. Each answer of a model is an `assistant` event
    with the model's name; an answer of a helper agent has a `parent_tool_use_id`. One answer
    can come in several events with the same message id."""
    try:
        events = json.loads(output)
    except ValueError:
        return compat_core.Answers(readable=False)
    if not isinstance(events, list):
        return compat_core.Answers(readable=False)
    calls: dict[str, dict[str, object]] = {}
    text, error, counted = "", "", []
    for number, event in enumerate(item for item in events if isinstance(item, dict)):
        found = event.get("message")
        message: dict[str, object] = found if isinstance(found, dict) else {}
        if event.get("type") == "assistant" and message.get("model"):
            call = calls.setdefault(str(message.get("id") or number), {
                "answered": str(message["model"]), "thinking": False,
                "helper": event.get("parent_tool_use_id") is not None})
            content = message.get("content")
            parts = content if isinstance(content, list) else []
            if any(isinstance(part, dict) and part.get("type") == "thinking"
                   and part.get("thinking") for part in parts):
                call["thinking"] = True
        elif event.get("type") == "result":
            text = str(event.get("result") or "")
            if event.get("is_error") is True:
                error = text or "the session failed"     # whole: the trial masks, then cuts
            stats = event.get("stats")
            used = stats.get("models") if isinstance(stats, dict) else None
            # The tool's own count of the models it called. A helper agent's answers with no
            # tool call are not in the output; its model is still counted here.
            counted = [str(name) for name in used] if isinstance(used, dict) else []
    models = tuple(dict.fromkeys([*(str(c["answered"]) for c in calls.values()), *counted]))
    return compat_core.Answers(models=models, calls=tuple(calls.values()), text=text,
                               error=error)


def helper(clone: Path, model: str) -> None:
    compat_core.helper_file(clone, ".qwen/agents", model, "read_file")


def environment(environ: Mapping[str, str], trace: Path, work: Path) -> dict[str, str]:
    env = compat_core.scratch_home(environ, trace, work, keep=(local_models.KEY_VARIABLE,))
    if not env.get(local_models.KEY_VARIABLE):
        env[local_models.KEY_VARIABLE] = "none"     # a local server with no key still wants a word
    return env


# Qwen Code has no flag for an effort. It reads the file this variable names as its "system"
# settings, merged last, so it wins over the project's .qwen/settings.json, which stays as it
# is (P5-S10, measured with Qwen Code 0.25.0).
EFFORT_SETTINGS = "QWEN_CODE_SYSTEM_SETTINGS_PATH"
EFFORT_FILE = "effort-settings.json"
OFF = "off"
THINKING_FIELDS = ("chat_template_kwargs", "reasoning_effort")


def sent_effort(local: local_models.Local, role: str, word: str) -> str:
    """The word a role's model is sent for an effort, after its map (LOCAL_EFFORT_<ROLE>): a
    word in the map becomes its mapped word, null becomes `off`; any other word is sent as it
    is. Empty stays empty: the project's own settings."""
    table = local.effort.get(role, {})
    found = table[word] if word in table else word
    return OFF if found is None else found


def effort_settings(local: local_models.Local, role: str, word: str) -> dict[str, object]:
    """The per-run settings that send an effort word to the role's model: the whole
    modelProviders of the project (its merge replaces the list, and helper agents use the other
    role's entry), with only that model's extra fields changed."""
    sent = sent_effort(local, role, word)
    body = {key: value for key, value in local.extra(role).items()
            if key not in THINKING_FIELDS}
    if sent == OFF:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    else:
        body["reasoning_effort"] = sent
    providers = cast(dict[str, list[dict[str, object]]],
                     qc_generate.settings(local)["modelProviders"])
    for entry in providers["openai"]:
        if entry["id"] == local.model(role):
            config = cast(dict[str, object], entry["generationConfig"])
            entry["generationConfig"] = {**config, "extra_body": body}
    return {"modelProviders": providers}


def set_up(root: Path, clone: Path, work: Path) -> None:
    """The clone holds only committed files, so the tool's files are generated into it."""
    (work / compat_core.HOME_FOLDER).mkdir(parents=True, exist_ok=True)
    for name, content in qc_generate.render(clone, local_models.load(root)).items():
        path = clone / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def version_label(output: str) -> str:
    return "Qwen Code " + (output.strip().split() or ["version not known"])[-1]


DRIVER = compat_core.Driver(
    key="qwen-code", label="Qwen Code", binary="qwen", command=command, environment=environment,
    version_label=version_label, set_up=set_up, settings=".qwen/settings.json",
    first_line=compat_core.LOCAL_FIRST_LINE, ask=command, answers=answers, helper=helper)


def driver_for(local: local_models.Local) -> compat_core.Driver:
    """The driver with a mask: the tool's own error shows no model name or server address."""
    names = trial.local_names(local)
    return dataclasses.replace(DRIVER, clean=lambda text: trial.mask(text, names))


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None,
         which: Callable[[str], object] = shutil.which, root: Path = ROOT) -> int:
    try:
        local = local_models.load(root)
    except local_models.LocalError as error:
        print(f"compat: {error}", file=sys.stderr)
        return 2
    if acceptance.wanted(argv):
        return acceptance.main(driver_for(local), environ, which, root)
    is_trial, task = trial.wanted(argv)
    if is_trial:
        return trial.main(DRIVER, plan(local, environ), environ, which, root, only=task)
    return compat_core.main(driver_for(local), environ, which, root)


def plan(local: local_models.Local, environ: Mapping[str, str] | None) -> trial.Plan:
    """Route B: straight to the model servers. The tasks ask for the coding model, the
    helper agent for the fast one. Which model answered is read from the tool's output."""
    models = {role: local.model(role) for role in local_models.ROLES}
    return trial.Plan(
        model=models["coding"], helper=models["fast"], helper_main=models["coding"],
        expected={model: model for model in models.values()},
        names=trial.local_names(local), thinking=trial.thinking(local, models),
        served=lambda: trial.served(local, os.environ if environ is None else environ))


if __name__ == "__main__":
    sys.exit(main())
