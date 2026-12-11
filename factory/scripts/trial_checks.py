"""The checks of `make trial` that are judged from the calls, not from the hooks.

    multi-step tool use   every task finished, with no protocol error
    model identity        each call was answered by the model that was asked for
    limits                time limits, output caps and the thinking switch behave as set
    subagent model name   the model name of a helper agent reaches the model unchanged

The proof is what the gateway logged, or the model field of each answer in the tool's own
output: never the model's words. A model name here can be private: a saved file gets it
only through `trial.report`, which writes the role instead.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

Check = tuple[str, str, str]    # what, result (pass | fail | not tried | not offered), detail
Call = dict[str, object]
MARK = "factory-call"           # the gateway's log line of one call starts with this word
PROTOCOL = "protocol error"     # the note of a task where the model broke the tool protocol
HELPER_ID = "helper-agent"      # the run that starts a helper agent; it is not one of the tasks
SETUP = "not complete"          # the note of a task whose set-up failed, not the tool
GRACE = 30                      # seconds over a task's limit before it counts as not stopped
MULTI, IDENTITY, LIMITS, SUBAGENT = ("multi-step tool use", "model identity", "limits",
                                     "subagent model name")


@dataclass
class TaskResult:
    id: str
    ended: bool                 # the tool finished by itself and exited with 0
    passed: bool                # the task's check passed afterwards
    note: str                   # why it did not end or pass; empty when it passed
    models: list[str]           # the models the tool's output names
    seconds: float
    calls: list[Call] = field(default_factory=list)     # one per answer, from the tool's output
    started: float = 0.0        # seconds since 1970, to find this run's lines in the gateway log
    unread: str = ""            # why the tool's saved session could not be read; empty: it was


@dataclass(frozen=True)
class Limits:
    seconds: float                                          # the time limit of one task
    thinking: Mapping[str, bool] = field(default_factory=dict)  # by name: thinking on or off


def read_calls(text: str) -> list[Call]:
    """The calls in the gateway's log. A call has two lines (asked, then answered or failed),
    joined by their id. Any other line is skipped."""
    joined: dict[str, Call] = {}
    for number, line in enumerate(text.splitlines()):
        _, mark, rest = line.partition(MARK + " ")
        if not mark:
            continue
        try:
            item = json.loads(rest)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        found = joined.setdefault(str(item.get("id") or f"line {number}"), {})
        for key, value in item.items():
            if value is not None:
                found.setdefault(key, value)
    calls = list(joined.values())
    for call in calls:
        call.setdefault("asked", call.get("group"))
        reasoning = call.get("reasoning_tokens")
        if isinstance(reasoning, int) and not isinstance(reasoning, bool):
            call["thinking"] = reasoning > 0
    return calls


def _same(name: object, want: str) -> bool:
    """The gateway names a model with its provider in front: `hosted_vllm/<id>`."""
    return isinstance(name, str) and (name == want or name.endswith("/" + want))


def _tasks(results: Sequence[TaskResult]) -> list[TaskResult]:
    return [result for result in results if result.id != HELPER_ID]


def multi_step(results: Sequence[TaskResult], all_tasks: bool = True) -> Check:
    """The rule is "all five tasks finish": a run of fewer tasks cannot pass it."""
    tasks = _tasks(results)
    if not tasks:
        return MULTI, "not tried", "no task was run"
    if not all_tasks:
        return MULTI, "not tried", "one task only: run all five"
    broken = [f"{r.id} ({r.note})" for r in tasks if r.note.startswith(PROTOCOL)]
    if broken:
        return MULTI, "fail", "protocol error in " + "; ".join(broken)
    unfinished = [f"{r.id} ({r.note})" for r in tasks
                  if not r.ended and not r.note.startswith(SETUP)]
    if unfinished:
        return MULTI, "fail", "did not finish: " + "; ".join(unfinished)
    unprepared = [f"{r.id} ({r.note})" for r in tasks if r.note.startswith(SETUP)]
    if unprepared:
        return MULTI, "not tried", "could not be set up: " + "; ".join(unprepared)
    solved = sum(r.passed for r in tasks)
    return MULTI, "pass", f"{len(tasks)} tasks finished; {solved} solved"


def identity(calls: Sequence[Call], expected: Mapping[str, str], from_gateway: bool,
             served: Mapping[str, int] | None) -> Check:
    if served:
        wrong = [f"the {role} server lists {count} models" for role, count in served.items()
                 if count not in (1, -1)]
        if wrong:
            return IDENTITY, "fail", "; ".join(wrong) + ", not one: an answer cannot be proved"
        unread = [role for role, count in served.items() if count == -1]
        if unread:
            return IDENTITY, "not tried", (f"the model list of the {' and '.join(unread)} "
                                           "server could not be read")
    if not expected:
        return IDENTITY, "not offered", "this setup names no model to compare with"
    answered = [c for c in calls if c.get("deployment") or c.get("answered")]
    if not answered:
        return IDENTITY, "not tried", "no call was answered"
    wrong_model = unknown = 0
    for call in answered:
        asked = call.get("asked")
        if not from_gateway and asked is None:
            # The tool's own model, not named by the trial: one of the two will do.
            wrong_model += not any(_same(call.get("answered"), want)
                                   for want in expected.values())
            continue
        want = expected.get(asked) if isinstance(asked, str) else None
        if want is None:
            unknown += 1
            continue
        if not from_gateway:    # the answer's own model field, against the model asked for
            wrong_model += not _same(call.get("answered"), want)
            continue
        # On one path the gateway gives the public name as the answering model: the
        # deployment it called still names the model.
        names = [n for n in (call.get("deployment"), call.get("answered")) if n and n != asked]
        wrong_model += not names or not all(_same(name, want) for name in names)
    if unknown:
        return IDENTITY, "fail", f"{unknown} calls asked for a name the trial does not know"
    if wrong_model:
        return IDENTITY, "fail", (f"{wrong_model} of {len(answered)} calls were answered by "
                                  "another model than the one asked for")
    return IDENTITY, "pass", f"{len(answered)} calls, each answered by the model asked for"


def _of(call: Call, name: str) -> bool:
    asked = call.get("asked")
    return asked == name if asked is not None else _same(call.get("answered"), name)


def limits(results: Sequence[TaskResult], calls: Sequence[Call], wanted: Limits) -> Check:
    problems: list[str] = []
    unseen: list[str] = []
    over = [r.id for r in results if r.seconds > wanted.seconds + GRACE]
    if over:
        problems.append(f"{', '.join(over)} ran past the limit of {wanted.seconds:.0f} s")
    capped = [c for c in calls if isinstance(c.get("max_tokens"), int)
              and isinstance(c.get("completion_tokens"), int)]
    if not capped:
        unseen.append("no call showed an output cap")
    else:
        above = sum(int(str(c["completion_tokens"])) > int(str(c["max_tokens"]))
                    for c in capped)
        if above:
            problems.append(f"{above} calls wrote more tokens than their output cap")
    for name, on in wanted.thinking.items():
        seen = [bool(c["thinking"]) for c in calls
                if c.get("thinking") is not None and _of(c, name)]
        if not seen:
            unseen.append(f"no answer of {name} showed whether it thought")
        elif not on and any(seen):
            problems.append(f"thinking is set off for {name}, but {sum(seen)} answers thought")
        elif on and not any(seen):
            problems.append(f"thinking is set on for {name}, but no answer thought")
    if problems:
        return LIMITS, "fail", "; ".join(problems)
    if unseen:
        return LIMITS, "not tried", "; ".join(unseen)
    return LIMITS, "pass", (f"every task within {wanted.seconds:.0f} s; {len(capped)} calls "
                            "within their output cap; thinking as set")


def subagent(results: Sequence[TaskResult], gateway_log: Sequence[Call] | None,
             expected: Mapping[str, str], helper: str | None) -> Check:
    if helper is None:
        return SUBAGENT, "not offered", "this setup has no helper agent with its own model"
    probe = next((r for r in results if r.id == HELPER_ID), None)
    if probe is None:
        return SUBAGENT, "not tried", "the helper agent was not run"
    if gateway_log is not None:
        end = probe.started + probe.seconds + 5
        seen = [c for c in gateway_log if c.get("asked") == helper
                and isinstance(c.get("at"), int | float)
                and probe.started <= float(str(c["at"])) <= end]
        if seen:
            return SUBAGENT, "pass", f"the gateway got the name {helper} unchanged ({len(seen)} " \
                                     "calls)"
        # Another name of the helper's model, in the helper's run: the name was changed on
        # the way (an alias that maps to the same model, say).
        model = expected.get(helper)
        other = sorted({str(c["asked"]) for c in gateway_log
                        if c.get("asked") != helper and model is not None
                        and expected.get(str(c.get("asked"))) == model
                        and isinstance(c.get("at"), int | float)
                        and probe.started <= float(str(c["at"])) <= end})
        if other:
            return SUBAGENT, "fail", (f"while the helper ran, the gateway got "
                                      f"{', '.join(other)}, not {helper}: the name was changed")
        if helper in probe.models:
            return SUBAGENT, "fail", (f"the tool used {helper} for the helper, but the gateway "
                                      "never got that name")
        return SUBAGENT, "not tried", (f"the gateway got no call for {helper}: the model may "
                                       "not have started the helper agent")
    answers = [c for c in probe.calls if c.get("helper")]
    if not answers and helper in probe.models:
        # What the tool asked for is not what a server got: only an answer proves that.
        return SUBAGENT, "not tried", (f"the tool counts {helper}; no answer of the helper is "
                                       "in its output")
    if not answers:
        return SUBAGENT, "not tried", "no answer came from a helper agent"
    want = expected.get(helper, helper)
    if all(_same(c.get("answered"), want) for c in answers):
        return SUBAGENT, "pass", f"{len(answers)} answers of the helper agent, from {helper}"
    return SUBAGENT, "fail", "the helper agent was answered by another model than its own"


def checks(results: Sequence[TaskResult], gateway_log: Sequence[Call] | None,
           expected: Mapping[str, str], wanted: Limits,
           served: Mapping[str, int] | None = None, helper: str | None = None,
           all_tasks: bool = True, log_problem: str = "") -> list[Check]:
    """`gateway_log`: the calls of the gateway's log (Route A), or None: then the calls are
    the answers in the tool's own output (Route B). `expected`: the name asked -> the model
    that must answer. `served`: per role, how many models its server lists (-1: the list
    could not be read). `log_problem`: why the gateway's log of Route A could not be read;
    the checks that need it are then `not tried`, never `fail`."""
    log_problem = log_problem or "; ".join(
        f"{r.id}: {r.unread}" for r in results if r.unread)
    if log_problem:
        found = limits(results, [], wanted)
        return [multi_step(results, all_tasks),
                (IDENTITY, "not tried", log_problem),
                found if found[1] == "fail" else (LIMITS, "not tried", log_problem),
                subagent(results, None, expected, None) if helper is None else
                (SUBAGENT, "not tried", log_problem)]
    calls = list(gateway_log) if gateway_log is not None else [
        call for result in results for call in result.calls]
    return [multi_step(results, all_tasks),
            identity(calls, expected, gateway_log is not None, served),
            limits(results, calls, wanted),
            subagent(results, gateway_log, expected, helper)]
