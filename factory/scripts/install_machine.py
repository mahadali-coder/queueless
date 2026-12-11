"""./install.sh: set up this machine for one setup. The order of work, and the last lines.

Run by install.sh, which has put `uv` on the machine first. Each step lives where it already
was: the system tools in system_tools.py, the tools the factory installs itself in
install_tools.py (`make setup`), the health check in doctor.py (`make doctor`).

    ./install.sh [--setup <key>] [--no-sudo] [--yes] [--smoke-test] [--check]
    ./install.sh --uninstall [--tools] [--yes]

Exit codes. 0: done. 1: something is left for the person to do; the last lines say what.
2: wrong arguments, or a broken tool list. 130: stopped with Ctrl-C.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import ai_plugins
import child_env
import compat_core
import compat_scorecard
import install_tools
import local_models
import local_questions
import machine_record
import setups
import shell_path
import system_tools
import uninstall_machine
from doctor import change_command, check_tool, failed_todo, in_folder, node_elsewhere
from machine_record import Program, Record
from tools import Tool, ToolsListError, is_ci, load_tools, platform_key

ROOT = Path(__file__).resolve().parents[2]
# The generator of each setup whose files are made on the machine. `claude-code` and
# `claude-code-local` have none: the Claude Code files are committed.
GENERATORS = {"qwen-code": "qwen-code/qc_generate.py", "opencode": "opencode/oc_generate.py",
              "codex-local": "codex/cx_generate.py"}
UV_FLAG = "FACTORY_INSTALLED_UV"            # install.sh sets it to 1 when it installed uv
ORIGINAL_PATH = "FACTORY_ORIGINAL_PATH"     # the person's PATH, before install.sh added folders
INSTALL_LINE = "install   "                 # what `make setup` prints before it installs a tool
FAILED_LINE = "FAILED    "
SETUP_DONE = "Setup finished. Next: make doctor"    # its last line: not true inside the installer
WROTE = "wrote "                            # what a generator prints for each file
SMOKE_LINE = ("The smoke test starts the AI tool for real. A paid model spends tokens; a "
              "subscription spends a part of its limit.")
SIGN_IN = "Sign in to Claude Code, if you have not yet: run `claude`, then type /login"
KEY_HINT = (f"If your model server wants a key, set it in the shell before you start the tool: "
            f"export {local_models.KEY_VARIABLE}=<your key>")
GATEWAY_HINT = ("Start the gateway before you start the tool: make gateway. The installer does not "
                "start it. See docs/guides/local-models.md")
CODEX_SIGN_IN = "Sign in to Codex, if you have not yet: run `codex login`"
OPENCODE_FRONTIER = ("Set OPENCODE_MODEL=<provider>/<model> in .factory/config.env, export that "
                     "provider's key in your shell, then run make ai-tools-local")
REPLACE = install_tools.REPLACE        # Enter means yes (#408)
UPDATE_LINE = "update    "
SHELL_NOTE = "note      your shell ("
NEXT = {"claude-code": SIGN_IN, "qwen-code": KEY_HINT, "opencode": KEY_HINT,
        "claude-code-local": GATEWAY_HINT, "codex-local": GATEWAY_HINT, "codex": CODEX_SIGN_IN,
        "opencode-frontier": OPENCODE_FRONTIER}


def _child(env: Mapping[str, str] | None) -> dict[str, str]:
    """A program's environment: `env`, or this one, without install.sh's notes (#422)."""
    return child_env.without_notes(os.environ if env is None else env)


def install_plugins(environ: Mapping[str, str], out: Callable[[str], object]) -> list[str]:
    """The AI tool plugins (#453), for each AI tool on PATH: the lines of those left out."""
    return ai_plugins.install_missing(ai_plugins.lists(environ), ai_plugins.finder(environ),
                                      environ, out)


class Commands:
    """How the installer starts other programs. A test gives its own, so no test runs one."""

    def run(self, argv: list[str], cwd: Path, env: Mapping[str, str] | None = None) -> int:
        """Start a program, let it print, give its exit code. 127 when it cannot start."""
        try:
            return subprocess.run(argv, cwd=cwd, env=_child(env), check=False).returncode
        except OSError:
            return 127

    def shell(self, line: str, cwd: Path) -> int:
        """One install line of the tool list, as `make setup` runs it."""
        return subprocess.run(line, shell=True, cwd=cwd, env=_child(None),
                              check=False).returncode

    def output(self, argv: list[str], cwd: Path, env: Mapping[str, str] | None = None
               ) -> tuple[int, str, str]:
        """Start a program and give its exit code and what it printed (output, errors)."""
        try:
            done = subprocess.run(argv, cwd=cwd, env=_child(env), capture_output=True, text=True,
                                  check=False)
        except OSError as error:
            return 127, "", f"{argv[0]} could not start: {type(error).__name__}"
        return done.returncode, done.stdout, done.stderr


@dataclass
class Machine:
    """This machine, as far as the installer needs to know it."""
    root: Path
    platform: str                       # "linux" or "macos"
    environ: Mapping[str, str]
    interactive: bool                   # there is a terminal to ask in, and this is not CI
    as_root: bool
    has_apt: bool
    ask: Callable[[str], str] = input
    out: Callable[[str], object] = print
    commands: Commands = field(default_factory=Commands)
    models: local_questions.Models = local_questions.list_models    # asks a model server
    plugins: Callable[[Mapping[str, str], Callable[[str], object]], list[str]] = install_plugins

    @property
    def ci(self) -> bool:
        return is_ci(self.environ)


@dataclass(frozen=True)
class Options:
    setup: str | None = None            # None: the last recorded setup, or the default
    no_sudo: bool = False
    yes: bool = False
    smoke_test: bool = False
    check: bool = False                 # also run `make check` at the end (issue #376)


@dataclass
class Report:
    """What the last lines say."""
    new: list[str] = field(default_factory=list)        # programs installed in this run
    wrote: list[str] = field(default_factory=list)      # project files written in this run
    skipped: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)   # they do not change the exit code
    todo: list[str] = field(default_factory=list)       # any line here makes the exit code 1
    next: list[str] = field(default_factory=list)       # hints; they do not change the exit code
    start_files: list[str] = field(default_factory=list)    # shell start files changed (#432)
    no_terminal: bool = False


