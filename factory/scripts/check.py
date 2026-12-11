"""The gate. Runs the checks of one mode and says pass (exit 0) or fail (exit 2)."""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import resource
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import IO

import changelog_check
import eval_models
import events
import factory_tests
import gate_parts
import pass_stamp
import progress_check
import push_check
import release_tree
import routing
import secret_settings
import spec_rules

# Imported by name: main's `config_file` keyword (kept for its callers) would hide the module.
from config_file import read_config  # the reader of .factory/config.env

GATE = Path(__file__).resolve().parents[2]
STEPS = ("lint", "typecheck", "test", "secret_scan", "dep_audit")
SETTING = {"lint": "LINT_CMD", "typecheck": "TYPECHECK_CMD", "test": "TEST_CMD",
           "secret_scan": "SECRET_SCAN_CMD", "dep_audit": "DEP_AUDIT_CMD"}
MAX_LINES = 50
# In CI nobody can run a failed step's own command, so the whole output of a failed gate goes
# to this file in the runner's temp folder; factory-check.yml keeps it as the artifact
# `gate-output` (issue #33). Outside GitHub Actions nothing is written.
GATE_OUTPUT_FILE = "gate-output.txt"


class ConfigError(Exception):
    """The settings file asks for something the gate does not know."""


@dataclass
class StepResult:
    step: str
    result: str       # pass | fail | skipped | not_run (it had nothing to judge with)
    detail: str       # the reason (or the warnings of a pass). Shown to the person. Never logged.
    duration_ms: int
    cpu_ms: int = 0   # user plus system CPU time of the step's child processes
    why: str = ""     # a short reason shown on the step's own line (issue #323). Never logged.


def children_cpu_ms() -> int:
    """CPU time so far of the child processes this gate has waited for, in milliseconds."""
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    return int((used.ru_utime + used.ru_stime) * 1000)


def cpu_since(start: int, result: StepResult) -> StepResult:
    return replace(result, cpu_ms=max(0, children_cpu_ms() - start))


def required_steps(config: Mapping[str, str]) -> tuple[str, ...]:
    """The steps that must run. All five unless the settings say otherwise."""
    if "REQUIRED_STEPS" not in config:
        return STEPS
    names = tuple(config["REQUIRED_STEPS"].split())
    unknown = [name for name in names if name not in STEPS]
    if unknown:
        raise ConfigError(f"REQUIRED_STEPS names unknown step(s): {', '.join(unknown)}. "
                          f"Known steps: {' '.join(STEPS)}")
    return names


ENV: dict[str, str] = {}     # set once by main(); used for every child process
# FACTORY_PROGRESS=1 (the installer sets it) or a terminal: a full run says each step as it
# starts, so a run of many minutes is not silent (issue #258). The steps never see the setting.
PROGRESS = "FACTORY_PROGRESS"
SAY_STEPS: list[bool] = [False]     # set by main() for each run


# FACTORY_PROGRESS=1 only: a step that runs long says how far it is, one line at most every
# PROGRESS_SECONDS (issue #386), from what it printed so far: pytest's last `[ nn%]`, or how many
# lines. Never the text itself, which may hold a secret. The report gets the output as before.
STREAM: list[bool] = [False]        # set by main() for each run
PROGRESS_SECONDS = 30
TICK_SECONDS = 1.0
CLOCK = time.monotonic              # tests give their own
PERCENT = re.compile(r"\[\s*(\d{1,3})%\]\s*$")


def running_line(step: str, seconds: float, lines: Sequence[str]) -> str:
    whole = int(seconds)
    line = f"running  {step} ({whole // 60} min {whole % 60} s)"
    for text in reversed(lines):
        found = PERCENT.search(text)
        if found:
            return f"{line}: pytest at {found.group(1)}%"
    return f"{line}: {len(lines)} lines of output" if lines else line


def announce(step: str) -> None:
    if SAY_STEPS[0]:
        print(f"start    {step}", file=sys.stderr, flush=True)


def set_env(gate: Path) -> None:
    """Children get FACTORY_GATE, and no GIT_* variable that could point at another repository.

    GIT_INDEX_FILE stays: inside a commit hook it names the index that is being committed.
    """
    ENV.clear()
    ENV.update({key: value for key, value in os.environ.items()
                if not key.startswith("GIT_") or key == "GIT_INDEX_FILE"})
    ENV["FACTORY_GATE"] = str(gate)
    ENV.pop(PROGRESS, None)


def _env() -> dict[str, str] | None:
    return ENV or None


def run_command(command: str, cwd: Path, step: str | None = None) -> tuple[int, str]:
    if step is not None and STREAM[0]:
        return run_watched(command, cwd, step)
    done = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True, env=_env(),
                          errors="replace", check=False)
    return done.returncode, (done.stdout + done.stderr).strip()


def _drain(stream: IO[str] | None, into: list[str]) -> None:
    if stream is not None:
        for line in iter(stream.readline, ""):
            into.append(line)


def run_watched(command: str, cwd: Path, step: str) -> tuple[int, str]:
    """run_command's answer (the output, then the errors, whole), and meanwhile one progress
    line on standard error at most every PROGRESS_SECONDS."""
    child = subprocess.Popen(command, shell=True, cwd=cwd, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, env=_env(), errors="replace")
    out: list[str] = []
    err: list[str] = []
    readers = [threading.Thread(target=_drain, args=(child.stdout, out), daemon=True),
               threading.Thread(target=_drain, args=(child.stderr, err), daemon=True)]
    for reader in readers:
        reader.start()
    start = last = CLOCK()
    while True:
        try:
            child.wait(timeout=TICK_SECONDS)
            break
        except subprocess.TimeoutExpired:
            pass
        now = CLOCK()
        if now - last >= PROGRESS_SECONDS:
            print(running_line(step, now - start, [*out, *err]), file=sys.stderr, flush=True)
            last = now
    for reader in readers:
        reader.join()
    return child.returncode, ("".join(out) + "".join(err)).strip()


def empty_step(step: str, required: tuple[str, ...]) -> StepResult:
    """A step with no command: a failure when required, otherwise skipped."""
    name = SETTING[step]
    if step in required:
        return StepResult(step, "fail", f"{name} is empty, but {step} is a required step. "
                          "Set it in .factory/config.env.", 0)
    return StepResult(step, "skipped", f"{name} is empty and {step} is not required", 0)


def run_configured(step: str, config: Mapping[str, str], required: tuple[str, ...],
                   root: Path) -> StepResult:
    command = config.get(SETTING[step], "")
    if not command:
        return empty_step(step, required)
    return run_step(step, command, root)


def run_step(step: str, command: str, root: Path) -> StepResult:
    announce(step)
    cpu = children_cpu_ms()
    start = time.monotonic()
    code, output = run_command(command, root, step)
    took = int((time.monotonic() - start) * 1000)
    if code == 0:
        # A passing step keeps only its warnings and notes, so a person still sees them.
        warnings = [line for line in output.splitlines()
                    if line.startswith(("warning:", "note:"))]
        return cpu_since(cpu, StepResult(step, "pass", "\n".join(warnings), took))
    return cpu_since(cpu, StepResult(step, "fail", f"$ {command}\n{output}\n(exit {code})",
                                     took))


HERE = Path(__file__).resolve().parent      # factory/scripts of the gate itself


def base_problem(root: Path, base: str) -> str | None:
    """The scanner exits 0 on a range git cannot read, so the range is checked here first."""
    if not base:
        return None
    done = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "--quiet",
                           f"{base}^{{commit}}"], capture_output=True, check=False, env=_env())
    if done.returncode == 0:
        return None
    return (f"cannot find '{base}' in this repository. Run: git fetch origin,\n"
            "or, in a new repository, push the default branch first (see the install guide).\n"
            "To check the whole history instead, give this run an empty base: "
            "CHECK_BASE= make check")


def never_pushed(root: Path, remote: str) -> bool:
    """`remote` is a configured remote and git holds no ref of it: nothing was ever pushed to it
    or fetched from it (issue #381). Read from this clone only: no network."""
    if not remote or remote.startswith("-"):
        return False
    known = subprocess.run(["git", "-C", str(root), "remote"], capture_output=True, text=True,
                           check=False, env=_env())
    if known.returncode != 0 or remote not in known.stdout.split():
        return False
    refs = subprocess.run(["git", "-C", str(root), "for-each-ref", "--count=1",
                           f"refs/remotes/{remote}/"], capture_output=True, text=True,
                          check=False, env=_env())
    return refs.returncode == 0 and not refs.stdout.strip()


