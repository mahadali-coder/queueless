"""Four readiness checks for a large repository (plan 7d): the map, the folder context files,
the gate parts, and the time of the full gate. Advice only, like every readiness check.

Each check is `(repo, ctx) -> (result, reason)`; `readiness.py` lists them in its table.
"""
from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

import check
import context_files
import events
import gate_parts
import source_size

if TYPE_CHECKING:
    from readiness import Context, Result

CONTEXT_MAX_LINES = 60
PARTS_FROM_LINES = 100_000      # the default of GATE_PARTS_FROM_LINES
SHOWN = 5
RUNS = 10
MIN_RUNS = 3
LOG = Path(".factory") / "log" / "events.jsonl"


def _named(items: Sequence[str]) -> str:
    shown = ", ".join(items[:SHOWN])
    more = len(items) - SHOWN
    return shown + (f" and {more} more" if more > 0 else "")


def _whole(value: str | None) -> int | None:
    """A whole number above 0, or None."""
    try:
        number = int((value or "").strip())
    except ValueError:
        return None
    return number if number > 0 else None


def parts_limit(config: Mapping[str, str] | None) -> int:
    return _whole((config or {}).get("GATE_PARTS_FROM_LINES")) or PARTS_FROM_LINES


# --- Rules are written

def map_names_every_folder(repo: Path, ctx: Context) -> tuple[Result, str]:
    text = ctx.text("AGENTS.md")
    if text is None:
        return "fail", "there is no AGENTS.md at the top, so there is no map."
    found = context_files.map_text(text)
    if found is None:
        return "fail", ("AGENTS.md has no map (a `## Map` section, or the map block of "
                        "make context-files).")
    if context_files.FILL in found:
        return "fail", f"the map still holds `{context_files.FILL}`: a person writes each line."
    missing = context_files.missing_folders(found, context_files.top_folders(ctx.tracked))
    if missing:
        return "fail", f"the map does not name: {_named([f'{name}/' for name in missing])}."
    return "pass", ""


def _context_files(tracked: Sequence[str]) -> list[str]:
    return [path for path in tracked if path.endswith("/" + context_files.AGENTS)
            and not source_size.skipped(path)]


def context_files_short(repo: Path, ctx: Context) -> tuple[Result, str]:
    files = _context_files(ctx.tracked)
    long: list[str] = []
    unfilled: list[str] = []
    for path in files:
        text = ctx.text(path) or ""
        if text.count("\n") + (0 if text.endswith("\n") or not text else 1) > CONTEXT_MAX_LINES:
            long.append(path)
        if context_files.FILL in text:
            unfilled.append(path)
    problems = []
    if long:
        problems.append(f"over {CONTEXT_MAX_LINES} lines: {_named(long)}")
    if unfilled:
        problems.append(f"still holding `{context_files.FILL}`: {_named(unfilled)}")
    if problems:
        return "fail", "; ".join(problems) + "."
    if not files:
        limit = parts_limit(ctx.config)
        if not source_size.count(repo, ctx.tracked, stop_after=limit).complete:
            return "fail", (f"over {limit} lines of source and no folder has its own "
                            "AGENTS.md: run make context-files.")
    return "pass", ""


# --- Tests can be trusted

def gate_has_parts(repo: Path, ctx: Context) -> tuple[Result, str]:
    limit = parts_limit(ctx.config)
    try:
        config = ctx.config or {}
        # The same read the gate makes (check.py), required steps included.
        parts = gate_parts.read_parts(config, repo, check.required_steps(config))
    except (gate_parts.PartsError, check.ConfigError) as error:
        return "fail", str(error)
    if not parts:
        size = source_size.count(repo, ctx.tracked, stop_after=limit)
        if size.complete:
            return "pass", _share(size, None)
        return "fail", (f"over {limit} lines of source and GATE_PARTS is empty. "
                        + _share(size, None))
    size = source_size.count(repo, ctx.tracked)
    paths = [path for part in parts for path in part.paths]
    inside = source_size.count(repo, [name for name in ctx.tracked
                                      if any(gate_parts.covers(name, p) for p in paths)])
    return "pass", _share(size, inside)


def _share(size: source_size.Size, inside: source_size.Size | None) -> str:
    counted = f"{size.lines}" + ("" if size.complete else "+")
    if inside is None:
        text = f"share: 0% of {counted} lines of source are in a gate part (no parts)"
    else:
        share = 100 * inside.lines / size.lines if size.lines else 0.0
        text = f"share: {share:.0f}% of {counted} lines of source are in a gate part"
    if size.skipped_large:
        text += f"; {size.skipped_large} file(s) over 2 MB not read"
    return text


def _full_runs(lines: Sequence[Mapping[str, object]]) -> list[list[Mapping[str, object]]]:
    """The changed-stage full runs of the log, in order, by gate_id. A run whose lines are
    all not_run is left out."""
    runs: dict[str, list[Mapping[str, object]]] = {}
    for line in lines:
        data = line.get("data")
        if line.get("event") != "check_step" or not isinstance(data, Mapping):
            continue
        gate = data.get("gate_id")
        if (data.get("mode") == "full" and data.get("stage") in ("changed", None)
                and isinstance(gate, str) and gate):
            runs.setdefault(gate, []).append(data)
    return [run for run in runs.values() if any(d.get("result") != "not_run" for d in run)]


def _sum(run: Sequence[Mapping[str, object]], key: str) -> float | None:
    values = [d.get(key) for d in run]
    numbers = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return float(sum(numbers)) if numbers else None


def gate_time_within_limit(repo: Path, ctx: Context) -> tuple[Result, str]:
    limit = _whole((ctx.config or {}).get("GATE_LIMIT_MINUTES"))
    if limit is None:
        return "unknown", "GATE_LIMIT_MINUTES in .factory/config.env is missing or not above 0."
    lines, _ = events.read_events(repo / LOG)
    runs = _full_runs(lines)[-RUNS:]
    if len(runs) < MIN_RUNS:
        return "unknown", (f"{len(runs)} full gate run(s) in the local log; "
                           f"at least {MIN_RUNS} are needed.")
    median = statistics.median(_sum(run, "duration_ms") or 0.0 for run in runs) / 60000
    cpu = [value for run in runs if (value := _sum(run, "cpu_ms")) is not None]
    machine = f"{statistics.median(cpu) / 60000:.1f}" if cpu else None
    if median <= limit:
        text = f"median: {median:.1f} minutes"
        if machine:
            text += f", machine time median {machine} minutes"
        return "pass", f"{text}, over the last {len(runs)} full gate runs; the limit is {limit}"
    reason = (f"the median of the last {len(runs)} full gate runs is {median:.1f} minutes; "
              f"the limit is {limit}")
    if machine:
        reason += f"; machine time median {machine} minutes"
    return "fail", reason + "."
