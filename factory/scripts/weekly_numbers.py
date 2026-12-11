"""The figures of the weekly report. Pure: lines in, figures out. See docs/guides/events.md.

The file is not called numbers.py: that name is a module of Python's own library.

A figure that cannot be worked out is NO_DATA (it needs a later phase) or NOT_MEASURED (the
data is missing), with the reason. Never 0. The report holds numbers, IDs and labels only.
"""
from __future__ import annotations

import json
import math
import re
import statistics
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml

import events
import logs_archive
import progress_check

NO_DATA = "no data yet"
NOT_MEASURED = "not measured"
NOT_RECORDED = "not recorded"
NOT_ENTERED = "not entered"         # a figure a person types in, and has not
GROUPS = ("Delivery", "Reliability", "Initiatives", "Vigilance", "Efficiency")
# name, value, and the unit or the reason
Figure = tuple[str, float | int | str | None, str]
Line = Mapping[str, object]
WARN_FACTOR = 1.5
STEP_ID = re.compile(r"P[0-9]+-[A-Za-z0-9][A-Za-z0-9._-]*")
# `## 2026-10-15 · P6-S2` and `## 2026-10-15 · P6-S2 · Some title`
DATED = re.compile(r"^##\s+([0-9]{4}-[0-9]{2}-[0-9]{2})\s+·\s+(" + STEP_ID.pattern
                   + r")(?:\s+·.*)?\s*$")
# One file per step, `progress/steps/<STEP>.md` (issue #120); its first line may be a DATED
# heading. The name is a step ID exactly, as the progress check reads it.
STEPS_DIR = "progress/steps"
STEP_FILE = re.compile(r"(P[0-9]+-S[0-9]+[a-z]?)\.md")
# The runs that count as a gate run. `edit` is the lint of one file; it is counted apart.
FULL_MODES = ("full", "commit")
AUDIT_WORDS = ("pass", "fail", "skipped")
MODEL = re.compile(r"[A-Za-z0-9_.:/@\-\[\]+]{1,100}")
HOURS = 3600.0
LOCAL_ROLES = ("coding", "fast")    # the `model` of a local model's line (local_models.ROLES)
LOCAL_PRICES = "local"              # its `prices_of`: no API price, cost 0


# --- weeks and reading

def week_bounds(week: str) -> tuple[datetime, datetime]:
    """Monday 00:00 UTC of an ISO week, and the Monday after it. ValueError for a bad week."""
    if not re.fullmatch(r"[0-9]{4}-W[0-9]{2}", week):
        raise ValueError(f"{week[:20]!r} is not a week like 2026-W42")
    start = datetime.fromisocalendar(int(week[:4]), int(week[6:]), 1).replace(tzinfo=UTC)
    return start, start + timedelta(days=7)


def week_of(moment: datetime) -> str:
    year, number, _ = moment.isocalendar()
    return f"{year}-W{number:02d}"


def last_full_week(now: datetime) -> str:
    return week_of(now.astimezone(UTC) - timedelta(days=7))


def setting(root: Path, environ: Mapping[str, str], name: str) -> str:
    """The mapping given wins (never the process environment), then .factory/config.env. Empty
    when neither has it, or when the file cannot be read."""
    if environ.get(name):
        return environ[name]
    try:
        text = (root / ".factory" / "config.env").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == name and value.strip():
            return value.strip().strip("\"'")
    return ""


def billing(root: Path, environ: Mapping[str, str]) -> tuple[str, str | None]:
    """`subscription` or `api`, and one line when the setting is something else (then `api`).
    Empty means `api`."""
    value = setting(root, environ, "BILLING")
    if value in ("", "api", "subscription"):
        return value or "api", None
    return "api", (f"BILLING is {value[:30]!r}, not subscription or api; the report uses api "
                   "wording.")


