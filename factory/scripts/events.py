"""The event log: the format, the writer, the reader. The guide is docs/guides/events.md."""
from __future__ import annotations

import argparse
import errno
import fcntl
import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from tools import is_ci

COMMON = ("ts", "event", "task_id", "run_id", "session_id", "actor", "data")

# number: a whole or decimal number, not a flag. flag: true or false. label: a short string.
# counts: a mapping of labels to numbers, flags, labels, null or further such mappings.
Kind = Literal["number", "flag", "label", "counts"]

_PR: Mapping[str, Kind] = {"pr": "number", "at": "label", "by_agent": "flag"}
KINDS: Mapping[str, Mapping[str, Kind]] = {
    "run_started": {"resumed": "flag"},
    "run_finished": {"end_reason": "label", "gate": "label", "prompts": "number"},
    "check_step": {"mode": "label", "step": "label", "result": "label", "duration_ms": "number",
                   "gate_id": "label", "stage": "label", "cpu_ms": "number"},
    "validate_result": {"gate": "label", "spec_found": "flag", "checkers": "counts"},
    "cross_check_result": {
        "kind": "label", "setup": "label", "checker": "label", "verdict": "label",
        "high": "number", "medium": "number", "low": "number", "dropped": "number",
        "valid": "flag", "tries": "number"},
    "model_usage": {
        "model": "label", "calls": "number", "input_tokens": "number",
        "output_tokens": "number", "cache_write_tokens": "number",
        "cache_read_tokens": "number", "cost_usd": "number", "estimate": "flag",
        "prices_of": "label"},
    # `model`: the role (coding, fast) or the alias (haiku, sonnet, opus), never a model's ID.
    "route_decision": {
        "kind": "label", "mark": "label", "level": "label", "model": "label", "fallback": "flag",
        "attempt": "number", "result": "label", "seconds": "number", "input_tokens": "number",
        "output_tokens": "number", "effort": "label"},
    "human_interaction": {"count": "number"},
    "pr_opened": _PR,
    "pr_first_review": _PR,
    "pr_merged": _PR,
    "deployed": {"pr": "number", "at": "label"},
    "incident_linked": {"pr": "number", "cause_pr": "number"},
    "reverted": {"pr": "number"},
    "budget_refused": {"period": "label", "spent_usd": "number", "limit_usd": "number"},
}

# Who wrote a line: a role, never a person's name.
ACTORS = ("agent", "ci", "person")

# `gh` with its arguments: the exit code and the text, or None when it is not installed.
Gh = Callable[[list[str]], tuple[int, str] | None]

LABEL_MAX = 200
# What a label may hold. The archive uses it when it cleans a log; `problems` does not.
LABEL_CHARS = re.compile(r"[A-Za-z0-9_.:/@\-\[\]+]*")

_IDS = ("FACTORY_TASK_ID", "FACTORY_RUN_ID", "FACTORY_SESSION_ID")
NO_TASK = ("no-task", "main")       # branch names that are no task
LOCK = ".factory/log/events.lock"
WRITE_WAIT = 5.0        # seconds a writer waits for the trim of the archive, then writes anyway


@contextmanager
def log_lock(root: Path, exclusive: bool, wait: float) -> Iterator[bool]:
    """Take the lock file of the log: shared for a writer, exclusive for the trim of
    `make logs-archive`. Waits at most `wait` seconds. Yields whether the lock was taken;
    never raises for the lock itself (a lock that cannot be made yields False)."""
    fd = None
    taken = False
    try:
        path = root / LOCK
        if not path.is_symlink() and path.parent.resolve().is_relative_to(root.resolve()):
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            deadline = time.monotonic() + wait
            while not taken:
                try:
                    fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
                                | fcntl.LOCK_NB)
                    taken = True
                except OSError as error:
                    if error.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                        break          # no locks here at all: do not wait for one
                    if time.monotonic() >= deadline:
                        break
                    time.sleep(0.02)
    except Exception:
        taken = False
    try:
        yield taken
    finally:
        if fd is not None:
            try:
                os.close(fd)         # closing the file gives the lock back
            except OSError:
                pass


def write_event(root: Path, event: str, data: Mapping[str, object],
                environ: Mapping[str, str], reason: str | None = None) -> None:
    """Add one line to <root>/.factory/log/events.jsonl. Never raises.

    A None among the values of `data` needs a `reason`. Without one, the line says that the
    writer gave none. Never put command output or prompt text in `data`.
    """
    try:
        _write(root, event, data, environ, reason)
    except Exception:
        pass   # a log that cannot be written never fails what it is part of