def unpushed_base(root: Path, base: str) -> tuple[str, str | None]:
    """The base from the settings (BASE_REF), and a line when that base is not here (issue
    #380). Before main is first pushed `origin/main` does not exist: the run then checks the
    whole history, as `CHECK_BASE=` does, and says so in one line instead of failing on git's
    "cannot find". Only when the remote has no ref at all (issue #381): a base git does not know
    for another reason (a typo such as origin/mian, a branch never fetched, a remote that is not
    there) fails as before, so the rules that read the base cannot stop unnoticed. A base given
    with --base or CHECK_BASE is used as given."""
    if base_problem(root, base) is None:
        return base, None
    remote, _, branch = base.partition("/")
    if not branch or not never_pushed(root, remote):
        return base, None
    return "", (f"note: {base} is not here yet: {branch} is not pushed yet (push it with: "
                f"git push -u {remote} {branch}; or git fetch {remote}), so this run checks the "
                "whole history instead, as CHECK_BASE= does")


def copy_tracked(root: Path, target: Path) -> None:
    """Copy the tracked files as they are on disk. Ignored files, such as .env, stay behind."""
    names = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True,
                           check=True, env=_env()).stdout
    for raw in names.split(b"\0"):
        if not raw:
            continue
        name = os.fsdecode(raw)
        source = root / name
        if source.is_symlink() or not source.is_file():
            continue
        copy = target / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, copy)


def _git_out(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          check=True, env=_env()).stdout.strip()


FACTORY_SCAN_SETTINGS = HERE.parent / "gitleaks.toml"


def scan_flags(settings: Path = FACTORY_SCAN_SETTINGS, baseline: Path | None = None) -> str:
    """The scanner's settings come from the gate, and what it finds is never printed whole."""
    flags = f"--no-banner --redact -v --ignore-gitleaks-allow -c {shlex.quote(str(settings))}"
    if baseline is not None:
        flags += f" --baseline-path {shlex.quote(str(baseline))}"
    return flags


def copy_names(root: Path, target: Path, names: Sequence[str]) -> None:
    """Copy these files as they are on disk. A name that is no longer a file is left out."""
    for name in names:
        source = root / name
        if source.is_symlink() or not source.is_file():
            continue
        copy = target / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, copy)


def copy_to_scan(mode: str, root: Path, files: Path,
                 names: Sequence[str] | None = None) -> None:
    """The files to scan, in `files`: what is staged (commit mode), the changed files on disk
    (quick mode, given as `names`; None: every tracked and new file) or what git tracks. Every
    .gitleaksignore of the change is left out."""
    files.mkdir()
    if mode == "commit":
        _git_out(root, "checkout-index", "-a", f"--prefix={files}/")   # what is staged
    elif mode == "quick":
        copy_names(root, files, tracked_files(root) + new_files(root) if names is None
                   else names)
    else:
        copy_tracked(root, files)
    for found in files.rglob(".gitleaksignore"):
        found.unlink()


def scan_texts(scanner: str, texts: Mapping[str, str]) -> tuple[int, str]:
    """Scan these texts and nothing else: each is one file of an empty throwaway folder.

    For a text that is about to be sent somewhere: the review of one document. Gives the
    scanner's exit code and its output; 0 means it found nothing.
    """
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in texts.items():
            (Path(tmp) / name).write_text(text, encoding="utf-8")
        return run_command(f"{scanner} dir . {scan_flags()}", Path(tmp))


def secret_scan(mode: str, config: Mapping[str, str], required: tuple[str, ...], root: Path,
                base: str, gate: Path, names: Sequence[str] | None = None) -> StepResult:
    """Scan copies, never the repository folder itself.

    The scanner reads .gitleaks.toml and .gitleaksignore from the folder it scans. A change
    could add either to hide a secret, so the settings come from the gate and every
    .gitleaksignore is removed from the copy before the scan. The project's own allowlist
    and baseline (secret_settings.py) are read from the gate's folder too: in CI that is the
    default branch, so a change cannot loosen the scan of itself.
    """
    scanner = config.get("SECRET_SCAN_CMD", "")
    if not scanner:
        return empty_step("secret_scan", required)
    announce("secret_scan")
    if mode == "full":
        problem = base_problem(root, base)
        if not problem and _git_out(root, "rev-parse", "--is-shallow-repository") == "true":
            problem = ("this is a shallow clone, so part of the history is missing. "
                       "Run: git fetch --unshallow")
        if problem:
            return StepResult("secret_scan", "fail", problem, 0)
    cpu = children_cpu_ms()
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        try:
            flags = scan_flags(*secret_settings.scanner_files(FACTORY_SCAN_SETTINGS, gate,
                                                               Path(tmp)))
        except secret_settings.SettingsError as error:
            return StepResult("secret_scan", "fail", str(error), 0)
        files = Path(tmp) / "files"
        copy_to_scan(mode, root, files, names)
        runs = [run_command(f"{scanner} dir . {flags}", files)]
        if mode == "full":
            # The history is read through a clone with no files checked out.
            history = Path(tmp) / "history"
            _git_out(root, "clone", "-q", "--shared", "--no-checkout", str(root), str(history))
            head = _git_out(root, "rev-parse", "HEAD")
            span = f"{_git_out(root, 'rev-parse', base)}..{head}" if base else head
            # -m: also show what a merge commit itself added.
            log_opts = shlex.quote(f"--log-opts=-m {span}")
            runs.append(run_command(f"{scanner} git . {log_opts} {flags}", history))
    took = int((time.monotonic() - start) * 1000)
    failed = [output for code, output in runs if code != 0]
    if not failed:
        return cpu_since(cpu, StepResult("secret_scan", "pass", "", took))
    if (gate / secret_settings.PROJECT_FILE).is_file() and any(
            "leaks found" not in output for output in failed):
        failed.append(f"note: the scanner's settings hold the allowlists of "
                      f"{secret_settings.PROJECT_FILE}; if the scanner could not load its "
                      "settings, look there first")
    return cpu_since(cpu, StepResult("secret_scan", "fail", "\n".join(failed), took))


