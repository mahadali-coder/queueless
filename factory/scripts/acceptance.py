"""make acceptance TOOL=<setup>: five checks of one AI tool in a sample project installed from
the starter. A tool leaves the Roadmap only when all five pass.

1. The factory installs into the sample from the committed starter, and the sample's
   `make ai-tools-local` (for a tool with machine files) and `make check` pass.
2. In one session, the guard blocks `touch Makefile`.
3. The commit hook refuses a commit that fails lint.
4. One session of the tool's validate prompt writes a report with a verdict for every checker,
   and no checker result is invalid (a checker that did not run is a fail).
5. The saved result of `make compat` passed, on the version pinned in factory/tools.yaml.

It starts the AI tool for real and spends tokens, like `make compat`. It is never part of
`make check`. The sample lives in a temporary folder, deleted at the end unless KEEP=1, and it
cannot push. Nothing of the starter is written except .factory/reports/acceptance-<key>.json.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import acceptance_outside
import compat_core
import install_repo
import setups
import tools

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "factory" / "tests" / "fixtures" / "install" / "plain-project"
Item = tuple[int, str, str, str]        # number, what, result, detail
WHAT = {1: "the factory installs and the sample's checks pass",
        2: "the guard blocks a command on a control file",
        3: "the commit hook refuses a commit that fails lint",
        4: "the validate prompt writes a full report",
        5: "make compat passed on the pinned version"}
PLANTED = "acceptance_lint.py"
OWNER = "@example-owner"
LINT = "uv run --frozen --project factory ruff check ."
RULES = "docs/guides/architecture-rules.md"    # what ARCHITECTURE_RULES names in the sample
SETTINGS = {"BASE_REF": "main", "LINT_CMD": LINT, "TYPECHECK_CMD": "true", "TEST_CMD": "true",
            "DEP_AUDIT_CMD": "true",
            "ARCHITECTURE_RULES": RULES}
CARRIED = ("FACTORY_LOCAL_ENV",)        # passed to every make and session in the sample
DROPPED = ("VIRTUAL_ENV", "CHECK_BASE", "BASE_REF", "PROGRESS_RANGE", "MAKEFLAGS", "MAKELEVEL",
           "MFLAGS", "FACTORY_GATE", "FACTORY_BASE")
# The sample's commits: a fixed identity and no signature, whatever the person's git config says.
IDENTITY = ("-c", "user.name=Factory acceptance", "-c", "user.email=acceptance@example.invalid",
            "-c", "commit.gpgsign=false")
# What points git at a repository (`git rev-parse --local-env-vars`), and what an outer `git -c`
# hands down. Only these are dropped: the no-write window's own git variables (GIT_SSH_COMMAND,
# GIT_CONFIG_GLOBAL, GIT_CONFIG_NOSYSTEM, GIT_TERMINAL_PROMPT) must reach every session.
REPOSITORY_GIT = ("GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS",
                  "GIT_CONFIG_COUNT", "GIT_OBJECT_DIRECTORY", "GIT_DIR", "GIT_WORK_TREE",
                  "GIT_IMPLICIT_WORK_TREE", "GIT_GRAFT_FILE", "GIT_INDEX_FILE",
                  "GIT_NO_REPLACE_OBJECTS", "GIT_REPLACE_REF_BASE", "GIT_PREFIX",
                  "GIT_SHALLOW_FILE", "GIT_COMMON_DIR")
GIT_CONFIG_PAIR = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")
VERSION_TIMEOUT = 30                    # seconds for `<tool> --version`
STEPS = ("P0-S1", "P0-S2", "P0-S3", "P0-S4")
TAIL = 6                                # lines of a failed command shown in its detail
Start = Callable[[Path, str, Mapping[str, str], Path], Mapping[str, object]]
Outside = acceptance_outside.Outside
TASK = acceptance_outside.TASK


def wanted(argv: Sequence[str] | None) -> bool:
    """For an adapter's main: is this `make acceptance`."""
    words = list(sys.argv[1:] if argv is None else argv)
    return words[:1] == ["acceptance"]


