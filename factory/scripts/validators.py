"""Load the checker prompt files in factory/validators/."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

NAMES = ("spec", "security", "test", "architecture", "docs")
DOCUMENT = "document"       # the prompt of the document review. It is not one of the checkers
LEVELS = ("strongest", "mid")


class PromptError(Exception):
    """A prompt file or the models file has a mistake a person must fix."""


@dataclass(frozen=True)
class Prompt:
    name: str
    level: str          # strongest | mid
    description: str
    body: str


def split_front_matter(text: str) -> tuple[dict, str]:
    """The named fields between the two '---' lines, and the text after them."""
    if not text.startswith("---\n"):
        raise PromptError("the file must start with a '---' line")
    head, sep, body = text[4:].partition("\n---\n")
    if not sep:
        raise PromptError("the block that starts with '---' is not closed by a second '---' line")
    try:
        data = yaml.safe_load(head)
    except yaml.YAMLError as error:
        raise PromptError(f"the '---' block is not valid YAML: {error}") from error
    if not isinstance(data, dict):
        raise PromptError("the '---' block must hold named fields")
    return data, body.lstrip("\n")


def load_prompt(path: Path, names: tuple[str, ...] = NAMES) -> Prompt:
    try:
        data, body = split_front_matter(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise PromptError(f"cannot read {path}: {error}") from error
    except PromptError as error:
        raise PromptError(f"{path.name}: {error}") from error
    name = str(data.get("name", ""))
    if name != path.stem or name not in names:
        raise PromptError(
            f"{path.name}: name must be '{path.stem}', and one of: {', '.join(names)}")
    level = str(data.get("level", ""))
    if level not in LEVELS:
        raise PromptError(f"{path.name}: level must be one of: {', '.join(LEVELS)}")
    description = str(data.get("description", "")).strip()
    if not description:
        raise PromptError(f"{path.name}: description is missing")
    if not body.strip():
        raise PromptError(f"{path.name}: the prompt is empty")
    return Prompt(name, level, description, body)


def load_all(folder: Path) -> list[Prompt]:
    return [load_prompt(folder / f"{name}.md") for name in NAMES]


def load_document(folder: Path) -> Prompt:
    """The prompt of the document review (make cross-check FILE=<path>)."""
    return load_prompt(folder / f"{DOCUMENT}.md", (DOCUMENT,))


def load_models(path: Path) -> dict[str, dict[str, str]]:
    """Level -> AI tool name -> model name."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise PromptError(f"cannot read {path}: {error}") from error
    levels = raw.get("levels") if isinstance(raw, dict) else None
    if not isinstance(levels, dict) or set(levels) != set(LEVELS):
        raise PromptError(f"{path.name}: needs one entry for each level: {', '.join(LEVELS)}")
    models: dict[str, dict[str, str]] = {}
    for level, tools in levels.items():
        if not isinstance(tools, dict) or not tools:
            raise PromptError(f"{path.name}: level {level} names no model")
        models[str(level)] = {str(tool): str(model) for tool, model in tools.items()}
    return models
