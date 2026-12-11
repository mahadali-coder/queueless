"""./install.sh --uninstall: take away what the installer wrote in this project folder.

Only what the record (.factory/machine.json) lists is removed, only where the installer writes
(`.env`, the local file, the files of the local tools), and never a file that git tracks. The
record is a file like any other: nothing it says can make this code remove a committed file.

With `--tools`, the programs in the record are removed too, each with the `uninstall` command of
the tool list. A program with no such command is named, not removed. So is the PATH line set-up
put in the person's shell start file (#432): only that marked line goes, only from the start
files the record names (shell_path.START_FILES), and nothing else of those files.
"""
from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import local_models
import machine_record
import shell_path
from doctor import check_tool, uninstall_command
from install_tools import env_from_example
from machine_record import Record
from tools import Tool, ToolsListError, load_tools

ENV, ENV_EXAMPLE = ".env", ".env.example"
OUR_FILES = (ENV, local_models.FILE, "opencode.json")
OUR_FOLDERS = (".qwen", ".opencode", ".codex")      # .claude/ is committed: never in this list
HOOKS_SETTING, HOOKS_VALUE = "core.hooksPath", ".githooks"
QUESTION = "Remove these? [y/n, Enter = n] "
NEVER = ("sign-ins, and your own settings of any tool in your home folder",
         "the lines that the installers of uv and pnpm added to your shell's start file",
         "Python and the Python packages of the factory (factory/.venv): this command runs "
         "on them")


@dataclass
class Plan:
    """What an uninstall will do, worked out before anything is asked or removed."""
    files: list[str] = field(default_factory=list)          # removed from the project folder
    kept: list[str] = field(default_factory=list)           # "name: why it stays"
    restore_hooks: bool = False
    programs: list[tuple[str, str]] = field(default_factory=list)   # name, uninstall command
    named: list[str] = field(default_factory=list)          # never removed, only named
    start_files: list[str] = field(default_factory=list)    # their PATH line is taken out

    @property
    def empty(self) -> bool:
        return not (self.files or self.restore_hooks or self.programs or self.start_files)


def ours(name: str) -> bool:
    """Is this a place where the installer writes?"""
    return name in OUR_FILES or name.split("/")[0] in OUR_FOLDERS


class GitError(Exception):
    """git could not say which files are committed."""


def tracked(root: Path, names: list[str]) -> set[str]:
    """The names that git tracks. When git cannot answer, nothing is guessed: GitError."""
    if not names:
        return set()
    try:
        done = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", *names],
                              capture_output=True, text=True, check=False)
    except OSError as error:
        raise GitError from error
    if done.returncode != 0:
        raise GitError
    return {name for name in done.stdout.split("\0") if name}


def _led_out(root: Path, name: str) -> bool:
    """Does a link on the way lead this name out of its folder?"""
    try:
        return (root / name).parent.resolve() != (root.resolve() / name).parent
    except (OSError, RuntimeError):
        return True


def _same(one: Path, other: Path) -> bool:
    try:
        return one.read_bytes() == other.read_bytes()
    except OSError:
        return False


def _made_from_example(env: Path, example: Path) -> bool:
    """.env is still what the installer made from the example (or a plain copy of it)."""
    if _same(env, example):
        return True
    try:
        made = env_from_example(example.read_text(encoding="utf-8"))
        return env.read_text(encoding="utf-8") == made
    except (OSError, UnicodeDecodeError):
        return False


