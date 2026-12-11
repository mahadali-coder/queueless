"""Which model does which job: fixed rules, never the model's own choice.

    make routes                                        the table in force
    make job KIND=<kind> INPUT=<file> [MARK=judgment]

factory/routing.yaml says which kind of job goes to which level. The ROUTE_ lines of
.factory/config.env say which model each level uses: a local model by its role, a hosted
(frontier) model by its Claude Code alias. T1 and T2 always run on a local role. T3 and T4 are
hosted levels, but their line may name a local role (`coding`, `fast`) instead of an alias: the
level then runs on that local model as T1 and T2 do, with no cap (a full-local project). Only a
job whose issue a person labelled `routine` runs below T4: the label is read with `gh`, never
taken from the caller. Any other job counts as `judgment` and runs at T4; a program (T0) stays
at T0. The setting picks the model of a level, never the level: a model never chooses its own.

Each attempt writes one `route_decision` event: IDs, kind, mark, level, the role or alias that
answered, times, token counts and the result. Never the prompt or the answer. The answer goes
to .factory/jobs/<id>.txt, which git ignores. An attempt on a local role also writes one
`model_usage` line: the role, its token counts and cost 0 (usage.local_usage). See
docs/guides/local-models.md.

A local model that does not answer (refused, timed out, not in its tool's format, an error)
gives the job one run on the small frontier model, and the event says `fallback: true`. With
ROUTE_FALLBACK_MODEL=none there is no such run: the attempt fails and the event says
`fallback: false`. With no local model set up (no .factory/local.env, or its model lines left
empty) a local level runs on the fallback model from the start, and says so. A frontier run
spends no more than the lower of its own cap and RUN_MAX_USD (budget.py, plan 4b). After a
local session that changed files, the router runs the full gate itself (the session's Stop hook
does not: FACTORY_JOB_CHECKS=router). A job moves up one level only on a clear failure: the
check still failing after `local_attempts` local attempts, lint still failing, or more than
`max_files` files touched. The next level gets the failure output; a level whose line names a
local role runs it on that local model. A hosted level never goes back down.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import re
import secrets
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import yaml

import compat_core
import events
import hook_core
import local_models
import trial
import usage as usage_prices

ROOT = Path(__file__).resolve().parents[2]
FACTORY = Path(__file__).resolve().parents[1]
FILE = "factory/routing.yaml"
CONFIG = ".factory/config.env"
JOBS = ".factory/jobs"

LEVELS = ("T0", "T1", "T2", "T3", "T4")
RUNNERS = ("script", "local", "frontier")
ALIASES = ("haiku", "sonnet", "opus")          # Claude Code's own names for its models
ROLES = local_models.ROLES
NO_FALLBACK = "none"            # ROUTE_FALLBACK_MODEL: no hosted run when a local model fails
MARKS = ("routine", "judgment")
# One list of effort words for every level. `off` (thinking off) is for local levels only:
# Claude Code's --effort has no off. Empty means the tool's or the model's own default.
EFFORTS = ("off", "low", "medium", "high", "xhigh", "max")
FRONTIER_EFFORTS = EFFORTS[1:]
DEFAULT_EFFORT = "default"      # what an event and `make routes` say for an empty effort
# Every setting the routing file may name, and what its value must be. `model`: the line of a
# hosted level, an alias or a local role. `model-effort`: its effort, checked against the local
# words when the level's model line names a local role, else against the frontier words.
SETTINGS = {"ROUTE_T1_ROLE": "role", "ROUTE_T2_ROLE": "role", "ROUTE_T3_MODEL": "model",
            "ROUTE_T4_MODEL": "model", "ROUTE_FALLBACK_MODEL": "fallback",
            "ROUTE_T3_CAP_USD": "cap", "ROUTE_T4_CAP_USD": "cap",
            "ROUTE_FALLBACK_CAP_USD": "cap", "ROUTE_OPEN_WEIGHT": "flag",
            "ROUTE_T1_EFFORT": "local-effort", "ROUTE_T2_EFFORT": "local-effort",
            "ROUTE_T3_EFFORT": "model-effort", "ROUTE_T4_EFFORT": "model-effort",
            "ROUTE_FALLBACK_EFFORT": "frontier-effort"}
EFFORT_KINDS = ("local-effort", "frontier-effort", "model-effort")
# The values each kind of model line takes.
MODEL_VALUES = {"role": ROLES, "model": (*ALIASES, *ROLES), "fallback": (*ALIASES, NO_FALLBACK)}
ALLOWED = {"role": "use one of: " + ", ".join(ROLES),
           "model": "use one of: " + ", ".join(MODEL_VALUES["model"]),
           "fallback": "use one of: " + ", ".join(MODEL_VALUES["fallback"]),
           "cap": "use a number of US dollars, 0.01 or more",
           "flag": "use yes or no",
           "local-effort": "use one of: " + ", ".join(EFFORTS) + ", or leave it empty",
           "frontier-effort": "use one of: " + ", ".join(FRONTIER_EFFORTS)
           + ", or leave it empty"}
EFFORT_MODEL = {"ROUTE_T3_EFFORT": "ROUTE_T3_MODEL", "ROUTE_T4_EFFORT": "ROUTE_T4_MODEL"}
VENDOR_SETTING = re.compile(r"[A-Z][A-Z0-9_]*")
OTHER = "another model"        # what an event says of a model that is no known role or alias
NO_ANSWER = "no answer"
SCRIPT = "script"
IDS = ("FACTORY_TASK_ID", "FACTORY_RUN_ID", "FACTORY_SESSION_ID", "FACTORY_ACTOR")
SCRIPT_LIMIT = 600              # seconds for a T0 program
MIN_CAP = 0.01                  # US dollars: a cap shown with two decimals is never $0.00
INPUT_LIMIT = 100 * 1024        # bytes of a job's input file
NOT_ROUTINE = "the issue is not labelled routine by a person"
# Why an attempt failed, as far as the next step needs to know. A failure with none of these
# (a setting to fix, an input that cannot be read) ends the job.
NO_ANSWER_FAILURE = "no-answer"     # the local model refused, timed out, or answered out of form
CHECK_FAILURE = "check"             # the gate failed after the session
LINT_FAILURE = "lint"               # ... and its lint step was among the failures
FILES_FAILURE = "files"             # more files touched than `max_files`
FAILURE_LIMIT = 4000                # characters of failure output the next attempt gets
FAILURE_HEADER = "The last attempt at this job failed. Its failure output:"
FELL_BACK = "the local model did not answer; the small frontier model did"
NO_LOCAL = ("no local model is set up (.factory/local.env is missing or its model lines are "
            "empty); the job runs on the small frontier model")
NO_LOCAL_DONE = "no local model is set up; the small frontier model answered"
NO_FALLBACK_RAN = ("the local model did not answer and ROUTE_FALLBACK_MODEL is none: no hosted "
                   "model ran, the job ends here")


class RoutingError(Exception):
    """The routing file, a setting or a request is wrong. The text never holds a setting's
    value: a model's private name typed by mistake must not be shown again."""


@dataclass(frozen=True)
class Level:
    name: str
    runner: str
    role: str = ""              # local: the setting that names the role
    model: str = ""             # frontier: the setting that names the alias (or a local role)
    cap: str = ""               # frontier: the setting that names the cap
    effort: str = ""            # the setting that names the effort ("" for a program)
    max_output_tokens: int | None = None