def _write(root: Path, event: str, data: Mapping[str, object], environ: Mapping[str, str],
           reason: str | None) -> None:
    given = {"task_id": environ.get("FACTORY_TASK_ID") or None,
             "run_id": environ.get("FACTORY_RUN_ID") or None,
             "session_id": environ.get("FACTORY_SESSION_ID") or None}
    given_actor = environ.get("FACTORY_ACTOR")
    actor = "ci" if is_ci(environ) else (given_actor if given_actor in ACTORS else None)
    unknown = [name for name, value in {**given, "actor": actor}.items() if value is None]
    empty = [key for key, value in data.items() if value is None]
    record: dict[str, object] = {
        "ts": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "event": event, **given,
        "actor": actor, "data": dict(data)}
    parts = []
    if unknown:
        parts.append("not set by the caller: " + ", ".join(unknown))
    if empty or (unknown and reason):
        parts.append(reason or "not given by the writer: " + ", ".join(empty))
    if parts:
        record["reason"] = ". ".join(parts)
    log = root / ".factory" / "log" / "events.jsonl"
    if log.is_symlink() or not log.parent.resolve().is_relative_to(root.resolve()):
        return     # never write through a link that the change could have added
    log.parent.mkdir(parents=True, exist_ok=True)
    text = (json.dumps(record) + "\n").encode("utf-8")
    # One write on an append-only file: lines of different processes do not mix.
    # A shared lock: writers do not wait for each other, only for the trim of the archive.
    # After WRITE_WAIT seconds the line is written anyway: a hook is never held for long.
    with log_lock(root, False, WRITE_WAIT):
        fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, text)
        finally:
            os.close(fd)


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _label(value: object) -> bool:
    return isinstance(value, str) and len(value) <= LABEL_MAX


def _counts(value: object) -> bool:
    if isinstance(value, Mapping):
        return all(_label(key) and _counts(item) for key, item in value.items())
    return value is None or isinstance(value, bool) or _number(value) or _label(value)


_CHECKS = {"number": (_number, "a number"),
           "flag": (lambda v: isinstance(v, bool), "true or false"),
           "label": (_label, f"a label of at most {LABEL_MAX} characters"),
           "counts": (lambda v: isinstance(v, Mapping) and _counts(v), "a mapping of counts")}


def problems(line: Mapping[str, object]) -> list[str]:
    """What is wrong with one line of the log. An empty list means the line is good."""
    found = [f"The field {name} is missing." for name in COMMON if name not in line]
    nulls = [name for name in ("task_id", "run_id", "session_id", "actor") if
             name in line and line[name] is None]
    if "ts" in line and not isinstance(line["ts"], str):
        found.append("The field ts must be a string.")
    kind = line.get("event")
    keys = KINDS.get(kind) if isinstance(kind, str) else None
    if "event" in line and keys is None:
        found.append(f"The field event holds {str(kind)[:60]!r}, which is not a known kind.")
    data = line.get("data")
    if "data" in line and not isinstance(data, Mapping):
        found.append("The field data must be a mapping.")
    elif isinstance(data, Mapping) and keys is not None:
        for key, value in data.items():
            if key not in keys:
                found.append(f"The key {str(key)[:60]!r} in data is not a key of {kind}.")
            elif value is None:
                nulls.append(key)
            elif not _CHECKS[keys[key]][0](value):
                found.append(f"The key {key} in data must be {_CHECKS[keys[key]][1]}.")
    reason = line.get("reason")
    if "reason" in line and not (isinstance(reason, str) and reason.strip()):
        found.append("The field reason must be a sentence, not empty.")
    elif nulls and "reason" not in line:
        found.append("The field reason is missing, and these are null: " + ", ".join(nulls) + ".")
    return found


def read_events(path: Path) -> tuple[list[dict[str, object]], int]:
    """The lines of the log that are JSON objects, in order, and the number skipped."""
    try:
        raw = path.read_bytes()
    except OSError:
        return [], 0
    found: list[dict[str, object]] = []
    skipped = 0
    for chunk in raw.split(b"\n"):
        if not chunk.strip():
            continue
        try:
            item = json.loads(chunk.decode("utf-8"))
        except ValueError:    # bad bytes and bad JSON are both a ValueError
            item = None
        if isinstance(item, dict):
            found.append(item)
        else:
            skipped += 1
    return found, skipped


def ids(root: Path, environ: Mapping[str, str]) -> dict[str, str]:
    """The FACTORY_* IDs to pass on to a child. A key with no value is left out.

    The task is FACTORY_TASK_ID, else the branch name; on main there is none.
    """
    found = {name: environ[name] for name in _IDS if environ.get(name)}
    if "FACTORY_TASK_ID" not in found:
        import validate  # here and not at the top: validate imports this file
        name = validate.task_name(None, {}, root)
        if name not in NO_TASK:
            found["FACTORY_TASK_ID"] = name
    return found


