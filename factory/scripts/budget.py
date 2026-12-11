"""The spending limit and `make budget`. See docs/guides/events.md.

  budget.py          (settings: BUDGET_DAY_USD, BUDGET_WEEK_USD, RUN_MAX_USD, BILLING)

Usage so far is the `cost_usd` of the `model_usage` lines of the local log, for the UTC day and
the ISO week. It is the tool's estimate at API prices: on a subscription it is not money
charged, and the limits guard the subscription's usage allowance. A `null` cost is counted as
unknown, never as 0. The prompt hook asks `check` before each prompt (stage 1 is a guard rail,
not a safe: a check that cannot work lets the prompt through with one line).
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import report
import weekly_numbers as numbers

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
NAMES = (("day", "BUDGET_DAY_USD"), ("week", "BUDGET_WEEK_USD"), ("run", "RUN_MAX_USD"))
AMOUNT = re.compile(r"[0-9]+(?:\.[0-9]+)?")
Spent = dict[str, tuple[float, int]]


@dataclass(frozen=True)
class Limits:
    day: float | None
    week: float | None
    run: float | None
    run_text: str | None = field(default=None, compare=False)   # the setting's own text


def read_limits(root: Path, environ: Mapping[str, str]) -> tuple[Limits, list[str]]:
    """The three limits, and one line for each setting that is not a number above 0 (that one
    is treated as no limit). Empty means no limit, with no line."""
    found: dict[str, float | None] = {}
    notes: list[str] = []
    texts: dict[str, str] = {}
    for period, name in NAMES:
        text = numbers.setting(root, environ, name)
        value = float(text) if AMOUNT.fullmatch(text) else None
        if text and (value is None or not math.isfinite(value) or value <= 0):
            notes.append(f"budget: {name} is {text[:30]!r}, not an amount above 0; "
                         f"no {period} limit is applied.")
            value = None
        found[period] = value if text else None
        if value is not None:
            texts[period] = text
    return Limits(found["day"], found["week"], found["run"], texts.get("run")), notes


def _moment(text: object) -> datetime | None:
    if not isinstance(text, str):
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def spent(lines: Sequence[Mapping[str, object]], now: datetime) -> Spent:
    """For `day` (the UTC day of `now`) and `week` (its ISO week): the sum of the known
    `cost_usd` of `model_usage` lines, and the number of lines whose cost is not a number."""
    now = now.astimezone(UTC)
    total = {"day": 0.0, "week": 0.0}
    unknown = {"day": 0, "week": 0}
    for line in lines:
        data = line.get("data")
        moment = _moment(line.get("ts"))
        if line.get("event") != "model_usage" or moment is None or not isinstance(data, Mapping):
            continue
        periods = []
        if moment.date() == now.date():
            periods.append("day")
        if moment.isocalendar()[:2] == now.isocalendar()[:2]:
            periods.append("week")
        cost = data.get("cost_usd")
        known = isinstance(cost, int | float) and not isinstance(cost, bool)
        for period in periods:
            if known:
                total[period] += float(cost)           # type: ignore[arg-type]
            else:
                unknown[period] += 1
    return {period: (round(total[period], 6), unknown[period]) for period in total}


def over(limits: Limits, used: Spent) -> tuple[str, float, float] | None:
    """The first of day and week whose limit is reached: (period, spent, limit)."""
    for period in ("day", "week"):
        limit = getattr(limits, period)
        if limit is not None and used[period][0] >= limit:
            return period, used[period][0], limit
    return None


def run_args(limits: Limits) -> list[str]:
    """The tool's own per-run limit (Claude Code: --max-budget-usd), or nothing."""
    return [] if limits.run is None else ["--max-budget-usd", limits.run_text or str(limits.run)]


def run_limit(root: Path, environ: Mapping[str, str]) -> list[str]:
    """`run_args` for the settings of a root. A bad setting gives no limit here."""
    return run_args(read_limits(root, environ)[0])


CHUNK = 1024 * 1024       # bytes read back from the end of the log at a time


def _ts(line: bytes) -> datetime | None:
    try:
        item = json.loads(line.decode("utf-8"))
    except ValueError:
        return None
    return _moment(item.get("ts")) if isinstance(item, dict) else None