def take_baseline(config: Mapping[str, str], root: Path, gate: Path) -> int:
    """Save what the scan of the tracked files finds now as the project's baseline, so the
    gate passes those findings from now on (issue #124). The same copy and settings as the
    full gate, with no old baseline. Prints one line per finding, never the secret."""
    scanner = config.get("SECRET_SCAN_CMD", "")
    if not scanner:
        print("SECRET_SCAN_CMD is empty in .factory/config.env", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        try:
            settings, _ = secret_settings.scanner_files(FACTORY_SCAN_SETTINGS, gate, Path(tmp),
                                                        baseline=False)
        except secret_settings.SettingsError as error:
            print(error, file=sys.stderr)
            return 2
        files, report = Path(tmp) / "files", Path(tmp) / "report.json"
        copy_to_scan("full", root, files)
        code, output = run_command(f"{scanner} dir . {scan_flags(settings)} --report-format json "
                                   f"--report-path {shlex.quote(str(report))}", files)
        try:
            found = json.loads(report.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"the scanner wrote no report (exit {code}):\n{output}", file=sys.stderr)
            return 2
    target = root / secret_settings.BASELINE_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    target.write_text(json.dumps(found, indent=1) + "\n", encoding="utf-8")
    for item in found:
        print(f"{item.get('File')}:{item.get('StartLine')} {item.get('RuleID')}")
    print(f"{len(found)} finding(s) saved in {secret_settings.BASELINE_FILE}. Read each one "
          "before you commit the file: the gate will not show them again at that place.")
    return 0


def changelog_record(config: Mapping[str, str]) -> StepResult | None:
    """With CHANGELOG_RECORD off, one `not run` line, as for the step record (issue #338). Only
    where the product's rules run (PRODUCT_PARTS names a part): the rule is part of their lint.
    With the record on the rule runs in lint, and this says nothing."""
    if not config.get("PRODUCT_PARTS", "").strip() or changelog_check.record_on(config):
        return None
    return StepResult("changelog", "not_run", "", 0, why=progress_check.record_reason(
        changelog_check.NO_CHANGELOG_RECORD, "CHANGELOG_RECORD", config.get("CHANGELOG_RECORD")))


def progress(root: Path, base: str, config: Mapping[str, str]) -> StepResult:
    """The progress check. STEP_RECORD comes from the gate's own settings (in CI: the main
    branch's), never from the change, and the check gets it with --step-record (issue #333)."""
    value = config.get("STEP_RECORD")
    if not progress_check.record_is_on(value):
        return StepResult("progress", "not_run", "", 0, why=progress_check.record_reason(
            progress_check.NO_STEP_RECORD, "STEP_RECORD", value))
    problem = base_problem(root, base)
    if problem:
        return StepResult("progress", "fail", problem, 0)
    cpu = children_cpu_ms()
    start = time.monotonic()
    rev_range = f"{base}..HEAD" if base else "HEAD"
    done = subprocess.run([sys.executable, str(HERE / "progress_check.py"), "--repo", str(root),
                           "--range", rev_range, "--step-record", "on"], capture_output=True,
                          text=True, check=False, env=_env())
    took = int((time.monotonic() - start) * 1000)
    if done.returncode == 0:
        return cpu_since(cpu, StepResult("progress", "pass", "", took))
    return cpu_since(cpu, StepResult("progress", "fail", (done.stdout + done.stderr).strip(),
                                     took))


def routing_step(root: Path) -> StepResult | None:
    """The routing file must follow the model scorecard. None when the project has no routing
    file. With no scorecard (or one that cannot be read) nothing is compared: `not_run` with
    an advice line, never a pass. Unknown is not zero (spec 04, R8)."""
    if not (root / routing.FILE).is_file():
        return None
    start = time.monotonic()

    def done(result: str, detail: str, why: str = "") -> StepResult:
        return StepResult("routing", result, detail, int((time.monotonic() - start) * 1000),
                          why=why)

    report = root / eval_models.REPORT
    try:
        table = routing.load(root / routing.FILE)
        found = routing.read_settings(root)
    except routing.RoutingError as error:
        return done("fail", str(error))
    try:
        card = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else None
    except (OSError, ValueError):
        return done("not_run", "warning: the model scorecard cannot be read. To make it again: "
                    f"{routing.EVAL_MODELS_COST}")
    if not isinstance(card, dict):
        return done("not_run", routing.NO_SCORECARD, routing.NO_SCORECARD_SHORT)
    lines = routing.check(table, card, found)
    if lines:
        return done("fail", "\n".join(lines))
    left = routing.unjudged(table, card, found)
    if left:
        return done("pass", "warning: " + "; ".join(left) + ".")
    return done("pass", "")


BOTS = ("dependabot[bot]", "github-actions[bot]")
NUMBER_IN_TEXT = re.compile(r"#(\d+)\b")
HOW_TO_NAME = ("Name the issue: start the branch with its number (12-short-name) and write "
               "'Closes #12' in the pull request (or 'Refs #12' if it only helps: the issue "
               "stays open).")


def issue_link(facts_path: str | None, root: Path, mode_ci: bool) -> StepResult:
    """Every piece of work starts from an issue: the pull request must name an open one.

    In CI the facts file (made by main's board.py before the gate, with a read token) says
    which issue the pull request names. Locally there is no file, so only the branch name and
    the last commit are read, and a missing number is a warning.
    """
    start = time.monotonic()

    def done(result: str, detail: str) -> StepResult:
        return StepResult("issue_link", result, detail, int((time.monotonic() - start) * 1000))

    if not mode_ci:
        branch = subprocess.run(["git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD"],
                                capture_output=True, text=True, check=False, env=_env()).stdout
        message = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%B"],
                                 capture_output=True, text=True, check=False, env=_env()).stdout
        if re.match(r"\d+-", branch.strip()) or NUMBER_IN_TEXT.search(f"{branch}\n{message}"):
            return done("pass", "")
        return done("pass", "warning: issue_link: no issue number (#n) in the branch name or "
                    f"the last commit. {HOW_TO_NAME}")
    path = Path(facts_path) if facts_path else None
    if path is None or not path.is_file():
        event = os.environ.get("EVENT")
        if event in ("push", "schedule"):     # schedule: the nightly complete stage on main
            return done("pass", "not a pull request: no issue is needed")
        if not event:
            # Another CI job that runs make check (the set-up job's install.sh): the pull
            # request's gate job, which sets EVENT, checks the link.
            return done("pass", "note: issue_link: not the pull request's gate job; the gate "
                        "checks the link")
        return done("fail", "issue_link: the facts file about the issue was not made, so the "
                    "link cannot be checked. The CI step 'facts' writes it before the gate "
                    "(ISSUE_FACTS). Look at that step, then re-run the job.")
    try:
        facts = json.loads(path.read_text(encoding="utf-8"))
        author, opened = str(facts["author"]), list(facts["open"])
        named, closed = list(facts["named"]), list(facts["closed"])
        not_issue = list(facts["not_issue"])
        left_out = int(facts.get("left_out") or 0)
    except (OSError, ValueError, KeyError, TypeError):
        return done("fail", "issue_link: the facts file cannot be read. Re-run the job.")
    if author in BOTS:
        return done("pass", f"note: issue_link: pull request opened by {author}; "
                    "no issue is needed.")
    if opened:
        return done("pass", "")
    lines = ["issue_link: this pull request names no open issue."]
    if not named:
        lines.append("No issue number was found in the branch name or in the description.")
    lines += [f"#{n} is closed. Name an open issue, or reopen it." for n in closed]
    lines += [f"#{n} is not an issue of this repository (a pull request, or no such number)."
              for n in not_issue]
    if left_out:
        lines.append(f"{left_out} more named issues were not looked at; name at most "
                     f"{len(named)}.")
    lines.append(HOW_TO_NAME)
    return done("fail", "\n".join(lines))


def lint_file(config: Mapping[str, str], root: Path, file: str) -> StepResult:
    command = config.get("LINT_FILE_CMD", "")
    patterns = config.get("LINT_FILE_GLOB", "").split()
    name = Path(file).name
    if not command or not any(fnmatch.fnmatch(name, pattern) for pattern in patterns):
        return StepResult("lint_file", "skipped", "no linter is set for this kind of file", 0)
    cpu = children_cpu_ms()
    start = time.monotonic()
    code, output = run_command(f"{command} {shlex.quote(file)}", root)
    took = int((time.monotonic() - start) * 1000)
    if code == 0:
        return cpu_since(cpu, StepResult("lint_file", "pass", "", took))
    return cpu_since(cpu, StepResult("lint_file", "fail", output, took))


# Gate parts (docs/guides/the-gate.md, "Gate parts"). The three rules of the product judge
# only backend/ and frontend/ and run only inside product_check.py, through a global command:
# each rule, with the step whose global command runs it.
PRODUCT_RULES = (("coverage of changed lines", "test"), ("file length rule", "lint"),
                 ("changelog rule", "lint"))
SHOWN_FILES = 5


@dataclass(frozen=True)
class Parted:
    """The parts of the settings and the ones this run chose, with the lines printed first."""
    parts: tuple[gate_parts.Part, ...]
    choice: gate_parts.Choice
    lines: tuple[str, ...]


def stage_line(stage: str, choice: gate_parts.Choice) -> str:
    return (f"stage: {stage}; parts run: {', '.join(choice.run) or 'none'}; "
            f"not run: {', '.join(choice.not_run) or 'none'}; "
            f"outside every part: {len(choice.outside)}")


def tracked_files(root: Path) -> list[str]:
    names = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True,
                           check=True, env=_env()).stdout
    return [os.fsdecode(raw) for raw in names.split(b"\0") if raw]


def new_files(root: Path) -> list[str]:
    """The files git does not know yet and does not ignore."""
    names = subprocess.run(["git", "-C", str(root), "ls-files", "--others", "--exclude-standard",
                            "-z"], capture_output=True, check=True, env=_env()).stdout
    return [os.fsdecode(raw) for raw in names.split(b"\0") if raw]


def changed_since(root: Path, base: str) -> list[str] | None:
    """What the change holds: the files that differ from the merge base of `base` and HEAD, on
    disk, new files included. None when there is no base or git cannot say."""
    if not base:
        return None
    return changelog_check.changed_files(root, base, untracked=True)[0]


def plan_parts(config: Mapping[str, str], required: tuple[str, ...], root: Path, gate: Path,
               mode: str, base: str, stage: str = "changed") -> Parted | None:
    """None when GATE_PARTS is empty: the gate then runs as it always did.

    Reads only the settings and git's list of changed files. Raises PartsError for a setting
    that would make a part silently never run.
    """
    parts = gate_parts.read_parts(config, gate, required)
    if not parts:
        return None
    extra = gate_parts.all_paths(config)
    if stage == "complete":
        choice = gate_parts.everything(parts, tracked_files(root))
        lines = [stage_line("complete", choice), *rule_notes(config)]
        return Parted(parts, choice, tuple(lines))
    changed: list[str] | None
    if mode == "commit":
        changed = gate_parts.staged_files(root, _env())
        why = "git could not list the staged files"
    elif mode == "quick" and not base:
        changed, why = None, "the quick check was given no base"
    elif not base:
        changed, why = None, gate_parts.NO_BASE
    else:
        # New files count, added or not (issue #140): an agent may only write a new file.
        changed, why, _ = changelog_check.changed_files(root, base, untracked=True)
    choice = gate_parts.choose(parts, changed, extra, why or gate_parts.NO_BASE)
    if changed is None:
        # Nothing to compare to: the whole tree is the change, so its files in no part count.
        choice = replace(choice, outside=gate_parts.everything(parts, tracked_files(root)).outside)
    missing = gate_parts.missing_in(root, parts)
    if missing:
        choice = replace(choice, run=tuple(part.name for part in parts), not_run=(),
                         reason="a part's path is missing in this change's tree")
    lines = [stage_line(mode if mode in ("commit", "quick", "fast") else "changed", choice)]
    if choice.reason != gate_parts.TOUCHED:
        lines.append(f"note: every part runs: {choice.reason}")
    lines += [f"warning: {setting}: '{path}' is missing in this change's tree, so every part "
              "runs. Fix the setting on the main branch." for setting, path in missing]
    if mode == "full":
        lines += rule_notes(config)
    return Parted(parts, choice, tuple(lines))