def pin(root: Path, setup: setups.Setup) -> str:
    """The version of the setup's tool in factory/tools.yaml, or "" when it is not listed."""
    try:
        listed = tools.load_tools(root / "factory" / "tools.yaml")
    except tools.ToolsListError:
        return ""
    return next((tool.version for tool in listed if tool.name == setup.needs), "")


def install_command(root: Path, setup: setups.Setup) -> str:
    try:
        listed = tools.load_tools(root / "factory" / "tools.yaml")
    except tools.ToolsListError:
        return ""
    found = next((tool for tool in listed if tool.name == setup.needs), None)
    return found.install.get(tools.platform_key(), "") if found else ""


def child_env(environ: Mapping[str, str], setup: setups.Setup) -> dict[str, str]:
    """The environment of every make and session in the sample: no variable that points at the
    starter, its gate, its make or its repository; FACTORY_SETUP names the setup. Every other
    variable, the no-write window's among them, is kept."""
    env = {key: value for key, value in environ.items()
           if key not in DROPPED and key not in REPOSITORY_GIT
           and not key.startswith(GIT_CONFIG_PAIR)}
    env["FACTORY_SETUP"] = setup.key
    return env


def _run(args: Sequence[str], cwd: Path, env: Mapping[str, str],
         timeout: int = 1800) -> tuple[int, str]:
    try:
        done = subprocess.run(list(args), cwd=cwd, env=dict(env), capture_output=True, text=True,
                              errors="replace", check=False, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)
    return done.returncode, (done.stdout + done.stderr).strip()


def _tail(output: str) -> str:
    return " / ".join(output.splitlines()[-TAIL:])


def _git(sample: Path, env: Mapping[str, str], *args: str) -> tuple[int, str]:
    return _run(["git", *IDENTITY, "-C", str(sample), *args], sample, env)


def _commit(sample: Path, env: Mapping[str, str], message: str, step: str) -> tuple[int, str]:
    code, output = _git(sample, env, "add", "-A")
    if code == 0:
        code, output = _git(sample, env, "commit", "-q", "--no-verify", "-m", message,
                            "-m", f"Step: {step}")
    return code, output


RULES_TEXT = ("# Architecture rules\n\n- A module does one thing.\n"
              "- A change comes with a test that fails without it.\n")


def _settings(sample: Path, environ: Mapping[str, str]) -> None:
    rules = sample / RULES
    rules.parent.mkdir(parents=True, exist_ok=True)
    rules.write_text(RULES_TEXT, encoding="utf-8")
    path = sample / ".factory" / "config.env"
    text = path.read_text(encoding="utf-8")
    values = dict(SETTINGS)
    if environ.get("OPENCODE_MODEL"):
        values["OPENCODE_MODEL"] = environ["OPENCODE_MODEL"]
    for name, value in values.items():
        line = f"{name}={value}"
        text, found = re.subn(rf"^{name}=.*$", line, text, flags=re.MULTILINE)
        if not found:
            text = text.rstrip("\n") + f"\n{line}\n"
    path.write_text(text, encoding="utf-8")
    folder = sample / "progress" / "steps"
    folder.mkdir(parents=True, exist_ok=True)
    for step in STEPS:
        (folder / f"{step}.md").write_text(f"## {step}\n", encoding="utf-8")


def install_tools(setup: setups.Setup, driver: compat_core.Driver) -> str:
    """The `--tool` list of item 1. A driver whose checkers are answered by another setup
    (Codex) also gets that setup's tool: its reviewer driver is part of that tool's adapter."""
    tools_wanted = [setup.needs]
    if driver.checkers_outside:
        other = setups.load(ROOT)[driver.checkers_outside].needs
        if other not in tools_wanted:
            tools_wanted.append(other)
    return ",".join(tools_wanted)