def this_machine() -> Machine:
    # What install.sh kept aside of the person's environment comes back before anything starts,
    # so `make doctor`, `make check` and the tools' installs never see uv run's own (#422).
    child_env.give_back()
    environ = os.environ
    return Machine(root=ROOT, platform=platform_key(), environ=environ,
                   interactive=sys.stdin.isatty() and not is_ci(environ),
                   as_root=os.geteuid() == 0, has_apt=shutil.which("apt-get") is not None)


def confirmer(machine: Machine, options: Options, report: Report
              ) -> Callable[..., bool]:
    """The installer's own yes/no questions. `--yes` answers yes. With no terminal, and in CI,
    every answer is no, unless `--yes`. (In CI no system tool is installed: system_tools
    stops it. Only root's command for the browser's system packages runs there.)
    An empty answer (Enter) is the question's default, which its text says.
    A terminal that is closed in the middle of a question is a no."""
    def confirm(question: str, default: bool = False) -> bool:
        if options.yes:
            return True
        if not machine.interactive:
            report.no_terminal = report.no_terminal or not machine.ci
            return False
        try:
            answer = machine.ask(question).strip().lower()
        except EOFError:
            return False
        return default if answer == "" else answer in ("y", "yes")
    return confirm


def hooks_path(root: Path) -> tuple[bool, str | None]:
    """(is this a git repository, the value of core.hooksPath in it or None when not set)."""
    try:
        inside = subprocess.run(["git", "-C", str(root), "rev-parse", "--git-dir"],
                                capture_output=True, text=True, check=False)
        if inside.returncode != 0:
            return False, None
        done = subprocess.run(["git", "-C", str(root), "config", "--local", "--get",
                               "core.hooksPath"], capture_output=True, text=True, check=False)
    except OSError:
        return False, None
    return True, done.stdout.strip() if done.returncode == 0 else None