def rule_notes(config: Mapping[str, str]) -> list[str]:
    """With parts set: one line for each product rule that does not run where it runs today."""
    product = bool(config.get("PRODUCT_PARTS", "").split())
    return [f"note: {rule}: not run: it judges only backend/ and frontend/ (PRODUCT_PARTS)"
            for rule, step in PRODUCT_RULES if not (product and config.get(SETTING[step], ""))]


# Two stages (docs/guides/the-gate.md, "Two stages"). COMPLETE_STAGE says when CI runs the
# complete one: before-merge (also when empty or missing) or nightly.
COMPLETE_STAGES = ("before-merge", "nightly")
NOT_RUN_CODE = -1     # write_summary: the stage was not run
SUMMARY_HEADER = ("| Stage | Result | Parts run | Not run |", "|---|---|---|---|")


def complete_stage_problem(config: Mapping[str, str]) -> str | None:
    value = config.get("COMPLETE_STAGE", "")
    if value and value not in COMPLETE_STAGES:
        return (f"COMPLETE_STAGE is '{value}'; it must be {' or '.join(COMPLETE_STAGES)} "
                "(empty means before-merge)")
    return None


def _in_ci(environ: Mapping[str, str]) -> bool:
    # CI is read as tools.is_ci reads it: `1` or `true`, nothing else.
    return environ.get("CI", "").strip().lower() in ("1", "true")


def complete_due(config: Mapping[str, str], environ: Mapping[str, str]) -> str | None:
    """None: run the complete stage. Otherwise the line that says why it is not run.

    Outside CI it always runs: a person who asks for it gets it.
    """
    if not _in_ci(environ):
        return None
    if not config.get("GATE_PARTS", "").split():
        if not factory_tests.may_leave_out(config):
            return ("stage: complete: not run again: there are no GATE_PARTS, so the changed "
                    "stage ran every check")
        if environ.get("EVENT") != "schedule":
            return ("stage: complete: not run on this event: there are no GATE_PARTS, and the "
                    "changed stage may leave out the factory's own tests (FACTORY_TESTS); "
                    "factory-nightly runs them on main each night")
    if config.get("COMPLETE_STAGE") == "nightly" and environ.get("EVENT") == "pull_request":
        return ("stage: complete: not run on a pull request: COMPLETE_STAGE is nightly; "
                "factory-nightly runs it on main")
    return None


def write_summary(path: Path, stage: str, choice: gate_parts.Choice | None, code: int) -> None:
    """One row of the job's step summary: the stage, its result and the parts. The header is
    written once per file. Never fails the gate."""
    result = "not run" if code == NOT_RUN_CODE else ("pass" if code == 0 else "fail")
    if choice is None:
        ran, left = ("none" if code == NOT_RUN_CODE else "every step (no GATE_PARTS)"), "none"
    else:
        ran, left = ", ".join(choice.run) or "none", ", ".join(choice.not_run) or "none"
    try:
        old = path.read_text(encoding="utf-8") if path.is_file() else ""
        lines = [] if SUMMARY_HEADER[0] in old.splitlines() else [*SUMMARY_HEADER]
        lines.append(f"| {stage} | {result} | {ran} | {left} |")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(("\n" if old and not old.endswith("\n") else "") + "\n".join(lines)
                         + "\n")
    except OSError:
        print(f"warning: the step summary could not be written: {path}", file=sys.stderr)


def run_global(step: str, config: Mapping[str, str], required: tuple[str, ...], root: Path,
               choice: gate_parts.Choice) -> StepResult:
    """A global command with parts set: one that is set runs, as always. An empty one checks
    nothing, which is fine only when every changed file is inside a part."""
    if config.get(SETTING[step], ""):
        return run_configured(step, config, required, root)
    if not choice.outside:
        return StepResult(step, "skipped", "covered by the gate parts", 0)
    count = len(choice.outside)
    shown = ", ".join(choice.outside[:SHOWN_FILES])
    more = f" and {count - SHOWN_FILES} more" if count > SHOWN_FILES else ""
    return StepResult(step, "not_run", f"{step}: {count} file(s) in no part are checked by "
                      f"nothing: {shown}{more}. Set {SETTING[step]}, or add them to a part.", 0)


def run_parts(step: str, parts: Sequence[gate_parts.Part], choice: gate_parts.Choice,
              root: Path, required: tuple[str, ...]) -> list[StepResult]:
    """One result per part, named <step>:<part>. A part not chosen is `not_run`, never pass."""
    results: list[StepResult] = []
    for part in parts:
        name = f"{step}:{part.name}"
        command = part.commands.get(step, "")
        if part.name not in choice.run:
            results.append(StepResult(name, "not_run", "", 0))
        elif not command:   # read_parts already stopped the gate when the step is required
            setting = gate_parts.key(part.name, gate_parts.COMMAND_KEYS[step])
            results.append(StepResult(name, "skipped", f"{setting} is empty and {step} is not "
                                      "required", 0))
        else:
            results.append(run_step(name, command, root))
    return results


def checked_steps(steps: Sequence[str], config: Mapping[str, str], required: tuple[str, ...],
                  root: Path, parted: Parted | None) -> list[StepResult]:
    """lint, type check and test: the global command, then each part at the same place."""
    results: list[StepResult] = []
    for step in steps:
        if parted is None:
            results.append(run_configured(step, config, required, root))
            continue
        results.append(run_global(step, config, required, root, parted.choice))
        results += run_parts(step, parted.parts, parted.choice, root, required)
    return results


def run_commit(config: Mapping[str, str], required: tuple[str, ...], root: Path,
               parted: Parted | None = None, gate: Path = GATE) -> list[StepResult]:
    return [*checked_steps(("lint", "typecheck"), config, required, root, parted),
            secret_scan("commit", config, required, root, "", gate)]


def run_quick(config: Mapping[str, str], required: tuple[str, ...], root: Path, base: str,
              parted: Parted | None = None, gate: Path = GATE) -> list[StepResult]:
    """The stop hook's check: lint, type check and the secret scan of what changed since
    `base` (the session's start) and on disk. With no base every file is scanned."""
    names = changed_since(root, base)
    return [*checked_steps(("lint", "typecheck"), config, required, root, parted),
            secret_scan("quick", config, required, root, base, gate, names)]


def _shown(root: Path, ref: str, name: str) -> str | None:
    done = subprocess.run(["git", "-C", str(root), "show", f"{ref}:{name}"], capture_output=True,
                          text=True, check=False, env=_env())
    return done.stdout if done.returncode == 0 else None


def _backend_name(root: Path, ref: str) -> str | None:
    """The name in backend/pyproject.toml at `ref`: `backend` in the starter, `<x>-backend` in
    a project that setup or `make new-project` made."""
    text = _shown(root, ref, "backend/pyproject.toml")
    found = re.search(r'^name = "([^"]+)"', text or "", flags=re.M)
    return found.group(1) if found else None


def _project_name(root: Path) -> str | None:
    """The name in backend/pyproject.toml of HEAD, or of the working tree while it still says
    `backend` there (make new-project's own gate runs before the commit)."""
    head = _backend_name(root, "HEAD")
    if head == "backend":
        # make new-project's own gate runs before the commit: only the working tree is renamed.
        try:
            text = (root / "backend" / "pyproject.toml").read_text(encoding="utf-8")
        except OSError:
            text = ""
        found = re.search(r'^name = "([^"]+)"', text, flags=re.M)
        head = found.group(1) if found else None
    return head


def base_is_starter(root: Path, base: str) -> bool:
    """A project whose base is the starter's main: before its first push (issue #338)."""
    head = _project_name(root)
    return bool(base) and head not in (None, "backend") and _backend_name(root, base) == "backend"