def load(root: Path, environ: Mapping[str, str]) -> list[dict[str, object]]:
    """The local log and every archive week, each line once (the key is the JSON of the
    cleaned line), in time order. A folder or a file that cannot be read counts as empty."""
    sources: list[list[dict[str, object]]] = []
    local, _ = events.read_events(root / ".factory" / "log" / "events.jsonl")
    sources.append(local)
    name = setting(root, environ, "LOG_ARCHIVE_DIR")
    if name:
        folder = Path(name) if Path(name).is_absolute() else root / name
        try:
            weeks = sorted(folder.iterdir()) if folder.is_dir() else []
        except OSError:
            weeks = []
        for week in weeks:
            if week.is_symlink() or not week.is_dir() or not logs_archive.WEEK.fullmatch(week.name):
                continue
            try:
                files = sorted(week.glob("*.jsonl"))
            except OSError:
                continue
            for path in files:
                if logs_archive.SOURCE.fullmatch(path.stem) and not path.is_symlink():
                    sources.append(events.read_events(path)[0])
    seen: set[str] = set()
    found: list[dict[str, object]] = []
    for lines in sources:
        for line in lines:
            cleaned = logs_archive.clean(line)
            if cleaned is None:
                continue
            key = json.dumps(cleaned, sort_keys=True)
            if key not in seen:
                seen.add(key)
                found.append(cleaned)
    found.sort(key=lambda item: str(item.get("ts", "")))
    return found


def _time(text: object) -> datetime | None:
    if not isinstance(text, str):
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _data(line: Line) -> Mapping[str, object]:
    data = line.get("data")
    return data if isinstance(data, Mapping) else {}


def _num(value: object) -> float | None:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
                        or not math.isfinite(value)):
        return None
    return float(value)


def _task(line: Line) -> str | None:
    task = line.get("task_id")
    return task if isinstance(task, str) and task else None


def _of(lines: Sequence[Line], kind: str) -> list[Line]:
    return [line for line in lines if line.get("event") == kind]


def _in(moment: datetime | None, week: str) -> bool:
    start, end = week_bounds(week)
    return moment is not None and start <= moment < end


def _pr_lines(lines: Sequence[Line], kind: str) -> dict[object, tuple[datetime, Line]]:
    """One line per pull request: the first of the kind, in time by `at` (else `ts`)."""
    found: dict[object, tuple[datetime, Line]] = {}
    for line in _of(lines, kind):
        number = _data(line).get("pr")
        when = _time(_data(line).get("at")) or _time(line.get("ts"))
        if number is None or when is None or (number in found and found[number][0] <= when):
            continue
        found[number] = (when, line)
    return found


def _median(values: Sequence[float]) -> float:
    return statistics.median(values)


def _empty(name: str, kind: str, reason: str) -> Figure:
    return (name, kind, reason)


# --- the groups

def _delivery(lines: Sequence[Line], week: str) -> tuple[list[Figure], list[str]]:
    all_merged = _pr_lines(lines, "pr_merged")
    merged = {n: v for n, v in all_merged.items() if _in(v[0], week)}
    last: dict[str, datetime] = {}          # per task: the time of its last merge in the week
    for when, line in merged.values():
        task = _task(line)
        if task and (task not in last or when > last[task]):
            last[task] = when
    tasks = sorted(last)
    no_task = len(merged) - sum(1 for _, line in merged.values() if _task(line))
    out: list[Figure] = []
    if not merged:
        why = f"no pull request was merged in {week}"
        out.append(_empty("Tasks finished", NO_DATA, why))
        out.append(_empty("Time per task", NO_DATA, why))
    elif not tasks:
        out.append(_empty("Tasks finished", NOT_MEASURED,
                          f"{no_task} merged pull requests have no task"))
        out.append(_empty("Time per task", NOT_MEASURED, "no merged pull request has a task"))
    else:
        out.append(("Tasks finished", len(tasks), "tasks" + (
            f" ({no_task} merged pull request{'s' if no_task > 1 else ''} with no task "
            "not counted)" if no_task else "")))
        first: dict[str, datetime] = {}
        for line in _of(lines, "run_started"):
            task, when = _task(line), _time(line.get("ts"))
            if task and when and (task not in first or when < first[task]):
                first[task] = when
        spans = []
        skipped = 0
        for task, end in last.items():
            if task not in first:
                continue
            span = (end - first[task]).total_seconds() / HOURS
            if span < 0:
                skipped += 1
            else:
                spans.append(span)
        if spans:
            out.append(("Time per task", round(_median(spans), 1),
                        f"hours, median of {len(spans)} task{'s' if len(spans) > 1 else ''}"
                        + (f", {skipped} skipped: merged before its first run" if skipped
                           else "")))
        else:
            out.append(_empty("Time per task", NOT_MEASURED,
                              "no run was recorded for the finished tasks"
                              + (f" ({skipped} merged before its first run)" if skipped
                                 else "")))
    out.append(_empty("Kickoff to deploy", NO_DATA,
                      "deployed events start in Phase 6"))
    opened = _pr_lines(lines, "pr_opened")
    waits = [(r[0] - opened[n][0]).total_seconds() / HOURS
             for n, r in _pr_lines(lines, "pr_first_review").items()
             if n in opened and _in(r[0], week)]
    if waits:
        out.append(("Waiting for first review", round(_median(waits), 1),
                    f"hours, median of {len(waits)} pull requests"))
    else:
        out.append(_empty("Waiting for first review", NO_DATA,
                          f"no first review in {week}"))
    mine = [n for n, (when, line) in opened.items()
            if _in(when, week) and _data(line).get("by_agent") is True]
    if mine:
        done = sum(1 for n in mine if n in all_merged)
        out.append(("Agent pull requests merged", round(100 * done / len(mine), 1),
                    f"% ({done} of {len(mine)} opened in the week by an agent)"))
    else:
        out.append(_empty("Agent pull requests merged", NO_DATA,
                          f"no agent pull request was opened in {week}"))
    return out, tasks