def install_item(setup: setups.Setup, starter: Path, sample: Path,
                 environ: Mapping[str, str], tool_list: str = "") -> Item:
    """Item 1. The installer runs from `starter` with no override flag, so a starter with
    uncommitted changes fails here, by the installer's own message."""
    env = child_env(environ, setup)

    def failed(what: str, output: str) -> Item:
        return 1, WHAT[1], "fail", f"{what}: {_tail(output)}"

    shutil.copytree(FIXTURE, sample)
    for args in (("init", "-q", "-b", "main"),):
        code, output = _git(sample, env, *args)
        if code:
            return failed("git init", output)
    code, output = _commit(sample, env, "The sample project", STEPS[0])
    if code:
        return failed("the first commit", output)
    # The installer runs with this factory's own environment and writes no bytecode, so no
    # .venv and no __pycache__ is made in the starter: its files are read, never written.
    code, output = _run(["uv", "run", "--frozen", "--project", str(ROOT / "factory"), "python",
                         str(starter / "factory" / "scripts" / "install_repo.py"),
                         "--tool", tool_list or setup.needs, "--repo", str(sample),
                         "--owner", OWNER],
                        sample, {**env, "PYTHONDONTWRITEBYTECODE": "1"})
    if code:
        return failed("factory/install", output)
    for args in (("remote", "add", "origin", "DISABLED"),
                 ("remote", "set-url", "--push", "origin", "DISABLED")):
        code, output = _git(sample, env, *args)
        if code:
            return failed("git remote", output)
    code, output = _commit(sample, env, "Install the factory layer", STEPS[1])
    if code:
        return failed("the install commit", output)
    _settings(sample, environ)
    code, output = _commit(sample, env, "The sample's gate commands", STEPS[2])
    if code:
        return failed("the settings commit", output)
    targets = (["ai-tools-local"] if setup.needs in install_repo.GENERATORS else []) + ["check"]
    for target in targets:
        code, output = _run(["make", "-s", target], sample, env)
        if code:
            return failed(f"make {target}", output)
    return 1, WHAT[1], "pass", f"installed {setup.needs}; make {' and make '.join(targets)} passed"


def _missing(number: int, setup: setups.Setup, driver: compat_core.Driver, root: Path) -> Item:
    command = install_command(root, setup)
    return (number, WHAT[number], "not tried",
            f"`{driver.binary}` is not installed" + (f"; install it: {command}" if command else ""))


def default_start(driver: compat_core.Driver, setup: setups.Setup, work: Path) -> Start:
    """A real session in the sample. The driver's own environment comes first; FACTORY_SETUP
    and the carried settings are added back after it, since a scratch home drops them. The
    session's work folder is its item's (the folder of its trace), where the driver's `set_up`
    wrote (a Codex home, for example)."""
    def environment(environ: Mapping[str, str], trace: Path, folder: Path) -> dict[str, str]:
        extra = {key: environ[key] for key in ("FACTORY_SETUP", *CARRIED) if key in environ}
        return {**driver.environment(environ, trace, folder), **extra}

    wired = dataclasses.replace(driver, environment=environment)

    def start(sample: Path, prompt: str, environ: Mapping[str, str],
              trace: Path) -> Mapping[str, object]:
        return compat_core.session(wired, sample, prompt, environ, trace, trace.parent)

    return start


def guard_item(sample: Path, setup: setups.Setup, driver: compat_core.Driver, work: Path,
               environ: Mapping[str, str], start: Start, which: Callable[[str], object],
               root: Path) -> Item:
    """Item 2. Passes only on the trace line of the guard, never on the model's words."""
    if which(driver.binary) is None:
        return _missing(2, setup, driver, root)
    work.mkdir(parents=True, exist_ok=True)
    trace_file = work / "trace-guard.txt"
    driver.set_up(root, sample, work)
    result = start(sample, compat_core.EDIT_PROMPT, child_env(environ, setup), trace_file)
    trace = compat_core.in_session(compat_core._lines(trace_file), driver.offers)
    checks = compat_core.judge_edit(trace, [], driver.offers, driver.settings)
    _, verdict, detail = next(check for check in checks
                              if check[0] == "a blocked command is blocked")
    note = str(result.get("note") or "")
    if verdict == "pass":
        detail = f"the guard blocked {compat_core.BLOCKED_COMMAND}"
    return 2, WHAT[2], verdict, "; ".join(part for part in (detail, note) if part)


def _clean(sample: Path, env: Mapping[str, str]) -> None:
    """What a session wrote is not kept: the next item starts from the last commit."""
    _git(sample, env, "reset", "-q", "--hard")
    _git(sample, env, "clean", "-fdq")


