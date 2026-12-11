"""What a hook of any AI tool does: ask the guard, lint the edited file, run the stop loop,
and log when a run starts and ends and how often a person stepped in.

Nothing here knows an AI tool. An adapter in factory/ai-tools/<tool>/ gives a `Tool`: how to
read that tool's hook input, and where that tool says the project is.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import events
import guard
import guard_secrets
import run_hooks
import stop_loop
from run_hooks import Result, agent_env

SCRIPTS = Path(__file__).resolve().parent
EVENTS = ("pre", "post", "stop", "start", "prompt", "end")
QUIET = ("start", "prompt", "end")      # hooks that only keep a record: they never fail
CONTROL = "FACTORY_GUARD_CONTROL"
# `make job`, local session: `router`; the router runs the full gate after it (Qwen Code: 60 s).
JOB_CHECKS = "FACTORY_JOB_CHECKS"
ROUTER_CHECKS = "router"
ROUTER_SKIP = "make job runs the check after the session"
BROKEN = "broken"       # the last word of a trace line when the guard could not run
NO_GUARD = "guard: the guard could not run"
Edit = Callable[[Path, Mapping[str, str], str], str]
Gate = Callable[[Path, Mapping[str, str]], tuple[int, str]]
GuardInput = Callable[[Mapping[str, object]], dict[str, object] | None]


@dataclass(frozen=True)
class Tool:
    """One AI tool, as far as the hooks need to know it."""
    name: str                               # for messages: "Claude Code"
    guard_input: GuardInput                 # the tool call in the guard's words, or None.
    #                                         For a command it may add "cwd": the folder the
    #                                         tool was told to run it in.
    root_variables: tuple[str, ...]         # variables that hold the project folder, best first
    settings_folder: str                    # ".claude": in the project and in the home folder
    project_settings: tuple[str, ...] = ()  # files in <project>/<settings_folder> with `env`
    home_settings: tuple[str, ...] = ()     # the same, in <home>/<settings_folder>
    approve: Callable[[Mapping[str, object], Path, dict[str, str]], str] | None = None
    ask: Callable[[Mapping[str, object], str], tuple[str, str]] | None = None  # #334, guard.py


def control_set_in_settings(tool: Tool, root: Path, home: Path) -> Path | None:
    """The settings file that sets FACTORY_GUARD_CONTROL, if one does.

    The AI tool gives the `env` values of a settings file to every hook. A settings file is
    something an agent could write, so the variable counts only when it comes from the shell.
    """
    paths = [root / tool.settings_folder / name for name in tool.project_settings]
    paths += [home / tool.settings_folder / name for name in tool.home_settings]
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        env = data.get("env") if isinstance(data, dict) else None
        if isinstance(env, dict) and CONTROL in env:
            return path
    return None


def _folder(payload: Mapping[str, object], root: Path) -> Path:
    """The folder the tool call runs in: what the AI tool says, or the top of the repository."""
    cwd = payload.get("cwd")
    return Path(cwd) if isinstance(cwd, str) and os.path.isdir(cwd) else root


def _named_folder(given: object, cwd: Path) -> Path:
    """The folder a tool was told to run a command in.

    Some tools let the model name the folder of a command instead of a `cd`. A relative name
    is read from the folder of the call. A name that is no folder (yet) still counts: a tool
    may make the folder first. Anything that is not a name leaves the folder of the call.
    """
    if not isinstance(given, str) or not given or "\0" in given:
        return cwd
    return Path(os.path.join(cwd, given))       # an absolute name stands alone


def _no_guard(why: str) -> str:
    return (f"{NO_GUARD} ({why}). The action is blocked. "
            "Run `make doctor`, then try again.\n")


def _under(folder: Path, path: str, cwd: Path) -> bool:
    """Is the path in the folder? Links are followed on both sides."""
    folder = Path(os.path.realpath(folder))
    return any(folder == place or folder in place.parents for place in guard.places(cwd, path))


def pre(tool: Tool, payload: Mapping[str, object], root: Path, environ: Mapping[str, str],
        home: Path) -> Result:
    """Before a command or a write: ask the guard. Exit 2 blocks."""
    data = tool.guard_input(payload)
    if data is None:
        return 0, "", ""
    env = dict(environ)
    env[guard.ROOT_SETTING] = str(root)       # the guard judges against the project, always
    # The guard reads a relative path from `cwd`. "cwd" in `data` is for here, not for the
    # guard. The guard runs in that folder when it is there. When it is not (yet), the guard
    # runs in the folder of the call and is told the folder to judge from.
    run_in = _folder(payload, root)
    cwd = _named_folder(data.pop("cwd", None), run_in)
    env.pop(guard.CWD_SETTING, None)          # only this hook sets it, never the shell
    if os.path.isdir(cwd):
        run_in = cwd
    else:
        env[guard.CWD_SETTING] = str(cwd)
    note = ""
    source = control_set_in_settings(tool, root, home)
    if source is not None and env.pop(CONTROL, None) is not None:
        note = (f"guard: {CONTROL} is set in {source}; it is ignored there. "
                f"A person sets it in the shell, before starting {tool.name}.\n")
    path = data.get("path")
    if (data["tool"] == "write" and env.get(CONTROL) != "allow" and isinstance(path, str)
            and path and _under(home / tool.settings_folder, path, cwd)):
        return 2, "", (note + f"guard: {path} is a settings file of the AI tool. "
                       "An agent does not write it.\n")
    if data["tool"] == "read":       # #344: judged here, as the read tool is called often
        return guard_secrets.hook_read(cwd, data, note)
    # A named folder that is not there: a tool may make it first, or may run the command in
    # the folder of the call. So the guard judges from both, and either "no" blocks.
    judged_from = [env]
    if guard.CWD_SETTING in env:
        judged_from.insert(0, {name: value for name, value in env.items()
                               if name != guard.CWD_SETTING})
    question = ""
    for guard_env in judged_from:
        try:
            done = subprocess.run([str(SCRIPTS / "guard.sh")], input=json.dumps(data),
                                  cwd=run_in, env=guard_env, capture_output=True, text=True,
                                  check=False)
        except OSError as error:
            return 2, "", note + _no_guard(type(error).__name__)
        if done.returncode == 2:
            return 2, "", note + done.stderr
        if done.returncode == guard.ASK_CODE and guard.asked(done.stdout):  # "" is no answer
            question = guard.asked(done.stdout)
        elif done.returncode != 0:    # a guard that cannot answer must not read as "allowed"
            return 2, "", note + _no_guard(f"exit code {done.returncode}")
    if question:        # #334: an approval label; the tool asks the person, or it blocks
        return guard.approval_answer(tool.name, tool.ask, payload, question, note)
    return 0, tool.approve(payload, root, env) if tool.approve else "", note  # cc_hook.approve


def _lint_failed(log: Path, start: int, session: str) -> bool:
    """Did this session's `check.sh --edit` log a failed lint step after byte `start`?

    The log is shared: another session may append to it at the same time, so only events of
    this session and of edit mode count.
    """
    try:
        with log.open("rb") as handle:
            handle.seek(start)
            lines = handle.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return False
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        data = event.get("data") if isinstance(event, dict) else None
        if (isinstance(data, dict) and event.get("event") == "check_step"
                and event.get("session_id") == session and data.get("mode") == "edit"
                and data.get("step") == "lint_file" and data.get("result") == "fail"):
            return True
    return False


def run_edit(root: Path, environ: Mapping[str, str], file: str,
             scripts: Path | None = None) -> str:
    """Lint one file with the gate. The warning text, or "" when the lint is clean.

    `check.sh --edit` always exits 0 and prints the linter's text on standard error only when
    the lint failed. But standard error can also hold other text, such as a `uv` warning. So
    the answer is read from the event the gate logs, not from the text.
    """
    log = root / ".factory" / "log" / "events.jsonl"
    try:
        start = log.stat().st_size
    except OSError:
        start = 0
    done = subprocess.run([str((scripts or SCRIPTS) / "check.sh"), "--edit", file], cwd=root,
                          env=dict(environ), capture_output=True, text=True, errors="replace",
                          check=False)
    if not _lint_failed(log, start, environ.get("FACTORY_SESSION_ID", "")):
        return ""
    return done.stderr.strip() or "the linter reported a problem"


def post(tool: Tool, payload: Mapping[str, object], root: Path, environ: Mapping[str, str],
         edit: Edit = run_edit) -> Result:
    """After an edit: lint that file. Warns, never blocks."""
    data = tool.guard_input(payload)
    path = data.get("path") if data else None
    if data is None or data["tool"] != "write" or not isinstance(path, str) or not path:
        return 0, "", ""
    cwd = payload.get("cwd")
    if not os.path.isabs(path) and isinstance(cwd, str) and cwd:
        path = os.path.join(cwd, path)      # the tool call's folder, not the repository's top
    warning = edit(root, agent_env(payload, root, environ), path)
    if not warning:
        return 0, "", ""
    text = "Lint warning for the file you just changed. Fix it before you finish:\n" + warning
    return 0, json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                 "additionalContext": text}}), ""


def run_gate(root: Path, environ: Mapping[str, str],
             scripts: Path | None = None) -> tuple[int, str]:
    """The quick check since the session's start (#331). Cannot start: a failed round."""
    since = stop_loop.start_commit(root, environ.get("FACTORY_SESSION_ID"))
    try:
        done = subprocess.run([str((scripts or SCRIPTS) / "check.sh"), "--quick", "--base",
                               since], cwd=root, env=dict(environ), capture_output=True, text=True,
                              errors="replace", check=False)
    except OSError as error:
        return 2, (f"The gate could not run ({type(error).__name__}: {error.strerror or error}). "
                   "Check that factory/scripts/check.sh exists and can be run, then run "
                   "`make check`.")
    reason = done.stderr.strip()
    if done.returncode != 0 and not reason:
        reason = (f"The gate failed with exit code {done.returncode} and gave no text. "
                  "Run `make check` to see why.")
    return done.returncode, reason