def system_step(machine: Machine, options: Options, tools: list[Tool], record: Record,
                report: Report, confirm: Callable[[str], bool]) -> tuple[bool, Record]:
    """Step 1: the tools that need administrator rights."""
    code, programs = system_tools.install(
        tools, machine.platform, machine.root, ci=machine.ci, no_sudo=options.no_sudo,
        as_root=machine.as_root, has_apt=machine.has_apt, confirm=confirm,
        run=lambda argv: machine.commands.run(argv, machine.root), out=machine.out)
    for program in programs:
        record = record.with_program(program)
        report.new.append(program.name)
    if code != 0:
        report.todo.append("Install the system tools listed above, then run ./install.sh again.")
    return code == 0, record


def libraries_step(machine: Machine, options: Options, tools: list[Tool], report: Report,
                   confirm: Callable[[str], bool]) -> bool:
    """Step 2b: the system packages of a tool the factory installed in step 2 (the browser).
    It cannot be part of step 1: its command is run by the tool's own program."""
    code = system_tools.libraries(
        [tool for tool in tools if not tool.base], machine.platform, machine.root,
        ci=machine.ci, no_sudo=options.no_sudo, as_root=machine.as_root,
        has_apt=machine.has_apt, confirm=confirm,
        run=lambda argv: machine.commands.run(argv, machine.root), out=machine.out,
        path=machine.environ.get("PATH", ""))
    if code != 0:
        report.todo.append("Run the system packages command listed above, then run "
                           "./install.sh again.")
    return code == 0


def own_tools_step(machine: Machine, tools: list[Tool], record: Record, report: Report,
                   confirm: Callable[..., bool]) -> tuple[bool, Record]:
    """Steps 2 and 6: the code of `make setup`, for the tools the factory installs itself,
    then `.env` and the git hooks. What it did is read from its lines and from the folder."""
    root, platform = machine.root, machine.platform
    mine = [tool for tool in tools if not tool.base and tool.kind not in ("ai-tool", "ai-model")]
    by_name = {tool.name: tool for tool in mine}
    missing = {tool.name for tool in mine if tool.needed != "optional"
               and check_tool(tool, platform, root).state == "missing"}
    env_was_there = (root / ".env").exists()
    is_repository, before = hooks_path(root)
    installed: list[str] = []

    def listen(line: str) -> None:
        if line == SETUP_DONE:
            return
        if line.startswith(INSTALL_LINE):
            installed.append(line[len(INSTALL_LINE):])
        elif line.startswith(FAILED_LINE) and installed:
            installed.pop()
        elif line.startswith(SHELL_NOTE):     # pnpm and a shell it does not know (review M6)
            report.next.append(line[len("note      "):])
        machine.out(line)

    code = install_tools.run_setup(mine, platform, root, ci=machine.ci,
                                   ask=lambda question: "y" if confirm(question, True) else "n",
                                   out=listen, environ=machine.environ)
    for name in installed:
        if name in missing:     # a program that was already there is not recorded
            record = record.with_program(Program(name, by_name[name].install[platform]))
            report.new.append(name)
    if not env_was_there and (root / ".env").exists():
        record = record.with_files([".env"])
        report.wrote.append(".env")
    if is_repository:
        record = record.with_hooks(before)
    if code != 0:
        report.todo.append("A tool could not be installed, or was left at the wrong version. "
                           "Read the lines above, then run ./install.sh again.")
        # A Node.js from Homebrew or nvm: say how to change it (#411).
        for tool in mine:
            if (elsewhere := node_elsewhere(tool, machine.environ)) and \
                    check_tool(tool, platform, root).state != "ok":
                report.todo.append(f"Node.js: {elsewhere}")
    return code == 0, record


