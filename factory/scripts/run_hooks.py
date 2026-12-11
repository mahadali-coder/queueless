"""The run events of the hooks: a session starts, a person steps in, a session ends.

hook_core.py calls these. They keep a record (events and the small files of .factory/log/);
they never fail the session. Nothing here knows an AI tool.
"""
from __future__ import annotations

import json
import os
import shlex
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import agent_identity
import events
import stop_loop
import usage

ENV_FILE = "CLAUDE_ENV_FILE"       # Claude Code's file of exports for later shell commands
# Claude Code's own notice that a background helper agent has finished (seen in 2.1.299). It
# comes as a new prompt turn, but no person sent it. Only "does the prompt start with this" is
# asked, in memory; nothing of the text is kept.
HELPER_NOTICE = "<task-notification>"
GATE_WINDOW = 1024 * 1024       # the last gate is looked for in the last 1 MB of the log
NO_GATE = "No full gate ran in this session"
NO_GATE_IN_WINDOW = "No full gate of this session in the last 1 MB of the log"
Result = tuple[int, str, str]          # exit code, standard output, standard error


def agent_env(payload: Mapping[str, object], root: Path,
              environ: Mapping[str, str]) -> dict[str, str]:
    """The environment for the gate and the events, so they say which task, run, session and
    who. The run is the one the start hook made; with none, the events say so."""
    session = payload.get("session_id")
    env = {**environ, "FACTORY_SESSION_ID": stop_loop.safe_id(session),
           "FACTORY_ACTOR": environ.get("FACTORY_ACTOR") or "agent"}
    run = stop_loop.read_run_id(root, session)
    if run:
        env["FACTORY_RUN_ID"] = run
    else:
        env.pop("FACTORY_RUN_ID", None)
    env.update(events.ids(root, env))
    return env


def start(payload: Mapping[str, object], root: Path, environ: Mapping[str, str]) -> Result:
    """A session starts or resumes: remember its start commit, make or find its run."""
    session = payload.get("session_id")
    stop_loop.record_start(root, session)
    resumed = stop_loop.read_run_id(root, session) is not None
    stop_loop.run_id(root, session)
    env = agent_env(payload, root, environ)
    events.write_event(root, "run_started", {"resumed": resumed}, env)
    path = environ.get(ENV_FILE)
    lines, note = _identity(root, environ) if path else ("", "")
    give_ids(path, env, lines)
    return 0, note, ""


def _identity(root: Path, environ: Mapping[str, str]) -> tuple[str, str]:
    """Issue #340: the lines that give the agent's shell its own GitHub login, and the note
    Claude Code shows the agent (where to point the person when the token is refused), or
    ("", "")."""
    home = Path(environ.get("HOME") or Path.home())
    try:
        lines = agent_identity.session_lines(root, home)
        return (lines, agent_identity.session_note(root, home)) if lines else ("", "")
    except (OSError, ValueError):
        return "", ""


def give_ids(path: str | None, env: Mapping[str, str], more: str = "") -> None:
    """Claude Code runs the lines of the file in CLAUDE_ENV_FILE before each later shell
    command of the session (seen in 2.1.299). So a gate or a checker the agent runs by hand
    carries the run, the session and the role too. IDs only; never the task, which follows
    the branch. Nothing when the tool gives no such file; never through a link. `more`: the
    agent identity's lines (agent_identity.session_lines), which hold no token."""
    if not path:
        return
    lines = [f"export {name}={shlex.quote(env[name])}\n" for name in
             ("FACTORY_RUN_ID", "FACTORY_SESSION_ID", "FACTORY_ACTOR") if env.get(name)]
    lines.append(more)
    fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        size = os.fstat(fd).st_size
        last = os.pread(fd, 1, size - 1) if size else b"\n"
        os.write(fd, ("" if last == b"\n" else "\n").encode() + "".join(lines).encode("utf-8"))
    finally:
        os.close(fd)