def hooks_value(root: Path) -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(root), "config", "--local", "--get",
                               HOOKS_SETTING], capture_output=True, text=True, check=False)
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def make_plan(root: Path, record: Record, tools: dict[str, Tool], platform: str,
              with_tools: bool) -> Plan:
    plan = Plan()
    committed = tracked(root, list(record.files))
    for name in record.files:
        path = root / name
        if not ours(name):
            plan.kept.append(f"{name}: not a file the installer writes")
        elif name in committed:
            plan.kept.append(f"{name}: git tracks it, and a committed file is never removed")
        elif _led_out(root, name):
            plan.kept.append(f"{name}: a link leads out of its folder")
        elif path.is_dir() and not path.is_symlink():
            plan.kept.append(f"{name}: it is a folder now")
        elif not path.exists() and not path.is_symlink():
            continue                                    # gone already
        elif name == ENV and not _made_from_example(path, root / ENV_EXAMPLE):
            plan.kept.append(f"{name}: it is no longer equal to {ENV_EXAMPLE}, so it is yours")
        else:
            plan.files.append(name)
    now = hooks_value(root)
    if record.hooks_known and now != record.hooks_before:
        if now == HOOKS_VALUE:
            plan.restore_hooks = True
        else:
            plan.kept.append(f"the git hooks setting ({HOOKS_SETTING}): it was changed after "
                             "the install")
    system = [program.name for program in record.programs if program.sudo]
    home = [program for program in record.programs if not program.sudo]
    if system:
        plan.named.append("system packages installed with sudo (" + ", ".join(system)
                          + "): remove them with your package manager if you want to")
    if home and not with_tools:
        plan.named.append("programs in your home folder (" + ", ".join(p.name for p in home)
                          + "): to remove them, run ./install.sh --uninstall --tools")
    for program in reversed(home if with_tools else []):    # the last one installed goes first
        tool = tools.get(program.name)
        # By what the factory recorded: an npm install of Claude Code goes with npm (#408).
        command = uninstall_command(tool, platform, program.command) if tool else None
        if command:
            plan.programs.append((program.name, command))
        else:
            where = f"see {tool.source}" if tool else "it is no longer in the tool list"
            plan.named.append(f"{program.name}: the tool list has no uninstall command for it; "
                              f"{where}")
    if with_tools:
        plan.start_files = list(record.start_files)
    elif record.start_files:
        plan.named.append("the PATH line set-up added to "
                          + ", ".join(shell_path.shown(name) for name in record.start_files)
                          + ": to take it out, run ./install.sh --uninstall --tools")
    plan.named += NEVER
    return plan


def show(plan: Plan, record: Record, out: Callable[[str], object]) -> None:
    if plan.files or plan.restore_hooks:
        out("This will be removed from the project folder:")
        for name in plan.files:
            out(f"  {name}")
        if plan.restore_hooks:
            out(f"  the git hooks setting ({HOOKS_SETTING}), back to: "
                + (record.hooks_before or "not set"))
    if plan.programs:
        out("These programs will be removed:")
        for name, command in plan.programs:
            out(f"  {name}: {command}")
    if plan.start_files:
        out("This line will be taken out of your shell's start file:")
        for name in plan.start_files:
            out(f"  {shell_path.shown(name)}: {shell_path.MARKED}")
    if plan.kept:
        out("Kept:")
        for line in plan.kept:
            out(f"  {line}")
    out("Never removed by the installer:")
    for line in plan.named:
        out(f"  {line}")


def remove_files(root: Path, names: list[str], out: Callable[[str], object]) -> None:
    """Remove the files, then every folder of ours that is empty now."""
    for name in names:
        (root / name).unlink(missing_ok=True)
        out(f"removed   {name}")
    folders = {parent for name in names for parent in Path(name).parents
               if parent.parts and parent.parts[0] in OUR_FOLDERS}
    for folder in sorted(folders, key=lambda path: len(path.parts), reverse=True):
        try:
            (root / folder).rmdir()         # only an empty folder goes
        except OSError:
            if len(folder.parts) == 1:
                out(f"kept      {folder}/: it still holds files the installer did not write")


def restore_hooks(root: Path, before: str | None) -> bool:
    """Put the git hooks setting back. False when git did not do it."""
    args = ["--unset", HOOKS_SETTING] if before is None else [HOOKS_SETTING, before]
    try:
        done = subprocess.run(["git", "-C", str(root), "config", "--local", *args],
                              capture_output=True, text=True, check=False)
    except OSError:
        return False
    return done.returncode == 0 and hooks_value(root) == before