def _reliability(lines: Sequence[Line], week: str) -> list[Figure]:
    name = "Reverts and incidents per merged change"
    merged = _pr_lines(lines, "pr_merged")
    this_week = sum(1 for when, _ in merged.values() if _in(when, week))
    bad = [line for kind in ("reverted", "incident_linked") for line in _of(lines, kind)
           if _in(_time(line.get("ts")), week)]
    out: list[Figure]
    if not any(_of(lines, kind) for kind in ("reverted", "incident_linked")):
        out = [_empty(name, NO_DATA, "first data from Phase 6: no revert or incident line yet")]
    elif not this_week:
        out = [_empty(name, NOT_MEASURED, f"no pull request was merged in {week}")]
    else:
        out = [(name, round(len(bad) / this_week, 2),
                f"per merged change ({len(bad)} recorded, {this_week} merged)")]
    seen: set[object] = set()
    for line in bad:
        number = _data(line).get("pr")
        if number in seen or number not in merged:
            continue
        seen.add(number)
        own = week_of(merged[number][0])
        if own != week:
            out.append((f"Late incident, pull request {number}", f"merged in {own}",
                        f"counted in {week}; the file of {own} is not changed"))
    return out


def _roadmap_steps(roadmap: Path | None) -> tuple[dict[str, datetime | None] | None, bool]:
    """Step ID to its date (None: no date) from the roadmap file, or None when unreadable;
    and whether the file holds a dated heading at all."""
    try:
        text = roadmap.read_text(encoding="utf-8") if roadmap else None
    except (OSError, UnicodeDecodeError):
        text = None
    if text is None:
        return None, False
    found: dict[str, datetime | None] = {}
    any_dated = False
    for raw in text.splitlines():
        dated = DATED.match(raw)
        if dated:
            any_dated = True
            found[dated.group(2)] = _time(dated.group(1)) or found.get(dated.group(2))
        elif STEP_ID.fullmatch(raw.strip()):
            found.setdefault(raw.strip(), None)
    return found, any_dated


def _file_steps(steps: Path | None) -> dict[str, datetime | None]:
    """Step ID to its date from `progress/steps/<STEP>.md`: the date of a DATED first line for
    that step, else None."""
    found: dict[str, datetime | None] = {}
    if steps is None or not steps.is_dir():
        return found
    for path in steps.iterdir():
        name = STEP_FILE.fullmatch(path.name)
        if not name or not path.is_file():
            continue
        try:
            first = (path.read_text(encoding="utf-8").splitlines() or [""])[0]
        except (OSError, UnicodeDecodeError):
            first = ""
        dated = DATED.match(first)
        found[name.group(1)] = (_time(dated.group(1))
                                if dated and dated.group(2) == name.group(1) else None)
    return found


def _initiatives(roadmap: Path | None, week: str, steps: Path | None = None) -> list[Figure]:
    """Steps per phase from the roadmap file and the step files. A step in both places counts
    once, with the date of either."""
    name = "Steps recorded"
    listed, dated = _roadmap_steps(roadmap)
    files = _file_steps(steps)
    if listed is None and not files:
        return [_empty(name, NOT_MEASURED, "the roadmap file is not set or cannot be read, "
                       "and there is no step file")]
    known = dict(listed or {})
    for step, when in files.items():
        known[step] = when or known.get(step)
    dated = dated or any(when is not None for when in files.values())
    total: dict[str, set[str]] = {}
    mine: dict[str, set[str]] = {}
    for step, when in known.items():
        phase = step.split("-")[0][1:]
        total.setdefault(phase, set()).add(step)
        if _in(when, week):
            mine.setdefault(phase, set()).add(step)
    if not total:
        return [_empty(name, NOT_MEASURED, "the roadmap file holds no step ID")]
    return [(f"Steps recorded, phase {phase}",
             len(mine.get(phase, ())) if dated else len(total[phase]),
             f"steps this week (total {len(total[phase])})" if dated else "steps in total")
            for phase in sorted(total, key=int)]


