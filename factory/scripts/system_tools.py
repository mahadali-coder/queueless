"""Step 1 of the installer: the tools that need administrator rights.

They are shown in one list with the commands that will run, then one question is asked. The
commands come from `sudo_install` in factory/tools.yaml. They run only on Linux with apt-get:
nothing of this was tried on another system.
"""
from __future__ import annotations

import os
import shlex
from collections.abc import Callable
from pathlib import Path

from doctor import Result, check_needed, check_tool, libraries_missing, person_install
from machine_record import Program
from tools import Tool

Run = Callable[[list[str]], int]            # starts one command, gives its exit code
Check = Callable[..., Result]
QUESTION = "Install these with sudo? [y/n, Enter = n] "
QUESTION_AS_ROOT = "Install these? [y/n, Enter = n] "


def wanted(tools: list[Tool], platform: str, root: Path, *, ci: bool,
           check: Check = check_needed) -> list[tuple[Tool, Result]]:
    """Every tool a person must install (`base: true`), AI tools aside, that is missing or old."""
    found = []
    for tool in tools:
        if not tool.base or tool.kind == "ai-tool":
            continue
        result = check(tool, platform, root, ci=ci)
        if result.state in ("missing", "wrong"):
            found.append((tool, result))
    return found


# The system folders of the administrator's search path. The folders of pnpm and node come
# before them: a system Node.js that is too old would otherwise be found first.
SYSTEM_PATH = ("/usr/local/sbin", "/usr/local/bin", "/usr/sbin", "/usr/bin", "/sbin", "/bin")
SHELL = "/bin/sh"
ENV = "/usr/bin/env"


def _folder_of(program: str, path: str) -> str | None:
    """The first folder of `path` that holds `program`. Only a full path counts: an empty
    or a relative entry means "the folder you are in", which the administrator must not use."""
    for entry in path.split(os.pathsep):
        if not os.path.isabs(entry):
            continue
        found = os.path.join(entry, program)
        if os.path.isfile(found) and os.access(found, os.X_OK):
            return os.path.normpath(entry)
    return None


def administrator_path(path: str) -> str:
    """The search path for a command that runs with administrator rights.

    The folder of pnpm and the folder of node as the person's `path` finds them, then the
    system folders, and nothing else of that path. sudo does not look in those two folders.
    They come first because the command must run the person's Node.js: many systems have
    an older one in /usr/bin, and Playwright refuses it.
    """
    folders: list[str] = []
    for entry in (_folder_of("pnpm", path), _folder_of("node", path)):
        if entry and entry not in folders and entry not in SYSTEM_PATH:
            folders.append(entry)
    return os.pathsep.join([*folders, *SYSTEM_PATH])


def administrator_line(command: str, *, as_root: bool, path: str | None = None) -> list[str]:
    """One command, as it is started with administrator rights. As root there is no `sudo`.

    This one function makes the line that is shown and the line that is run. With `path`
    (the person's search path) the command gets the search path of `administrator_path`.
    """
    line = [SHELL, "-c", command]
    if path is not None:
        line = [ENV, f"PATH={administrator_path(path)}", *line]
    return line if as_root else ["sudo", *line]


def command_line(command: str, as_root: bool) -> list[str]:
    """One command of the tool list, as it is started. As root there is no `sudo`."""
    return administrator_line(command, as_root=as_root)


def _state(result: Result) -> str:
    if result.state == "missing":
        return "missing"
    return f"found {result.found}, wanted {result.wanted}"