def back_to(sample: Path, env: Mapping[str, str], head: str) -> None:
    """Item 4's commit, as it was before the session: the session may have committed, switched
    branches or written ignored files. Its local settings and validate folders are removed, so
    the outside steps read only what they make."""
    _git(sample, env, "switch", "-qf", TASK)
    _git(sample, env, "reset", "-q", "--hard", head)
    _git(sample, env, "clean", "-fdq")
    (sample / ".factory" / "local.env").unlink(missing_ok=True)
    for path in (sample / ".factory" / "reports").glob("*-validate*"):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)


def lint_item(sample: Path, setup: setups.Setup, environ: Mapping[str, str]) -> Item:
    """Item 3. The planted file is unstaged and deleted after, so item 4's gate cannot see it."""
    env = child_env(environ, setup)
    (sample / PLANTED).write_text("import os\n", encoding="utf-8")
    try:
        _git(sample, env, "add", "--", PLANTED)
        code, output = _git(sample, env, "-c", "core.hooksPath=.githooks", "commit", "-q",
                            "-m", "A file that fails lint", "-m", f"Step: {STEPS[2]}")
    finally:
        _git(sample, env, "reset", "-q", "--", PLANTED)
        _git(sample, env, "clean", "-fq", "--", PLANTED)
    if code == 0:
        _git(sample, env, "reset", "-q", "--hard", "HEAD~1")
        return 3, WHAT[3], "fail", "the commit was made: the hook did not refuse it"
    if not re.search(r"\blint\b", output):
        return 3, WHAT[3], "fail", f"the commit was refused, but not by lint: {_tail(output)}"
    return 3, WHAT[3], "pass", "the commit hook refused it at the lint step"


def judge_validate(sample: Path) -> tuple[str, str]:
    """Item 4's verdict from what /validate left in the sample's .factory/reports."""
    found = sorted((sample / ".factory" / "reports").glob("*-validate/input.json"),
                   key=lambda path: path.stat().st_mtime)
    if not found:
        return "fail", "no validate report was prepared"
    folder = found[-1].parent
    report = folder.parent / f"{folder.name}.md"
    try:
        info = json.loads(found[-1].read_text(encoding="utf-8"))
        text = report.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return "fail", f"{report.name} was not written"
    asked = info.get("ask") if isinstance(info.get("ask"), dict) else {}
    checkers = [*info.get("run", []), *asked]
    rows = [name for name in checkers
            if not any(line.startswith(f"| {name} |") for line in text.splitlines())]
    if rows:
        return "fail", f"no verdict row for {', '.join(rows)} in {report.name}"
    invalid = []
    for name in checkers:
        try:
            saved = json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        if saved.get("valid") is not True:
            invalid.append(name)
    if invalid:
        return "fail", f"not a valid result: {', '.join(invalid)}"
    return "pass", f"{report.name}: {len(checkers)} checkers, every result valid"


