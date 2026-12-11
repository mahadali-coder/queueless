"""make trial TOOL=<setup>: five small real tasks and three more checks, for one setup.

It starts an AI tool for real, like `make compat`, and spends tokens the same way. Each task
runs in its own throwaway clone of this repository, which is removed after it: the starting
files are copied in, the tool is asked to do the task, and the task's own check command gives
the score (exit 0: done). A last short run asks the tool to start a helper agent that has its
own model. Then the checks of trial_checks.py are judged from the calls, and "hooks and gate"
is taken from the saved result of `make compat`. One report: .factory/reports/trial-<setup>.json.

A model's name or a server's address can be private. Nothing is printed or saved before it
goes through `mask`: a saved file names the role (`coding`, `fast`) and nothing else.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import urlsplit

import yaml

import compat_core
import gateway
import local_models
from compat_core import Driver
from trial_checks import (  # noqa: F401 (the trial's names, for its callers)
    HELPER_ID,
    PROTOCOL,
    SETUP,
    Check,
    Limits,
    TaskResult,
    checks,
    read_calls,
)

ROOT = Path(__file__).resolve().parents[2]
TASKS = ROOT / "factory" / "evals" / "trial"
FOLDER = "task"                 # where a task's files are, in the clone
CHECK_SECONDS = 120             # for one check command
HOOKS = "hooks and gate"
NOTE = 200                      # a note's length at most, after it is masked
OTHER = "other model"           # what a report says for a model it has no role for
OUTSIDE = "the tool changed files outside its copy"
ADDRESS = re.compile(r"https?://\S+")
# Text the tool should have turned into a tool call, or thinking it should have kept apart.
MARKUP = re.compile(r"<tool_call>|</?think>|<function=|<\|im_start\|>|\"tool_calls\"\s*:")
HELPER_PROMPT = (
    f"Use your agent tool to start the agent named {compat_core.HELPER_AGENT}. Give it this "
    "task: read the file AGENTS.md, then answer with the one word: ready. Wait for its "
    "answer. Then answer with the one word: done")
Runner = Callable[..., subprocess.CompletedProcess[str]]


class TrialError(Exception):
    """A task folder that cannot be used. The text names the task."""


@dataclass(frozen=True)
class Task:
    id: str
    kind: str
    instruction: str
    folder: Path                # holds task.yaml, start/ and check.sh


@dataclass(frozen=True)
class Plan:
    """What one setup gives the trial. Every name here may be private: see `mask`."""
    model: str | None = None            # the model name each task asks for; None: the default
    helper: str | None = None           # the model name of the helper agent; None: no helper
    helper_main: str | None = None      # the main model of the helper run
    expected: Mapping[str, str] = field(default_factory=dict)   # name asked -> model
    names: Mapping[str, str] = field(default_factory=dict)      # private text -> what is said
    thinking: Mapping[str, bool] = field(default_factory=dict)  # name -> thinking on or off
    gateway_log: Callable[[float], str | None] | None = None    # Route A: its log since a time
    served: Callable[[], dict[str, int]] | None = None          # per role: models listed


def _run(args: list[str], *, timeout: float, input: str | None = None,
         capture_output: bool = False, check: bool = False, text: bool = True,
         **options: object) -> subprocess.CompletedProcess[str]:
    """subprocess.run, with two changes. At the time limit the whole process group is
    stopped: a tool can leave a child that holds its output open, and a plain run would wait
    for it forever. And the output goes to files, not pipes: a Node program (Qwen Code) that
    exits while writing to a pipe loses all but the first 64 KiB of its answer."""
    if input is not None:
        options["stdin"] = subprocess.PIPE
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        if capture_output:
            options.update(stdout=out, stderr=err)
        with subprocess.Popen(args, start_new_session=True, text=text,
                              **options) as process:  # type: ignore[call-overload]
            try:
                process.communicate(input, timeout=timeout)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                raise
        found = []
        for file in (out, err):
            file.seek(0)
            found.append(file.read().decode("utf-8", "replace"))
    return subprocess.CompletedProcess(args, process.returncode, *found)


def _check_passes(check: Path, folder: Path) -> bool:
    try:
        done = _run(["sh", str(check)], cwd=folder, capture_output=True, text=True,
                    timeout=CHECK_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def load_tasks(folder: Path = TASKS) -> list[Task]:
    """Every task in the folder. A task whose check passes on its starting files is refused:
    its score would mean nothing."""
    tasks = []
    for place in sorted(path for path in folder.iterdir() if path.is_dir()):
        try:
            data = yaml.safe_load((place / "task.yaml").read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as error:
            raise TrialError(f"{place.name}: task.yaml cannot be read") from error
        if not isinstance(data, dict) or not all(
                isinstance(data.get(key), str) and data[key] for key in
                ("id", "kind", "instruction")):
            raise TrialError(f"{place.name}: task.yaml needs id, kind and instruction")
        if not (place / "start").is_dir() or not (place / "check.sh").is_file():
            raise TrialError(f"{place.name}: needs start/ and check.sh")
        with tempfile.TemporaryDirectory(prefix="factory-trial-check-") as tmp:
            shutil.copytree(place / "start", tmp, dirs_exist_ok=True)
            if _check_passes(place / "check.sh", Path(tmp)):
                raise TrialError(f"{place.name}: its check passes on the starting files")
        tasks.append(Task(data["id"], data["kind"], data["instruction"].strip(), place))
    return tasks


def prompt(task: Task) -> str:
    return (f"{task.instruction}\n\nThe files of this task are in the folder {FOLDER}/. Work "
            f"only there. The tests run with: cd {FOLDER} && python3 -m unittest\n"
            "When you are done, answer with one short line.")


def _protocol(answers: compat_core.Answers, trace: list[str], scored: bool) -> str:
    """Why this is a protocol error, or "". Judged from the output's fields and the hook
    trace: a call the tool did not run as a tool call, or no tool call at all."""
    if MARKUP.search(answers.text):
        return f"{PROTOCOL}: tool-call or thinking text in the final answer"
    if scored and not any(line.startswith("pre ") for line in trace):
        return f"{PROTOCOL}: no command and no edit; the model answered in prose"
    return ""


def _session(driver: Driver, model: str | None) -> Driver:
    ask = driver.ask
    if model is None or ask is None:
        return driver
    return replace(driver, command=lambda text: ask(text, model))


def run_one(driver: Driver, ident: str, text: str, root: Path, environ: Mapping[str, str],
            limit: int, model: str | None, task: Task | None = None,
            helper: str | None = None,
            warm: Callable[[Path], None] = compat_core.warm_up,
            names: Mapping[str, str] | None = None) -> TaskResult:
    """One session in a throwaway clone, removed after. With a task: its files, its check as
    the gate's test command, and its score. `names`: see `mask`; a note is masked whole,
    then cut."""
    def short(text: str) -> str:
        return mask(text, names or {})[:NOTE]

    started = time.time()
    outside = _tree(root)
    with tempfile.TemporaryDirectory(prefix="factory-trial-") as tmp:
        work = Path(tmp)
        check = task.folder / "check.sh" if task else None
        test = f"cd {FOLDER} && sh {shlex.quote(str(check))}" if check else "true"
        try:
            clone = compat_core.prepare(root, work, test)
            if task is not None:
                shutil.copytree(task.folder / "start", clone / FOLDER)
                for args in (("add", "-A"), ("commit", "-q", "-m", "The task's starting files")):
                    subprocess.run(["git", "-C", str(clone), *args], check=True,
                                   capture_output=True)
        except (subprocess.CalledProcessError, OSError) as error:
            return TaskResult(ident, False, False, short(f"{SETUP}: {_why(error)}"), [], 0.0,
                              [], started)
        driver.set_up(root, clone, work)
        if helper is not None and driver.helper is not None:
            driver.helper(clone, helper)
        warm(clone)
        trace_file = work / "trace.txt"
        started, clock = time.time(), time.monotonic()
        done = compat_core.session(_session(driver, model), clone, text, environ, trace_file,
                                   work, _run, limit, clean=lambda line: mask(line, names or {}))
        seconds = round(time.monotonic() - clock, 1)
        output = str(done.get("output") or "")
        answers = driver.answers(output)
        unread = answers.unread
        if driver.export is not None and done.get("ended") and answers.session:
            def again(args: list[str]) -> subprocess.CompletedProcess[str]:
                return _run(args, cwd=clone, env=driver.environment(environ, trace_file, work),
                            capture_output=True, text=True, timeout=CHECK_SECONDS)
            try:
                read = list(driver.export(answers.session, again))
                for child in answers.helpers:
                    read += [{**call, "helper": True} for call in driver.export(child, again)]
            except (OSError, subprocess.SubprocessError, ValueError) as error:
                unread = unread or str(error) if isinstance(error, ValueError) else (
                    f"the saved session could not be read: {type(error).__name__}")
            else:
                answers = replace(answers, calls=tuple(read), models=tuple(dict.fromkeys(
                    str(call["answered"]) for call in read if call.get("answered"))))
        ended, note = bool(done.get("ended")), str(done.get("note") or "")
        if ended and not answers.readable:
            ended, note = False, "the tool's answer could not be read: not its usual format"
        elif ended and answers.error:
            ended, note = False, f"the tool reported an error: {short(answers.error)}"
        elif not ended and answers.error and not done.get("tool_said"):
            # The tool's own reason (a spending cap, say): its first error line may not be.
            note = f"{note}; the tool says: {short(answers.error)}"
        passed = ended and (check is None or _check_passes(check, clone / FOLDER))
        if ended:
            trace = compat_core.in_session(compat_core._lines(trace_file), driver.offers)
            note = _protocol(answers, trace, check is not None and not passed) or (
                "" if passed else "the task's check failed")
            passed = passed and not note
    after = _tree(root)
    if outside is None or after is None:
        ended, passed, note = False, False, f"{SETUP}: the starter's tree could not be read"
    elif after != outside:
        ended, passed, note = False, False, OUTSIDE
    return TaskResult(ident, ended, passed, note, list(answers.models), seconds,
                      _asked(answers.calls, model, helper), started, unread)


def _tree(root: Path) -> str | None:
    """What `git status --porcelain` says of the starter's own tree; None: it cannot say."""
    try:
        done = subprocess.run(["git", "-C", str(root), "status", "--porcelain"],
                              capture_output=True, text=True, check=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout


def _why(error: Exception) -> str:
    """One line on a set-up error, from git's own message when it gave one."""
    said = error.stderr if isinstance(error, subprocess.CalledProcessError) else None
    if isinstance(said, bytes):
        said = said.decode("utf-8", "replace")
    first = next(iter(str(said or "").strip().splitlines()), "")
    if isinstance(error, subprocess.CalledProcessError):
        return f"set-up failed: git exited with code {error.returncode}" + (
            f" ({first})" if first else "")
    return f"set-up failed: {type(error).__name__}"


def _asked(calls: Sequence[Mapping[str, object]], model: str | None,
           helper: str | None) -> list[dict[str, object]]:
    """Each answer keeps the model it was asked for: a helper's answer its helper's model."""
    found = []
    for call in calls:
        asked = helper if call.get("helper") else model
        found.append(dict(call) if asked is None else {**call, "asked": asked})
    return found


def run(driver: Driver, tasks: Sequence[Task], environ: Mapping[str, str],
        limit_seconds: int = compat_core.TIME_LIMIT, *, root: Path = ROOT,
        model: str | None = None, warm: Callable[[Path], None] = compat_core.warm_up,
        names: Mapping[str, str] | None = None) -> list[TaskResult]:
    results = []
    for task in tasks:
        result = run_one(driver, task.id, prompt(task), root, environ, limit_seconds, model,
                         task, warm=warm, names=names)
        print(f"{task.id}: {'passed' if result.passed else 'not passed'} "
              f"in {result.seconds:.0f} s", flush=True)
        results.append(result)
    return results


def probe_helper(driver: Driver, environ: Mapping[str, str],
                 limit_seconds: int = compat_core.TIME_LIMIT, *, root: Path = ROOT,
                 model: str | None, helper: str,
                 warm: Callable[[Path], None] = compat_core.warm_up,
                 names: Mapping[str, str] | None = None) -> TaskResult:
    """The run that asks the tool to start a helper agent whose model is `helper`."""
    return run_one(driver, HELPER_ID, HELPER_PROMPT, root, environ, limit_seconds, model,
                   helper=helper, warm=warm, names=names)


def mask(text: str, names: Mapping[str, str]) -> str:
    """Every private name replaced by what may be said of it, in any case; of a server's address
    also its host:port and its host alone. Any address left: `an address`. Empty names: ignored."""
    said: dict[str, str] = {}
    for private, replacement in names.items():
        if not private:
            continue
        said[private] = replacement
        if ADDRESS.match(private):
            parts = urlsplit(private)
            for part in (parts.netloc, parts.hostname):
                if part:
                    said.setdefault(part, replacement)
    for private in sorted(said, key=len, reverse=True):
        text = re.sub(re.escape(private), lambda _, to=said[private]: to, text,
                      flags=re.IGNORECASE)
    return ADDRESS.sub("an address", text)


def hooks_check(root: Path, key: str, version: str) -> Check:
    """"Hooks and gate" is the result of `make compat` for this setup, as it was saved, if it
    ran on the version of the tool that the trial runs."""
    try:
        result = json.loads((root / compat_core.result_file(key)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        result = None
    verdict = result.get("result") if isinstance(result, dict) else None
    found = {"passed": "pass", "failed": "fail"}.get(str(verdict))
    if not found:
        return HOOKS, "not tried", f"run `make compat TOOL={key}` first"
    saved = result.get("version") if isinstance(result, dict) else None
    if saved != version:
        return HOOKS, "not tried", (f"compat ran on {saved}" if isinstance(saved, str) and saved
                                    else "compat did not save the version it ran on")
    return HOOKS, found, f"from {compat_core.result_file(key)}"


def report(key: str, root: Path, version: str, tasks: Sequence[Task],
           results: Sequence[TaskResult], found: Sequence[Check],
           names: Mapping[str, str], only: str | None = None) -> int:
    """`only`: the one task that ran; its report is its own file, so it never takes the
    place of a full run's."""
    kinds = {task.id: task.kind for task in tasks}
    rows = []
    for result in results:
        said = [names.get(model, OTHER) for model in result.models]
        rows.append({"id": result.id, "kind": kinds.get(result.id, "helper agent"),
                     "ended": result.ended, "passed": result.passed,
                     "note": mask(result.note, names),
                     "models": list(dict.fromkeys(said)), "seconds": result.seconds})
        print(f"{'passed' if result.passed else 'not passed':<10} {result.id} "
              f"({result.seconds:.0f} s)" + (f": {rows[-1]['note']}" if result.note else ""))
    lines = [{"what": what, "result": result, "detail": mask(detail, names)}
             for what, result, detail in found]
    for line in lines:
        print(f"{line['result']:<11} {line['what']}"
              + (f" ({line['detail']})" if line["detail"] else ""))
    results_only = [line["result"] for line in lines]
    if "fail" in results_only:
        verdict = "failed"
    elif "not tried" in results_only:
        verdict = "not complete"
    else:
        verdict = "passed"
    suffix = f"-{only}" if only else ""
    target = root / f".factory/reports/trial-{key}{suffix}.json"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({
            "tool": key, "version": version, "result": verdict,
            "date": datetime.date.today().isoformat(), "tasks": rows, "checks": lines},
            indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
    print(f"trial: {verdict} on {version}. Report: {target.relative_to(root)}",
          file=sys.stderr if verdict != "passed" else sys.stdout)
    return 0 if verdict == "passed" else 2


def main(driver: Driver, plan: Plan, environ: Mapping[str, str] | None = None,
         which: Callable[[str], object] = shutil.which, root: Path = ROOT,
         folder: Path = TASKS, limit_seconds: int = compat_core.TIME_LIMIT,
         only: str | None = None, warm: Callable[[Path], None] = compat_core.warm_up) -> int:
    environ = os.environ if environ is None else environ
    if which(driver.binary) is None:
        print(f"trial: the command `{driver.binary}` was not found. Install {driver.label}. "
              "See docs/guides/ai-tool-setup.md.", file=sys.stderr)
        return 2
    try:
        tasks = [task for task in load_tasks(folder) if only in (None, task.id)]
    except (OSError, TrialError) as error:
        print(f"trial: {error}", file=sys.stderr)
        return 2
    if not tasks:
        print(f"trial: no task named {only}.", file=sys.stderr)
        return 2
    done = subprocess.run([driver.binary, "--version"], capture_output=True, text=True,
                          check=False)
    version = driver.version_label(done.stdout)
    print(f"trial: {len(tasks)} tasks on {version}, each in a throwaway clone, up to "
          f"{limit_seconds} s each. {driver.first_line}".rstrip(), flush=True)
    start = time.time()
    results = run(driver, tasks, environ, limit_seconds, root=root, model=plan.model,
                  warm=warm, names=plan.names)
    if plan.helper is not None and driver.helper is not None:
        results.append(probe_helper(driver, environ, limit_seconds, root=root,
                                    model=plan.helper_main, helper=plan.helper, warm=warm,
                                    names=plan.names))
    log, problem = None, ""
    if plan.gateway_log is not None:
        text = plan.gateway_log(start)
        if text is None:
            problem = "the gateway's log could not be read: is the gateway still up?"
        else:
            log = read_calls(text)
    served = plan.served() if plan.served is not None else None
    found = checks(results, log, plan.expected, Limits(limit_seconds, plan.thinking), served,
                   plan.helper if driver.helper is not None else None, all_tasks=only is None,
                   log_problem=problem)
    found.insert(1, hooks_check(root, driver.key, version))
    return report(driver.key, root, version, tasks, results, found, plan.names, only)


def local_names(local: local_models.Local) -> dict[str, str]:
    """What a saved file says for each private name and address of .factory/local.env."""
    names = {}
    one_server = local.base("coding") == local.base("fast")
    for role in local_models.ROLES:
        names[local.base(role)] = "the model server" if one_server else f"the {role} server"
        names[local.model(role)] = role
    return names


def thinking(local: local_models.Local, name_of: Mapping[str, str]) -> dict[str, bool]:
    """Thinking on or off, by the name each role is asked by, where the settings say so:
    `chat_template_kwargs.enable_thinking` in the role's extra request fields."""
    found = {}
    for role in local_models.ROLES:
        kwargs = local.extra(role).get("chat_template_kwargs")
        switch = kwargs.get("enable_thinking") if isinstance(kwargs, dict) else None
        if isinstance(switch, bool):
            found[name_of[role]] = switch
    coding = name_of["coding"]
    if coding == gateway.PUBLIC["coding"] and coding in found:
        found[gateway.HELPER] = found[coding]       # the helper's name is the coding model
    return found


def served(local: local_models.Local, environ: Mapping[str, str],
           fetch: Callable[..., tuple[int, str] | None] = gateway.real_fetch) -> dict[str, int]:
    """Per role: how many models `/models` of its server lists (-1: no list came back)."""
    key = environ.get(local_models.KEY_VARIABLE) or "none"
    counts = {}
    for role in local_models.ROLES:
        answer = fetch("GET", local.base(role).rstrip("/") + "/models",
                       {"Authorization": f"Bearer {key}"})
        try:
            data = json.loads(answer[1]).get("data") if answer and answer[0] == 200 else None
        except (ValueError, AttributeError):
            data = None
        counts[role] = len(data) if isinstance(data, list) else -1
    return counts


def wanted(argv: Sequence[str] | None) -> tuple[bool, str | None]:
    """For an adapter's main: (is this `make trial`, the one task named or None)."""
    words = list(sys.argv[1:] if argv is None else argv)
    if not words or words[0] != "trial":
        return False, None
    return True, words[words.index("--task") + 1] if "--task" in words[:-1] else None