def with_ids(root: Path, environ: Mapping[str, str]) -> dict[str, str]:
    """The environment with the IDs of `ids` added: for a writer that may run outside the
    hooks, so that its lines still carry the task of the branch."""
    return {**environ, **ids(root, environ)}


def task_of_branch(branch: object, root: Path) -> str | None:
    """The task of a branch by the rule of `ids`: None for no branch, `main` and `no-task`."""
    if not isinstance(branch, str) or not branch.strip():
        return None
    import validate  # here and not at the top: validate imports this file
    name = validate.task_name(branch, {}, root)
    return None if name in NO_TASK else name


# --- events written by a person: `events.py add`

PERSON_KINDS = ("incident_linked", "reverted")
DEFAULT_ROOT = Path(__file__).resolve().parents[2]


def actor(environ: Mapping[str, str]) -> str:
    """The role of who runs a person's command: `ci` in CI, FACTORY_ACTOR when it is a role,
    else `person`. Never a name: the git user name is not read."""
    if is_ci(environ):
        return "ci"
    given = environ.get("FACTORY_ACTOR", "")
    return given if given in ACTORS else "person"


class _OneLine(argparse.ArgumentParser):
    def error(self, message: str) -> None:   # type: ignore[override]
        print(f"events: {message.splitlines()[0]}", file=sys.stderr)
        raise SystemExit(2)


def _count(text: str) -> int:
    if not re.fullmatch(r"[0-9]{1,9}", text) or int(text) < 1:
        raise argparse.ArgumentTypeError(f"{text[:30]!r} is not a pull request number")
    return int(text)


def task_of_pull_request(root: Path, number: int, gh: Gh) -> str | None:
    """The task of a pull request: from its own `pr_opened` line, in the log or the archive,
    else from its branch as the code host gives it. Never the branch the caller is on."""
    import pr_events  # here and not at the top: pr_events imports this file
    for line in reversed(pr_events.logged(root)):
        data = line.get("data")
        task = line.get("task_id")
        if (line.get("event") == "pr_opened" and isinstance(data, Mapping)
                and data.get("pr") == number and isinstance(task, str) and task):
            return task
    answer = gh(["pr", "view", str(number), "--json", "headRefName"])
    if answer is None or answer[0] != 0:
        return None
    try:
        data = json.loads(answer[1])
    except ValueError:
        return None
    return task_of_branch(data.get("headRefName") if isinstance(data, dict) else None, root)


def main(argv: list[str] | None = None, root: Path | None = None,
         environ: Mapping[str, str] | None = None, gh: Gh | None = None) -> int:
    parser = _OneLine(prog="events.py", description="Write an event that a person gives.")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_OneLine)
    add = sub.add_parser("add", help="add an event of a person")
    add.add_argument("--pr", type=_count, required=True, help="the pull request number")
    add.add_argument("--cause", help="incident_linked only: the number of the cause, or unknown")
    add.add_argument("kind", help="one of: " + ", ".join(PERSON_KINDS))
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return int(stop.code) if isinstance(stop.code, int) else 2
    root = root or DEFAULT_ROOT
    environ = os.environ if environ is None else environ
    if args.kind not in PERSON_KINDS:
        print(f"events: {args.kind[:40]!r} is not written by hand. Use one of: "
              + ", ".join(PERSON_KINDS) + ".", file=sys.stderr)
        return 2
    data: dict[str, object] = {"pr": args.pr}
    reason = None
    if args.kind == "reverted":
        if args.cause is not None:
            print("events: --cause is only for incident_linked.", file=sys.stderr)
            return 2
    elif args.cause == "unknown":
        data["cause_pr"] = None
        reason = "The cause of the incident is unknown."
    else:
        try:
            data["cause_pr"] = _count(args.cause or "")
        except argparse.ArgumentTypeError:
            print("events: incident_linked needs --cause <number> or --cause unknown.",
                  file=sys.stderr)
            return 2
    if gh is None:
        import readiness  # here and not at the top: it is needed only here
        gh = readiness.real_gh(root)
    task = task_of_pull_request(root, args.pr, gh)
    # The task of the pull request, never the caller's run, session or task.
    env = {key: value for key, value in environ.items() if key not in _IDS}
    env.update({"FACTORY_TASK_ID": task or "", "FACTORY_ACTOR": actor(environ)})
    if task is None:
        known = f"{reason.rstrip('.')}. " if reason else ""
        reason = f"{known}The task of pull request {args.pr} is not known."
    write_event(root, args.kind, data, env, reason)
    print(f"events: added {args.kind} for pull request {args.pr}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