@dataclass(frozen=True)
class Route:
    kind: str
    mark: str                   # the mark that counts: a missing one is `judgment`
    level: str
    note: str = ""              # one sentence for the person when the rule is not the plain one


@dataclass(frozen=True)
class Routing:
    levels: dict[str, Level]
    kinds: dict[str, str]
    checkers: tuple[str, ...]
    checkers_floor: str
    open_weight_checkers: str
    move_up: dict[str, int]
    fallback_model: str
    fallback_cap: str
    scripts: dict[str, tuple[str, ...]]
    fallback_effort: str = ""   # the setting that names the fallback's effort
    # The setting that names a setup of another model family for some checkers, and those
    # checkers (kinds of this file). ("", ()) when the file has no such line.
    checker_vendor: tuple[str, tuple[str, ...]] = ("", ())

    def route(self, kind: str, mark: str | None, open_weight: bool) -> Route:
        if kind not in self.kinds:
            raise RoutingError(f"{kind[:40]!r} is not a kind of job of {FILE}. The known kinds: "
                               + ", ".join(self.kinds) + ".")
        if mark not in (None, "", *MARKS):
            raise RoutingError(f"{str(mark)[:40]!r} is not a mark. Use routine or judgment, "
                               "or no mark (it counts as judgment).")
        counted = mark or "judgment"
        if kind in self.checkers:
            if open_weight:
                return Route(kind, counted, self.open_weight_checkers,
                             "This project works the fully open-weight way: the checker runs "
                             f"on the local model at {self.open_weight_checkers}, not on a "
                             "frontier model.")
            return Route(kind, counted, self.checkers_floor, "Spec and security checkers "
                         f"never run below {self.checkers_floor}.")
        if self.levels[self.kinds[kind]].runner == "script":
            return Route(kind, counted, self.kinds[kind], "A program has no model to choose: "
                         f"the job stays at {self.kinds[kind]} whatever the mark.")
        if counted == "judgment":
            note = ("The job has no mark: it counts as judgment, so the job runs at T4." if not
                    mark else "The job is marked judgment, so it runs at T4.")
            return Route(kind, counted, "T4", note)
        return Route(kind, counted, self.kinds[kind])

    def level_for(self, kind: str, mark: str | None, open_weight: bool) -> str:
        return self.route(kind, mark, open_weight).level

    def no_fallback(self, settings: Settings) -> bool:
        """The fallback line says `none`: no hosted run when a local model does not answer."""
        return settings.names.get(self.fallback_model) == NO_FALLBACK


@dataclass(frozen=True)
class Settings:
    """The ROUTE_ lines of .factory/config.env, checked."""
    names: dict[str, str]       # a role or alias setting -> its value
    caps: dict[str, float]
    open_weight: bool
    efforts: dict[str, str] = field(default_factory=dict)   # setting -> word, "" for default

    def effort(self, level: Level) -> str:
        """The effort word of a level; empty means the tool's or the model's own default."""
        return self.efforts.get(level.effort, "") if level.effort else ""

    def runner(self, level: Level) -> str:
        """Where a level runs: its runner in the routing file, except a hosted level whose
        model line names a local role, which runs on that local model."""
        if level.runner == "frontier" and self.names.get(level.model) in ROLES:
            return "local"
        return level.runner

    def target(self, level: Level) -> tuple[str, float]:
        """The role or alias of a level, and its cap (0 for no cap: a local run has none)."""
        if level.runner == "script":
            return SCRIPT, 0.0
        name = self.names[level.role if level.runner == "local" else level.model]
        return name, (0.0 if self.runner(level) == "local" else self.caps[level.cap])


@dataclass(frozen=True)
class Job:
    kind: str
    input_path: Path
    mark: str | None
    task: str | None
    # Filled in by run_job before a runner gets the job.
    level: str = ""
    model: str = ""             # the role, the alias or `script`
    cap_usd: float = 0.0
    effort: str = ""                # a word of EFFORTS; empty: the tool's own default
    max_output_tokens: int | None = None
    allow: tuple[str, ...] = ()     # frontier only: tool rules given on the command line
    failure_output: str = ""        # the last attempt's failure output, cut: added to the prompt


@dataclass(frozen=True)
class Outcome:
    ok: bool
    error: str                  # for the person only, never for an event
    answered: str               # the role or alias that answered, `script`, or empty
    seconds: float
    files_touched: int
    tokens: dict[str, int] = field(default_factory=dict)   # `input`, `output`
    text: str = ""              # the answer: written to .factory/jobs/, never to an event
    cost_usd: float | None = None   # a frontier run: Claude Code's own figure, else an estimate
    failure: str = ""           # one of the *_FAILURE names, or empty
    failure_output: str = ""    # what the next attempt gets: the gate's output, never the answer
    level: str = ""             # set by run_job: the level of the last attempt
    fallback: bool = False      # set by run_job: the last attempt was the fallback
    model: str = ""             # set by run_job: the role or alias the last attempt ran on


Runner = Callable[[Job, Path, Mapping[str, str]], Outcome]
Gate = Callable[[Path, Mapping[str, str]], tuple[int, str]]    # (exit code, the failure text)


# --- the routing file ---------------------------------------------------------------------------

def _need(found: bool, path: Path, message: str) -> None:
    if not found:
        raise RoutingError(f"{path.name}: {message}")


def _level(path: Path, name: str, raw: object) -> Level:
    _need(isinstance(raw, dict), path, f"level {name} must be a mapping")
    assert isinstance(raw, dict)
    runner = raw.get("runner")
    _need(runner in RUNNERS, path, f"level {name}: runner must be one of " + ", ".join(RUNNERS))
    wanted = {"script": {}, "local": {"role": "role"},
              "frontier": {"model": "model", "cap": "cap"}}[str(runner)]
    for key, kind in wanted.items():
        _need(SETTINGS.get(str(raw.get(key))) == kind, path,
              f"level {name}: {key} must name a ROUTE_ setting of .factory/config.env")
    cap, effort = raw.get("max_output_tokens"), raw.get("effort")
    _need("thinking" not in raw, path,
          f"level {name}: thinking is gone; name an effort (off, low, medium...) instead")
    if runner != "script":
        wanted_effort = "local-effort" if runner == "local" else "model-effort"
        _need(SETTINGS.get(str(effort)) == wanted_effort, path,
              f"level {name}: effort must name a ROUTE_ effort setting of .factory/config.env")
    _need(cap is None or (isinstance(cap, int) and not isinstance(cap, bool) and cap > 0), path,
          f"level {name}: max_output_tokens must be a whole number above 0")
    return Level(name, str(runner), str(raw.get("role", "")), str(raw.get("model", "")),
                 str(raw.get("cap", "")), str(effort or ""), cap)