def starter_base_line(root: Path, base: str) -> str | None:
    """Why a project's change runs the factory's tests when its base is the starter's (issue
    #338): before the first push `origin/main` is still the starter's main, and an upgrade brings
    the starter's new factory. None in the starter itself and for any other change."""
    if not base or _project_name(root) in (None, "backend"):
        return None
    if _backend_name(root, base) == "backend":
        return (f"note: the factory's tests run: the base {base} is the starter's main (before "
                "the project's first push), so every file that setup changed counts as changed")
    merged = subprocess.run(["git", "-C", str(root), "merge-base", base, "HEAD"],
                            capture_output=True, text=True, check=False, env=_env())
    if merged.returncode != 0:
        return None
    old = (_shown(root, merged.stdout.strip(), "factory/VERSION") or "").strip()
    new = (_shown(root, "HEAD", "factory/VERSION") or "").strip()
    if old and new and old != new:
        return (f"note: the factory's tests run: the change brings the starter's factory {old} "
                f"-> {new} (an upgrade), which changes control files")
    return None


RELEASE_LINE = ("note: factory/ and the other control files equal the starter release {version} "
                "(factory/RELEASE_TREE), whose CI ran the factory's tests: only those that read "
                "the project's settings run (pytest -m project_values)")
EVERY_LINE = "note: every factory test runs on this first push: {why}"
NOT_HEAD = "the push sends another commit than the one checked out (HEAD)"


def narrow_to_release(config: Mapping[str, str], root: Path, base: str,
                      changed: Sequence[str] | None, gate: Path,
                      pushes_head: bool) -> Mapping[str, str] | None:
    """A project's first push (no base, or the starter's main as base; issue #382): when its
    control files equal the starter release recorded in RELEASE_TREE (release_tree.matches),
    the settings with TEST_CMD narrowed to the factory tests that read the project's
    settings. None runs every test; on a first push one line says why. Never in the starter
    (FACTORY_TESTS=always) or the complete stage: the caller does not ask then."""
    if changed is not None and not base_is_starter(root, base):
        return None
    narrowed = factory_tests.only_project_values(config.get("TEST_CMD", ""))
    if narrowed is None:
        return None
    if not pushes_head:
        print(EVERY_LINE.format(why=NOT_HEAD), file=sys.stderr)
        return None
    same, said = release_tree.matches(root, gate, _env())
    if not same:
        print(EVERY_LINE.format(why=said), file=sys.stderr)
        return None
    print(RELEASE_LINE.format(version=said), file=sys.stderr)
    return {**config, "TEST_CMD": narrowed}


def split_factory_tests(config: Mapping[str, str], required: tuple[str, ...], root: Path,
                        base: str, stage: str, gate: Path = GATE,
                        pushes_head: bool = True) -> tuple[Mapping[str, str], list[StepResult]]:
    """FACTORY_TESTS: the settings for this run, and the `not run` lines when the factory's own
    tests are left out of TEST_CMD (factory_tests.py)."""
    rest = factory_tests.without_factory_tests(config.get("TEST_CMD", ""))
    if rest is None:
        return config, []
    changed = changed_since(root, base)
    if factory_tests.needed(config, changed, stage):
        if stage != "complete" and config.get(factory_tests.SETTING, "") != "always":
            narrowed = narrow_to_release(config, root, base, changed, gate, pushes_head)
            if narrowed is not None:
                return narrowed, []
            line = starter_base_line(root, base)
            if line:
                print(line, file=sys.stderr)
        return config, []
    lines = [StepResult("factory_tests", "not_run", "", 0, why=factory_tests.NOT_TOUCHED)]
    if not rest:
        # Then the test step checks nothing: like an empty command, that fails when required.
        if "test" in required:
            return config, [StepResult("test", "fail", f"{factory_tests.ONLY_FACTORY}, so test, a "
                                       "required step, checks nothing. Add the product's own "
                                       "tests to TEST_CMD, set FACTORY_TESTS=always, or take test "
                                       "out of REQUIRED_STEPS.", 0), *lines]
        return config, [StepResult("test", "not_run", "", 0, why=factory_tests.ONLY_FACTORY),
                        *lines]
    return {**config, "TEST_CMD": rest}, lines


def lock_pairs(config: Mapping[str, str], root: Path) -> list[str]:
    """The `pyproject.toml` files in GATE_FILES that have a `uv.lock` beside them in the change."""
    return [name for name in config.get("GATE_FILES", "").split()
            if Path(name).name == "pyproject.toml"
            and (root / Path(name).parent / "uv.lock").is_file()]


def workspace_above(name: str, root: Path) -> str | None:
    """Why `name` may not be checked on its own, or None: a `pyproject.toml` in a folder above it
    (up to the repository root) that has a `[tool.uv.workspace]` table, whatever its members say,
    or that cannot be read as TOML. uv takes such a file for the workspace root and checks the
    lock beside it, not the one beside `name`. A plain `pyproject.toml` above is fine: with real
    uv runs, only that table (not `tool.uv.sources`, not a `uv.toml`) captured a member."""
    for folder in Path(name).parent.parents:
        path = root / folder / "pyproject.toml"
        if not path.is_file():
            continue
        shown = (folder / "pyproject.toml").as_posix()
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, tomllib.TOMLDecodeError):
            return f"{shown} cannot be read as TOML, so it may be a uv workspace root"
        tool = data.get("tool")
        uv = tool.get("uv") if isinstance(tool, dict) else None
        if isinstance(uv, dict) and "workspace" in uv:
            return f"{shown} has a [tool.uv.workspace] table, so uv would check its lock"
    return None


def lock_agrees(config: Mapping[str, str], root: Path) -> StepResult | None:
    """Issue #424: the change's own `pyproject.toml` and `uv.lock` agree, checked before the gate
    brings main's `pyproject.toml` over the change's (bring_gate_files). The lock stays the
    change's own, so without this a change could edit one of the two and still pass in CI.
    `uv lock --check --offline --no-build`: no network, and no build program of the change runs.
    None when no listed pyproject.toml has a lock beside it (nothing to show)."""
    pairs = lock_pairs(config, root)
    if not pairs:
        return None
    announce("lock_agrees")
    cpu = children_cpu_ms()
    start = time.monotonic()
    problems = []
    for name in pairs:
        folder = Path(name).parent
        lock = (folder / "uv.lock").as_posix()
        above = workspace_above(name, root)
        if above:
            problems.append(f"{name} and {lock} cannot be checked: {above}. "
                            f"Take that file or its workspace table out of the repository.")
            continue
        try:
            done = subprocess.run(["uv", "lock", "--check", "--offline", "--no-build", "-q"],
                                  cwd=root / folder, capture_output=True, text=True, env=_env(),
                                  errors="replace", check=False)
        except OSError as error:
            problems.append(f"{name} and {lock}: uv could not run ({error})")
            continue
        if done.returncode != 0:
            problems.append(f"{name} and {lock} do not agree. "
                            f"Run `uv lock` in {folder.as_posix()} and commit both files.")
    took = int((time.monotonic() - start) * 1000)
    if problems:
        return cpu_since(cpu, StepResult("lock_agrees", "fail", "\n".join(problems), took))
    return cpu_since(cpu, StepResult("lock_agrees", "pass", "", took))


SKIPPED_FOLDERS = frozenset({".git", ".venv", "node_modules"})


def uv_locks(root: Path) -> list[str]:
    """Every `uv.lock` of the change: git's tracked and new files (not ignored), or, outside a
    git repository, a walk that skips `.git`, `.venv` and `node_modules`. Sorted."""
    done = subprocess.run(["git", "-C", str(root), "ls-files", "--cached", "--others",
                           "--exclude-standard", "-z"], capture_output=True, env=_env(),
                          check=False)
    if done.returncode == 0:
        names = {os.fsdecode(raw) for raw in done.stdout.split(b"\0") if raw}
    else:
        names = {path.relative_to(root).as_posix() for path in root.rglob("uv.lock")
                 if not SKIPPED_FOLDERS & set(path.relative_to(root).parts)}
    return sorted(name for name in names
                  if Path(name).name == "uv.lock" and (root / name).is_file())


def _workspace_place(found: Path, root: Path) -> str:
    if found == root:
        return "the repository root"
    if found.is_relative_to(root):
        return found.relative_to(root).as_posix()
    return "a folder outside the repository"


def ignored_locks(root: Path) -> set[str]:
    """The tracked `uv.lock` files that `.gitignore` matches (`git ls-files -ci`). A scanner that
    walks the tree, such as `osv-scanner scan source -r .`, skips them. Empty outside git."""
    done = subprocess.run(["git", "-C", str(root), "ls-files", "--cached", "--ignored",
                           "--exclude-standard", "-z"], capture_output=True, env=_env(),
                          check=False)
    if done.returncode != 0:
        return set()
    return {name for name in (os.fsdecode(raw) for raw in done.stdout.split(b"\0") if raw)
            if Path(name).name == "uv.lock"}