def _merged_initiatives(lines: Sequence[Line], week: str) -> list[Figure]:
    """A project keeps no step files (STEP_RECORD off, issue #333): the pull requests merged,
    by their merge dates (the `pr_merged` lines of the log, from `gh`)."""
    name = "Pull requests merged"
    merged = _pr_lines(lines, "pr_merged")
    if not merged:
        return [_empty(name, NO_DATA, "no merged pull request is recorded")]
    mine = sum(1 for when, _ in merged.values() if _in(when, week))
    return [(name, mine, f"merged this week (total {len(merged)}), from the pull request dates")]


def _vigilance(lines: Sequence[Line], week: str) -> list[Figure]:
    audits = [line for line in _of(lines, "check_step") if _data(line).get("step") == "dep_audit"
              and isinstance(_data(line).get("result"), str)
              and _in(_time(line.get("ts")), week)]
    audits.sort(key=lambda line: str(line.get("ts")))
    if audits:
        first = ("Package audit", _audit_word(_data(audits[-1]).get("result")),
                 "result of the last gate run")
    else:
        first = _empty("Package audit", NOT_MEASURED, f"no package audit ran in {week}")
    return [first, _empty("Package audit findings", NOT_MEASURED,
                          "the events hold the result, not the number of findings")]


def _audit_word(result: object) -> str:
    return result if isinstance(result, str) and result in AUDIT_WORDS else "other"


def _gate_runs(lines: Sequence[Line], modes: Sequence[str] = FULL_MODES,
               idle: bool = False) -> dict[str, list[Line]]:
    """The lines of each gate run (by gate_id) of the given modes. Both stages of one CI job
    share a gate_id, so they are one run. A run whose lines are all not_run (a complete stage
    with nothing to do) is left out, unless `idle` asks for it."""
    runs: dict[str, list[Line]] = {}
    for line in _of(lines, "check_step"):
        gate = _data(line).get("gate_id")
        if isinstance(gate, str) and gate and _data(line).get("mode") in modes:
            runs.setdefault(gate, []).append(line)
    if idle:
        return runs
    return {gate: run for gate, run in runs.items()
            if any(_data(line).get("result") != "not_run" for line in run)}


def _run_ms(run: Sequence[Line]) -> float:
    return sum(_num(_data(line).get("duration_ms")) or 0.0 for line in run)


def _warning(lines: Sequence[Line], week: str) -> list[Figure]:
    by_week: dict[str, list[float]] = {}
    for run in _gate_runs(lines).values():
        start = min((t for line in run if (t := _time(line.get("ts")))), default=None)
        if start is not None:
            by_week.setdefault(week_of(start), []).append(_run_ms(run))
    if week not in by_week:
        return []
    first = min(by_week)
    if first >= week:
        return []
    base, now = _median(by_week[first]), _median(by_week[week])
    if now > WARN_FACTOR * base:
        return [("Warning", f"gate runs are slower: median {now / 60000:.1f} minutes in {week}, "
                 f"{base / 60000:.1f} in {first}", f"more than {WARN_FACTOR} times the first week")]
    return []


def _model_shares(lines: Sequence[Line], week: str) -> list[Figure]:
    tokens: dict[str, float] = {}
    for line in _of(lines, "model_usage"):
        if not _in(_time(line.get("ts")), week):
            continue
        data = _data(line)
        parts = [_num(data.get(key)) for key in (
            "input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens")]
        model = data.get("model")
        if all(p is None for p in parts) or not isinstance(model, str):
            continue
        label = model if MODEL.fullmatch(model) else "other"
        tokens[label] = tokens.get(label, 0.0) + sum(p for p in parts if p is not None)
    total = sum(tokens.values())
    local = _local_share(lines, week)
    if not total:
        return [_empty("Share of work by model", NO_DATA, f"no model_usage line in {week}"),
                local]
    return [(f"Share of work by model: {model}", round(100 * count / total, 1),
             "% of tokens (all four kinds: input, output, cache write, cache read)")
            for model, count in sorted(tokens.items())] + [local]