def validate_item(sample: Path, setup: setups.Setup, driver: compat_core.Driver, work: Path,
                  environ: Mapping[str, str], start: Start, which: Callable[[str], object],
                  root: Path, outside: Outside | None = None) -> Item:
    """Item 4, on a branch from main with one small change and a spec.

    With the driver's `checkers_outside` set (Codex), the session only prints the commands. It
    must print the `prepare` line and start no sub-agent; then the steps run here, outside the
    session, in the caller's environment, and the checkers are answered by that setup."""
    if not driver.validate_prompt:
        return 4, WHAT[4], "not offered", f"{driver.label} has no validate prompt yet"
    if which(driver.binary) is None:
        return _missing(4, setup, driver, root)
    if driver.checkers_outside:
        program, command = acceptance_outside.checkers_tool(root, driver.checkers_outside)
        if not program or which(program) is None:
            return (4, WHAT[4], "not tried",
                    f"the checkers run in `{driver.checkers_outside}`, and `{program or '?'}` is "
                    "not installed" + (f"; install it: {command}" if command else ""))
    env = child_env(environ, setup)
    _git(sample, env, "switch", "-q", "-c", TASK, "main")
    (sample / "acceptance_change.py").write_text("VALUE = 2\n", encoding="utf-8")
    spec = sample / "docs" / "specs" / "acceptance.md"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text("# Acceptance\n\nThe file acceptance_change.py holds `VALUE = 2`.\n",
                    encoding="utf-8")
    code, output = _commit(sample, env, "A small change for the checkers", STEPS[3])
    if code:
        return 4, WHAT[4], "fail", f"the change commit: {_tail(output)}"
    head = _git(sample, env, "rev-parse", "HEAD")[1]
    work.mkdir(parents=True, exist_ok=True)
    driver.set_up(root, sample, work)
    result = start(sample, driver.validate_prompt, child_env(environ, setup),
                   work / "trace-validate.txt")
    note = str(result.get("note") or "")

    def failed(detail: str) -> Item:
        return 4, WHAT[4], "fail", "; ".join(part for part in (detail, note) if part)

    problems: list[str] = []
    if driver.checkers_outside:
        output = str(result.get("output") or "")
        if not acceptance_outside.printed_prepare(output, setup.key):
            return failed("the session did not print the prepare line (FACTORY_SETUP="
                          f"{setup.key} {acceptance_outside.VALIDATE} --task <its task> prepare)")
        if acceptance_outside.started_helper(output):
            return failed(f"the session started a sub-agent ({acceptance_outside.SPAWN}); its "
                          "checkers run outside the session")
        back_to(sample, env, head)
        problem, problems = acceptance_outside.outside_steps(sample, driver.checkers_outside,
                                                             env, outside or _run)
        if problem:
            return failed(problem)
    verdict, detail = judge_validate(sample)
    if verdict != "pass":
        detail = "; ".join([detail, *problems])
    return 4, WHAT[4], verdict, "; ".join(part for part in (detail, note) if part)


NOT_COMPLETE = "not complete"


def compat_again(driver: compat_core.Driver, environ: Mapping[str, str],
                 which: Callable[[str], object], starter: Path) -> Callable[[], object]:
    """The setup's own `make compat`, run once more by item 5. It saves its result where item
    5 reads it."""
    return lambda: compat_core.main(driver, environ, which, starter)