def stop(payload: Mapping[str, object], root: Path, environ: Mapping[str, str],
         gate: Gate = run_gate) -> Result:
    """When the agent wants to stop: the stop loop decides. In a `make job` session
    (FACTORY_JOB_CHECKS=router, exactly) the gate does not run here: the stop is allowed at
    once, one `check_step` line says it was skipped, and the router runs the gate after."""
    env = agent_env(payload, root, environ)
    if environ.get(JOB_CHECKS) == ROUTER_CHECKS:
        events.write_event(root, "check_step", {"mode": "stop", "step": "gate",
                                                "result": "skipped", "duration_ms": None},
                           env, ROUTER_SKIP)
        return 0, "", ""
    decision = stop_loop.decide(root, payload.get("session_id"),
                                bool(payload.get("stop_hook_active")),
                                lambda where: gate(where, env))
    if decision.action == "continue":
        return 2, "", decision.reason
    if decision.reason:         # a handover, or an allow the person should hear about
        return 0, json.dumps({"systemMessage": decision.reason}), ""
    return 0, "", ""


def find_root(tool: Tool, payload: Mapping[str, object], environ: Mapping[str, str]) -> Path:
    """The top of the project. The AI tool's project folder comes first: it stays the same for
    the whole session, and a command the agent runs cannot set it for a hook. The `cwd` of the
    call follows every `cd`, also into a second repository that the agent made."""
    project = next((environ[name] for name in tool.root_variables
                    if os.path.isdir(environ.get(name, ""))), "")
    start = str(project or payload.get("cwd") or os.getcwd())
    done = subprocess.run(["git", "-C", start, "rev-parse", "--show-toplevel"],
                          capture_output=True, text=True, check=False)
    return Path(done.stdout.strip() or start).resolve()