def _read(root: Path, now: datetime) -> list[dict[str, object]] | None:
    """The `model_usage` lines of the local log from the start of the ISO week of `now` on.
    The log is read from its end, a chunk at a time, until a whole line is from before that
    week; only lines that name `model_usage` are parsed. A missing log is no lines; None when
    it cannot be read."""
    log = root / ".factory" / "log" / "events.jsonl"
    now = now.astimezone(UTC)
    start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0,
                                                         microsecond=0)
    try:
        with log.open("rb") as handle:
            position = handle.seek(0, os.SEEK_END)
            raw = b""
            while position > 0:
                size = min(CHUNK, position)
                position -= size
                handle.seek(position)
                raw = handle.read(size) + raw
                complete = raw.split(b"\n")[1:] if position > 0 else raw.split(b"\n")
                first = next((line for line in complete if line.strip()), None)
                moment = _ts(first) if first is not None else None
                if moment is not None and moment < start:
                    break
    except FileNotFoundError:
        return []
    except OSError:
        return None
    found: list[dict[str, object]] = []
    for chunk in raw.split(b"\n"):
        if b'"model_usage"' not in chunk:
            continue
        try:
            item = json.loads(chunk.decode("utf-8"))
        except ValueError:
            continue
        if isinstance(item, dict):
            found.append(item)
    return found


def _label(root: Path, environ: Mapping[str, str]) -> tuple[str, str]:
    mode = numbers.billing(root, environ)[0]
    return mode, report.cost_label(mode)


Hit = tuple[str, float, float]


def evaluate(root: Path, environ: Mapping[str, str],
             now: datetime) -> tuple[Hit | None, list[str]]:
    """For the prompt hook: the limit that is reached (period, used, limit), else None, and
    the lines to print when a setting or the log could not be used. Never blocks for its own
    fault."""
    limits, notes = read_limits(root, environ)
    if (bad := numbers.billing(root, environ)[1]):
        notes.append(f"budget: {bad}")
    if limits.day is None and limits.week is None:
        return None, notes
    lines = _read(root, now)
    if lines is None:
        return None, [*notes, "budget: the event log could not be read, so the limit was not "
                      "checked; the prompt goes through."]
    return over(limits, spent(lines, now)), notes


def refusal(root: Path, environ: Mapping[str, str], hit: Hit) -> str:
    """The one line that stops a prompt."""
    period, used, limit = hit
    mode, label = _label(root, environ)
    what = "limit of the usage allowance" if mode == "subscription" else "limit"
    return (f"Stopped: the {period} {what} is reached ({used:g} of {limit:g} US dollars, "
            f"{label}). Run make budget.")


def check(root: Path, environ: Mapping[str, str],
          now: datetime) -> tuple[str | None, list[str]]:
    """`evaluate` with the refusal as one line."""
    hit, notes = evaluate(root, environ, now)
    return (None if hit is None else refusal(root, environ, hit)), notes


def main(root: Path, environ: Mapping[str, str], now: datetime) -> int:
    """`make budget`: one line for each period."""
    limits, notes = read_limits(root, environ)
    for note in notes:
        print(note, file=sys.stderr)
    mode, label = _label(root, environ)
    if (bad := numbers.billing(root, environ)[1]):
        print(f"budget: {bad}", file=sys.stderr)
    lines = _read(root, now)
    if lines is None:
        print("budget: the event log could not be read.", file=sys.stderr)
        lines = []
    used = spent(lines, now)
    for period in ("day", "week"):
        total, unknown = used[period]
        limit = getattr(limits, period)
        print(f"{period}: {total:g} US dollars ({label}); "
              + (f"limit {limit:g}" if limit is not None else "no limit set")
              + f"; unknown costs: {unknown}")
    print("run: " + (f"limit {limits.run:g} US dollars for each run of a script that starts "
                     "claude -p" if limits.run is not None else "no limit set"))
    if mode == "subscription":
        print("The limits guard the subscription's usage allowance, not money.")
    return 0


if __name__ == "__main__":
    sys.exit(main(DEFAULT_ROOT, os.environ, datetime.now(UTC)))