def install(tools: list[Tool], platform: str, root: Path, *, ci: bool, no_sudo: bool,
            as_root: bool, has_apt: bool, confirm: Callable[[str], bool], run: Run,
            out: Callable[[str], object], check: Check = check_needed,
            recheck: Check = check_tool) -> tuple[int, list[Program]]:
    """Install what is missing. Returns 0 or 1, and the programs that were not there before.

    1 means the person has something to do; the lines printed say what. In CI nothing is run:
    the list is printed and the result is 1, whatever `confirm` would answer.
    """
    found = wanted(tools, platform, root, ci=ci, check=check)
    if not found:
        return 0, []
    can_run = platform == "linux" and has_apt
    ours = [(tool, result) for tool, result in found if can_run and tool.sudo_install.get(platform)]
    by_hand = [(tool, result) for tool, result in found if (tool, result) not in ours]

    if ours:
        out("These tools need administrator rights. The commands that will run:")
        for tool, result in ours:
            out(f"  {tool.name} ({_state(result)})")
            for command in tool.sudo_install[platform]:
                out(f"      {shlex.join(command_line(command, as_root))}")
    if by_hand:
        out("Install these yourself:")
        for tool, result in by_hand:
            out(f"  {tool.name} ({_state(result)}): {person_install(tool, platform)}")
        if not can_run:
            out("The installer runs system commands only on Linux with apt-get. "
                "Nothing of this was tried on another system.")
    if not ours:
        out("Then run ./install.sh again.")
        return 1, []
    if ci:      # in CI no system command runs, whatever the answer would be
        out("System tools are not installed in CI. Add the tools listed above to the job, "
            "then run ./install.sh again.")
        return 1, []
    if no_sudo:
        out("Nothing was run (--no-sudo). Run the commands yourself, then run ./install.sh again.")
        return 1, []
    if not confirm(QUESTION_AS_ROOT if as_root else QUESTION):
        out("Nothing was run. Run the commands yourself, then run ./install.sh again.")
        return 1, []

    programs: list[Program] = []
    for tool, result in ours:
        out(f"install   {tool.name}")
        lines = [command_line(command, as_root) for command in tool.sudo_install[platform]]
        if any(run(line) != 0 for line in lines):
            out(f"FAILED    {tool.name}: a command did not work. Read its message above, "
                "then run ./install.sh again.")
            return 1, programs
        after = recheck(tool, platform, root)
        if after.state != "ok":
            out(f"FAILED    {tool.name}: the commands ran, but it is still not {after.wanted}.")
            return 1, programs
        if result.state == "missing":       # a program that was already there is not recorded
            programs.append(Program(tool.name, "; ".join(shlex.join(line) for line in lines),
                                    sudo=True))
    if by_hand:
        out("Install the tools named above yourself, then run ./install.sh again.")
        return 1, programs
    return 0, programs


def libraries(tools: list[Tool], platform: str, root: Path, *, ci: bool, no_sudo: bool,
              as_root: bool, has_apt: bool, confirm: Callable[[str], bool], run: Run,
              out: Callable[[str], object], path: str, check: Check = check_needed,
              recheck: Check = check_tool) -> int:
    """The system packages of a tool that is downloaded but cannot start (the browser).

    Returns 0 or 1, as `install` does. They come after the tool itself, because the command
    is one of the tool. As root nothing is asked and no sudo is used, also with `--no-sudo`:
    the command is shown, then run. A person is asked once, in the way of `install`. `path`
    is the PATH of the person: the folders of pnpm and node are taken from it (see
    `administrator_path`), because sudo would not find pnpm.
    """
    if platform != "linux" or not has_apt:
        return 0
    found = [(tool, tool.system_packages[platform]) for tool in tools
             if platform in tool.system_packages
             and libraries_missing(check(tool, platform, root, ci=ci))]
    if not found:
        return 0
    # Each line is built once: the line that is shown is the very list that is run.
    lines = [(tool, administrator_line(command, as_root=as_root, path=path))
             for tool, command in found]
    if not as_root:
        out("These tools cannot start: they need system packages, and that needs "
            "administrator rights. The commands that will run:")
        for tool, line in lines:
            out(f"  {tool.name}")
            out(f"      {shlex.join(line)}")
        if ci:
            out("System packages are not installed in CI by a person's command. "
                "Run the command shown above in the job.")
            return 1
        if no_sudo:
            out("Nothing was run (--no-sudo). Run the command shown above yourself, then run "
                "./install.sh again.")
            return 1
        if not confirm(QUESTION):
            out("Nothing was run. Run the command shown above yourself, then run "
                "./install.sh again.")
            return 1
    if as_root:
        # Root is not asked. The command is still shown before it runs.
        out("These tools cannot start: they need system packages. The commands that run now:")
        for tool, line in lines:
            out(f"  {tool.name}")
            out(f"      {shlex.join(line)}")
    for tool, line in lines:
        out(f"install   {tool.name} (system packages)")
        if run(line) != 0:
            out(f"FAILED    {tool.name}: the command did not work. Read its message above, "
                "then run ./install.sh again.")
            return 1
        if recheck(tool, platform, root).state != "ok":
            out(f"FAILED    {tool.name}: the command ran, but it still cannot start.")
            return 1
    return 0