def _is_local(line: Line) -> bool:
    data = _data(line)
    return data.get("model") in LOCAL_ROLES and data.get("prices_of") == LOCAL_PRICES


def _priced(lines: Sequence[Line]) -> list[Line]:
    """The `model_usage` lines that count for cost: not a local model's (its cost is 0; the
    machine is in the infrastructure cost)."""
    return [line for line in _of(lines, "model_usage") if not _is_local(line)]


def _local_share(lines: Sequence[Line], week: str) -> Figure:
    """The local roles' tokens (input plus output) over all models' tokens of the week."""
    local = every = 0.0
    seen = False
    for line in _of(lines, "model_usage"):
        if not _in(_time(line.get("ts")), week):
            continue
        data = _data(line)
        count = sum(_num(data.get(key)) or 0.0 for key in ("input_tokens", "output_tokens"))
        every += count
        if _is_local(line):
            seen = True
            local += count
    if not seen or not every:
        return _empty("Share of work by local models", NOT_MEASURED,
                      "the tools that run local models write no model_usage line")
    return ("Share of work by local models", round(100 * local / every, 1),
            "% of tokens (input plus output)")


def cost_by_model(lines: Sequence[Line], week: str) -> list[Figure]:
    """The cost of the week's `model_usage` lines per model, and the total. A line with no cost
    (a model with no price) is "not known (no price)" and makes the total "at least"."""
    known: dict[str, float] = {}
    missing: dict[str, int] = {}
    priced = 0
    for line in _priced(lines):
        if not _in(_time(line.get("ts")), week):
            continue
        model = _data(line).get("model")
        if not isinstance(model, str):
            continue
        label = model if MODEL.fullmatch(model) else "other"
        cost = _num(_data(line).get("cost_usd"))
        if cost is None:
            missing[label] = missing.get(label, 0) + 1
            known.setdefault(label, 0.0)
        else:
            priced += 1
            known[label] = known.get(label, 0.0) + cost
    if not known:
        return [_empty("Cost by model", NO_DATA, f"no model_usage line in {week}")]
    out: list[Figure] = []
    for model in sorted(known):
        name = f"Cost by model: {model}"
        count = missing.get(model, 0)
        if count and not known[model]:
            out.append((name, "not known (no price)", f"{count} usage line"
                        f"{'s' if count > 1 else ''} with no cost"))
        elif count:
            out.append((name, round(known[model], 4), f"USD, at least: {count} usage line"
                        f"{'s' if count > 1 else ''} with no cost"))
        else:
            out.append((name, round(known[model], 4), "USD"))
    lost = sum(missing.values())
    if lost and not priced:
        out.append(("Cost, all models", NOT_MEASURED, "no price for any call in the week"))
        return out
    out.append(("Cost, all models", round(sum(known.values()), 4),
                "USD" + (f", at least: {lost} usage line{'s' if lost > 1 else ''} with no cost"
                         if lost else "")))
    return out


def _efficiency(lines: Sequence[Line], week: str, tasks: list[str],
                ci_minutes: Mapping[str, float] | None) -> list[Figure]:
    out: list[Figure] = []
    mine = [line for line in lines if _task(line) in tasks]
    finished = len(tasks)
    # Cost
    name = "Cost per delivered task"
    usage = _priced(mine)
    if not finished:
        out.append(_empty(name, NO_DATA, "no task was finished in the week"))
    else:
        costs = [_num(_data(line).get("cost_usd")) for line in usage]
        known = [c for c in costs if c is not None]
        unknown = len(costs) - len(known)
        if not known:
            out.append(_empty(name, NOT_MEASURED, "no cost is recorded for the finished tasks"))
        else:
            text = "USD per task"
            if unknown:
                text += (f", at least: {unknown} usage line{'s' if unknown > 1 else ''} "
                         "of these tasks "
                         f"{'have' if unknown > 1 else 'has'} no cost")
            out.append((name, round(sum(known) / finished, 4), text))
    out += cost_by_model(lines, week)
    out += _model_shares(lines, week)
    # Per task counts
    name = "Human interactions per task"
    counted = {_task(line) for line in _of(mine, "human_interaction")}
    counted.discard(None)
    if not counted:
        out.append(_empty(name, NOT_MEASURED, "no human_interaction line for the finished tasks "
                          "- a tool may write none"))
    else:
        total = sum(c for line in _of(mine, "human_interaction")
                    if (c := _num(_data(line).get("count"))))
        out.append((name, round(total / len(counted), 2),
                    f"per task ({len(counted)} task{'s' if len(counted) > 1 else ''} "
                    "with such a line)"))
    name = "Check rounds per task"
    rounds = _of(mine, "validate_result")
    if not finished:
        out.append(_empty(name, NO_DATA, "no task was finished in the week"))
    elif not rounds:
        out.append(_empty(name, NOT_MEASURED, "no validate_result line for the finished tasks"))
    else:
        out.append((name, round(len(rounds) / finished, 2), f"per task ({finished} tasks)"))
    out += _gate(mine, finished)
    out.append(_ci_share(ci_minutes))
    out += _warning(lines, week)
    return out