def load(path: Path) -> Routing:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise RoutingError(f"{path.name} cannot be read: {type(error).__name__}") from error
    _need(isinstance(data, dict), path, "the file must be a mapping")
    levels_raw, kinds_raw = data.get("levels"), data.get("kinds")
    _need(isinstance(levels_raw, dict) and list(levels_raw) == list(LEVELS), path,
          "levels must be " + ", ".join(LEVELS) + ", in that order")
    _need(isinstance(kinds_raw, dict) and bool(kinds_raw), path, "kinds must be a mapping")
    levels = {name: _level(path, name, levels_raw[name]) for name in LEVELS}
    kinds = {str(kind): str(level) for kind, level in kinds_raw.items()}
    for kind, level in kinds.items():
        _need(level in LEVELS, path, f"kind {kind}: the level must be one of " + ", ".join(LEVELS))
    checkers = tuple(data.get("checkers") or ())
    _need(all(kind in kinds for kind in checkers), path, "checkers must be kinds of the file")
    floor, open_weight = data.get("checkers_floor"), data.get("open_weight_checkers")
    _need(floor in LEVELS, path, "checkers_floor must be a level")
    _need(open_weight in LEVELS and levels[str(open_weight)].runner == "local", path,
          "open_weight_checkers must be a local level")
    move_up = data.get("move_up")
    _need(isinstance(move_up, dict) and all(
        isinstance(move_up.get(key), int) and move_up[key] > 0
        for key in ("local_attempts", "max_files")), path,
        "move_up needs local_attempts and max_files, each a whole number above 0")
    fallback = data.get("fallback")
    _need(isinstance(fallback, dict) and SETTINGS.get(str(fallback.get("model"))) == "fallback"
          and SETTINGS.get(str(fallback.get("cap"))) == "cap"
          and SETTINGS.get(str(fallback.get("effort"))) == "frontier-effort", path,
          "fallback needs model, cap and effort, each naming a ROUTE_ setting of "
          ".factory/config.env")
    scripts_raw = data.get("scripts") or {}
    _need(isinstance(scripts_raw, dict), path, "scripts must be a mapping")
    scripts = {str(kind): tuple(str(word) for word in words)
               for kind, words in scripts_raw.items() if isinstance(words, list) and words}
    for kind, level in kinds.items():
        _need(levels[level].runner != "script" or kind in scripts, path,
              f"kind {kind} is at {level}, which runs a program, and scripts names none for it")
    vendor_raw = data.get("checker_vendor")
    vendor: tuple[str, tuple[str, ...]] = ("", ())
    if vendor_raw is not None:
        _need(isinstance(vendor_raw, dict) and isinstance(vendor_raw.get("setting"), str)
              and bool(VENDOR_SETTING.fullmatch(vendor_raw["setting"]))
              and isinstance(vendor_raw.get("checkers"), list) and bool(vendor_raw["checkers"])
              and all(kind in checkers for kind in vendor_raw["checkers"]), path,
              "checker_vendor needs a setting name and checkers, each a kind of `checkers`")
        assert isinstance(vendor_raw, dict)
        vendor = (vendor_raw["setting"], tuple(str(kind) for kind in vendor_raw["checkers"]))
    assert isinstance(fallback, dict) and isinstance(move_up, dict)
    return Routing(levels, kinds, checkers, str(floor), str(open_weight),
                   {key: int(move_up[key]) for key in ("local_attempts", "max_files")},
                   str(fallback["model"]), str(fallback["cap"]), scripts, str(fallback["effort"]),
                   vendor)


def vendor_routes_line(table: Routing, root: Path, environ: Mapping[str, str]) -> str:
    """The vendor line of `make routes`, checked the way /validate checks it."""
    import reviewers  # here: both import drivers and settings that a job does not need
    import validate
    setting = table.checker_vendor[0]
    if not setting:
        return ""
    config = {name: value for name, (_, value) in _config_lines(root).items()}
    try:
        key, _ = validate.checker_vendor(root, config, environ, root)
    except validate.ValidateError as error:
        return f"{', '.join(table.checker_vendor[1])}: not usable: {error}"
    return vendor_line(table, key, reviewers.DIFFERENT if key else "")


def vendor_line(table: Routing, key: str, relation: str = "") -> str:
    """One line of `make routes` for the checkers that may run on a second vendor."""
    setting, kinds = table.checker_vendor
    if not setting:
        return ""
    if not key:
        return f"{', '.join(kinds)}: in session ({setting} empty)"
    return f"{', '.join(kinds)}: by {key} ({relation})"


# --- the settings -------------------------------------------------------------------------------

def _config_lines(root: Path) -> dict[str, tuple[int, str]]:
    """Name -> (line number, value) of every NAME=value line. Quotes around a value go."""
    found: dict[str, tuple[int, str]] = {}
    try:
        text = (root / CONFIG).read_text(encoding="utf-8")
    except OSError as error:
        raise RoutingError(f"{CONFIG} cannot be read.") from error
    for number, line in enumerate(text.splitlines(), 1):
        name, mark, value = line.strip().partition("=")
        if mark and not name.startswith("#"):
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            found[name.strip()] = (number, value)
    return found


def _cap(value: str) -> float | None:
    try:
        number = float(value)
    except ValueError:
        return None
    return number if MIN_CAP <= number < float("inf") else None


def read_settings(root: Path) -> Settings:
    """The ROUTE_ lines, each checked. A wrong one stops with one line: where, and what may
    stand there. The wrong value is never shown."""
    lines = _config_lines(root)
    names: dict[str, str] = {}
    caps: dict[str, float] = {}
    efforts: dict[str, str] = {}
    open_weight = False
    for name, kind in SETTINGS.items():
        if kind in EFFORT_KINDS:     # a missing or empty line is the default (projects before 5c)
            number, value = lines.get(name, (0, ""))
            if kind == "model-effort":   # the model line comes first in SETTINGS
                kind = ("local-effort" if names.get(EFFORT_MODEL[name]) in ROLES
                        else "frontier-effort")
            if value not in ("", *(EFFORTS if kind == "local-effort" else FRONTIER_EFFORTS)):
                raise RoutingError(f"{CONFIG}, line {number}: {name} is not a known effort; "
                                   f"{ALLOWED[kind]}.")
            efforts[name] = value
            continue
        if name not in lines:
            if kind == "flag":
                continue             # no line: not an open-weight project
            raise RoutingError(f"{CONFIG}: the line {name}= is missing. Add it and "
                               f"{ALLOWED[kind]}.")
        number, value = lines[name]
        where = f"{CONFIG}, line {number}: {name}"
        if kind == "cap":
            cap = _cap(value)
            if cap is None:
                raise RoutingError(f"{where} must be a number of US dollars, 0.01 or more.")
            caps[name] = cap
        elif kind == "flag":
            if value not in ("yes", "no"):
                raise RoutingError(f"{where} is not a known value; {ALLOWED[kind]}.")
            open_weight = value == "yes"
        else:
            if value not in MODEL_VALUES[kind]:
                raise RoutingError(f"{where} is not a known model; {ALLOWED[kind]}.")
            names[name] = value
    return Settings(names, caps, open_weight, efforts)


# --- the scorecard ------------------------------------------------------------------------------

# `make eval-models` is never a step of the set-up: say it is optional and paid (issue #258).
EVAL_MODELS_COST = ("`make eval-models` is optional and makes paid model calls; nothing else "
                    "needs it.")
NO_SCORECARD = ("No model scorecard yet (.factory/reports/models-scorecard.json): the routing "
                f"file is not compared with one. To make one: {EVAL_MODELS_COST}")
# The routing step's line in `make check` when there is none: a new project has none (#323).
NO_SCORECARD_SHORT = "optional: no model scorecard yet, see make eval-models"
DEFAULT_ROLES = {"ROUTE_T1_ROLE": "fast", "ROUTE_T2_ROLE": "coding"}


def pair(level: Level, settings: Settings) -> str:
    """The run name of a level, as the scorecard names its cells: the role or alias, and
    `@effort` when the level sets one (`fast@off`, `sonnet@medium`); the plain model for the
    default effort. Empty when the settings do not name the level's model (or for a program)."""
    model = settings.names.get(level.role if level.runner == "local" else level.model, "")
    if level.runner == "script" or not model:
        return ""
    effort = settings.effort(level)
    return f"{model}@{effort}" if effort else model


