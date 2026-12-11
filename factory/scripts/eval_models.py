"""make eval-models: twenty small tasks, run three times on each model, one scorecard.

The tasks are in factory/evals/models/: four of each kind of job, five of them held out (never
used to tune prompts). Each is run in a throwaway folder; the task's own check.sh scores it
(exit 0: done). A writing task is scored by plain rules (rules.py), not by a judge model.

A run name is a model, or a model and an effort: `sonnet`, `sonnet@low`, `fast@off` (see
`split`). A plain name runs at the tool's own default effort. The scorecard holds, per run name
and kind of job: the success rate, the tasks that failed on every repeat, the median seconds and
an estimated cost. The three thresholds of spec 05, section 4, are applied against the baseline
(COMPARE_BASELINE, `sonnet` unless set), kind by kind:

    success rate at least 90% of the baseline's, and no task fails on all repeats, and the
    median time no more than twice the baseline's.

A kind that misses one moves up one level (the routing file does that; `routing.check` reads
this scorecard). Data rule: the report holds ids, kinds, roles, aliases, counts and times. Never
a task's text, an answer, or a model's private name: a model is named by its role (`coding`,
`fast`) or its alias (`sonnet`), with the effort it ran at.

A local model is run by Qwen Code and a frontier alias by Claude Code, through the runners of
routing.py, so a run is the same as a job of `make job`.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import yaml

import local_models
import routing
import trial
import usage

ROOT = Path(__file__).resolve().parents[2]
TASKS = ROOT / "factory" / "evals" / "models"
REPORT = ".factory/reports/models-scorecard.json"
KINDS = ("commit-message", "pr-summary", "unit-test", "single-file-fix", "small-feature")
BASELINE = "sonnet"                 # the frontier mid-tier model: the others are compared to it
REPEATS = 3
MAX_REPEATS = 10
DEFAULT_MODELS = ("coding", "fast", "sonnet")
CAP_USD = 0.5                       # the most one frontier run may spend
RATE_SHARE = (9, 10)                # success rate at least 9/10 of the baseline's
TIME_FACTOR = 2                     # median time at most twice the baseline's
CHECK_SECONDS = 120
OTHER = "another model"             # what the report says of a name that is no role or alias
MODELS = (*local_models.ROLES, *routing.ALIASES)
SETTINGS = ("COMPARE_MODELS", "COMPARE_REPEATS", "COMPARE_CAP_USD", "COMPARE_TOTAL_CAP_USD",
            "COMPARE_BASELINE")
RUN_NAMES = ("a run name is a model or model@effort; models: " + ", ".join(MODELS)
             + "; efforts: " + ", ".join(routing.EFFORTS) + " (off only for "
             + ", ".join(local_models.ROLES) + ")")
TOTAL_CAP_USD = 15.0              # the most the frontier runs of the whole comparison may spend
NOT_RUN = "not run (total cap)"
FRONTIER_ALLOW = ("Bash(python3:*)",)    # the tests, nothing more: a command-line rule
REASONS = ("", "set-up", "runner", "check")   # why a run did not pass: fixed words, no text
COST_NOTE = ("An estimate in US dollars. A frontier cell is Claude Code's own figure for each "
             "run, at API prices, which counts the cache; when a run gives none, the input and "
             "output tokens times the price list of the day shown (the cache not counted). It "
             "is not the bill. A local model has no price here.")
MISSED = {"success_rate": "success rate", "no_task_fails_all": "a task fails on all repeats",
          "median_time": "median time"}


class EvalError(Exception):
    """A task folder, a setting or a request that cannot be used. The text never holds a
    model's name or a setting's value: a private name typed by mistake is not shown again."""


@dataclass(frozen=True)
class Task:
    id: str
    kind: str
    instruction: str
    held_out: bool
    folder: Path                # holds task.yaml, start/ and check.sh


@dataclass(frozen=True)
class Attempt:
    """What one run gave. No text: only the result, the time and the counts."""
    passed: bool
    seconds: float
    input_tokens: int
    output_tokens: int
    answered: str               # the role or alias that answered, or empty
    cost_usd: float | None = None   # a frontier run: the real cost when known
    reason: str = ""            # not passed: `set-up`, `runner` or `check`; else empty


@dataclass(frozen=True)
class Row:
    """One run of one task on one model. A row has no field that can hold text: `model` is a
    run name that `split` accepts (the report keeps it only through `label`)."""
    model: str
    task: str
    kind: str
    held_out: bool
    repeat: int
    passed: bool
    seconds: float
    input_tokens: int
    output_tokens: int
    answered: str
    cost_usd: float | None = None
    ran: bool = True            # False: not started, the total cap would have been passed
    reason: str = ""            # one of REASONS, never free text

    def __post_init__(self) -> None:
        if self.reason not in REASONS:
            raise ValueError("a row's reason is one of: " + ", ".join(map(repr, REASONS)))


Attempter = Callable[[str, Task], Attempt]


def split(name: str) -> tuple[str, str]:
    """A run name -> (model, effort); the effort is empty for a plain name (the tool's own
    default). The model is a role or an alias, the effort a word of routing.EFFORTS, and `off`
    only for a role (Claude Code has no off). Anything else is refused; the name is not shown."""
    model, at, effort = name.partition("@") if isinstance(name, str) else ("", "", "")
    allowed = routing.EFFORTS if model in local_models.ROLES else routing.FRONTIER_EFFORTS
    if model not in MODELS or (at and effort not in allowed):
        raise EvalError(RUN_NAMES)
    return model, effort


def label(model: object) -> str:
    """What the report may say of a run: its name when `split` accepts it, else `another
    model`."""
    try:
        split(model)                                # type: ignore[arg-type]
    except EvalError:
        return OTHER
    return str(model)


def _model(name: str) -> str:
    """The model of a run name; a name `split` refuses is left as it is (`another model`)."""
    try:
        return split(name)[0]
    except EvalError:
        return name


# --- the tasks ----------------------------------------------------------------------------------

def load_tasks(folder: Path = TASKS) -> list[Task]:
    """Every task of the folder. The trial's checks apply: a task whose check passes on its
    starting files is refused. Also: `held_out` is true or false, the kind is known, and an id
    is used once."""
    found = []
    for task in trial.load_tasks(folder):
        data = yaml.safe_load((task.folder / "task.yaml").read_text(encoding="utf-8"))
        if not isinstance(data.get("held_out"), bool):
            raise EvalError(f"{task.folder.name}: held_out must be true or false")
        if task.kind not in KINDS:
            raise EvalError(f"{task.folder.name}: the kind is not one of: {', '.join(KINDS)}")
        if any(task.id == other.id for other in found):
            raise EvalError(f"{task.folder.name}: the id {task.id} is used twice")
        found.append(Task(task.id, task.kind, task.instruction, data["held_out"], task.folder))
    return found


def prompt(task: Task) -> str:
    return (f"{task.instruction}\n\nThe files of this task are in the current folder. Work "
            "only there. The tests, if there are any, run with: python3 -m unittest")


# --- one run ------------------------------------------------------------------------------------

def _cap(environ: Mapping[str, str], name: str = "COMPARE_CAP_USD",
         default: float = CAP_USD) -> float:
    raw = environ.get(name, "")
    if not raw:
        return default
    try:
        cap = float(raw)
    except ValueError:
        cap = math.nan
    if not routing.MIN_CAP <= cap < math.inf:
        raise EvalError(f"{name} must be a number of US dollars, {routing.MIN_CAP} or more")
    return cap


def _prepare(root: Path, work: Path, local: bool) -> None:
    """The folder a model works in: the task's files in a small git repository (the runners
    count the files a job touches with git). A local run also gets the local settings the Qwen
    Code runner reads; a frontier run never gets them (they name the owner's servers) but may
    run python3, as the local models can, to run the tests (a command-line rule, FRONTIER_ALLOW:
    a settings file in a new folder is ignored, the folder is not trusted)."""
    for name in (".qwen", ".factory/local.env") if local else ():
        source = root / name
        if source.is_dir():
            shutil.copytree(source, work / name)
        elif source.is_file():
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, work / name)
    try:
        for args in (("init", "-q"), ("add", "-A"),
                     ("-c", "user.name=eval", "-c", "user.email=eval", "commit", "-q", "-m",
                      "start")):
            subprocess.run(["git", "-C", str(work), *args], check=True, capture_output=True,
                           timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        raise EvalError(f"set-up failed: {type(error).__name__}") from error


def _score(check: Path, work: Path) -> bool:
    try:
        done = subprocess.run(["sh", str(check)], cwd=work, capture_output=True, text=True,
                              timeout=CHECK_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def real_attempt(root: Path, environ: Mapping[str, str],
                 runners: Mapping[str, routing.Runner] | None = None) -> Attempter:
    """Runs one task on one model in a throwaway folder and scores it with the task's check.
    `runners`: `local` and `frontier`, as in routing.py (stand-ins in tests)."""
    use = runners or {"local": routing.run_local, "frontier": routing.run_frontier}
    cap = routing.run_cap(_cap(environ), root, environ)     # never above RUN_MAX_USD

    def attempt(name: str, task: Task) -> Attempt:
        model, effort = split(name)
        local = model in local_models.ROLES
        with tempfile.TemporaryDirectory(prefix="factory-eval-") as tmp:
            work = Path(tmp) / "work"
            try:
                shutil.copytree(task.folder / "start", work)
                _prepare(root, work, local)
            except (EvalError, OSError):
                return Attempt(False, 0.0, 0, 0, "", None, "set-up")
            ask = Path(tmp) / "prompt.txt"
            ask.write_text(prompt(task), encoding="utf-8")
            job = routing.Job(kind="eval", input_path=ask, mark=None, task=None,
                              level="", model=model, cap_usd=0.0 if local else cap,
                              effort=effort, allow=() if local else FRONTIER_ALLOW)
            began = time.monotonic()
            try:
                outcome = use["local" if local else "frontier"](job, work, dict(environ))
            except (routing.RoutingError, OSError, subprocess.SubprocessError):
                # The real time it took counts in the median, like any failed run.
                return Attempt(False, round(time.monotonic() - began, 1), 0, 0, "", None,
                               "runner")
            answer = work / "answer.txt"
            if not answer.exists() and outcome.text.strip():
                answer.write_text(outcome.text, encoding="utf-8")
            passed = outcome.ok and _score(task.folder / "check.sh", work)
        reason = "" if passed else "check" if outcome.ok else "runner"
        return Attempt(passed, round(outcome.seconds, 1), outcome.tokens.get("input", 0),
                       outcome.tokens.get("output", 0), outcome.answered, outcome.cost_usd,
                       reason)

    return attempt


def worst_case(models: Sequence[str], tasks: int, repeats: int, run_cap: float) -> float:
    """The most the frontier runs can cost: every one of them up to its cap. Each frontier
    pair (`sonnet@low`, `sonnet@high`) counts as a model of its own."""
    return sum(_model(name) in routing.ALIASES for name in models) * tasks * repeats * run_cap


def run(models: Sequence[str], tasks: Sequence[Task], repeats: int = REPEATS,
        attempt: Attempter | None = None,
        progress: Callable[[Row], None] | None = None, *, run_cap: float = CAP_USD,
        total_cap: float | None = None) -> list[Row]:
    """Every run name on every task, `repeats` times. No text is kept: see Row. A frontier run is
    not started when the spending so far plus one run's cap would pass `total_cap`; its row says
    so (`ran` is False). A run whose cost is not known counts as a whole cap."""
    attempt = attempt or real_attempt(ROOT, os.environ)
    spent = 0.0
    rows = []
    for model in models:
        frontier = _model(model) in routing.ALIASES
        for task in tasks:
            for repeat in range(1, repeats + 1):
                if frontier and total_cap is not None and spent + run_cap > total_cap:
                    row = Row(model, task.id, task.kind, task.held_out, repeat, False, 0.0, 0,
                              0, "", None, False)
                else:
                    done = attempt(model, task)
                    if frontier:
                        spent += run_cap if done.cost_usd is None else done.cost_usd
                    row = Row(model, task.id, task.kind, task.held_out, repeat, done.passed,
                              done.seconds, done.input_tokens, done.output_tokens,
                              label(done.answered) if done.answered else "", done.cost_usd,
                              reason=done.reason)
                rows.append(row)
                if progress:
                    progress(row)
    return rows


# --- the scorecard ------------------------------------------------------------------------------

def _price(model: str, prices: Mapping[str, Mapping[str, float]]) -> Mapping[str, float] | None:
    return next((price for name, price in prices.items() if f"-{model}-" in name), None)


def _cost(name: str, rows: Sequence[Row],
          prices: Mapping[str, Mapping[str, float]]) -> float | None:
    model = _model(name)                # a pair is priced as its model
    if model in routing.ALIASES and rows and all(row.cost_usd is not None for row in rows):
        return round(sum(row.cost_usd or 0.0 for row in rows), 4)
    price = _price(model, prices) if model in routing.ALIASES else None
    counts = {"input_tokens": sum(row.input_tokens for row in rows),
              "output_tokens": sum(row.output_tokens for row in rows),
              "cache_write_tokens": 0, "cache_read_tokens": 0}
    return usage.cost(counts, price)


def _cell(model: str, rows: Sequence[Row], prices: Mapping[str, Mapping[str, float]]) -> dict:
    passed = sum(row.passed for row in rows)
    by_task: dict[str, list[bool]] = {}
    for row in rows:
        by_task.setdefault(row.task, []).append(row.passed)
    return {"runs": len(rows), "passed": passed,
            "success_rate": round(passed / len(rows), 4),
            "tasks_failing_all": sorted(t for t, results in by_task.items() if not any(results)),
            "median_seconds": round(statistics.median(row.seconds for row in rows), 2),
            "cost_usd": _cost(model, rows, prices)}


def _thresholds(cell: Mapping, base: Mapping | None) -> dict:
    if base is None:
        return {"keeps_kind": None, "missed": [],
                "note": "no runs of the baseline model for this kind"}
    rate = Fraction(cell["passed"], cell["runs"]) >= Fraction(*RATE_SHARE) * Fraction(
        base["passed"], base["runs"])
    checks = {"success_rate": rate,
              "no_task_fails_all": not cell["tasks_failing_all"],
              "median_time": cell["median_seconds"] <= TIME_FACTOR * base["median_seconds"]}
    missed = [text for name, text in MISSED.items() if not checks[name]]
    return {**checks, "keeps_kind": not missed, "missed": missed}


def scorecard(rows: Sequence[Row], baseline: str = BASELINE,
              prices: Mapping[str, Mapping[str, float]] | None = None,
              price_day: str | None = None) -> dict:
    """The report. Runs are named by `label` (`sonnet`, `sonnet@low`); `baseline` is the run
    name the others are compared to. A row's task text and answer do not exist."""
    prices = prices or {}
    everything = [Row(**{**row.__dict__, "model": label(row.model)}) for row in rows]
    models = list(dict.fromkeys(row.model for row in everything))
    not_run = {m: sum(not r.ran for r in everything if r.model == m) for m in models}
    not_run = {m: n for m, n in not_run.items() if n}
    named = [r for r in everything if r.ran]
    kinds = [k for k in KINDS if any(r.kind == k for r in named)] + sorted(
        {r.kind for r in named} - set(KINDS))
    card_kinds: dict[str, dict] = {}
    for kind in kinds:
        cells = {m: _cell(m, [r for r in named if r.kind == kind and r.model == m], prices)
                 for m in models if any(r.kind == kind and r.model == m for r in named)}
        for model, cell in cells.items():
            cell["thresholds"] = ({"baseline": True} if model == baseline
                                  else _thresholds(cell, cells.get(baseline)))
        card_kinds[kind] = {"tasks": len({r.task for r in named if r.kind == kind}),
                            "models": cells}
    held = [r for r in named if r.held_out]
    reasons = {m: {"runs": sum(r.model == m for r in named),
                   **{w: sum(r.model == m and r.reason == w for r in named)
                      for w in REASONS[1:]}} for m in models}
    return {
        "baseline": label(baseline),
        "complete": not not_run,
        "not_run": not_run,
        "models": models,
        "repeats": max((r.repeat for r in everything), default=0),
        "tasks": {"count": len({r.task for r in named}),
                  "per_kind": {k: v["tasks"] for k, v in card_kinds.items()}},
        "held_out": {
            "count": len({r.task for r in held}),
            "tasks": sorted({r.task for r in held}),
            "success_rate": {m: round(sum(r.passed for r in held if r.model == m)
                                      / sum(r.model == m for r in held), 4)
                             for m in models if any(r.model == m for r in held)}},
        "kinds": card_kinds,
        "reasons": reasons,
        "cost": {"estimate": True, "note": COST_NOTE, "prices_read_on": price_day},
    }


def table(card: Mapping) -> str:
    """The scorecard as text, one line per kind and run (role or alias, and its effort)."""
    lines = [f"Model comparison; the baseline is {card['baseline']}. Costs are estimates "
             "(not the bill; local models have none). A name without @effort ran at the "
             "tool's default effort.",
             f"{'kind':16} {'model':14} {'success':>8} {'fail-all':>9} {'median s':>9} "
             f"{'est. cost':>10}  keeps the kind"]
    for kind, entry in card["kinds"].items():
        for model, cell in entry["models"].items():
            rule = cell["thresholds"]
            keeps = ("baseline" if rule.get("baseline") else "no baseline" if
                     rule["keeps_kind"] is None else "yes" if rule["keeps_kind"] else
                     "no: " + "; ".join(rule["missed"]))
            cost = "-" if cell["cost_usd"] is None else f"${cell['cost_usd']:.2f}"
            lines.append(f"{kind:16} {model:14} {cell['success_rate']:>8.0%} "
                         f"{len(cell['tasks_failing_all']):>9} {cell['median_seconds']:>9.1f} "
                         f"{cost:>10}  {keeps}")
    if not card["complete"]:
        lines.append("INCOMPLETE: " + ", ".join(f"{m}: {n} runs {NOT_RUN}"
                                                 for m, n in card["not_run"].items()))
    for model, count in card.get("reasons", {}).items():
        if count["runs"] and count["set-up"] + count["runner"] == count["runs"]:
            lines.append(f"{model}: every run failed before the check; look at the set-up "
                         "(for a local role: make ai-tools-local).")
    held = card["held_out"]
    if held["count"]:
        rates = ", ".join(f"{m} {rate:.0%}" for m, rate in held["success_rate"].items())
        lines.append(f"Tasks held out ({held['count']}): {', '.join(held['tasks'])}. "
                     f"Success there: {rates}.")
    return "\n".join(lines)


def _not_passed(row: Row) -> str:
    return f"not passed ({row.reason})" if row.reason else "not passed"


# --- make eval-models ---------------------------------------------------------------------------

class _OneLine(argparse.ArgumentParser):
    def error(self, message: str) -> None:       # type: ignore[override]
        raise EvalError(message.splitlines()[0])


def _config(root: Path) -> dict[str, str]:
    try:
        lines = routing._config_lines(root)
    except routing.RoutingError:
        return {}
    return {name: value for name, (_, value) in lines.items() if name in SETTINGS}


def parse_models(raw: str) -> list[str]:
    """The run names, in order; a name given twice runs once."""
    names = [name.strip() for name in raw.split(",")]
    if not raw.strip() or any(not name for name in names):
        raise EvalError("--models is a list of run names, like coding,fast@off,sonnet@low")
    for name in names:
        split(name)
    return list(dict.fromkeys(names))


def baseline_of(settings: Mapping[str, str], models: Sequence[str]) -> str:
    """COMPARE_BASELINE (default `sonnet`): one of the run names. Only a run of local models
    alone may leave the default out (as before 5c: the scorecard then gives no verdicts); a run
    with a frontier model and no baseline would spend money for no verdict, so it is refused,
    as is any other baseline not among the run names. The value is not shown."""
    baseline = settings.get("COMPARE_BASELINE") or BASELINE
    frontier = any(_model(name) in routing.ALIASES for name in models)
    if baseline not in models and (frontier or baseline != BASELINE):
        raise EvalError("COMPARE_BASELINE must be one of the run names of the comparison "
                        "(--models or COMPARE_MODELS)")
    return baseline


def parse_repeats(raw: str) -> int:
    if not raw.strip().isdigit() or not 1 <= int(raw) <= MAX_REPEATS:
        raise EvalError(f"--repeats is a whole number from 1 to {MAX_REPEATS}")
    return int(raw)


def main(argv: Sequence[str] | None = None, root: Path = ROOT,
         environ: Mapping[str, str] | None = None, attempt: Attempter | None = None,
         tasks: Path | None = None) -> int:
    environ = os.environ if environ is None else environ
    try:
        parser = _OneLine(prog="eval_models", add_help=False)
        parser.add_argument("--models")
        parser.add_argument("--repeats")
        args = parser.parse_args(list(argv or []))
        settings = {**_config(root), **{k: v for k, v in environ.items() if v}}
        models = parse_models(args.models or settings.get("MODELS") or settings.get(
            "COMPARE_MODELS") or ",".join(DEFAULT_MODELS))
        repeats = parse_repeats(args.repeats or settings.get("REPEATS") or settings.get(
            "COMPARE_REPEATS") or str(REPEATS))
        baseline = baseline_of(settings, models)        # before any run starts
        cap = routing.run_cap(_cap(settings), root, environ)    # never above RUN_MAX_USD
        total_cap = _cap(settings, "COMPARE_TOTAL_CAP_USD", TOTAL_CAP_USD)
        found = load_tasks(tasks or root / "factory" / "evals" / "models")
        run_with = attempt or real_attempt(root, {**settings, "COMPARE_CAP_USD": str(cap)})
        total = len(models) * len(found) * repeats
        worst = worst_case(models, len(found), repeats, cap)
        print(f"{len(models)} models, {len(found)} tasks, {repeats} repeats: {total} runs. "
              f"A frontier run stops above ${cap:.2f}; worst case ${worst:.2f} for the frontier "
              f"runs, and none starts when the total could pass ${total_cap:.2f}.", flush=True)
        rows = run(models, found, repeats, run_with, lambda row: print(
            f"{row.model} {row.task} #{row.repeat}: "
            f"{NOT_RUN if not row.ran else 'passed' if row.passed else _not_passed(row)}",
            flush=True), run_cap=cap, total_cap=total_cap)
        card = scorecard(rows, baseline, usage.prices(usage.PRICES), usage.read_on(usage.PRICES))
        out = root / REPORT
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(card, indent=2) + "\n", encoding="utf-8")
        print(table(card))
        print(f"Stored: {REPORT}")
        return 0
    except (EvalError, trial.TrialError) as error:
        print(f"eval-models: {str(error).splitlines()[0]}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