def ai_tool_step(machine: Machine, tool: Tool, record: Record, report: Report,
                 confirm: Callable[..., bool]) -> tuple[bool, Record]:
    """Step 3: the AI tool of the chosen setup. It goes into the home folder: no sudo.
    One that is there at a wrong version is changed only the way it was installed (#408)."""
    root, platform, out = machine.root, machine.platform, machine.out
    result = check_tool(tool, platform, root)
    if result.state == "ok":
        out(f"ok        {tool.name}")
        return True, record
    command = (change_command(tool, platform, machine.environ)
               if result.state == "wrong" else tool.install[platform])
    if command is None:
        out(f"WRONG     {tool.name}: found {result.found}, wanted {result.wanted}")
        report.todo.append(failed_todo(tool, platform, machine.environ))
        return False, record
    if result.state == "wrong" and not confirm(
            REPLACE.format(name=tool.name, found=result.found, wanted=result.wanted), True):
        out(f"skipped   {tool.name} (left at {result.found})")
        report.todo.append(f"{tool.name} is at {result.found}, wanted {result.wanted}. "
                           f"To change it: {in_folder(command, tool, platform)}")
        return False, record
    if command == tool.install[platform]:
        out(f"{INSTALL_LINE}{tool.name}")
    else:
        out(f"{UPDATE_LINE}{tool.name}: {command}")
    if machine.commands.shell(command, root) != 0 or check_tool(
            tool, platform, root).state != "ok":
        out(f"{FAILED_LINE}{tool.name}: the command did not give {result.wanted}")
        # A tool that was missing has no install of its own kind to name.
        seen = machine.environ if result.state == "wrong" else {}
        report.todo.append(failed_todo(tool, platform, seen))
        return False, record
    if result.state == "missing":
        record = record.with_program(Program(tool.name, command))
        report.new.append(tool.name)
    return True, record


def plugins_step(machine: Machine, report: Report) -> None:
    """Step 3b: superpowers for each AI tool found, and context7 for Claude Code (#453). Best
    effort: a plugin left out is a warning with its command, never a stop."""
    report.warnings += machine.plugins(machine.environ, machine.out)


def local_values_step(machine: Machine, key: str, record: Record, report: Report
                      ) -> tuple[bool, Record]:
    """Step 4: the values of a local setup. A missing value is asked in the terminal."""
    outcome = local_questions.ensure(
        machine.root, key, interactive=machine.interactive, ask=machine.ask, out=machine.out,
        models=machine.models, environ=machine.environ)
    if outcome.created:
        record = record.with_files([local_models.FILE])
        report.wrote.append(local_models.FILE)
    report.warnings += outcome.warnings
    if not outcome.ok:
        report.todo.append(outcome.todo)
    return outcome.ok, record


def tool_files_step(machine: Machine, key: str, record: Record, report: Report
                    ) -> tuple[bool, Record]:
    """Step 5: the files of the chosen tool, by that one tool's generator. A generator that
    says nothing differs is not run again, so a second run rewrites no file."""
    script = GENERATORS.get(key)
    if script is None:
        return True, record
    root, out = machine.root, machine.out
    argv = [sys.executable, str(root / "factory" / "ai-tools" / script)]
    env = {**machine.environ, "PYTHONPATH": str(root / "factory" / "scripts")}
    code, _, _ = machine.commands.output([*argv, "--check"], root, env)
    if code == 0:
        out(f"ok        the files of {key}")
        return True, record
    code, text, errors = machine.commands.output(argv, root, env)
    written = [line[len(WROTE):] for line in text.splitlines() if line.startswith(WROTE)]
    for name in written:
        out(f"wrote     {name}")
    record = record.with_files(written)
    report.wrote += written
    if code != 0:
        for line in errors.splitlines():
            out(line)
        report.todo.append(f"The files of {key} could not be written. Read the lines above, "
                           "then run: make ai-tools-local")
        return False, record
    return True, record


# Said before `make check`, which runs for many minutes (issue #258). FACTORY_PROGRESS makes the
# gate say each step as it starts.
CHECK_LINE = ("check     make check: every check of the repository, about 10 to 15 minutes. "
              "Each step says when it starts.")