def _settings(given: Settings | Mapping[str, str] | None) -> Settings:
    """The settings to judge by. A plain mapping is the role and alias lines alone (no effort
    set); nothing at all is the shipped roles."""
    if isinstance(given, Settings):
        return given
    return Settings(dict(given or DEFAULT_ROLES), {}, False, {})


def _cells(scorecard: Mapping[str, object] | None, kind: str) -> Mapping[str, object] | None:
    """The cells of a kind the scorecard measured: run name -> cell. None when not measured."""
    kinds = scorecard.get("kinds") if isinstance(scorecard, Mapping) else None
    row = kinds.get(kind) if isinstance(kinds, dict) else None
    models = row.get("models") if isinstance(row, dict) else None
    return models if isinstance(models, dict) and models else None


def _verdict(cell: object) -> bool | None:
    """A cell's verdict: kept or not; the baseline keeps its kind; None when the cell has none
    (no baseline runs for the kind, or no thresholds)."""
    rule = cell.get("thresholds") if isinstance(cell, dict) else None
    if not isinstance(rule, dict):
        return None
    if rule.get("baseline") is True:
        return True
    return rule["keeps_kind"] if isinstance(rule.get("keeps_kind"), bool) else None


def _judged(table: Routing, scorecard: Mapping[str, object] | None,
            settings: Settings) -> list[tuple[str, str, str, Mapping[str, object] | None]]:
    """(kind, level, pair, the pair's cell or None) of each kind the scorecard can speak for:
    every kind at a local level (a hosted level whose line names a local role is one), and
    every measured kind at a frontier level."""
    found = []
    for kind, name in table.kinds.items():
        level = table.levels[name]
        run = pair(level, settings)
        cells = _cells(scorecard, kind)
        runner = settings.runner(level)
        if runner == "script" or not run or (runner == "frontier" and not cells):
            continue
        cell = cells.get(run) if cells else None
        found.append((kind, name, run, cell if isinstance(cell, dict) else None))
    return found


def check(table: Routing, scorecard: Mapping[str, object] | None,
          settings: Settings | Mapping[str, str] | None = None) -> list[str]:
    """One line for each kind whose level runs a pair (model and effort) that missed a
    threshold of the scorecard: a local level (T3 or T4 too when its line names a local role),
    or a frontier level the scorecard measured.
    Empty when the file agrees, or when there is no scorecard (NO_SCORECARD is the advice
    then). The verdicts are the scorecard's own (eval_models writes them); no number is judged
    here. `settings`: .factory/config.env's ROUTE_ lines; a plain mapping is the role lines."""
    use = _settings(settings)
    lines: list[str] = []
    if not scorecard:
        return lines
    for kind, level, run, cell in _judged(table, scorecard, use):
        if _verdict(cell) is not False:
            continue
        rule = cell.get("thresholds") if cell else None
        named = rule.get("missed") if isinstance(rule, dict) else None
        items = [str(item) for item in named] if isinstance(named, list) else []
        missed = ", ".join(items) or "a threshold"
        effort = table.levels[level].effort
        lines.append(f"{kind} at {level} uses {run} but missed: {missed}. "
                     + _advice(table, level, use, effort))
    return lines


def _local_role(level: Level, settings: Settings) -> str:
    """The local role a level runs on (`coding`, `fast`), or empty when it runs elsewhere."""
    if settings.runner(level) != "local":
        return ""
    name = settings.names.get(level.role if level.runner == "local" else level.model, "")
    return name if name in ROLES else ""


def _advice(table: Routing, level: str, settings: Settings, effort: str) -> str:
    """What to do about a kind that missed: move it up one level, unless the level above runs
    the same local role (full local T3 and T4 both `coding`), where moving up changes nothing:
    then the effort line or a stronger model for that role."""
    keep = f"set {effort} to an effort whose cell keeps it"
    if level == LEVELS[-1]:
        return f"Move it to another level in {FILE}, or {keep}."
    above = LEVELS[LEVELS.index(level) + 1]
    role = _local_role(table.levels[level], settings)
    if role and above in table.levels and _local_role(table.levels[above], settings) == role:
        return (f"{above} runs the same local role ({role}), so moving it up changes nothing: "
                f"{keep}, or host a stronger model as LOCAL_{role.upper()}_MODEL in "
                f"{local_models.FILE}.")
    return f"Move it up one level in {FILE}, or {keep}."


def unjudged(table: Routing, scorecard: Mapping[str, object] | None,
             settings: Settings | Mapping[str, str] | None = None) -> list[str]:
    """Advice, one line per kind the scorecard does not judge: a kind at a local level, or a
    measured kind at a frontier level, whose pair has no cell or no verdict. A kind at a
    frontier level that the scorecard did not measure is not named."""
    use = _settings(settings)
    lines = []
    for kind, level, run, cell in _judged(table, scorecard, use):
        if cell is None:
            lines.append(f"{kind} at {level} uses {run}; the scorecard did not measure it")
        elif _verdict(cell) is None:
            lines.append(f"{kind} at {level} uses {run}; the scorecard has no verdict for it")
    return lines


# --- one job ------------------------------------------------------------------------------------

def run_cap(cap: float, root: Path, environ: Mapping[str, str]) -> float:
    """The lower of a frontier run's own cap and RUN_MAX_USD (the environment given, then
    .factory/config.env of `root`), as cc_compat.run_budget does: the setting never raises a
    cap. A bad setting gives no limit here (budget.run_limit)."""
    import budget  # here and not at the top: budget imports check (through report), check us
    args = budget.run_limit(root, environ)
    return min(cap, float(args[1])) if args else cap


def local_set_up(root: Path) -> bool:
    """False when no local model is set up: .factory/local.env is missing, or every model line
    of it is empty (spec 05: a team without local models leaves these empty, and every job then
    goes to frontier models). A file that is half filled or wrong counts as set up: it is a
    setting to fix, and run_local says which."""
    try:
        text = (root / local_models.FILE).read_text(encoding="utf-8")
    except OSError:
        return False
    try:
        values = local_models.parse(text)
    except local_models.LocalError:
        return True
    return any(values.get(name) for name in local_models.REQUIRED)


def _said(answered: str) -> str:
    """What an event may say of the model that answered: a role, an alias, `script`."""
    if not answered:
        return NO_ANSWER
    return answered if answered in (*ROLES, *ALIASES, SCRIPT) else OTHER


def _planned(job: Job, table: Routing, settings: Settings, level: str,
             fallback: bool = False) -> Job:
    if fallback:
        return replace(job, level=level, model=settings.names[table.fallback_model],
                       cap_usd=settings.caps[table.fallback_cap],
                       effort=settings.efforts.get(table.fallback_effort, ""),
                       max_output_tokens=None)
    model, cap = settings.target(table.levels[level])
    found = table.levels[level]
    return replace(job, level=level, model=model, cap_usd=cap, effort=settings.effort(found),
                   max_output_tokens=found.max_output_tokens)


def _write_event(root: Path, env: Mapping[str, str], route: Route, job: Job, outcome: Outcome,
                 attempt: int, fallback: bool) -> None:
    data: dict[str, object] = {
        "kind": route.kind, "mark": route.mark, "level": job.level,
        "model": _said(outcome.answered), "fallback": fallback, "attempt": attempt,
        "effort": job.effort or DEFAULT_EFFORT,
        "result": "pass" if outcome.ok else "fail", "seconds": round(outcome.seconds, 1),
        "input_tokens": outcome.tokens.get("input"), "output_tokens": outcome.tokens.get("output")}
    reason = (None if None not in data.values()
              else "The tool's output gave no token counts.")
    events.write_event(root, "route_decision", data, env, reason)