def lock_problem(lock: str, root: Path) -> str | None:
    """Why uv would not install from `lock` for its own folder, or None."""
    folder = Path(lock).parent
    shown = folder.as_posix()
    try:
        done = subprocess.run(["uv", "workspace", "dir", f"--project={shown}", "--offline",
                               "--no-config"], cwd=root, capture_output=True, text=True,
                              env=_env(), errors="replace", check=False)
    except OSError as error:
        return f"{lock}: uv could not run ({error})"
    answer = done.stdout.strip()
    if done.returncode != 0 or not answer:
        why = (done.stderr.strip().splitlines() or ["no answer"])[0]
        return f"{lock}: uv cannot tell which lock it installs from ({why})"
    found = Path(answer).resolve()
    if found == (root / folder).resolve():
        return None
    place = _workspace_place(found, root.resolve())
    project = (folder / "pyproject.toml").as_posix()
    if not (root / project).is_file():
        return (f"{lock} is not the lock uv installs from: {shown} has no pyproject.toml, so "
                f"for {shown} uv takes {place} and installs from its uv.lock, which the package "
                f"audit may not read. Add {project} or take {lock} out.")
    return (f"{lock} is not the lock uv installs from: for {shown} uv takes {place} as the "
            f"workspace root and installs from its uv.lock, which the package audit may not "
            f"read. Keep {shown} out of that workspace (exclude it or take the "
            f"[tool.uv.workspace] table out) and keep {project}.")


def lock_workspace(root: Path) -> StepResult | None:
    """Issue #426: every `uv.lock` of the change is the lock `uv run --project <its folder>`
    installs from, and no tracked `uv.lock` is matched by `.gitignore`. uv takes the lock of the
    workspace root it finds by walking up from the folder, so a change that adds a
    `[tool.uv.workspace]` above (or takes the folder's `pyproject.toml` away) would make the
    gate's steps install from a lock that the package audit, which names the folder's own lock,
    never reads. uv itself answers which folder is the root (`uv workspace dir`, no network, no
    build, writes nothing), so its own rules for members and exclude apply, and a workspace whose
    members carry no lock of their own passes. An ignored lock is one a scanner that walks the
    tree skips. None when the change has no `uv.lock`."""
    locks = uv_locks(root)
    if not locks:
        return None
    announce("lock_workspace")
    cpu = children_cpu_ms()
    start = time.monotonic()
    ignored = ignored_locks(root)
    problems = []
    for lock in locks:
        if lock in ignored:
            problems.append(f"{lock} is ignored by .gitignore, so a scanner that walks the tree "
                            f"skips it. Take it out of .gitignore.")
        problems += [problem for problem in (lock_problem(lock, root),) if problem]
    took = int((time.monotonic() - start) * 1000)
    if problems:
        return cpu_since(cpu, StepResult("lock_workspace", "fail", "\n".join(problems), took))
    return cpu_since(cpu, StepResult("lock_workspace", "pass", "", took))


def bring_gate_files(config: Mapping[str, str], gate: Path, root: Path) -> None:
    """Copy the settings files the gate owns over those of the change.

    In CI the gate comes from main and the change is in another folder. A change must not
    loosen lint or type check for itself by editing their settings files.
    """
    if gate.resolve() == root.resolve():
        return
    for name in config.get("GATE_FILES", "").split():
        source, target = gate / name, root / name
        if not source.is_file():
            continue
        if target.is_symlink():
            target.unlink()
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def gate_files_problem(config: Mapping[str, str]) -> str | None:
    for name in config.get("GATE_FILES", "").split():
        if Path(name).is_absolute() or ".." in Path(name).parts:
            return f"GATE_FILES: '{name}' must be a path inside the repository"
    return None


def issue_link_step(config: Mapping[str, str], root: Path) -> StepResult:
    if config.get("ISSUE_LINK") != "required":
        return StepResult("issue_link", "skipped", "ISSUE_LINK is not 'required'", 0)
    announce("issue_link")
    # The path comes from the shell's $RUNNER_TEMP: in a container job `runner.temp` of the
    # workflow is the host's path, not the one the steps see.
    temp = os.environ.get("RUNNER_TEMP")
    facts = os.environ.get("ISSUE_FACTS") or (f"{temp}/issue-facts.json" if temp else None)
    return issue_link(facts, root, _in_ci(os.environ))


# The pre-push hook's stage (issue #400): `fast` (also when empty or missing) or `full`.
PRE_PUSH_SETTING = "PRE_PUSH_STAGE"
PRE_PUSH_STAGES = ("fast", "full")
FAST_TESTS_WHY = "fast stage: no gate part the change touches has tests"
FAST_LAST_LINE = ("pre-push: fast stage (PRE_PUSH_STAGE=fast); the full check runs in CI on "
                  "the pull request. Run `make check` to run it here.")


def pre_push_stage(config: Mapping[str, str], local: Mapping[str, str]) -> str:
    """The hook's stage: .factory/local.env (this machine) wins over .factory/config.env. Both
    are control files, so an agent cannot change it. Raises ConfigError for another value."""
    value = local.get(PRE_PUSH_SETTING, config.get(PRE_PUSH_SETTING, "")) or "fast"
    if value not in PRE_PUSH_STAGES:
        raise ConfigError(f"{PRE_PUSH_SETTING} is '{value}'; it must be "
                          f"{' or '.join(PRE_PUSH_STAGES)} (empty means fast)")
    return value


def fast_tests(config: Mapping[str, str], required: tuple[str, ...], root: Path, base: str,
               parted: Parted | None) -> list[StepResult]:
    """The tests of the fast stage: the one place where the choice of affected tests plugs in
    (issue #401). Today: the test commands of the gate parts the change touches; with no parts,
    none, and one `not run` line. The full check in CI runs every test."""
    del config, base     # the affected-test choice will read them
    if parted is None:
        return [StepResult("test", "not_run", "", 0, why=FAST_TESTS_WHY)]
    return run_parts("test", parted.parts, parted.choice, root, required)


def run_fast(config: Mapping[str, str], required: tuple[str, ...], root: Path, base: str,
             gate: Path, parted: Parted | None = None) -> list[StepResult]:
    """The pre-push hook's fast stage: what the full check reads first (secret scan, progress,
    issue link), then lint, type check and the affected tests. Same order rule as run_full."""
    results = [secret_scan("full", config, required, root, base, gate)]
    announce("progress")
    results.append(progress(root, base, config))
    results.append(issue_link_step(config, root))
    results += [step for step in (lock_agrees(config, root), lock_workspace(root)) if step]
    bring_gate_files(config, gate, root)
    results += checked_steps(("lint", "typecheck"), config, required, root, parted)
    return results + fast_tests(config, required, root, base, parted)


def run_full(config: Mapping[str, str], required: tuple[str, ...], root: Path, base: str,
             gate: Path, parted: Parted | None = None, stage: str = "changed",
             pushes_head: bool = True) -> list[StepResult]:
    # Order matters. The secret scan, the progress check and the package audit read the
    # change before any program of the change runs. From the lint step on, programs and
    # settings of the change run: the frontend's install, its ESLint and its TypeScript
    # compiler, the backend's packages, and then the tests. Such a program could write to
    # the gate's folder on disk before a later step reads it. A gate folder that the
    # change's commands cannot write is not built yet. So nothing that must be trusted
    # comes after the audit.
    results = [secret_scan("full", config, required, root, base, gate)]
    announce("progress")
    results.append(progress(root, base, config))
    results += [step for step in (changelog_record(config),) if step]
    if (root / routing.FILE).is_file():
        announce("routing")
    results += [step for step in (routing_step(root),) if step]
    # The issue link reads only the facts file of the event (made by main's code), nothing of
    # the change, so it may run here.
    results.append(issue_link_step(config, root))
    # The spec steps read only files and git's change list (issue #347): they may run here.
    announce("spec_ids")
    results.append(spec_rules.ids_step(root, config))
    announce("spec_match")
    results.append(spec_rules.match_step(root, config, spec_rules.task_file_for(root), base))
    announce("spec_change")
    results.append(spec_rules.change_step(changed_since(root, base) or [], config))
    results += [step for step in (lock_agrees(config, root), lock_workspace(root)) if step]
    bring_gate_files(config, gate, root)
    results.append(run_configured("dep_audit", config, required, root))
    # The parts' commands run at the place of the global step of the same name: after the
    # package audit, as the comment above requires.
    config, left_out = split_factory_tests(config, required, root, base, stage, gate,
                                           pushes_head)
    if left_out and left_out[0].step == "test":
        # Only the global command is left out: the parts' own tests still run.
        results += checked_steps(("lint", "typecheck"), config, required, root, parted)
        results.append(left_out[0])
        if parted is not None:
            results += run_parts("test", parted.parts, parted.choice, root, required)
        return results + left_out[1:]
    results += checked_steps(("lint", "typecheck", "test"), config, required, root, parted)
    return results + left_out