def _gate(mine: Sequence[Line], finished: int) -> list[Figure]:
    steps = _of(mine, "check_step")
    runs = _gate_runs(mine)
    edits = _gate_runs(mine, ("edit",))
    known = {id(line) for group in (_gate_runs(mine, idle=True), edits)
             for run in group.values() for line in run}
    left = [line for line in steps if id(line) not in known]
    odd = sum(1 for line in left if isinstance(_data(line).get("gate_id"), str)
              and _data(line).get("gate_id"))
    unknown = len(left) - odd
    out: list[Figure] = []
    # CI is the actor `ci`; every other actor (agent, person, none) is the person's machine.
    for label, is_ci in (("person's machine", False), ("CI", True)):
        name = f"Gate time per merged change, {label}"
        mine_lines = [line for run in runs.values() for line in run
                      if (line.get("actor") == "ci") is is_ci]
        total = sum(_num(_data(line).get("duration_ms")) or 0.0 for line in mine_lines)
        has = bool(mine_lines)
        if finished and has:
            out.append((name, round(total / 60000 / finished, 2),
                        f"minutes per task ({finished} tasks)"))
        elif not finished:
            out.append(_empty(name, NO_DATA, "no task was finished in the week"))
        else:
            out.append(_empty(name, NOT_MEASURED, f"no gate step with a run ID by {label} "
                              "for the finished tasks"))
    out.append(_machine_time(runs, finished))
    name = "Gate runs per merged change"
    if finished and runs:
        out.append((name, round(len(runs) / finished, 2), f"per task ({finished} tasks)"))
    elif not finished:
        out.append(_empty(name, NO_DATA, "no task was finished in the week"))
    else:
        out.append(_empty(name, NOT_MEASURED, "no gate step with a run ID for the finished tasks"))
    if edits:
        out.append(("Edit-mode gate runs", len(edits),
                    "runs of the lint of one edited file; not in gate runs or gate time"))
    if odd:
        out.append(("Gate steps with an unknown mode", odd,
                    "check_step lines with a gate_id but a mode that is missing or not full, "
                    "commit or edit; left out of gate time"))
    if unknown:
        out.append(("Gate runs not known", unknown,
                    "check_step lines with no gate_id, left out of gate time"))
    return out


def _machine_time(runs: Mapping[str, Sequence[Line]], finished: int) -> Figure:
    """The CPU time of the gate's commands (cpu_ms), on every machine together."""
    name = "Gate machine time per merged change"
    cpu = [_num(_data(line).get("cpu_ms")) for run in runs.values() for line in run]
    known = [value for value in cpu if value is not None]
    if not finished:
        return _empty(name, NO_DATA, "no task was finished in the week")
    if not known:
        return _empty(name, NOT_RECORDED, "no gate step of the finished tasks holds cpu_ms")
    # Lines of a gate older than cpu_ms have none: unknown is not zero, so the figure is a floor.
    lost = len(cpu) - len(known)
    floor = (f", at least: {lost} gate step{'s' if lost > 1 else ''} "
             f"{'have' if lost > 1 else 'has'} no cpu_ms") if lost else ""
    return (name, round(sum(known) / 60000 / finished, 2),
            f"CPU minutes per task ({finished} tasks), all machines{floor}")


def _ci_share(ci_minutes: Mapping[str, float] | None) -> Figure:
    name = "Share of CI minutes used by the gate"
    if ci_minutes is None:
        return _empty(name, NOT_MEASURED, "the code host gave no workflow runs (no gh, or off)")
    total = sum(ci_minutes.values())
    if not total:
        return _empty(name, NO_DATA, "no workflow ran in the week")
    own = ci_minutes.get(logs_archive.CI_WORKFLOW, 0.0)
    return (name, round(100 * own / total, 1), "% of workflow minutes (run time, not billed time)")