def next_step(table: Routing, job: Job, outcome: Outcome, here: int, fallback: bool,
              open_weight: bool, settings: Settings | None = None
              ) -> tuple[str, bool, str] | None:
    """The next attempt after this one: (level, fallback, one line for the person), or None
    when the job is done. `here`: the attempts made so far at this level. `settings`: the
    ROUTE_ lines, which say whether a hosted level runs on a local role and whether there is a
    fallback (None: the routing file's runners, and a fallback).

    Only a level that runs locally moves. A hosted level, the fallback or a program never does:
    a job never goes back down. A project with no frontier model (open weight) never leaves the
    levels that run locally; with ROUTE_FALLBACK_MODEL=none no fallback runs."""
    def runner(name: str) -> str:
        return settings.runner(table.levels[name]) if settings else table.levels[name].runner

    if outcome.ok or fallback or runner(job.level) != "local":
        return None
    index = LEVELS.index(job.level) + 1
    up = LEVELS[index] if index < len(LEVELS) else None
    if up is None or (open_weight and runner(up) == "frontier"):
        up = None
    if outcome.failure == NO_ANSWER_FAILURE:
        if open_weight or (settings is not None and table.no_fallback(settings)):
            return None
        return job.level, True, (f"the local model did not answer ({outcome.error[:200]}); "
                                 "the job runs once on the small frontier model")
    if outcome.failure == CHECK_FAILURE and here < table.move_up["local_attempts"]:
        return job.level, False, (f"the check failed after attempt {here} at {job.level}; "
                                  "one more local attempt, with the failure output")
    why = {CHECK_FAILURE: f"the check still fails after {here} local attempts",
           LINT_FAILURE: "lint still fails",
           FILES_FAILURE: f"more than {table.move_up['max_files']} files were touched"}
    if outcome.failure in why and up is not None:
        return up, False, f"{why[outcome.failure]}: the job moves up to {up}"
    return None


GATE_STEP = re.compile(r"^== (\S+) failed ==$", re.MULTILINE)


def failed_steps(output: str) -> set[str]:
    """The steps the gate's output names as failed (check.py prints `== <step> failed ==`)."""
    return set(GATE_STEP.findall(output))


# Variables of `make job` itself. The gate must not get them: a test that starts `make` would
# get them too (seen in the P5-S5 run: MARK=routine reached a test of `make job`).
NOT_FOR_THE_GATE = ("KIND", "INPUT", "MARK", "MAKEFLAGS", "MAKELEVEL", "MFLAGS")


def router_gate(root: Path, environ: Mapping[str, str]) -> tuple[int, str]:
    """The full gate, the same one the Stop hook runs (check.sh --full)."""
    return hook_core.run_gate(root, {name: value for name, value in environ.items()
                                     if name not in NOT_FOR_THE_GATE})


def _checked(table: Routing, outcome: Outcome, root: Path, env: Mapping[str, str],
             gate: Gate) -> Outcome:
    """A local session that answered: too many files touched, or the gate's verdict. A session
    that changed nothing has nothing to check, as in the Stop hook."""
    limit = table.move_up["max_files"]
    if outcome.files_touched > limit:
        text = (f"The last attempt changed {outcome.files_touched} files; a job at this level "
                f"may change at most {limit}.")
        return replace(outcome, ok=False, error=text, failure=FILES_FAILURE, failure_output=text)
    if outcome.files_touched == 0:
        return outcome
    code, output = gate(root, env)
    if code == 0:
        return outcome
    steps = failed_steps(output)
    named = ", ".join(sorted(steps)) or "the gate"
    return replace(outcome, ok=False, error=f"the check failed after the session ({named})",
                   failure=LINT_FAILURE if "lint" in steps else CHECK_FAILURE,
                   failure_output=output.strip()[:FAILURE_LIMIT])


def job_prompt(job: Job) -> str:
    """The prompt a runner sends: the input file, and the last failure output when there is one."""
    prompt = read_input(job.input_path)
    if job.failure_output:
        prompt += f"\n\n{FAILURE_HEADER}\n\n{job.failure_output}"
    return prompt


def read_input(path: Path) -> str:
    """The prompt of a job: UTF-8 text of at most INPUT_LIMIT bytes."""
    try:
        with path.open("rb") as handle:
            raw = handle.read(INPUT_LIMIT + 1)
    except OSError as error:
        raise RoutingError(f"the input file cannot be read ({type(error).__name__})") from error
    if len(raw) > INPUT_LIMIT:
        raise RoutingError(f"the input file is larger than {INPUT_LIMIT // 1024} KB")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise RoutingError("the input file is not UTF-8 text") from error


ISSUE_OF_BRANCH = re.compile(r"([0-9]{1,9})-")     # a branch `<issue number>-<short name>`


def issue_number(task: str | None) -> str | None:
    """The issue a task names: the task when it is only a number (a `#` before it is allowed),
    or the leading number of `<issue number>-<short name>`. Used only for the label check."""
    text = (task or "").lstrip("#")
    if re.fullmatch(r"[0-9]{1,9}", text):
        return text
    found = ISSUE_OF_BRANCH.match(text)
    return found.group(1) if found else None


def issue_labels(task: str | None, gh: events.Gh) -> tuple[list[str] | None, str]:
    """The labels of the task's issue, read with `gh`, or None and why they cannot be known."""
    number = issue_number(task)
    if number is None:
        return None, "the task names no issue number"
    answer = gh(["issue", "view", number, "--json", "labels"])
    if answer is None:
        return None, "gh is not installed"
    if answer[0] != 0:
        return None, "gh could not read the issue"
    try:
        data = json.loads(answer[1])
    except ValueError:
        data = None
    found = data.get("labels") if isinstance(data, dict) else None
    if not isinstance(found, list):
        return None, "gh gave no list of labels"
    return [str(item.get("name")) for item in found if isinstance(item, dict)], ""