GATE_RUN = re.compile(r"[A-Za-z0-9-]{1,40}")


def gate_run_id(environ: Mapping[str, str]) -> str:
    """FACTORY_GATE_RUN when it is set and well formed (a CI job sets it, so both stages of
    the job are one gate run); otherwise twelve random hex characters."""
    given = environ.get("FACTORY_GATE_RUN", "")
    return given if GATE_RUN.fullmatch(given) else secrets.token_hex(6)


def write_events(root: Path, mode: str, results: list[StepResult],
                 environ: Mapping[str, str], stage: str | None = None) -> None:
    """One line per step. Holds no command output: see the data rules. Outside the hooks the
    task still comes from the branch. Every line of one run holds the same gate_id, so the
    report can count gate runs. A full run's lines also hold the stage."""
    gate_id = gate_run_id(environ)
    environ = events.with_ids(root, environ)
    for result in results:
        data: dict[str, object] = {
            "mode": mode, "step": result.step, "result": result.result,
            "duration_ms": result.duration_ms, "gate_id": gate_id, "cpu_ms": result.cpu_ms}
        if stage is not None:
            data["stage"] = stage
        events.write_event(root, "check_step", data, environ)


def gate_output_path(environ: Mapping[str, str]) -> Path | None:
    """Where the whole output of a failed gate goes: only in a GitHub Actions job whose workflow
    asked for it (FACTORY_GATE_OUTPUT=yes) because it uploads the file as the artifact
    `gate-output`. A run that keeps no artifact must not name one."""
    if (environ.get("GITHUB_ACTIONS") == "true" and environ.get("FACTORY_GATE_OUTPUT") == "yes"
            and environ.get("RUNNER_TEMP")):
        return Path(environ["RUNNER_TEMP"]) / GATE_OUTPUT_FILE
    return None


def _write_whole_output(path: Path, lines: list[str]) -> bool:
    """Write the file fresh: the change's own tests ran before and may have planted a link
    there, which the upload would follow. A write that fails never ends the gate."""
    try:
        path.unlink(missing_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    except OSError:
        return False
    return True


CUT_MARK = "..."
FEWEST_LINES = 6       # a failed step always shows at least this many of its lines
LINE_WIDTH = 300       # a longer line (a minified file, a long assertion) is cut to this
# The fields of a secret scanner's finding that say where it is (gitleaks -v prints each
# finding as a group of "Name: value" lines, the first one "Finding:").
FINDING_FIELDS = ("File", "Line", "RuleID", "Commit")


def _narrow(line: str) -> str:
    if len(line) <= LINE_WIDTH:
        return line
    return f"{line[:LINE_WIDTH]} … ({len(line) - LINE_WIDTH} chars cut)"


def _findings(lines: Sequence[str]) -> list[str]:
    """One line per finding of a secret scan (file:line, rule, commit), then the scanner's
    count. Empty when the output holds no finding: then it is cut like any other."""
    found: list[dict[str, str]] = []
    counts: list[str] = []
    for line in lines:
        name, sep, value = line.partition(":")
        name = name.strip()
        if sep and name == "Finding":
            found.append({})
        elif sep and found and name in FINDING_FIELDS:
            found[-1][name] = value.strip()
        elif "leaks found" in line:
            counts.append(line.strip())
    rows = [f"{item.get('File', '?')}:{item.get('Line', '?')} {item.get('RuleID', '')}"
            + (f" (commit {item['Commit'][:12]})" if item.get("Commit") else "")
            for item in found]
    return [*rows, *counts] if rows else []


@dataclass
class Block:
    """The lines of one failed step: its name line first, then its reason."""
    step: str
    lines: list[str]

    @property
    def has_command(self) -> bool:
        return len(self.lines) > 1 and self.lines[1].startswith("$ ")


def _cut(block: Block, room: int) -> tuple[list[str], int]:
    """The block in at most `room` lines, and how many of its lines are left out.

    The name and the command stay, then the last lines: a tool prints its progress first and
    its reason last (issue #89). A secret scan keeps where each finding is instead."""
    lines = block.lines
    if len(lines) <= room:
        return lines, 0
    head = 2 if block.has_command else 1
    rest = lines[head:]
    if block.step == "secret_scan":
        rows = _findings(rest)
        if rows:
            tail = rows[-max(1, room - head - 1):]
            hidden = len(lines) - head - len(tail)
            return [*lines[:head], f"{CUT_MARK} {hidden} line(s) cut here; each finding "
                    "below is file:line and rule", *tail], hidden
    tail = rest[-max(1, room - head - 1):]
    hidden = len(lines) - head - len(tail)
    return [*lines[:head], f"{CUT_MARK} {hidden} line(s) cut here", *tail], hidden


def _rooms(sizes: Sequence[int], total: int) -> list[int]:
    """Lines for each block: a short block takes what it needs, and the rest is shared by the
    longer ones. Each gets at least FEWEST_LINES."""
    rooms = [0] * len(sizes)
    left = total
    order = sorted(range(len(sizes)), key=lambda index: sizes[index])
    for done, index in enumerate(order):
        share = max(FEWEST_LINES, left // (len(sizes) - done))
        rooms[index] = min(sizes[index], share)
        left -= rooms[index]
    return rooms


@dataclass
class Shown:
    lines: list[str]
    left_out: int            # lines of the whole output that are not shown
    cut: list[Block]         # the failed steps that lost lines
    notes_left_out: int      # notes of passing steps that did not fit


def shown_lines(blocks: list[Block], notes: list[str]) -> Shown:
    """The lines to print. At most MAX_LINES, unless so many steps failed that each shows
    only FEWEST_LINES. The notes of passing steps come last, as far as they fit."""
    if sum(len(block.lines) for block in blocks) + len(notes) <= MAX_LINES:
        return Shown([_narrow(line) for block in blocks for line in block.lines]
                     + [_narrow(line) for line in notes], 0, [], 0)
    shown: list[str] = []
    left_out = 0
    cut: list[Block] = []
    for block, room in zip(blocks, _rooms([len(b.lines) for b in blocks], MAX_LINES),
                           strict=True):
        part, hidden = _cut(block, room)
        shown += part
        left_out += hidden
        if hidden:
            cut.append(block)
    free = max(0, MAX_LINES - len(shown))
    dropped = max(0, len(notes) - free)
    return Shown([_narrow(line) for line in shown + notes[:free]], left_out + dropped, cut,
                 dropped)


def footer(shown: Shown, artifact: bool) -> str:
    """The last line when lines were left out: how many, and how to see them."""
    if artifact:
        return (f"{CUT_MARK} {shown.left_out} line(s) not shown. The whole output is in the "
                "artifact `gate-output` of this run.")
    parts = [f"{CUT_MARK} {shown.left_out} line(s) not shown."]
    own = [block.step for block in shown.cut if block.has_command]
    none = [block.step for block in shown.cut if not block.has_command]
    if own:
        parts.append(f"Run the `$` command of {', '.join(own)} to see all.")
    if none:
        parts.append(f"{', '.join(none)}: no command of its own; fix what is shown, then run "
                     "`make check` again.")
    if shown.notes_left_out:
        parts.append(f"{shown.notes_left_out} note(s) of passing steps did not fit.")
    return " ".join(parts)


def report(results: list[StepResult], environ: Mapping[str, str] | None = None) -> int:
    for result in results:
        shown = result.result.replace("_", " ")
        why = f" ({result.why})" if result.why else ""
        print(f"{shown:<8} {result.step}{why} ({result.duration_ms} ms)")
    blocks = [Block(result.step, [f"== {result.step} failed ==", *result.detail.splitlines()])
              for result in results if result.result == "fail"]
    notes = [line for result in results
             if result.result in ("pass", "not_run") and result.detail
             for line in result.detail.splitlines()]
    failed = bool(blocks)
    lines = [line for block in blocks for line in block.lines] + notes
    if not lines:
        return 0
    view = shown_lines(blocks, notes)
    for line in view.lines:
        print(line, file=sys.stderr)
    whole = gate_output_path(os.environ if environ is None else environ) if failed else None
    if whole is not None and not _write_whole_output(whole, lines):
        whole = None
    if view.left_out:
        print(footer(view, whole is not None), file=sys.stderr)
    return 2 if failed else 0


def pushes_head(root: Path, push_lines: str) -> bool:
    """Does every ref the pre-push hook was given send the commit checked out (HEAD)? The gate
    checks the files on disk, so only then is the checked commit the pushed one."""
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=False, env=_env()).stdout.strip()
    sent = [words[1] for words in (line.split() for line in push_lines.splitlines())
            if len(words) == 4 and not push_check.ZERO.fullmatch(words[1])]
    return bool(head) and bool(sent) and all(sha == head for sha in sent)


NO_STAMP_LINE = ("note: no pass stamp kept for the push: {name} is set, and it changes what the "
                 "check runs")


def stamp_before(name: str, root: Path, gate: Path, settings_file: Path,
                 config: Mapping[str, str], base: str) -> dict[str, str] | None:
    """The stamp key of HEAD before the steps run (issue #399, review I-1), only for a full run
    outside CI on a clean tree; None otherwise."""
    if name != "full" or _in_ci(os.environ):
        return None
    return pass_stamp.snapshot(root, gate, settings_file, config, base, _env())


def keep_stamp(name: str, code: int, before: Mapping[str, str] | None, root: Path, gate: Path,
               settings_file: Path, config: Mapping[str, str], base: str) -> None:
    """Issue #399: a passed full check keeps a stamp the pre-push hook may reuse, only when the
    key taken before the steps equals the one after (same commit, tree, gate, base; a clean
    tree both times) and no variable that changes the check is set. A failed full check or
    pre-push stage deletes it. A partial run (commit, quick, edit) never writes one, and CI
    neither writes nor reads one: CI is the gate."""
    if name not in ("full", "fast") or _in_ci(os.environ):
        return
    if code != 0:
        pass_stamp.remove(root, _env())
        return
    if name != "full":
        return
    changing = pass_stamp.changing_variable(os.environ)
    if changing:
        print(NO_STAMP_LINE.format(name=changing), file=sys.stderr)
        return
    if before is None:
        return
    after = pass_stamp.snapshot(root, gate, settings_file, config, base, _env())
    if after is not None and after == before:
        pass_stamp.write(root, after, _env())


def find_root(given: str | None) -> Path:
    if given:
        return Path(given).resolve()
    done = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True,
                          text=True, check=False, env=_env())
    return Path(done.stdout.strip() or ".").resolve()


