"""`make report`: the weekly summary of the event log. See docs/guides/events.md.

  report.py          (settings: WEEK, REPORT_DIR, ROADMAP_FILE, PR_EVENTS, BILLING,
                      INFRA_COSTS_FILE)

Writes <REPORT_DIR>/<week>.md and nothing else. Numbers, IDs and labels only: no prompt, no
answer, no `reason`, no name of a person.
"""
from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

import logs_archive
import pr_events
import readiness
import spec_overrides
import weekly_numbers as numbers

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
RUN_LIMIT = 500          # runs asked of `gh run list`; a busier week is cut


SUBSCRIPTION_LABEL = "API-equivalent cost; on a subscription this is not money charged"
# Money a person typed in. It is real, so it is not labelled as an estimate.
REAL_MONEY = ("Infrastructure", "Bill")


def cost_label(billing: str = "api") -> str:
    """The words that stand next to every AI cost. One place, so the wording can change."""
    if billing == "subscription":
        return f"{SUBSCRIPTION_LABEL}; estimate"
    return "estimate"


def _value(value: object) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def render(week: str, groups: Mapping[str, Sequence[numbers.Figure]], made_at: str,
           billing: str = "api") -> str:
    label = cost_label(billing)
    if billing == "subscription":
        what = ("the AI cost is API-equivalent usage, an estimate; on a subscription it is not "
                "money charged")
    else:
        what = f"the AI cost is an {label}"
    out = [f"# Weekly report {week}", "", f"Made {made_at}. Numbers only: {what}.", ""]
    for group, figures in groups.items():
        out += [f"## {group}", ""]
        for name, value, unit in figures:
            if name.startswith("Cost"):
                name = f"{name} ({label})"
            line = f"- {name}: {_value(value)}" + (f" ({unit})" if unit else "")
            if (group not in REAL_MONEY and ("USD" in line or "cost" in line.lower())
                    and label not in line):
                line += f" ({label})"
            out.append(line)
        out.append("")
    return "\n".join(out)


def ci_minutes(week: str, gh: readiness.Tools) -> dict[str, float] | None:
    """Run time in minutes per workflow for the runs that started in the week. None when `gh`
    gave no answer."""
    start, end = numbers.week_bounds(week)
    answer = gh.gh(["run", "list", "--limit", str(RUN_LIMIT), "--json",
                    "workflowName,startedAt,updatedAt", "--created",
                    f"{start:%Y-%m-%d}..{end:%Y-%m-%d}"])
    if answer is None or answer[0] != 0:
        return None
    try:
        runs = json.loads(answer[1])
    except ValueError:
        return None
    if isinstance(runs, list) and len(runs) >= RUN_LIMIT:
        print(f"report: gh run list reached its limit of {RUN_LIMIT} runs; the CI share may be "
              "too low.", file=sys.stderr)
    found: dict[str, float] = {}
    for item in runs if isinstance(runs, list) else []:
        if not isinstance(item, dict):
            continue
        name, began, ended = item.get("workflowName"), numbers._time(item.get("startedAt")), \
            numbers._time(item.get("updatedAt"))
        if isinstance(name, str) and began and ended and began >= start and began < end:
            found[name] = found.get(name, 0.0) + max(0.0, (ended - began).total_seconds() / 60)
    return found


def _say(message: str) -> int:
    print(f"report: {message}", file=sys.stderr)
    return 2


def _write(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise OSError("the report file is a link")
    temp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def main(argv: Sequence[str] | None, root: Path | None = None,
         environ: Mapping[str, str] | None = None, tools: readiness.Tools | None = None,
         now: datetime | None = None) -> int:
    del argv                               # the values come as settings, never as words
    root = root or DEFAULT_ROOT
    environ = os.environ if environ is None else environ
    now = now or datetime.now(UTC)
    folder = numbers.setting(root, environ, "REPORT_DIR")
    if not folder:
        return _say("REPORT_DIR is not set. Give it on the command line or in "
                    ".factory/config.env (see docs/guides/the-gate.md).")
    week = numbers.setting(root, environ, "WEEK") or numbers.last_full_week(now)
    try:
        numbers.week_bounds(week)
    except ValueError:
        return _say("WEEK must be an ISO week like 2026-W42.")
    mode, note = numbers.billing(root, environ)
    if note:
        print(f"report: {note}", file=sys.stderr)
    costs = numbers.setting(root, environ, "INFRA_COSTS_FILE")
    costs_path = (Path(costs) if Path(costs).is_absolute() else root / costs) if costs else None
    use_gh = numbers.setting(root, environ, "PR_EVENTS") != "no"
    tools = tools or readiness.Tools(gh=readiness.real_gh(root), run_tests=lambda repo: None)
    minutes = None
    if use_gh:
        try:
            pr_events.main(["--root", str(root)], tools, environ)
            minutes = ci_minutes(week, tools)
        except Exception:
            print("report: the code host could not be asked; the report goes on without it.",
                  file=sys.stderr)
    lines = numbers.load(root, environ)
    groups = numbers.summary(lines, week, numbers.roadmap_path(root, environ), minutes,
                             costs_path, mode, steps=numbers.steps_path(root),
                             step_record=numbers.step_record(root, environ))
    if use_gh and numbers.setting(root, environ, "SPEC_RULES") == "on":
        groups["Vigilance"].append(spec_overrides.figure(week, tools.gh, root, environ))
    text = render(week, groups, now.strftime(logs_archive.TS), mode)
    base = Path(folder) if Path(folder).is_absolute() else root / folder
    try:
        _write(base / f"{week}.md", text)
    except OSError as error:
        return _say(f"the report could not be written ({error.strerror or error}).")
    print(f"report: wrote {base / (week + '.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