# --- infrastructure cost and the bill: typed in by hand in INFRA_COSTS_FILE
#
#   weeks:
#     2026-W42: {ci_minutes: 120, hosting_usd: 5, storage_usd: 1, local_model_hours: 3}
#   months:
#     2026-09: {bill_usd: 200}

INFRA_KEYS = (("ci_minutes", "CI minutes", "minutes"), ("hosting_usd", "Hosting", "USD"),
              ("storage_usd", "Storage", "USD"),
              ("local_model_hours", "Local model hours", "hours"))
SECTIONS = {"weeks": [key for key, _, _ in INFRA_KEYS], "months": ["bill_usd"]}


def _costs(path: Path) -> tuple[Mapping[str, Mapping[str, Mapping[str, float]]] | None, str]:
    """The file as a mapping, or None and one line naming the file (its name only) and, when
    one value is wrong, the key."""
    file = path.name
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None, f"{file} cannot be read"
    except yaml.YAMLError:
        return None, f"{file} is not YAML"
    if loaded is None:
        return {}, ""
    if not isinstance(loaded, Mapping):
        return None, f"{file} is not YAML with the keys weeks and months"
    for section, keys in SECTIONS.items():
        entries = loaded.get(section)
        if entries is None:
            continue
        if not isinstance(entries, Mapping):
            return None, f"{file}: {section} is not a list of entries"
        for period, values in entries.items():
            if not isinstance(values, Mapping):
                return None, f"{file}: {section}.{period} is not a list of values"
            for key, value in values.items():
                if key not in keys:
                    continue
                if (isinstance(value, bool) or not isinstance(value, (int, float))
                        or not math.isfinite(value)):
                    return None, (f"{file}: {section}.{period}.{key} is "
                                  f"{'text' if isinstance(value, str) else 'not a number'}, "
                                  "not a number")
                if value < 0:
                    return None, f"{file}: {section}.{period}.{key} is below zero"
    return loaded, ""                                      # type: ignore[return-value]


def _entry(path: Path | None, loaded: tuple[object, str] | None, section: str, period: str,
           key: str) -> tuple[float | None, str]:
    """The value typed in, or None and the reason it is missing. `loaded` is the file read
    once by the caller."""
    if path is None or loaded is None:
        return None, "INFRA_COSTS_FILE is not set"
    costs, problem = loaded
    if costs is None:
        return None, problem
    value = (costs.get(section) or {}).get(period, {}).get(key)   # type: ignore[attr-defined]
    if value is None:
        return None, f"no entry for {period} in {path.name}"
    return value, ""                                       # type: ignore[return-value]


def infra(path: Path | None, week: str,
          loaded: tuple[object, str] | None = None) -> list[Figure]:
    """The infrastructure cost of the week, apart from the AI cost. A missing entry is "not
    entered". A file that cannot be used is one line naming the file and the key."""
    if path is None:
        return [("Infrastructure cost", NOT_ENTERED, "INFRA_COSTS_FILE is not set")]
    loaded = loaded or _costs(path)
    if loaded[0] is None:
        return [("Infrastructure cost", NOT_MEASURED, loaded[1])]
    out: list[Figure] = []
    for key, name, unit in INFRA_KEYS:
        value, why = _entry(path, loaded, "weeks", week, key)
        out.append((name, NOT_ENTERED, why) if value is None else (name, value, unit))
    return out


def _month_cost(lines: Sequence[Line], month: str) -> tuple[float, int, int]:
    """The known cost of a month, the lines with no cost, and all the usage lines of it."""
    known, missing, count = 0.0, 0, 0
    for line in _priced(lines):
        when = _time(line.get("ts"))
        if when is None or f"{when:%Y-%m}" != month:
            continue
        count += 1
        cost = _num(_data(line).get("cost_usd"))
        if cost is None:
            missing += 1
        else:
            known += cost
    return round(known, 4), missing, count


def _reaches_back(lines: Sequence[Line], month: str) -> bool:
    """True when some line, of any kind, is from on or before the first day of the month."""
    limit = datetime.fromisoformat(f"{month}-01").replace(tzinfo=UTC) + timedelta(days=1)
    return any((when := _time(line.get("ts"))) is not None and when < limit for line in lines)