def main(argv: list[str] | None = None, config_file: Path | None = None,
         gate: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--full", action="store_true", help="every check; used by CI and pre-push")
    mode.add_argument("--edit", metavar="FILE", help="lint one file; warns, never blocks")
    mode.add_argument("--commit", action="store_true", help="fast checks of what is staged")
    mode.add_argument("--quick", action="store_true",
                      help="lint, type check and secret scan of what changed since --base and "
                      "on disk; used by the stop hook")
    mode.add_argument("--pre-push", action="store_true",
                      help="the pre-push hook: reads git's ref lines on standard input, then "
                      "runs every check unless the push brings no new code")
    mode.add_argument("--secret-baseline", action="store_true",
                      help="save what the secret scan finds now as the project's baseline")
    parser.add_argument("--root", default=None, help="the repository to check (default: this one)")
    parser.add_argument("--base", default=None,
                        help="check commits since this point (default: BASE_REF in the settings)")
    parser.add_argument("--url", default="",
                        help="with --pre-push: the URL git pushes to (the hook's second word)")
    parser.add_argument("--stage", choices=("changed", "complete"), default=None,
                        help="with --full: the parts the change touches (changed, the default) "
                        "or every part (complete)")
    args = parser.parse_args(argv)
    if args.stage and not args.full:
        print("--stage goes with --full only", file=sys.stderr)
        return 2
    if args.url and not args.pre_push:
        print("--url goes with --pre-push only", file=sys.stderr)
        return 2
    stage = args.stage or "changed"
    push_lines = sys.stdin.read() if args.pre_push else ""
    args.full = args.full or args.pre_push
    SAY_STEPS[0] = args.full and (os.environ.get(PROGRESS) == "1" or sys.stderr.isatty())
    STREAM[0] = args.full and os.environ.get(PROGRESS) == "1"

    gate = gate or GATE
    set_env(gate)
    root = find_root(args.root)
    settings_file = config_file or gate / ".factory" / "config.env"
    config = read_config(settings_file)
    push_stage = "full"
    try:
        required = required_steps(config)
        problem = (gate_files_problem(config) or complete_stage_problem(config)
                   or factory_tests.problem(config))
        if problem:
            raise ConfigError(problem)
        if args.pre_push:
            push_stage = pre_push_stage(config, read_config(settings_file.parent / "local.env"))
    except ConfigError as error:
        print(error, file=sys.stderr)
        return 2
    unpushed = None
    if args.base is not None:
        base = args.base
    elif "CHECK_BASE" in os.environ:
        base = os.environ["CHECK_BASE"]
    else:
        base, unpushed = unpushed_base(root, config.get("BASE_REF", "origin/main"))
    if args.secret_baseline:
        try:
            return take_baseline(config, root, gate)
        except subprocess.CalledProcessError:
            print(f"the gate could not read the repository at {root}", file=sys.stderr)
            return 2

    if args.pre_push:
        skip = push_check.skip_reason(root, args.url, push_lines, _env())
        if skip:
            print(skip)
            return 0
        # A full check passed on exactly this commit, with the same gate and base (issue #399).
        reuse = pass_stamp.skip_line(
            root, pass_stamp.key(root, gate, settings_file, config, base, _env()), push_lines,
            _env())
        if reuse:
            print(reuse)
            return 0
    if unpushed and (args.full or args.quick):
        print(unpushed, file=sys.stderr)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if args.full and stage == "complete":
        why = complete_due(config, os.environ)
        if why:
            print(why)
            write_events(root, "full", [StepResult("complete_stage", "not_run", why, 0)],
                         os.environ, stage)
            if summary:
                names = tuple(config.get("GATE_PARTS", "").split())
                write_summary(Path(summary), stage,
                              gate_parts.Choice((), names, why, ()) if names else None,
                              NOT_RUN_CODE)
            return 0
    try:
        kind = ("commit" if args.commit else "quick" if args.quick
                else "fast" if push_stage == "fast" else "full")
        parted = None if args.edit else plan_parts(config, required, root, gate, kind, base,
                                                   stage)
    except gate_parts.PartsError as error:
        print(error, file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as error:
        # Without git's answer the parts cannot be chosen; running without them would hide it.
        said = error.stderr or ""
        said = said.decode(errors="replace") if isinstance(said, bytes) else said
        reason = said.strip().splitlines()[:1]
        print(f"the gate could not read the repository at {root}: {' '.join(reason)}",
              file=sys.stderr)
        return 2
    name = "" if args.edit else kind if kind in ("full", "fast") else ""
    before = stamp_before(name, root, gate, settings_file, config, base)
    try:
        if args.edit:
            result = lint_file(config, root, args.edit)
            write_events(root, "edit", [result], os.environ)
            if result.result == "fail":
                # The gate's cut, with no name line: the cut line, then the last lines,
                # where a linter sums up.
                lines, _ = _cut(Block("lint_file", ["", *result.detail.splitlines()]),
                                MAX_LINES + 1)
                for line in lines[1:]:
                    print(_narrow(line), file=sys.stderr)
            return 0
        if args.commit:
            results, name = run_commit(config, required, root, parted, gate), "commit"
        elif args.quick:
            results, name = run_quick(config, required, root, base, parted, gate), "quick"
        elif push_stage == "fast":
            ENV["FACTORY_BASE"] = base
            results, name = run_fast(config, required, root, base, gate, parted), "fast"
        else:
            ENV["FACTORY_BASE"] = base      # for the commands that check a product part
            results = run_full(config, required, root, base, gate, parted, stage,
                               pushes_head=not args.pre_push or pushes_head(root, push_lines))
            name = "full"
        write_events(root, name, results, os.environ, stage if name == "full" else None)
        for line in parted.lines if parted else ():
            print(line, file=sys.stderr)
        code = report(results)
        if summary and name == "full":
            write_summary(Path(summary), stage, parted.choice if parted else None, code)
        keep_stamp(name, code, before, root, gate, settings_file, config, base)
        return code
    except subprocess.CalledProcessError as error:
        # git could not answer, for example because this folder is not a repository.
        reason = (error.stderr or "").strip().splitlines()[:1]
        print(f"the gate could not read the repository at {root}: {' '.join(reason)}",
              file=sys.stderr)
        keep_stamp(name, 2, None, root, gate, settings_file, config, base)
        return 2
    finally:
        if push_stage == "fast" and args.pre_push:
            sys.stdout.flush()
            print(FAST_LAST_LINE, file=sys.stderr)

if __name__ == "__main__":
    sys.exit(main())