# The default (issue #376): a fresh clone holds code that main already tested.
CHECK_SKIPPED = ("make check (the whole gate: your first push runs it; "
                 "./install.sh --check runs it now)")


def checks_step(machine: Machine, report: Report, check: bool = False) -> bool:
    """Step 7: the health check, then, only with `--check`, every check (`make check`)."""
    if machine.commands.run(["make", "doctor"], machine.root) != 0:
        report.todo.append("`make doctor` found a problem. Follow the STATUS column of its "
                           "table above, then run ./install.sh again.")
        return False
    if not check:
        report.skipped.append(CHECK_SKIPPED)
        return True
    machine.out(CHECK_LINE)
    progress = {**machine.environ, "FACTORY_PROGRESS": "1"}
    if machine.commands.run(["make", "check"], machine.root, progress) != 0:
        report.todo.append("`make check` did not pass. Read its output above, then run: "
                           "make check")
        return False
    return True


def _changed(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def smoke_step(machine: Machine, key: str, report: Report) -> None:
    """Section 20: one run of `make compat`. Its result is reported as it is, never repeated."""
    saved = machine.root / compat_core.result_file(key)
    before = _changed(saved)
    machine.out(SMOKE_LINE)
    if machine.commands.run(["make", "compat", f"TOOL={key}"], machine.root) == 0:
        return
    result = compat_scorecard.read_result(machine.root, key) if _changed(saved) != before else None
    if result is not None and result.get("result") == "not complete":
        report.todo.append("The smoke test was not complete: the model did not try every "
                           f"action. That is not a failure. Run it again: make compat TOOL={key}")
        return
    hint = f"{SIGN_IN}. " if key == setups.DEFAULT else ""
    report.todo.append(f"The smoke test did not pass. {hint}Then run: make compat TOOL={key}")


def home_folder(machine: Machine) -> Path:
    return Path(machine.environ.get("HOME") or Path.home())


def needs_new_terminal(machine: Machine) -> bool:
    """Does the person's own terminal look in ~/.local/bin, where the programs were put?"""
    home_bin = str(home_folder(machine) / ".local" / "bin")
    path = machine.environ.get(ORIGINAL_PATH, machine.environ.get("PATH", ""))
    return home_bin not in path.split(os.pathsep)


NEW_TERMINAL = ("Open a new terminal before you use the new programs: this one does not look "
                "in ~/.local/bin.")


def path_step(machine: Machine, record: Record, report: Report) -> Record:
    """Codex, Claude Code and OpenCode are in ~/.local/bin (#432). When the person's own PATH
    lacks that folder, one marked line in their shell's start file puts it there, once. Not in
    CI. Another shell gets the line to add, and no file is changed."""
    if machine.ci or not needs_new_terminal(machine):
        return record
    home, shell = home_folder(machine), machine.environ.get("SHELL", "")
    zdotdir = machine.environ.get("ZDOTDIR", "")
    if os.path.basename(shell) == "zsh" and zdotdir and Path(zdotdir) != home:
        # zsh reads $ZDOTDIR/.zshrc, not ~/.zshrc: set-up writes only in the home folder.
        report.next.append(f"Your zsh reads its start file from ZDOTDIR ({zdotdir}), which "
                           f"set-up does not change. Add this line to {zdotdir}/.zshrc, then "
                           f"open a new terminal: {shell_path.LINE}")
        return record
    found = shell_path.start_files(shell, machine.platform, home)
    if found is None:
        name = os.path.basename(shell) or "not set"
        fish = " (fish: fish_add_path ~/.local/bin)" if name == "fish" else ""
        report.next.append(f"Your shell ({name}) is not one set-up writes a start file for. "
                           f"Put ~/.local/bin on its PATH, then open a new terminal. The line "
                           f"for sh, bash and zsh: {shell_path.LINE}{fish}")
        return record
    names, note = found
    for name in names:
        result = shell_path.add(home, name)
        if result in ("added", "created"):
            machine.out(f"added     {shell_path.shown(name)}: {shell_path.MARKED}")
            report.start_files.append(shell_path.shown(name))
            # Only a run that added the line records it: one that found it there (another
            # project's run) leaves it to that run's uninstall (review S1).
            record = record.with_start_file(name, created=result == "created")
        elif result == "failed":
            report.warnings.append(f"{shell_path.shown(name)} could not be changed. Add this "
                                   f"line to it yourself: {shell_path.LINE}")
    report.next.append(NEW_TERMINAL)
    if note:
        report.next.append(note)
    return record


def last_lines(machine: Machine, key: str, report: Report) -> int:
    """Step 8: what was installed, what was skipped, what is still for the person to do."""
    out = machine.out
    out("")
    out("New on this machine: " + (", ".join(report.new) or "nothing"))
    if report.wrote:
        out("Files written: " + ", ".join(report.wrote))
    if report.start_files:
        out(f"Shell start file changed: {', '.join(report.start_files)} (one line added: "
            f"{shell_path.LINE})")
    if report.skipped:
        out("Skipped: " + "; ".join(report.skipped))
    if report.warnings:
        out("Warnings:")
        for line in report.warnings:
            out(f"  - {line}")
    if report.no_terminal:
        report.todo.append("There was no terminal to ask in. Run ./install.sh in a terminal, "
                           "or with --yes.")
    if report.todo:
        out("Still for you to do:")
        for line in report.todo:
            out(f"  - {line}")
        return 1
    if report.next:
        out("Next:")
        for line in report.next:
            out(f"  - {line}")
    out(f"Done. This machine is set up for {key}.")
    return 0


def install(options: Options, machine: Machine) -> int:
    root, out = machine.root, machine.out
    try:
        tools = load_tools(root / "factory" / "tools.yaml")
        listed = setups.load(root)
    except (ToolsListError, ValueError, OSError) as error:
        out(str(error))
        return 2
    needs = {name: setup.needs for name, setup in listed.items()}
    if options.setup is not None and options.setup not in needs:
        out(f"Unknown setup '{options.setup}'. Use one of:")
        for name in needs:
            out(f"  {name}")
        return 2
    try:
        record = machine_record.load(root) or Record()
    except machine_record.RecordError as error:
        out(f"{error}. Nothing was changed. That file is the list of what an earlier run "
            "installed. Move it away, then run ./install.sh again.")
        return 1
    recorded = [key for key in record.setups if key in needs]
    key = options.setup or (recorded[-1] if recorded else setups.DEFAULT)
    ai_tool = {tool.name: tool for tool in tools if tool.kind == "ai-tool"}.get(needs[key])
    if ai_tool is None:
        out(f"factory/ai-tools/setups.yaml: the setup {key} needs {needs[key]}, and "
            "factory/tools.yaml lists no AI tool of that name.")
        return 2

    report = Report()
    confirm = confirmer(machine, options, report)
    # install.sh put uv on the machine before any argument was read: record it first, so a run
    # that stops early does not lose it. (--help and a wrong --setup end before this point.)
    uv = next((tool for tool in tools if tool.name == "uv" and not tool.base), None)
    if (machine.environ.get(UV_FLAG) == "1" and uv is not None
            and all(program.name != "uv" for program in record.programs)):
        record = record.with_program(Program("uv", uv.install[machine.platform]))
        report.new.append("uv")
        machine_record.save(root, record)

    def keep(result: tuple[bool, Record]) -> bool:
        nonlocal record
        go_on, record = result
        machine_record.save(root, record)
        return go_on

    def finish() -> int:
        """The PATH line goes in also when a later step stops the run: uv and the tools
        installed so far are in ~/.local/bin too (#432)."""
        keep((True, path_step(machine, record, report)))
        return last_lines(machine, key, report)

    if not keep(system_step(machine, options, tools, record, report, confirm)):
        # A no at the sudo question: nothing runs (installing.md step 1), so no start file
        # is changed either (review S2).
        return last_lines(machine, key, report)
    if not keep(own_tools_step(machine, tools, record, report, confirm)):
        return finish()
    if not libraries_step(machine, options, tools, report, confirm):
        return finish()
    if machine.ci:
        keep((True, record.with_setup(key)))
        report.skipped.append("the AI tool and its files (not installed in CI)")
    else:
        if not keep(ai_tool_step(machine, ai_tool, record, report, confirm)):
            return finish()
        # Only now: a setup whose AI tool did not arrive must not make `make doctor` ask for it.
        keep((True, record.with_setup(key)))    # from here on `make doctor` follows the setup
        plugins_step(machine, report)
        # Only a setup on a model the team serves itself has values to ask for.
        if listed[key].local and not keep(local_values_step(machine, key, record, report)):
            return finish()
        if not keep(tool_files_step(machine, key, record, report)):
            return finish()
    if not checks_step(machine, report, options.check):
        return finish()
    if options.smoke_test and machine.ci:
        report.skipped.append("the smoke test (no AI tool in CI)")
    elif options.smoke_test:
        smoke_step(machine, key, report)
    if not machine.ci:
        report.next.append(NEXT.get(key, KEY_HINT))
    return finish()


def parser() -> argparse.ArgumentParser:
    made = argparse.ArgumentParser(
        prog="./install.sh", allow_abbrev=False,
        description="Set up this machine to work in this repository, for one setup.")
    made.add_argument("--setup", metavar="<key>",
                      help="one of the keys in factory/ai-tools/setups.yaml "
                           f"(default: {setups.DEFAULT})")
    made.add_argument("--no-sudo", action="store_true",
                      help="never ask for sudo and never use it: print the commands and stop")
    made.add_argument("--yes", action="store_true",
                      help="answer yes to the installer's own yes/no questions")
    made.add_argument("--smoke-test", action="store_true",
                      help="at the end, start the AI tool for real (spends tokens)")
    made.add_argument("--check", action="store_true",
                      help="at the end, also run the whole gate (`make check`)")
    made.add_argument("--no-check", action="store_true",
                      help="the default: end with `make doctor` only, not `make check`")
    made.add_argument("--uninstall", action="store_true",
                      help="remove what the installer wrote in this project folder")
    made.add_argument("--tools", action="store_true",
                      help="with --uninstall: also remove the programs the installer installed")
    return made


def uninstall(options: Options, machine: Machine, with_tools: bool) -> int:
    report = Report()
    code = uninstall_machine.uninstall(
        machine.root, machine.platform, with_tools=with_tools,
        confirm=confirmer(machine, options, report),
        shell=lambda line: machine.commands.shell(line, machine.root), out=machine.out,
        home=home_folder(machine))
    if report.no_terminal:
        machine.out("There was no terminal to ask in. Run ./install.sh --uninstall in a "
                    "terminal, or with --yes.")
    return code


def main(argv: list[str] | None = None, machine: Machine | None = None) -> int:
    made = parser()
    try:
        args = made.parse_args(argv)
        if args.tools and not args.uninstall:
            made.error("--tools goes with --uninstall")
        if args.uninstall and (args.setup or args.no_sudo or args.smoke_test or args.no_check
                               or args.check):
            made.error("--uninstall takes only --tools and --yes")
        if args.check and args.no_check:
            made.error("--check does not go with --no-check")
    except SystemExit as stop:      # argparse has printed the reason: 2, or 0 after --help
        return stop.code if isinstance(stop.code, int) else 2
    try:
        machine = machine or this_machine()
    except ToolsListError as error:
        print(error)
        return 1
    try:
        if args.uninstall:
            return uninstall(Options(yes=args.yes), machine, args.tools)
        return install(Options(setup=args.setup, no_sudo=args.no_sudo, yes=args.yes,
                               smoke_test=args.smoke_test, check=args.check), machine)
    except KeyboardInterrupt:       # Ctrl-C, for example at the password of sudo
        machine.out("Stopped. Run ./install.sh again to go on.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