def _trace(environ: Mapping[str, str], event: str, kind: object, code: int | str) -> None:
    """One line per call, only when the smoke test asks for it. Never any content.
    The last word is the exit code, or `broken` when the guard could not run."""
    target = environ.get("FACTORY_COMPAT_TRACE")
    if not target:
        return
    try:
        with open(target, "a", encoding="utf-8") as out:
            out.write(f"{event} {kind if isinstance(kind, str) else '-'} {code}\n")
    except OSError:
        pass


def handle(tool: Tool, event: str, payload: Mapping[str, object], root: Path,
           environ: Mapping[str, str], home: Path, edit: Edit = run_edit,
           gate: Gate = run_gate) -> Result:
    if event == "pre":
        return pre(tool, payload, root, environ, home)
    if event == "post":
        return post(tool, payload, root, environ, edit)
    if event == "stop":
        return stop(payload, root, environ, gate)
    if event == "prompt":
        return run_hooks.prompt(payload, root, environ)
    if event == "end":
        return run_hooks.end(payload, root, environ)
    return run_hooks.start(payload, root, environ)   # prints a note if set up


def main(tool: Tool, argv: list[str] | None = None, stdin: str | None = None,
         environ: Mapping[str, str] | None = None, home: Path | None = None,
         edit: Edit = run_edit, gate: Gate = run_gate) -> int:
    args = sys.argv[1:] if argv is None else argv
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else home
    event = args[0] if args else ""
    if event not in EVENTS:
        print(f"hook: use one of: {' | '.join(EVENTS)}", file=sys.stderr)
        return 0
    try:
        raw = sys.stdin.buffer.read().decode("utf-8") if stdin is None else stdin
        payload = json.loads(raw)
    except ValueError:      # includes input that is not valid UTF-8
        payload = None
    if not isinstance(payload, dict):
        print("hook: the input is not a JSON object.", file=sys.stderr)
        code = 2 if event == "pre" else 0     # before a tool call: block. Otherwise never trap.
        _trace(environ, event, "-", code)
        return code
    try:
        root = find_root(tool, payload, environ)
        code, out, err = handle(tool, event, payload, root, environ, home, edit, gate)
        kind = (tool.guard_input(payload) or {}).get("tool") if event in ("pre", "post") else "-"
    except Exception as error:
        if event in QUIET:      # a record that cannot be kept never fails the session
            _trace(environ, event, "-", 0)
            return 0
        if event != "pre":
            raise
        # Before a tool call, an error in the hook must not read as "allowed". Only the kind
        # of error is named: its text can hold a part of the tool call.
        print(_no_guard(type(error).__name__).rstrip(), file=sys.stderr)
        _trace(environ, event, "-", BROKEN)
        return 2
    if out:
        print(out)
    if err:
        print(err.rstrip(), file=sys.stderr)
    # A guard that crashed blocks like a guard that said no. The trace keeps them apart.
    _trace(environ, event, kind, BROKEN if event == "pre" and NO_GUARD in err else code)
    return code