def take_out_lines(home: Path, names: list[str], created: tuple[str, ...],
                   out: Callable[[str], object]) -> list[str]:
    """Take set-up's PATH line out of each start file; a file set-up made goes when nothing
    else is in it. The names whose line is still there."""
    failed = []
    for name in names:
        result = shell_path.take_out(home, name, created=name in created)
        if result == "failed":
            out(f"FAILED    the PATH line in {shell_path.shown(name)}: the file could not be "
                f"changed. Take out this line yourself: {shell_path.MARKED}")
            failed.append(name)
        elif result == "removed":
            out(f"removed   the PATH line from {shell_path.shown(name)}")
    return failed


def uninstall(root: Path, platform: str, *, with_tools: bool, confirm: Callable[[str], bool],
              shell: Callable[[str], int], out: Callable[[str], object],
              home: Path | None = None) -> int:
    """0: done, or nothing to do. 1: something is left for the person. 2: a broken tool list.
    `home`: the person's home folder, where the start files are (default: this user's)."""
    try:
        record = machine_record.load(root)
    except machine_record.RecordError as error:
        out(f"{error}. Nothing was removed.")
        return 1
    if record is None:
        out(f"There is no record of an install ({machine_record.FILE}). Nothing was removed.")
        return 0
    try:
        tools = {tool.name: tool for tool in load_tools(root / "factory" / "tools.yaml")}
    except ToolsListError as error:
        out(str(error))
        return 2
    try:
        plan = make_plan(root, record, tools, platform, with_tools)
    except GitError:
        out("git could not say which files are committed. Nothing was removed.")
        return 1
    show(plan, record, out)
    if not plan.empty and not confirm(QUESTION):
        out("Nothing was removed.")
        return 1

    remove_files(root, plan.files, out)
    failed: list[str] = []
    hooks_failed = False
    if plan.restore_hooks:
        if restore_hooks(root, record.hooks_before):
            out("restored  the git hooks setting")
        else:
            out("FAILED    the git hooks setting: git did not change it.")
            hooks_failed = True
    for name, command in plan.programs:
        if shell(command) != 0 or check_tool(tools[name], platform, root).state != "missing":
            out(f"FAILED    {name}: it is still there. Its command: {command}")
            failed.append(name)
        else:
            out(f"removed   {name}")
    # A program with no command of its own can go with another one (Node lives in pnpm's
    # folder). Say so, or the hint above reads as if it were still there.
    for program in record.programs if with_tools else ():
        tool = tools.get(program.name)
        if (tool is not None and not program.sudo and not tool.uninstall.get(platform)
                and check_tool(tool, platform, root).state == "missing"):
            out(f"removed   {program.name} (it went with another program)")

    lines_left = take_out_lines(home or Path.home(), plan.start_files,
                                record.created_start_files, out)
    if not with_tools:
        lines_left = list(record.start_files)
    # Without --tools every program is still here. With it, only the ones that failed.
    left = tuple(program for program in record.programs
                 if not with_tools or program.name in failed)
    if left or hooks_failed or lines_left:
        # The hooks setting stays in the record when git did not change it: a later run can.
        machine_record.save(root, Record(programs=left, hooks_known=hooks_failed,
                                         hooks_before=record.hooks_before
                                         if hooks_failed else None,
                                         start_files=tuple(lines_left),
                                         created_start_files=tuple(
                                             name for name in record.created_start_files
                                             if name in lines_left)))
        out(f"The record stays ({machine_record.FILE}): it lists what is still here.")
    else:
        machine_record.remove(root)
    if failed or hooks_failed or (with_tools and lines_left):
        out("Not everything was removed. Read the lines above.")
        return 1
    out("Done." if not plan.empty else "There was nothing to remove.")
    return 0