def _branch(root: Path) -> str | None:
    try:
        done = subprocess.run(["git", "branch", "--show-current"], cwd=root, capture_output=True,
                              text=True, check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() or None if done.returncode == 0 else None


def label_task(root: Path, given: str | None) -> tuple[str | None, str]:
    """The task whose issue label decides the mark, or None and why.

    The task is bound to the branch: when the branch names a task, that task is used, and a
    task given from outside (FACTORY_TASK_ID, a job's task) whose issue number differs from the
    branch's means no task. Only when the branch names none is the given task used, and then it
    is trusted. The issue number of `42-login` is 42 (`issue_number`)."""
    of_branch = events.task_of_branch(_branch(root), root)
    if of_branch is None:
        return given or None, ""
    if given and issue_number(given) != issue_number(of_branch):
        return None, "the task in the environment does not match the branch"
    return of_branch, ""


def decide_mark(mark: str | None, task: str | None, gh: events.Gh,
                no_task: str = "") -> tuple[str, str]:
    """The mark that counts, and one line for the person when it is not the one asked for.

    A model never sets this mark for its own task: `routine` counts only when a person put the
    `routine` label on the task's issue. `judgment` is always taken, and asks no one.
    """
    if mark not in (None, "", *MARKS):
        raise RoutingError(f"{str(mark)[:40]!r} is not a mark. Use routine or judgment, "
                           "or no mark (it counts as judgment unless the issue is labelled "
                           "routine).")
    if mark == "judgment":
        return "judgment", ""
    labels, why = (None, no_task) if no_task else issue_labels(task, gh)
    if labels is not None and "routine" in labels:
        return "routine", ""
    because = why or "the issue has no routine label"
    return "judgment", f"The job runs as judgment: {NOT_ROUTINE} ({because})."


def _real_gh(root: Path) -> events.Gh:
    import readiness  # here and not at the top: it is needed only when no stand-in is given
    return readiness.real_gh(root)


def run_job(job: Job, root: Path, environ: Mapping[str, str], runners: Mapping[str, Runner],
            table: Routing | None = None, settings: Settings | None = None,
            gh: events.Gh | None = None, decided: Route | None = None,
            gate: Gate | None = None, say: Callable[[str], None] | None = None) -> Outcome:
    """Choose the level by the fixed rules, run the job there, write one event per attempt,
    and take the next step (`next_step`) until the job is done.

    The mark is checked against the issue's label (`decide_mark`) unless the caller already
    did so and passes the route it `decided`. `gate`: the check after a local session (the
    full gate by default). `say`: gets one line for the person at each next step."""
    table = table or load(root / FILE)
    settings = settings or read_settings(root)
    env = events.with_ids(root, environ)
    if job.task:
        env["FACTORY_TASK_ID"] = job.task
    if decided is None:
        task, no_task = label_task(root, job.task or environ.get("FACTORY_TASK_ID"))
        mark, _ = decide_mark(job.mark, task, gh or _real_gh(root), no_task)
        decided = table.route(job.kind, mark, settings.open_weight)
    route = decided
    job = replace(job, mark=route.mark)
    env["FACTORY_ACTOR"] = events.actor(environ)
    level, fallback, attempt, here, carried = route.level, False, 1, 1, ""
    if (settings.runner(table.levels[level]) == "local" and not settings.open_weight
            and not table.no_fallback(settings) and not local_set_up(root)):
        fallback = True
        if say:
            say(NO_LOCAL)
    while True:
        planned = replace(_planned(job, table, settings, level, fallback),
                          failure_output=carried)
        runner = "frontier" if fallback else settings.runner(table.levels[level])
        if runner == "frontier":
            planned = replace(planned, cap_usd=run_cap(planned.cap_usd, root, environ))
        outcome = runners[runner](planned, root, env)
        if runner == "local" and outcome.ok:
            outcome = _checked(table, outcome, root, env, gate or router_gate)
        outcome = replace(outcome, level=level, fallback=fallback, model=planned.model)
        _write_event(root, env, route, planned, outcome, attempt, fallback)
        if runner == "local":
            # The work of a local role, for the report's local share. Its cost is 0.
            usage_prices.local_usage(root, planned.model, outcome.tokens.get("input"),
                                     outcome.tokens.get("output"), env)
        step = next_step(table, planned, outcome, here, fallback, settings.open_weight, settings)
        if step is None:
            if (say and runner == "local" and outcome.failure == NO_ANSWER_FAILURE
                    and table.no_fallback(settings) and not settings.open_weight):
                say(NO_FALLBACK_RAN)
            return outcome
        if say:
            say(step[2])
        here = here + 1 if step[0] == level and not step[1] else 1
        (level, fallback, _), attempt = step, attempt + 1
        carried = outcome.failure_output or carried


# --- the three runners --------------------------------------------------------------------------

def _adapter(folder: str, name: str) -> ModuleType:
    """A module of factory/ai-tools/<folder>/: the adapters are not in factory/scripts/."""
    path = str(FACTORY / "ai-tools" / folder)
    if path not in sys.path:
        sys.path.append(path)
    return importlib.import_module(name)


def _changed(root: Path) -> dict[str, str]:
    """Each changed or new file of the working tree, with a hash of its content ("" when it is
    gone). So a file already changed before a job still counts when the job changes it again."""
    try:
        done = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                              cwd=root, capture_output=True, text=True, check=False, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if done.returncode != 0:
        return {}
    found = {}
    for line in done.stdout.splitlines():
        name = line[3:].split(" -> ")[-1]
        try:
            found[name] = hashlib.sha256((root / name).read_bytes()).hexdigest()
        except OSError:
            found[name] = ""
    return found


def _touched(before: Mapping[str, str], after: Mapping[str, str]) -> int:
    """The files a job changed: new in the list, gone from it, or with other content."""
    return sum(1 for name in set(before) | set(after) if before.get(name) != after.get(name))


def _tokens(usage: object) -> dict[str, int]:
    if not isinstance(usage, dict):
        return {}
    found = {}
    for key, name in (("input_tokens", "input"), ("output_tokens", "output")):
        value = usage.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            found[name] = value
    return found


def _usage(output: str) -> object:
    """The `usage` of a tool's JSON output: the top level (Claude Code) or the `result` event
    of a list (Qwen Code)."""
    try:
        data = json.loads(output)
    except ValueError:
        return None
    if isinstance(data, dict):
        return data.get("usage")
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("type") == "result":
                return item.get("usage")
    return None


def _cost(output: str, alias: str) -> float | None:
    """US dollars of a frontier run: `total_cost_usd` of Claude Code's JSON (it includes the
    cache), else an estimate from the token counts (cache too) and the price list. None when
    neither is known: never a guess."""
    try:
        data = json.loads(output)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    given = data.get("total_cost_usd")
    if isinstance(given, (int, float)) and not isinstance(given, bool) and given >= 0:
        return float(given)
    counts = data.get("usage")
    if not isinstance(counts, dict):
        return None
    prices = usage_prices.prices(usage_prices.PRICES)
    price = next((value for name, value in prices.items() if f"-{alias}-" in name), None)
    return usage_prices.cost({
        "input_tokens": counts.get("input_tokens"), "output_tokens": counts.get("output_tokens"),
        "cache_write_tokens": counts.get("cache_creation_input_tokens", 0),
        "cache_read_tokens": counts.get("cache_read_input_tokens", 0)}, price)


def _last_line(text: str) -> str:
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return lines[-1][:300] if lines else ""


def _session(argv: list[str], root: Path, env: Mapping[str, str], limit: int,
             run: Callable[..., subprocess.CompletedProcess[str]], label: str,
             answer: Path | None = None
             ) -> tuple[subprocess.CompletedProcess[str] | None, str]:
    """Run one session. `answer`: a file for its standard output, read back into `stdout`.
    Qwen Code ends before a pipe takes more than 64 KB of its answer (seen in the P5-S5 run:
    the answer was cut at 65536 bytes), so its answer goes to a file."""
    try:
        if answer is None:
            return run(argv, cwd=root, env=dict(env), capture_output=True, text=True,
                       timeout=limit, check=False), ""
        with answer.open("w", encoding="utf-8") as handle:
            done = run(argv, cwd=root, env=dict(env), stdout=handle, stderr=subprocess.PIPE,
                       text=True, timeout=limit, check=False)
        if not isinstance(done.stdout, str):
            done.stdout = answer.read_text(encoding="utf-8", errors="replace")
        return done, ""
    except subprocess.TimeoutExpired:
        return None, f"{label} did not answer within {limit} seconds"
    except OSError as error:
        return None, f"{label} could not start ({type(error).__name__})"


def run_script(job: Job, root: Path, environ: Mapping[str, str],
               run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
               limit: int = SCRIPT_LIMIT) -> Outcome:
    """T0: the kind's program from the routing file, with the input file added. No AI."""
    start = time.monotonic()
    command = load(root / FILE).scripts.get(job.kind)
    if not command:
        return Outcome(False, f"the routing file names no program for {job.kind}", SCRIPT,
                       0.0, 0)
    before = _changed(root)
    done, error = _session([*command, str(job.input_path)], root, environ, limit, run,
                           "the program")
    seconds = time.monotonic() - start
    touched = _touched(before, _changed(root))
    if done is None:
        return Outcome(False, error, SCRIPT, seconds, touched, {"input": 0, "output": 0})
    ok = done.returncode == 0
    return Outcome(ok, "" if ok else _last_line(done.stderr or done.stdout), SCRIPT, seconds,
                   touched, {"input": 0, "output": 0}, done.stdout)


def _map_hint(job: Job, error: str, sent: str) -> str:
    """A local model that gave no answer to an effort word may not take that word (Review Focus
    1a: an on/off model answers 500 to `medium`). The line says where to map it. First, so a
    cut line keeps it. `sent` is the word after the role's map: thinking off (`off`) is the one
    word every model takes, so a model that did not answer it gets no such advice."""
    if not job.effort or sent in ("", "off"):
        return error
    setting = local_models.EFFORTS.get(job.model, "LOCAL_EFFORT_<ROLE>")
    return (f"it may not take the effort {job.effort}: map the word in {setting} of "
            f"{local_models.FILE}; {error}")


def run_local(job: Job, root: Path, environ: Mapping[str, str],
              run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
              limit: int = compat_core.TIME_LIMIT) -> Outcome:
    """T1 and T2, and T3 or T4 when its line names a local role: Qwen Code headless on the
    role's model, with the throwaway home folder and the short list of variables that
    `make compat TOOL=qwen-code` gives it."""
    start = time.monotonic()
    try:
        local = local_models.load(root)
        model = local.model(job.model)
    except local_models.LocalError as error:
        return Outcome(False, str(error), "", 0.0, 0)
    if not (root / ".qwen" / "settings.json").is_file():
        return Outcome(False, "the Qwen Code files of this machine are missing: run "
                       "make ai-tools-local first", "", 0.0, 0)
    qc = _adapter("qwen-code", "qc_compat")
    try:
        prompt = job_prompt(job)
    except RoutingError as error:
        return Outcome(False, str(error), "", 0.0, 0)
    sent = qc.sent_effort(local, job.model, job.effort) if job.effort else ""
    before = _changed(root)
    with tempfile.TemporaryDirectory(prefix="factory-job-") as folder:
        work = Path(folder)
        env = qc.environment(environ, work / "trace.jsonl", work)
        env.update({name: environ[name] for name in IDS if environ.get(name)})
        # Qwen Code headless waits about 60 seconds for a hook; the full gate takes minutes. So
        # the Stop hook skips it here, and run_job runs it after the session.
        env[hook_core.JOB_CHECKS] = hook_core.ROUTER_CHECKS
        (work / compat_core.HOME_FOLDER).mkdir(parents=True, exist_ok=True)
        if job.effort:
            # The effort goes in a per-run settings file in the throwaway home (P5-S10): the
            # project's .qwen/settings.json is not changed.
            path = work / compat_core.HOME_FOLDER / qc.EFFORT_FILE
            path.write_text(json.dumps(qc.effort_settings(local, job.model, job.effort)),
                            encoding="utf-8")
            env[qc.EFFORT_SETTINGS] = str(path)
        done, error = _session(qc.command(prompt, model), root, env, limit, run,
                               "the local model", work / "answer.json")
    seconds = time.monotonic() - start
    touched = _touched(before, _changed(root))
    if done is None:
        return Outcome(False, _map_hint(job, error, sent), "", seconds, touched,
                       failure=NO_ANSWER_FAILURE)
    found = qc.answers(done.stdout)
    roles = {local.model(role): role for role in ROLES}
    answered = next((roles[name] for name in found.models if name in roles),
                    OTHER if found.models else "")
    if not found.readable:
        error = "the answer was not in Qwen Code's format"
    elif found.error or done.returncode != 0:
        error = (found.error or _last_line(done.stderr)
                 or f"Qwen Code ended with {done.returncode}")
    tokens = _tokens(_usage(done.stdout))
    if error and not tokens.get("output"):
        # Qwen Code names the model it asked even when nothing answered (P5-S5: an address
        # where nothing listens gave the model's name and 0 tokens). Spec 05, rule 5: the event
        # names the model that really answered, so this one is `no answer`.
        answered = ""
        error = _map_hint(job, error, sent)
    return Outcome(not error, error, answered, seconds, touched, tokens,
                   found.text, failure=NO_ANSWER_FAILURE if error else "")


def frontier_command(prompt: str, alias: str, cap_usd: float,
                     allow: tuple[str, ...] = (), effort: str = "") -> list[str]:
    """`claude -p` on one alias, always with a spending cap. `allow`: tool rules, each its own
    argument after `--allowedTools` (a rule in a new folder's settings file is ignored: the
    folder is not trusted), so they come last. `effort`: Claude Code's `--effort`; empty gives
    no flag (Claude Code's own default)."""
    command = ["claude", "-p", prompt, "--model", alias, "--max-budget-usd", f"{cap_usd:.2f}",
               "--output-format", "json", "--permission-mode", "acceptEdits",
               "--no-session-persistence"]
    if effort:
        command += ["--effort", effort]
    return [*command, "--allowedTools", *allow] if allow else command


def run_frontier(job: Job, root: Path, environ: Mapping[str, str],
                 run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
                 limit: int = compat_core.TIME_LIMIT) -> Outcome:
    """T3 and T4 on an alias, and the fallback: Claude Code headless on the alias, stopped above
    the lower of the level's cap and RUN_MAX_USD."""
    if job.model not in ALIASES:
        raise RoutingError(f"a frontier job needs one of: {', '.join(ALIASES)}")
    if job.effort not in ("", *FRONTIER_EFFORTS):
        # Claude Code only warns about a word it does not know, runs at its default and bills
        # the run (P5-S10): the job stops here. The word is not shown.
        raise RoutingError("a frontier job's effort must be one of: "
                           + ", ".join(FRONTIER_EFFORTS) + ", or empty")
    cap = run_cap(job.cap_usd, root, environ)
    if not cap >= MIN_CAP:
        raise RoutingError(f"a frontier job needs a spending cap of {MIN_CAP} US dollars or more "
                           "(its level's cap and RUN_MAX_USD)")
    start = time.monotonic()
    cc = _adapter("claude-code", "cc_compat")
    try:
        prompt = job_prompt(job)
    except RoutingError as error:
        return Outcome(False, str(error), "", 0.0, 0)
    # Claude Code waits for a long hook, so its Stop hook runs the gate as in any session.
    env = {key: value for key, value in environ.items()
           if key not in ("FACTORY_GUARD_CONTROL", hook_core.JOB_CHECKS)}
    before = _changed(root)
    command = frontier_command(prompt, job.model, cap, job.allow, job.effort)
    done, error = _session(command, root, env, limit,
                           run, "the frontier model")
    seconds = time.monotonic() - start
    touched = _touched(before, _changed(root))
    if done is None:
        return Outcome(False, error, "", seconds, touched)
    found = cc.answers(done.stdout)
    names = [str(name).lower() for name in found.models]
    aliases = [alias for alias in ALIASES if any(alias in name for name in names)]
    answered = (job.model if job.model in aliases else
                aliases[0] if aliases else OTHER if names else "")
    if not found.readable:
        error = "the answer was not in Claude Code's format"
    elif found.error or done.returncode != 0:
        error = (found.error or _last_line(done.stderr)
                 or f"Claude Code ended with {done.returncode}")
    return Outcome(not error, error, answered, seconds, touched, _tokens(_usage(done.stdout)),
                   found.text, _cost(done.stdout, job.model))


RUNNERS_IN_USE: dict[str, Runner] = {"script": run_script, "local": run_local,
                                     "frontier": run_frontier}


# --- make routes and make job -------------------------------------------------------------------

def _runs_on(runner: str) -> str:
    return {"script": "no AI", "local": "local", "frontier": "frontier"}[runner]


def _how(level: Level, effort: str) -> str:
    if level.runner == "script":
        return ""
    words = f"effort {effort or DEFAULT_EFFORT}"
    if level.max_output_tokens:
        words += f", answers up to {level.max_output_tokens} tokens"
    return words


def routes(table: Routing, settings: Settings) -> str:
    """The table in force: kind, level, model or role, where it runs, cap per run."""
    rows = [("kind", "level", "model", "runs on", "cap", "")]
    for kind in table.kinds:
        route = table.route(kind, "routine", settings.open_weight)
        level = table.levels[route.level]
        model, cap = settings.target(level)
        note = "open-weight project: on the local model" if (
            kind in table.checkers and settings.open_weight) else _how(
                level, settings.effort(level))
        rows.append((kind, route.level, model, _runs_on(settings.runner(level)),
                     f"${cap:.2f}" if cap else "-", note))
    fallback_effort = settings.efforts.get(table.fallback_effort)
    if table.no_fallback(settings):
        rows.append(("fallback", "-", NO_FALLBACK, "-", "-",
                     "a local model that does not answer fails the attempt; no hosted run"))
    else:
        rows.append(("fallback", "-", settings.names[table.fallback_model], "frontier",
                     f"${settings.caps[table.fallback_cap]:.2f}",
                     f"effort {fallback_effort or DEFAULT_EFFORT}, when a local model does "
                     "not answer"))
    widths = [max(len(row[column]) for row in rows) for column in range(5)]
    body = "\n".join(("  ".join(cell.ljust(width) for cell, width in zip(row, widths,
                                                                        strict=False))
                      + "  " + row[5]).rstrip() for row in rows)
    t4 = settings.target(table.levels["T4"])[0]
    return (f"Routes in force, from {FILE} and the ROUTE_ lines of {CONFIG}.\n"
            "Each row is for a job whose issue a person labelled routine. Any other job counts "
            f"as judgment and runs at T4 ({t4}), except a program, which stays at T0.\n\n"
            + body.rstrip() + "\n")


class _OneLine(argparse.ArgumentParser):
    def error(self, message: str) -> None:   # type: ignore[override]
        print(f"job: {message.splitlines()[0]}", file=sys.stderr)
        raise SystemExit(2)


def _names(root: Path) -> dict[str, str]:
    try:
        return trial.local_names(local_models.load(root))
    except local_models.LocalError:
        return {}


def _describe(runner: str, model: str, cap: float, effort: str = "") -> str:
    if runner == "script":
        return "a program, no AI"
    how = f", effort {effort or DEFAULT_EFFORT}"
    if runner == "local":
        return f"the local model {model}{how}"
    return f"the frontier model {model}, stopped above ${cap:.2f}{how}"


def job_main(args: argparse.Namespace, root: Path, environ: Mapping[str, str],
             runners: Mapping[str, Runner], gh: events.Gh, gate: Gate | None = None) -> int:
    table, settings = load(root / FILE), read_settings(root)
    path = Path(args.input)
    if not path.is_absolute():
        path = Path.cwd() / path
    if not path.is_file():
        print(f"job: the input file cannot be read: {args.input[:200]}", file=sys.stderr)
        return 2
    try:
        read_input(path)
    except RoutingError as error:
        print(f"job: {error}. Give UTF-8 text of at most {INPUT_LIMIT // 1024} KB.",
              file=sys.stderr)
        return 2
    table.route(args.kind, "routine", settings.open_weight)    # an unknown kind stops here
    task, no_task = label_task(root, environ.get("FACTORY_TASK_ID"))
    mark, why = decide_mark(args.mark, task, gh, no_task)
    route = table.route(args.kind, mark, settings.open_weight)
    level = table.levels[route.level]
    model, cap = settings.target(level)
    runner = settings.runner(level)
    if runner == "frontier":
        cap = run_cap(cap, root, environ)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    ident = f"{stamp}-{args.kind}-{secrets.token_hex(3)}"
    print(f"job: {args.kind} ({route.mark}) runs at {route.level} on "
          f"{_describe(runner, model, cap, settings.effort(level))}.")
    if why and runner != "script":
        print(f"job: {why}")
    if route.note:
        print(f"job: {route.note}")
    env = {**environ}
    env.setdefault("FACTORY_RUN_ID", ident)
    outcome = run_job(Job(args.kind, path, route.mark, task), root, env, runners, table,
                      settings, decided=route, gate=gate,
                      say=lambda line: print(f"job: {trial.mask(line, _names(root))}.",
                                             flush=True))
    answer = f"{JOBS}/{ident}.txt"
    if outcome.text:
        (root / JOBS).mkdir(parents=True, exist_ok=True)
        (root / answer).write_text(outcome.text, encoding="utf-8")
    where = f"The answer is in {answer}." if outcome.text else "There is no answer text."
    if not outcome.ok:
        error = trial.mask(outcome.error, _names(root))[:300] or "no reason given"
        ran_on = _said(outcome.answered or outcome.model or model)
        print(f"job: failed at {outcome.level or route.level} ({ran_on}) after "
              f"{outcome.seconds:.1f} seconds: {error}. {where}", file=sys.stderr)
        return 1
    if outcome.fallback:
        print(f"job: {FELL_BACK if local_set_up(root) else NO_LOCAL_DONE}.")
    print(f"job: answered by {_said(outcome.answered)} in {outcome.seconds:.1f} seconds. "
          f"{where}")
    return 0


def main(argv: list[str] | None = None, root: Path = ROOT,
         environ: Mapping[str, str] | None = None,
         runners: Mapping[str, Runner] | None = None,
         gh: events.Gh | None = None, gate: Gate | None = None) -> int:
    import os  # here: the environment is read only when none is given
    parser = _OneLine(prog="routing.py", description="Which model does which job.")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_OneLine)
    sub.add_parser("routes", help="print the table in force")
    job = sub.add_parser("job", help="run one job at the level the rules choose")
    job.add_argument("--kind", required=True)
    job.add_argument("--input", required=True, help="the file that holds the job's prompt")
    job.add_argument("--mark", default=None,
                     help="judgment, or routine (counts only with the routine label on the issue)")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return int(stop.code) if isinstance(stop.code, int) else 2
    environ = os.environ if environ is None else environ
    try:
        if args.command == "routes":
            table = load(root / FILE)
            print(routes(table, read_settings(root)), end="")
            line = vendor_routes_line(table, root, environ)
            if line:
                print(f"\n{line}")
            return 0
        return job_main(args, root, environ, runners or RUNNERS_IN_USE, gh or _real_gh(root),
                        gate)
    except RoutingError as error:
        print(f"{args.command}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