def prompt(payload: Mapping[str, object], root: Path, environ: Mapping[str, str]) -> Result:
    """A person sent a prompt. Only the count is kept, never the text. The first prompt starts
    the work; each one after it is a person stepping in. The tool's notice that a background
    helper finished is not a person's prompt, and is not counted."""
    text = payload.get("prompt")
    if isinstance(text, str) and text.lstrip().startswith(HELPER_NOTICE):
        return 0, "", ""
    refused, notes = _budget(root, environ)
    if refused:
        events.write_event(root, "budget_refused", refused[1], agent_env(payload, root, environ))
        return 2, "", refused[0]
    count = stop_loop.count_prompt(root, payload.get("session_id"))
    if count > 1:
        events.write_event(root, "human_interaction", {"count": count - 1},
                           agent_env(payload, root, environ))
    return 0, "", " ".join(notes)


def _budget(root: Path, environ: Mapping[str, str]
            ) -> tuple[tuple[str, dict[str, object]] | None, list[str]]:
    """The spending limit (budget.py): the refusal line and its event data when a limit is
    reached, and the notes to print. A check that cannot work lets the prompt through with one
    line; it never blocks the prompt itself."""
    try:
        import budget  # here, so the other hooks do not load the report modules
        hit, notes = budget.evaluate(root, environ, datetime.now(UTC))
        if hit is None:
            return None, notes
        period, used, limit = hit
        return (budget.refusal(root, environ, hit),
                {"period": period, "spent_usd": used, "limit_usd": limit}), notes
    except Exception:
        return None, ["budget: the check could not run, so the limit was not checked; "
                      "the prompt goes through."]


def _tail(root: Path) -> tuple[list[dict[str, object]], bool]:
    """The lines in the last GATE_WINDOW bytes of the log, and whether the log is longer
    (so that earlier lines were not read). A first line cut in the middle is left out."""
    log = root / ".factory" / "log" / "events.jsonl"
    try:
        with log.open("rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            cut = size > GATE_WINDOW
            handle.seek(max(0, size - GATE_WINDOW))
            raw = handle.read()
    except OSError:
        return [], False
    if cut:
        raw = raw.partition(b"\n")[2]
    found: list[dict[str, object]] = []
    for chunk in raw.split(b"\n"):
        try:
            item = json.loads(chunk.decode("utf-8"))
        except ValueError:
            continue
        if isinstance(item, dict):
            found.append(item)
    return found, cut


def last_gate(root: Path, session: str) -> str | None:
    """The result of this session's last full gate: fail if one of its steps failed.
    None when no full gate of this session is in the last 1 MB of the log."""
    found, _ = _tail(root)
    steps: dict[str, object] = {}
    for line in reversed(found):
        data = line.get("data")
        if (line.get("event") != "check_step" or line.get("session_id") != session
                or not isinstance(data, dict) or data.get("mode") != "full"):
            continue
        step = data.get("step")
        if not isinstance(step, str) or step in steps:
            break               # a step seen twice: the run before the last one starts here
        steps[step] = data.get("result")
    if not steps:
        return None
    return "fail" if "fail" in steps.values() else "pass"


def gate_reason(root: Path, session: str) -> str:
    """Why `last_gate` found none: the log is longer than the part that is read, or no gate ran."""
    return NO_GATE_IN_WINDOW if _tail(root)[1] else NO_GATE


def end(payload: Mapping[str, object], root: Path, environ: Mapping[str, str]) -> Result:
    """The session ends: what its models used (usage.py), then the tool's reason, the last
    full gate, and the number of prompts."""
    env = agent_env(payload, root, environ)
    reason = payload.get("reason")
    label = (reason if isinstance(reason, str) and 0 < len(reason) <= events.LABEL_MAX
             and events.LABEL_CHARS.fullmatch(reason) else None)
    gate = last_gate(root, env["FACTORY_SESSION_ID"])
    why = []
    if label is None:
        why.append("The tool gave no end reason that is a short label")
    if gate is None:
        why.append(gate_reason(root, env["FACTORY_SESSION_ID"]))
    record = payload.get("transcript_path")
    try:
        usage.collect(root, Path(record) if isinstance(record, str) and record else None, env)
    except Exception:       # the usage is a record too: it never stops the end of the run
        pass
    events.write_event(root, "run_finished",
                       {"end_reason": label, "gate": gate,
                        "prompts": stop_loop.read_prompts(root, payload.get("session_id"))},
                       env, ". ".join(why) or None)
    return 0, "", ""
