"""The Codex model and reasoning level of this machine (#455): CODEX_MODEL and CODEX_EFFORT in
.factory/local.env. Set-up asks them, `make next` and the Codex checker reviews pass them, and
`make doctor` shows them.

Set-up offers the models of ~/.codex/models_cache.json (only the ones Codex lists) and reads
two keys of ~/.codex/config.toml: `model` and `model_reasoning_effort`. Nothing else of
~/.codex is read; never the sign-in file.

A value that is not a plain model name, or not a known level, is not passed: one line says so.
"""
from __future__ import annotations

import json
import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

MODEL_KEY = "CODEX_MODEL"
EFFORT_KEY = "CODEX_EFFORT"
EFFORTS = ("low", "medium", "high", "xhigh")
DEFAULT_EFFORT = "high"
SLUG = re.compile(r"[A-Za-z0-9._-]+")
EFFORT_SETTING = "model_reasoning_effort"
WHERE = f"{MODEL_KEY}, {EFFORT_KEY} in .factory/local.env"
BAD_MODEL = f"{MODEL_KEY} in .factory/local.env is not a model name, so it is not used."
BAD_EFFORT = (f"{EFFORT_KEY} in .factory/local.env is not one of {', '.join(EFFORTS)}, so "
              f"{DEFAULT_EFFORT} is used.")
HINT = "Codex model or reasoning: run ./factory-setup --ai"


@dataclass(frozen=True)
class Model:
    slug: str
    name: str                   # display_name
    efforts: tuple[str, ...]    # the known levels it supports, in EFFORTS order


def folder(home: Path | None = None, environ: Mapping[str, str] | None = None) -> Path:
    """~/.codex, or the folder CODEX_HOME names."""
    environ = os.environ if environ is None else environ
    named = environ.get("CODEX_HOME", "").strip()
    return Path(named) if named else Path(home or Path.home()) / ".codex"


def good_model(value: str) -> bool:
    return bool(SLUG.fullmatch(value)) and not value.startswith("-")


def _levels(entry: dict) -> tuple[str, ...]:
    found = set()
    for level in entry.get("supported_reasoning_levels") or []:
        word = level.get("effort") if isinstance(level, dict) else level
        if isinstance(word, str):
            found.add(word)
    return tuple(level for level in EFFORTS if level in found) or EFFORTS


def listed(codex: Path) -> list[Model] | None:
    """The models Codex lists (visibility "list") in models_cache.json; None when the file is
    missing or cannot be read."""
    try:
        data = json.loads((codex / "models_cache.json").read_text(encoding="utf-8"))
        entries = data["models"]
        if not isinstance(entries, list):
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return [Model(entry["slug"], str(entry.get("display_name") or entry["slug"]),
                  _levels(entry))
            for entry in entries
            if isinstance(entry, dict) and entry.get("visibility") == "list"
            and isinstance(entry.get("slug"), str) and good_model(entry["slug"])]


def current(codex: Path) -> tuple[str, str]:
    """(model, model_reasoning_effort) of config.toml; "" for one not there or not readable."""
    try:
        with (codex / "config.toml").open("rb") as file:
            data = tomllib.load(file)
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        return "", ""
    model, effort = data.get("model"), data.get(EFFORT_SETTING)
    return (model if isinstance(model, str) else "", effort if isinstance(effort, str) else "")


def ordered(models: list[Model], first: str) -> list[Model]:
    """`first` (the current or saved model) at the top, the others in the cache's order."""
    return sorted(models, key=lambda model: model.slug != first)


def settings(local: Mapping[str, str]) -> tuple[str, str, list[str]]:
    """(the model, "" for Codex's own default; the level; a line for each value not used)."""
    notes = []
    model = local.get(MODEL_KEY, "").strip()
    if model and not good_model(model):
        notes.append(BAD_MODEL)
        model = ""
    effort = local.get(EFFORT_KEY, "").strip()
    if effort and effort not in EFFORTS:
        notes.append(BAD_EFFORT)
        effort = ""
    return model, effort or DEFAULT_EFFORT, notes


def effort_args(effort: str) -> list[str]:
    return ["-c", f"{EFFORT_SETTING}={effort}"]


def describe(model: str, effort: str) -> str:
    """The model and level as `make next` and `make doctor` say them."""
    return f"{model or 'your Codex default'}, reasoning {effort}"