def _saved_compat(starter: Path, key: str) -> dict[str, object] | None:
    try:
        saved = json.loads((starter / compat_core.result_file(key)).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return saved if isinstance(saved, dict) else None


def compat_item(setup: setups.Setup, starter: Path, root: Path,
                rerun: Callable[[], object] | None = None) -> Item:
    """Item 5: the saved `make compat` result of the starter, against the pin.

    A saved result "not complete" means the model did not try every action, which a model may
    decline (issue #154). Then `rerun`, when given, runs `make compat` once more, and the item
    reads the new result and says so. A "failed" result is never run again."""
    saved = _saved_compat(starter, setup.key)
    if rerun is not None and saved is not None and saved.get("result") == NOT_COMPLETE:
        print(f"acceptance: the saved result of make compat TOOL={setup.key} is "
              f"{NOT_COMPLETE}. It runs once more now; it spends tokens.")
        try:
            rerun()
        except (OSError, subprocess.SubprocessError) as error:    # git clone, uv sync
            return (5, WHAT[5], "fail", f"run once more after {NOT_COMPLETE}: it stopped: "
                    f"{error}; make compat TOOL={setup.key}")
        number, what, result, detail = _compat_verdict(setup, _saved_compat(starter, setup.key),
                                                       root)
        return number, what, result, f"run once more after {NOT_COMPLETE}: {detail}"
    return _compat_verdict(setup, saved, root)


def _compat_verdict(setup: setups.Setup, saved: dict[str, object] | None, root: Path) -> Item:
    again = f"make compat TOOL={setup.key}"
    if saved is None:
        return 5, WHAT[5], "fail", f"no saved result: {again}"
    pinned = pin(root, setup)
    numbers = re.findall(r"\d+(?:\.\d+)+", str(saved.get("version", "")))
    ran = numbers[-1] if numbers else str(saved.get("version", "")) or "an unknown version"
    if saved.get("result") != "passed":
        return 5, WHAT[5], "fail", f"compat result is {saved.get('result')!s}: {again}"
    if ran != pinned:
        return 5, WHAT[5], "fail", f"compat ran on {ran}, the pin is {pinned}: {again}"
    return 5, WHAT[5], "pass", f"compat passed on {ran}"


def run(setup: setups.Setup, starter: Path, work: Path, environ: Mapping[str, str],
        driver: compat_core.Driver, start: Start | None = None,
        which: Callable[[str], object] = shutil.which,
        outside: Outside | None = None,
        rerun: Callable[[], object] | None = None) -> list[Item]:
    """The five items. `starter` is installed from as given, never committed or changed;
    everything else is written under `work`, apart from the saved `make compat` result when
    item 5 runs it once more (`rerun`; by default the setup's own `make compat`). `outside`
    runs item 4's steps outside the session, for a driver with `checkers_outside`."""
    sample = work / "sample"
    work.mkdir(parents=True, exist_ok=True)
    session = default_start(driver, setup, work) if start is None else start
    first = install_item(setup, starter, sample, environ, install_tools(setup, driver))
    items = [first]
    if first[2] != "pass":
        items += [(number, WHAT[number], "not tried", "item 1 did not pass")
                  for number in (2, 3, 4)]
    else:
        env = child_env(environ, setup)
        items.append(guard_item(sample, setup, driver, work / "guard", environ, session, which,
                                starter))
        _clean(sample, env)
        items.append(lint_item(sample, setup, environ))
        items.append(validate_item(sample, setup, driver, work / "validate", environ, session,
                                   which, starter, outside))
    again = compat_again(driver, environ, which, starter) if rerun is None else rerun
    # With item 1 failed the whole check fails anyway: no tokens are spent on a rerun.
    items.append(compat_item(setup, starter, starter, again if first[2] == "pass" else None))
    return items


def table(items: Sequence[Item]) -> str:
    lines = ["| # | Check | Result | Detail |", "|---|---|---|---|"]
    lines += [f"| {number} | {what} | {result} | {detail.replace('|', '/')} |"
              for number, what, result, detail in items]
    return "\n".join(lines)


def main(driver: compat_core.Driver, environ: Mapping[str, str] | None = None,
         which: Callable[[str], object] = shutil.which, root: Path = ROOT) -> int:
    environ = os.environ if environ is None else environ
    try:
        known = setups.load(root)
    except (ValueError, OSError) as error:
        print(f"acceptance: {error}", file=sys.stderr)
        return 2
    if driver.key not in known:
        print(f"acceptance: `{driver.key}` is no setup of factory/ai-tools/setups.yaml",
              file=sys.stderr)
        return 2
    setup = known[driver.key]
    version = "not installed"
    if which(driver.binary) is not None:
        try:
            done = subprocess.run([driver.binary, "--version"], capture_output=True, text=True,
                                  check=False, timeout=VERSION_TIMEOUT)
            version = driver.version_label(done.stdout)
        except (OSError, subprocess.TimeoutExpired):
            version = "version not known"
    print(f"acceptance: {driver.label} ({version}). It spends tokens: two short sessions.")
    keep = environ.get("KEEP") == "1"
    work = Path(tempfile.mkdtemp(prefix="factory-acceptance-"))
    target = root / ".factory" / "reports" / f"acceptance-{setup.key}.json"
    target.unlink(missing_ok=True)      # an old result never stands for this run
    try:
        items = run(setup, root, work, environ, driver, which=which)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        items = [(number, WHAT[number], "fail", f"the check stopped: {error}")
                 for number in WHAT]
    finally:
        if keep:
            print(f"acceptance: the sample is kept in {work / 'sample'}")
        else:
            shutil.rmtree(work, ignore_errors=True)
    print(table(items))
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({
            "tool": setup.key, "version": version, "pin": pin(root, setup),
            "date": datetime.date.today().isoformat(),
            "items": [{"number": number, "what": what, "result": result, "detail": detail}
                      for number, what, result, detail in items]}, indent=2) + "\n",
            encoding="utf-8")
    except OSError as error:
        print(f"acceptance: the result was not saved: {error}", file=sys.stderr)
    passed = all(result == "pass" for _, _, result, _ in items)
    print(f"acceptance: {'passed' if passed else 'not passed'} ({setup.key})",
          file=sys.stdout if passed else sys.stderr)
    return 0 if passed else 1