def bill_check(lines: Sequence[Line], path: Path | None, month: str, billing: str = "api",
               loaded: tuple[object, str] | None = None) -> list[Figure]:
    """The estimate of a month, the provider's bill, and how they differ. On a subscription the
    bill is the fee and the second figure is the share of it the usage would be. The month may
    be only partly in the log: then the figures say so. A month with no cost known is "not
    measured"; with some unknown, the difference is "at least"."""
    subscription = billing == "subscription"
    cost, missing, count = _month_cost(lines, month)
    partial = not _reaches_back(lines, month)
    note = ", may be incomplete: the log does not reach back to the start of the month" \
        if partial else ""
    name = f"Cost of {month}"
    if not count:
        out: list[Figure] = [(name, NO_DATA, f"no model_usage line in {month}" + note)]
    elif missing == count:
        out = [(name, NOT_MEASURED, f"no price for any call in {month}" + note)]
    else:
        out = [(name, cost, "USD" + (
            f", at least: {missing} usage line{'s' if missing > 1 else ''} with no cost"
            if missing else "") + note)]
    usable = bool(count) and missing < count
    if path is not None:
        loaded = loaded or _costs(path)
        if loaded[0] is None:
            return out + [("Bill check", NOT_MEASURED, loaded[1])]
    bill, why = _entry(path, loaded, "months", month, "bill_usd")
    fee = "the subscription fee" if subscription else "the provider's bill"
    bill_name = f"Bill of {month}"
    out.append((bill_name, NOT_ENTERED, why) if bill is None else
               (bill_name, bill, f"USD, {fee}"))
    diff_name = "Share of the fee used" if subscription else "Difference to the bill"
    if bill is None or not usable:
        out.append((diff_name, NOT_MEASURED,
                    "no bill entered" if bill is None else f"no cost known for {month}"))
    elif not bill:
        out.append((diff_name, NOT_MEASURED, "the bill is 0"))
    else:
        low = f", at least: {missing} usage line{'s' if missing > 1 else ''} with no cost" \
            if missing else ""
        basis = ", based on a cost that may be incomplete" if partial else ""
        if subscription:
            out.append((diff_name, round(100 * cost / bill, 1),
                        "% (API-equivalent usage divided by the fee" + low + basis + ")"))
        else:
            out.append((diff_name, round(100 * (cost - bill) / bill, 1),
                        "% (estimate against bill" + low + basis + ")"))
    return out


def _bill_month(week: str) -> str | None:
    """The month to check in `week`: the month before it, when the week is the first ISO week
    of its month (its Thursday is on day 1 to 7). Otherwise None."""
    thursday = week_bounds(week)[0] + timedelta(days=3)
    if thursday.day > 7:
        return None
    last = thursday.replace(day=1) - timedelta(days=1)
    return f"{last:%Y-%m}"


def summary(lines: Sequence[Line], week: str, roadmap: Path | None,
            ci_minutes: Mapping[str, float] | None, infra_file: Path | None = None,
            billing: str = "api", steps: Path | None = None,
            step_record: bool = True) -> dict[str, list[Figure]]:
    """The groups of the report for one ISO week. The bill check comes only in the first ISO
    week of a month. With `step_record` False (a project) Initiatives counts the merged pull
    requests instead of the steps."""
    loaded = _costs(infra_file) if infra_file else None
    delivery, tasks = _delivery(lines, week)
    found = {"Delivery": delivery, "Reliability": _reliability(lines, week),
             "Initiatives": (_initiatives(roadmap, week, steps) if step_record
                             else _merged_initiatives(lines, week)),
             "Vigilance": _vigilance(lines, week),
             "Efficiency": _efficiency(lines, week, tasks, ci_minutes),
             "Infrastructure": infra(infra_file, week, loaded)}
    month = _bill_month(week)
    if month:
        found["Bill"] = bill_check(lines, infra_file, month, billing, loaded)
    return found


def step_record(root: Path, environ: Mapping[str, str]) -> bool:
    """True when the repository keeps the step record (STEP_RECORD=on: the starter)."""
    return progress_check.record_is_on(setting(root, environ, "STEP_RECORD"))


def steps_path(root: Path) -> Path:
    """The folder of the step files, `progress/steps/` at the top of the repository."""
    return root / STEPS_DIR


def roadmap_path(root: Path, environ: Mapping[str, str]) -> Path | None:
    name = setting(root, environ, "ROADMAP_FILE") or setting(root, environ, "PROGRESS_FILE")
    if not name:
        return None
    return Path(name) if Path(name).is_absolute() else root / name
