"""The model `make next` starts the AI tool on (issue #365; tools other than Claude Code: #383,
ai_tool.model_args).

The spec step runs at the routing level of the kind `spec-check` (factory/routing.yaml, the
ROUTE_ lines of .factory/config.env; ROUTE_OPEN_WEIGHT=yes puts it on the local model, and so
does a ROUTE_T4_MODEL line that names a local role, as the local profile's does). The
build step runs on NEXT_MODEL: .factory/local.env wins over .factory/config.env, and an empty or
missing line means the T4 model. A config.env with no ROUTE_ line at all gives Claude Code's
own default (no `--model`), as before the router. A frontier model is passed by its alias or
id; a local role (`coding`, `fast`) goes through the factory gateway (`make gateway`), whose
Claude Code settings file is in the main checkout, never in the task's worktree.

Only the alias or the role is ever shown: never a model's private name or an address.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import config_file
import local_models

CONFIG = ".factory/config.env"
LOCAL = ".factory/local.env"
KEY = "NEXT_MODEL"
PROFILE_KEY = "MODEL_PROFILE"
# The settings read here (test_settings_named), besides the ROUTE_ lines routing.SETTINGS names.
SETTINGS_READ = (KEY, PROFILE_KEY)
SPEC_KIND = "spec-check"        # the routing kind of the spec step
SPEC_MARK = "judgment"
# Issue #414: the build of a `judgment` issue runs at the level the router gives a job of this
# kind marked judgment (`make job KIND=multi-file-change MARK=judgment`): T4, or what the profile
# routes T4 to. Only a NEXT_MODEL line in .factory/local.env, set there on purpose, overrides it.
JUDGMENT_BUILD_KIND = "multi-file-change"
T4 = "T4"
GATEWAY_SETTINGS = Path(".factory/gateway/claude-settings.json")
NO_ROUTES = "model: Claude Code's own default (no ROUTE_ lines in .factory/config.env)"
NO_GATEWAY = "the gateway is not set up: make gateway"
WORD = re.compile(r"[A-Za-z0-9._:-]+")


@dataclass
class Choice:
    model: str                  # the alias, the model id or the local role
    args: list[str] = field(default_factory=list)   # what goes to `claude` before the prompt
    why: str = ""               # the line printed before the session starts
    problem: str | None = None  # the session does not start; this line says why
    named: bool = False         # NEXT_MODEL named it (not the router): another tool may take it


def _target(model: str, why: str, root: Path, effort: str = "") -> Choice:
    """The arguments for one model: a local role through the gateway, else `--model`."""
    if model in local_models.ROLES:
        import gateway  # here: `next_task.py --help` needs no yaml
        settings = root.resolve() / GATEWAY_SETTINGS     # absolute: claude runs in the worktree
        args = ["--settings", str(settings), "--model", gateway.PUBLIC[model]]
        return Choice(model, args, why, None if settings.is_file() else NO_GATEWAY)
    args = ["--model", model] + (["--effort", effort] if effort else [])
    return Choice(model, args, why)


def _at_level(root: Path, profile: str, routes: bool, kind: str | None = None,
              why_mark: str = "") -> Choice:
    """The model of a routing level: the level the router gives `kind` (as a judgment job),
    or T4 when no kind is given. A frontier level passes its effort, as the router does.
    A config.env with no ROUTE_ line at all (a project from before the router) gives Claude
    Code's own default, as before; one with some ROUTE_ lines must have them all right."""
    if not routes:
        return Choice("", [], NO_ROUTES)
    # Imported here: `next_task.py --help` needs no yaml.
    import routing
    try:
        table = routing.load(routing.ROOT / routing.FILE)
        settings = routing.read_settings(root)
        name = table.level_for(kind, SPEC_MARK, settings.open_weight) if kind else T4
        level = table.levels[name]
        model, _cap = settings.target(level)
    except routing.RoutingError as error:
        return Choice("", [], "", str(error))
    why = (f"model: {model} ({why_mark}{name}"
           + (f", profile {profile})" if profile else ")"))
    hosted = settings.runner(level) == "frontier"     # T3 or T4 may name a local role
    return _target(model, why, root, settings.effort(level) if hosted else "")


def choose(kind: Literal["spec", "build"], root: Path, environ: Mapping[str, str],
           judgment: bool = False) -> Choice:
    """The model for a `make next` session. `root` is the main checkout. A `judgment` build
    reads NEXT_MODEL from .factory/local.env only, else the router's judgment level (#414)."""
    import model_profiles  # here: `next_task.py --help` needs no yaml
    config = config_file.read_config(root / CONFIG)
    profile = config.get(PROFILE_KEY, "")
    profile = profile if profile in model_profiles.PROFILES else ""
    routes = any(name.startswith("ROUTE_") for name in config)
    if kind == "spec":
        return _at_level(root, profile, routes, SPEC_KIND)
    try:
        local = local_models.read_values(root, environ)
    except local_models.LocalError as error:
        return Choice("", [], "", str(error))
    sources = ((LOCAL, local),) if judgment else ((LOCAL, local), (CONFIG, config))
    for where, values in sources:
        model = values.get(KEY, "")
        if not model:
            continue
        # The value is never shown: it may be anything. A leading `-` would read as a flag.
        if not WORD.fullmatch(model) or model.startswith("-"):
            return Choice("", [], "", f"{KEY} in {where} is not a model: use a Claude Code "
                          "alias or model id, or a local role (coding, fast)")
        target = _target(model, f"model: {model} ({KEY} in {where})", root)
        target.named = True
        return target
    if judgment:
        return _at_level(root, profile, routes, JUDGMENT_BUILD_KIND, "judgment: ")
    return _at_level(root, profile, routes)
