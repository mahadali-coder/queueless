"""Check every tool in the tool list and say what to do about each problem."""
from __future__ import annotations

import dataclasses
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from pathlib import Path

import agent_identity
import ai_plugins
import ai_tool
import codex_model
import config_file
import factory_tests
import install_record
import local_models
import machine_record
import model_profiles
import progress_check
import review_input
import setups
import spec_rules
from tools import (
    Tool,
    ToolsListError,
    checked_by_installing,
    is_ci,
    load_tools,
    parse_version,
    platform_key,
    version_ok,
)


@dataclass(frozen=True)
class Result:
    name: str
    wanted: str
    found: str
    state: str   # "ok", "missing", "wrong" or "skipped"
    action: str


def _run(command: str, root: Path) -> tuple[int, str]:
    try:
        done = subprocess.run(command, shell=True, cwd=root, capture_output=True,
                              text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return 124, ""
    return done.returncode, done.stdout + done.stderr


NODE = "node"
# A check that exits with this code says: the tool is there, but it cannot start for want of
# system packages (see `system_packages` in tools.py).
CANNOT_START = "cannot start"
EXIT_CANNOT_START = 3


# What a person does about missing system packages. The command needs administrator rights
# and a search path with the folders of pnpm and node, which nobody should type by hand:
# the installer builds the line and shows it before it runs it; a normal user is asked first
# (system_tools.py).
INSTALL_PACKAGES = "./install.sh (it shows the command for the system packages before it runs it)"


def libraries_missing(result: Result) -> bool:
    """True when the tool is there but cannot start: its system packages are missing."""
    return result.state == "wrong" and result.found == CANNOT_START


def pnpm_cannot_install_node() -> bool:
    """True when the pnpm on this machine is not the one `make setup` installs.

    Only that pnpm (in PNPM_HOME) can install Node.js. A pnpm put there by npm or by the
    system gives the error ERR_PNPM_CANNOT_MANAGE_NODE, so the install command of node would
    fail. With no pnpm at all, the answer is False: the normal advice is right.
    """
    found = shutil.which("pnpm")
    if found is None:
        return False
    home = os.environ.get("PNPM_HOME") or os.path.join(os.path.expanduser("~"), ".local",
                                                      "share", "pnpm")
    return os.path.commonpath([os.path.abspath(found), os.path.abspath(home)]) != \
        os.path.abspath(home)


def node_by_hand(tool: Tool) -> str | None:
    """The advice for Node.js when this machine cannot install it with pnpm; else None."""
    if tool.name != NODE or not pnpm_cannot_install_node():
        return None
    return (f"the pnpm here was not installed by make setup, so it cannot install Node.js. "
            f"Install Node.js {install_line(tool)} "
            f"({wanted_text(tool)}) yourself ({tool.source}), then run make doctor again")


def first_line(tool: Tool) -> str:
    """The first major line a version or a range names: `22` of `^22.22.2 || >=24`."""
    match = re.search(r"\d+", tool.version)
    return match.group(0) if match else tool.version


def install_version(tool: Tool) -> str:
    """What the install line gives: `26.13.1` of `pnpm env use --global 26.13.1` (issue #412).
    Else the first line of the version."""
    for line in tool.install.values():
        match = re.search(r"pnpm env use --global (\d+(?:\.\d+)*)", line)
        if match:
            return match.group(1)
    return first_line(tool)


def install_line(tool: Tool) -> str:
    """The major line the install line gives (`26`): the line to advise."""
    return install_version(tool).split(".")[0]


def person_install(tool: Tool, platform: str) -> str:
    """The line a person runs to install a base tool: on Linux the one for the first package
    manager of `install_by_manager` this machine has (review I3), else `install`."""
    if platform == "linux":
        for manager, line in tool.install_by_manager.items():
            if shutil.which(manager):
                return line
    return tool.install[platform]


def wanted_text(tool: Tool) -> str:
    """What the check wants, as the tables and lines say it: `= 3.13`, `>= 2.60`, or the range
    itself (`^22.22.2 || ^24.15.0 || ^26.0.0`)."""
    if tool.version_rule == "range":
        return tool.version
    return f"{'=' if tool.version_rule == 'exact' else '>='} {tool.version}"


def node_elsewhere(tool: Tool, environ: Mapping[str, str]) -> str | None:
    """For Node.js found outside the pnpm folder of `make setup` (Homebrew, nvm or another
    installer): how to change that one, or how to put the one of `make setup` first (#411).
    `pnpm env use` changes only its own Node.js. None for any other tool or place."""
    if tool.name != NODE:
        return None
    found = shutil.which("node", path=environ.get("PATH", ""))
    home = environ.get("PNPM_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share",
                                                    "pnpm")
    if found is None or os.path.commonpath([os.path.abspath(found), os.path.abspath(home)]) == \
            os.path.abspath(home):
        return None
    line = install_line(tool)
    real = os.path.realpath(found)
    if "/Cellar/" in real or "/homebrew/" in real:
        # Homebrew has no node@26 (review I1): its formula `node` is the newest line, which
        # moves on by itself, so the person checks what it gave.
        how = (f"it is from Homebrew: brew upgrade node (brew install node if it is not "
               f"installed), then check that node --version shows v{line}; if it shows "
               "another line, use the Node.js of make setup below")
    elif "/.nvm/" in real:
        how = f"it is from nvm: nvm install {line} && nvm alias default {line}"
    else:
        how = "update it the way you installed it"
    return (f"the node found first is {found}; {how}. Or use the Node.js of make setup: "
            f"pnpm env use --global {install_version(tool)}, with {home} before "
            f"{os.path.dirname(found)} on your PATH")


# --- Claude Code: which install is on this machine, and the command that fits it (#408) ---
# Claude Code is installed in more than one way, and each way owns its files: Anthropic's
# installer (the "native" install: ~/.local/bin/claude points into
# ~/.local/share/claude/versions/), npm (<prefix>/lib/node_modules/@anthropic-ai/claude-code) or
# Homebrew (.../Caskroom/<cask>/). A second installer on top of the first one fails or leaves two
# copies that fight over ~/.local/bin/claude (npm: EEXIST). So a missing Claude Code is installed
# with the line of factory/tools.yaml (Anthropic's installer), and one that is there is changed
# only with the tool of the kind that put it there. Every other tool keeps its tool-list lines.

CLAUDE = "claude-code"
CLAUDE_PACKAGE = "@anthropic-ai/claude-code"
LATEST = "latest"      # the release a below-minimum Claude Code is moved to (#432)
CLAUDE_TROUBLESHOOT = "https://code.claude.com/docs/en/troubleshoot-install"


@dataclass(frozen=True)
class ClaudeInstall:
    kind: str           # "native", "npm", "homebrew" or "other"
    path: str           # the file `claude` leads to, after every link
    where: str = ""     # npm: its prefix; homebrew: the cask


def find_claude(environ: Mapping[str, str]) -> ClaudeInstall | None:
    """The Claude Code that `claude` on the PATH of `environ` is; None when there is none."""
    launcher = shutil.which("claude", path=environ.get("PATH", ""))
    if launcher is None:
        return None
    real = Path(os.path.realpath(launcher))
    parts = real.parts
    if real.parent.name == "versions" and real.parent.parent.name == "claude":
        return ClaudeInstall("native", str(real))
    scope = CLAUDE_PACKAGE.split("/")[0]
    if "node_modules" in parts and scope in parts:
        at = parts.index("node_modules")
        if at >= 2 and parts[at - 1] == "lib":     # npm's <prefix>/lib/node_modules
            return ClaudeInstall("npm", str(real), str(Path(*parts[:at - 1])))
        return ClaudeInstall("other", str(real))   # bun or another tool: not npm's prefix
    if "Caskroom" in parts and parts.index("Caskroom") + 1 < len(parts):
        return ClaudeInstall("homebrew", str(real), parts[parts.index("Caskroom") + 1])
    return ClaudeInstall("other", str(real))


def _npm_prefix(found: ClaudeInstall, environ: Mapping[str, str]) -> str:
    """The npm prefix as a shell word: `"$HOME/.local"` for the one the factory used."""
    home = environ.get("HOME")
    if home and found.where == str(Path(home) / ".local"):
        return '"$HOME/.local"'
    return shlex.quote(found.where)


def _npm(found: ClaudeInstall, environ: Mapping[str, str], verb: str, package: str) -> str:
    return f"npm {verb} -g --prefix {_npm_prefix(found, environ)} {package}"


def change_command(tool: Tool, platform: str, environ: Mapping[str, str]) -> str | None:
    """The command that brings this tool to its version. None: only the person can, because
    the factory does not know the installer that put it there."""
    found = find_claude(environ) if tool.name == CLAUDE else None
    if found is None:
        return tool.install[platform]
    if found.kind == "native":
        # Its own install command, to the newest release, as a fresh install gets (#432: the
        # owner's exception to the seven-day rule). Not `claude update`, which follows the
        # person's own channel setting.
        return f"claude install {LATEST}"
    if found.kind == "npm":
        return _npm(found, environ, "install", f"{CLAUDE_PACKAGE}@{LATEST}")
    if found.kind == "homebrew":
        return f"brew upgrade --cask {shlex.quote(found.where)}"
    return None


def _claude_removal(found: ClaudeInstall, environ: Mapping[str, str]) -> str | None:
    if found.kind == "npm":
        return _npm(found, environ, "uninstall", CLAUDE_PACKAGE)
    if found.kind == "homebrew":
        return f"brew uninstall --cask {shlex.quote(found.where)}"
    return None


def uninstall_command(tool: Tool, platform: str, recorded: str) -> str | None:
    """How `./install.sh --uninstall --tools` takes away what the factory installed, by the
    command it recorded (review M5): an npm install of Claude Code by an older factory is
    undone by npm at the same prefix; anything else by the tool list's line."""
    words = recorded.split()
    if tool.name == CLAUDE and words[:3] == ["npm", "install", "-g"] and \
            words[-1].lstrip("@").split("@")[0] == CLAUDE_PACKAGE[1:]:
        return " ".join(["npm", "uninstall", *words[2:-1], CLAUDE_PACKAGE])
    return tool.uninstall.get(platform)


def in_folder(command: str, tool: Tool, platform: str) -> str:
    """A tool list line that runs the factory's own scripts works only in the project folder,
    so a line shown for a person to paste says so (review N1)."""
    if command == tool.install.get(platform) and "--project factory" in command:
        return f"in the project folder, in bash or zsh: {command}"
    return command


# The processors the pinned Claude Code download covers (factory/tools.yaml, review N2).
CLAUDE_MACHINES = ("x86_64", "amd64", "aarch64", "arm64")


def this_machine() -> tuple[str, bool]:
    """The processor, and whether this is a musl Linux: its loader for this processor, as the
    install line checks (a glob there fails in zsh, re-review 2 R1)."""
    machine = os.uname().machine
    return machine, Path(f"/lib/ld-musl-{machine}.so.1").exists()


def claude_uncovered(platform: str) -> str | None:
    """The machine, when the pinned download of Claude Code has no binary for it."""
    machine, musl = this_machine()
    if machine in CLAUDE_MACHINES and not (platform == "linux" and musl):
        return None
    return f"{machine}{', musl' if musl else ''}"


def failed_todo(tool: Tool, platform: str, environ: Mapping[str, str]) -> str:
    """The line for "Still for you to do" when the install or the update did not give the
    version. It never repeats a command that would fail the same way."""
    install = tool.install[platform]
    found = find_claude(environ) if tool.name == CLAUDE else None
    if tool.name != CLAUDE:
        return (f"Install {tool.name} yourself, then run ./install.sh again: "
                f"{in_folder(install, tool, platform)}")
    if (machine := claude_uncovered(platform)):
        # The same line would fail the same way here (review N2).
        return (f"The pinned download of {tool.name} {tool.version} has no binary for this "
                f"machine ({machine}). Install it with Anthropic's installer as "
                f"{CLAUDE_TROUBLESHOOT} says (see Claude Code in docs/guides/troubleshooting.md),"
                " then run ./install.sh again.")
    pinned = f"the pinned release binary, in the project folder, in bash or zsh: {install}"
    if found is None:
        return (f"Install {tool.name} yourself from {pinned}. Then run ./install.sh again "
                f"(if it fails, see {CLAUDE_TROUBLESHOOT})")
    if found.kind == "native":
        return f"Update {tool.name} yourself from {pinned}. Then run ./install.sh again."
    if (removal := _claude_removal(found, environ)):
        how = "npm" if found.kind == "npm" else "Homebrew"
        return (f"{tool.name} was installed with {how} ({found.path}) and could not be "
                f"updated that way. Run {removal}, then install it from {pinned}. Then run "
                "./install.sh again.")
    return (f"{tool.name} at {found.path} was not installed by Anthropic's installer, npm or "
            "Homebrew, so the factory does not change it. Update it the way you installed it, "
            f"or take it away and install it from {pinned}. Then run ./install.sh again.")


def check_tool(tool: Tool, platform: str, root: Path) -> Result:
    if tool.kind == "ai-model":
        return Result(tool.name, "-", "served elsewhere", "ok", "")
    code, output = _run(tool.verify, root)

    if tool.kind == "library-group":
        # Setup never rewrites a lock file: a person updates it and commits it.
        wanted = str(tool.lock_file)
        project = Path(wanted).parent.as_posix()
        if not checked_by_installing(tool, platform):
            action = f"run: uv lock --project {project}, then commit {wanted}"
        else:
            # The check is the install command itself (pnpm): running it again is the fix.
            action = f"run: {tool.install[platform]}"
        if not (root / wanted).is_file():
            return Result(tool.name, wanted, "no lock file", "wrong", action)
        if code == 0:
            return Result(tool.name, wanted, "in sync", "ok", "")
        return Result(tool.name, wanted, "out of sync", "wrong", action)

    wanted = wanted_text(tool)
    if code == EXIT_CANNOT_START and tool.system_packages.get(platform):
        return Result(tool.name, wanted, CANNOT_START, "wrong", f"run: {INSTALL_PACKAGES}")

    found = parse_version(output) if code == 0 else None
    if found is None:
        if tool.base:
            command = in_folder(person_install(tool, platform), tool, platform)
            action = f"install it yourself{'' if command.startswith('in ') else ':'} {command}"
        elif (by_hand := node_by_hand(tool)):
            action = by_hand
        else:
            action = "run: make setup"
        return Result(tool.name, wanted, "missing", "missing", action)

    found_text = ".".join(str(part) for part in found)
    if version_ok(found, tool.version, tool.version_rule):
        return Result(tool.name, wanted, found_text, "ok", "")
    # Claude Code is changed the way it was installed (#408); None: only the person can.
    change = node_by_hand(tool) or change_command(tool, platform, os.environ)
    if change is None:
        return Result(tool.name, wanted, found_text, "wrong",
                      f"wanted {wanted}; {failed_todo(tool, platform, os.environ)}")
    # A Node.js from Homebrew or nvm: how to change that one too (#411).
    elsewhere = None if node_by_hand(tool) else node_elsewhere(tool, os.environ)
    change = in_folder(change, tool, platform)
    return Result(tool.name, wanted, found_text, "wrong", f"wanted {wanted}; to change it: "
                  f"{change}" + (f". Also: {elsewhere}" if elsewhere else ""))


def product_parts(root: Path) -> set[str] | None:
    """The parts named in PRODUCT_PARTS of .factory/config.env, or None with no such file.
    A file with no PRODUCT_PARTS line names no part (as the installer writes it). It reads the
    file as check.read_config does, without importing the gate."""
    path = root / ".factory" / "config.env"
    if not path.is_file():
        return None
    parts: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key.strip() == "PRODUCT_PARTS":
            parts = set(value.strip().strip("\"'").split())
    return parts


def check_needed(tool: Tool, platform: str, root: Path, *, ci: bool) -> Result:
    """Like check_tool, but skips a dev tool in CI, a tool of a product part that
    PRODUCT_PARTS does not name, and accepts a missing optional tool."""
    if tool.part:
        parts = product_parts(root)
        if parts is not None and tool.part not in parts:
            action = f"not needed: PRODUCT_PARTS names no {tool.part}"
            if (root / tool.part).is_dir():
                action += (f" ({tool.part}/ exists: name it in PRODUCT_PARTS if it is a "
                           "product part)")
            return Result(tool.name, "-", "not checked", "skipped", action)
    if tool.needed == "dev" and ci:
        return Result(tool.name, "-", "not checked", "skipped", "skipped: not needed in CI")
    result = check_tool(tool, platform, root)
    if tool.needed == "optional" and result.state != "ok":
        return Result(tool.name, result.wanted, result.found, "skipped", "optional: not installed")
    return result


def follow_setups(tools: list[Tool], wanted: Collection[str]) -> list[Tool]:
    """The tool list of a machine with a chosen setup: the AI tools named in `wanted` are for
    developers (`dev`), every other AI tool is optional. No other tool changes."""
    return [tool if tool.kind != "ai-tool" else
            dataclasses.replace(tool, needed="dev" if tool.name in wanted else "optional")
            for tool in tools]


def _ai_tool_name(root: Path, out: Callable[[str], object]) -> str:
    """The tools.yaml name of AI_TOOL in .factory/local.env (#383); "" when it has none, or
    one that cannot be used (named in a note, and as a problem by ai_tool_lines)."""
    try:
        value = ai_tool.local_value(root)
    except ai_tool.ToolError as error:
        out(f"note: {error}. Checked without it.")
        return ""
    return ai_tool.TOOLS[value].name if value else ""


def for_machine(tools: list[Tool], root: Path, out: Callable[[str], object] = print
                ) -> list[Tool]:
    """The tool list as this machine needs it: the AI tools of the chosen setups
    (.factory/machine.json) and the person's AI tool (AI_TOOL in .factory/local.env, #383).
    With neither, the list is returned as it is."""
    tool = _ai_tool_name(root, out)
    wanted = {tool} if tool else set()
    try:
        record = machine_record.load(root)
        if record is None or not record.setups:
            return follow_setups(tools, wanted) if wanted else tools
        needs = setups.needs(root)
    except (machine_record.RecordError, ValueError, OSError) as error:
        out(f"note: {error}. Checked as on a machine with no chosen setup.")
        return follow_setups(tools, wanted) if wanted else tools
    return follow_setups(tools, wanted | {needs[key] for key in record.setups if key in needs})


def ai_tool_lines(root: Path) -> list[str]:
    """A problem line when AI_TOOL in .factory/local.env is not one of the four: make next
    refuses on it."""
    try:
        ai_tool.local_value(root)
    except ai_tool.ToolError as error:
        return [f"\nproblem: {error}. Set it to one of them, or delete the line."]
    return []


def check_all(tools: list[Tool], platform: str, root: Path, *, ci: bool = False) -> list[Result]:
    return [check_needed(tool, platform, root, ci=ci) for tool in tools]


def plugin_results(environ: Mapping[str, str], ci: bool = False) -> list[Result]:
    """#453: one optional row per AI tool on PATH: is superpowers there? A missing one is
    advice only (state "skipped"): set-up installs it, or the person runs the command."""
    if ci:
        return []
    rows = ai_plugins.doctor_rows(ai_plugins.lists(environ, most=15),
                                  ai_plugins.finder(environ), environ)
    return [Result(name, "optional", "installed" if there else "missing",
                   "ok" if there else "skipped", f"optional: run {command}")
            for name, there, command in rows]


def problems(results: list[Result]) -> list[Result]:
    return [result for result in results if result.state in ("missing", "wrong")]


def format_table(results: list[Result]) -> str:
    rows = [("TOOL", "WANTED", "FOUND", "STATUS")]
    rows += [(r.name, r.wanted, r.found, "OK" if r.state == "ok" else r.action) for r in results]
    widths = [max(len(row[column]) for row in rows) for column in range(3)]
    return "\n".join(
        "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row[:3])) + "  " + row[3]
        for row in rows
    )


def leftover_lines(root: Path) -> list[str]:
    """The `.new` files `factory/install` left beside an edited file: a conflict nobody
    settled. Each one is merged into its file or deleted."""
    found = install_record.leftover_new(root)
    if not found:
        return []
    return [f"\n{len(found)} .new file(s) from factory/install are still here. Merge each into "
            "its file, or delete it:", *(f"  {path}" for path in found)]


def record_lines(root: Path) -> list[str]:
    """A STEP_RECORD or CHANGELOG_RECORD value in .factory/config.env that is not on, off or
    empty (issue #333): it is read as off, so a typing slip would turn a check off unseen."""
    found = [problem for name in ("STEP_RECORD", "CHANGELOG_RECORD")
             if (problem := progress_check.record_problem(
                 name, progress_check.raw_record(root, name)))]
    if not found:
        return []
    return ["\n.factory/config.env has a record setting that is not on or off. Write on or "
            "off:", *(f"  {line}" for line in found)]


def factory_tests_lines(root: Path) -> list[str]:
    """A FACTORY_TESTS value in .factory/config.env that is not `always` or `when-changed`:
    the full check stops on it, so it is named here first (review M4, issue #330)."""
    path = root / ".factory" / "config.env"
    if not path.is_file():
        return []
    problem = factory_tests.problem(config_file.read_config(path))
    return [f"\n.factory/config.env: {problem}"] if problem else []


def spec_lines(root: Path) -> list[str]:
    """One note while SPEC_RULES is not on: the spec checks of the gate do not run. Advice
    only (issue #347): it never fails doctor."""
    path = root / ".factory" / "config.env"
    if path.is_file() and spec_rules.rules_on(config_file.read_config(path)):
        return docs_size_lines(root, config_file.read_config(path))
    return ["\nnote: SPEC_RULES is off: the gate does not check the specs (advice only). "
            "Run make specs-init to turn it on."]


# As spec_review_read.MAX_INPUT_CHARS (a test keeps them equal); that module needs the model's.
REVIEW_LIMIT = 120_000
DOCS_TOO_LARGE = (
    "\nnote: the docs DOCS_PATHS names hold {size} characters, more than the spec review can "
    "send ({limit}), so it sends only the docs a change touches (advice only). Name the "
    "project's own docs in DOCS_PATHS, for example README.md docs/architecture.md "
    "docs/developer-guide.md docs/user-guide.md (issue #363).")


def docs_size_lines(root: Path, config: dict[str, str]) -> list[str]:
    docs = review_input.docs_files(root, config, spec_rules.spec_dir(config))
    size = len(review_input.bundle(docs))
    return [DOCS_TOO_LARGE.format(size=size, limit=REVIEW_LIMIT)] if size > REVIEW_LIMIT else []


OVERRIDE_LOGIN_NOTE = (
    "\nnote: the spec review is on (SPEC_REVIEW_ENABLED is yes) and AGENT_LOGIN is empty, so "
    "the agent works with your own login and an override comment rests on the guard alone "
    "(advice only). See docs/guides/agent-identity.md.")


REVIEW_OFF_NOTE = (
    "\nnote: SPEC_RULES is on, but the spec review in CI is off (SPEC_REVIEW_ENABLED is not "
    "yes), so no pull request is read against the specs on GitHub (advice only). See "
    "docs/guides/checkers.md, \"Turning it on\".")


MACHINE_NOTE = (
    "\nnote: the spec review runs on this machine (SPEC_REVIEW_WHERE is machine): make next "
    "reviews its pull request after a build, and make spec-review PR=<n> reviews any other "
    "(advice only). See docs/guides/checkers.md, \"On this machine\".")
def leaves_lines(root: Path, environ: Mapping[str, str], ci: bool = False) -> list[str]:
    """#371: full local with a checker whose address leaves this machine: one warning line
    (advice only). Not in CI, where no review on this machine runs."""
    try:
        warning = None if ci else model_profiles.leaves_line(root, environ)
    except OSError:
        return []
    return [f"\nwarning: {warning} (advice only)."] if warning else []


def where_lines(root: Path) -> list[str]:
    """A problem line when SPEC_REVIEW_WHERE holds a value that is not one of
    model_profiles.WHERE_VALUES: no spec review then knows where to run."""
    config = config_file.read_config(root / ".factory" / "config.env")
    problem = model_profiles.where_problem(config)
    return [f"\nproblem: {problem} in .factory/config.env. Set it to one of them."] if problem \
        else []


def override_login_lines(root: Path, run: Callable = subprocess.run, ci: bool = False
                         ) -> list[str]:
    """Advice on the CI spec review, nothing when GitHub cannot be asked. Final review I1 (b):
    it is on and the agent has no login of its own. #360: SPEC_RULES is on and it is off.
    #365: with SPEC_REVIEW_WHERE=machine the CI review is meant to be off: a note on the
    review on this machine instead, and no GitHub call."""
    config = config_file.read_config(root / ".factory" / "config.env")
    rules_on = config.get("SPEC_RULES", "").strip() == "on"
    agent = agent_identity.agent_login(config)
    if ci or (agent and not rules_on):
        return []
    if model_profiles.where(config) == "machine":
        return [MACHINE_NOTE] if rules_on else []
    try:
        done = run(["gh", "variable", "get", "SPEC_REVIEW_ENABLED"], capture_output=True,
                   text=True, timeout=15, stdin=subprocess.DEVNULL, check=False, cwd=root)
    except (OSError, subprocess.SubprocessError):
        return []
    if done.returncode == 0:
        on = str(done.stdout).strip() == "yes"
    elif "not found" in str(getattr(done, "stderr", "")):
        on = False
    else:
        return []
    if on:
        return [] if agent else [OVERRIDE_LOGIN_NOTE]
    return [REVIEW_OFF_NOTE] if rules_on else []


BRANCHES_KEPT_NOTE = (
    "\nnote: merged branches stay on GitHub (delete_branch_on_merge is off) (advice only). An "
    "admin of the repository turns it on: gh repo edit --delete-branch-on-merge. See "
    "docs/guides/setup.md.")


GITHUB_REPO = re.compile(r"(?:https://(?:[^@/]+@)?github\.com/|git@github\.com:|"
                         r"ssh://git@github\.com/)([\w.-]+)/([\w.-]+?)(?:\.git)?/?")
STARTER_NAME = "factory-starter"


def own_repository(root: Path) -> bool:
    """origin is the project's own GitHub repository: set-up has made it (a remote `starter`
    exists beside it), or origin is not the starter (an installed project). A clone whose
    origin is still the starter, the starter itself among them, is not."""
    def url(remote: str) -> str:
        try:
            done = subprocess.run(["git", "-C", str(root), "remote", "get-url", remote],
                                  capture_output=True, text=True, check=False, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return ""
        return done.stdout.strip() if done.returncode == 0 else ""
    found = GITHUB_REPO.fullmatch(url("origin"))
    if not found:
        return False
    return bool(url("starter")) or found.group(2) != STARTER_NAME


def branch_cleanup_lines(root: Path, run: Callable = subprocess.run, ci: bool = False
                         ) -> list[str]:
    """#413: a note when GitHub keeps merged branches; nothing when it cannot be asked, and
    nothing before the project's own repository is set up (re-review N2)."""
    if ci or not own_repository(root):
        return []
    try:
        done = run(["gh", "repo", "view", "--json", "deleteBranchOnMerge",
                    "-q", ".deleteBranchOnMerge"], capture_output=True, text=True, timeout=15,
                   stdin=subprocess.DEVNULL, check=False, cwd=root)
    except (OSError, subprocess.SubprocessError):
        return []
    if done.returncode == 0 and str(done.stdout).strip() == "false":
        return [BRANCHES_KEPT_NOTE]
    return []


CODEX_SANDBOX = ("codex", "sandbox", "-P", ":workspace")
CODEX_SANDBOX_HINT = (
    "\nnote: Codex is chosen, but its sandbox does not start here (`codex sandbox -P "
    ":workspace -C <folder> -- /bin/true` failed) (advice only). "
    "On Ubuntu 24.04 see \"Codex on Ubuntu 24.04\" in docs/guides/ai-tool-setup.md.")


def codex_sandbox_lines(root: Path, platform: str, run: Callable = subprocess.run,
                        which: Callable = shutil.which) -> list[str]:
    """One note when Codex is a chosen tool on Linux and its sandbox does not start. It is
    advice only: it never fails doctor and changes nothing of ours (Codex may write
    its own files). Without Codex it runs nothing."""
    if platform != "linux":
        return []
    try:
        codex = ai_tool.local_value(root) == "codex"
    except ai_tool.ToolError:
        codex = False
    try:
        record = machine_record.load(root)
        if (record is None or not record.setups) and not codex:
            return []
        needs = setups.needs(root) if record is not None and record.setups else {}
    except (machine_record.RecordError, ValueError, OSError):
        return []
    recorded = record.setups if record is not None else ()
    if not (codex or any(needs.get(key) == "codex" for key in recorded)) or not which("codex"):
        return []
    try:
        # Issue #444: Codex 0.163 needs a permission profile. `:workspace` is the builder's
        # sandbox (`workspace-write`); `:workspace-write` is no built-in profile name.
        with tempfile.TemporaryDirectory(prefix="factory-doctor-") as folder:
            done = run([*CODEX_SANDBOX, "-C", folder, "--", "/bin/true"], capture_output=True,
                       timeout=15, stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.SubprocessError):
        return [CODEX_SANDBOX_HINT]
    return [] if done.returncode == 0 else [CODEX_SANDBOX_HINT]


def codex_model_lines(root: Path, which: Callable = shutil.which) -> list[str]:
    """#455: one info line with the Codex model and reasoning level make next passes, when
    Codex is installed and is the AI tool. Advice only: it never fails doctor."""
    if not which("codex"):
        return []
    try:
        if ai_tool.chosen(root) != "codex":
            return []
    except ai_tool.ToolError:
        return []
    try:
        local = local_models.read_values(root)
    except local_models.LocalError:
        local = {}
    model, effort, notes = codex_model.settings(local)
    return ["", *(f"note: {note}" for note in notes),
            f"codex model: {model or 'default'}, reasoning {effort} (./factory-setup --ai "
            "changes it)"]


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[2]
    try:
        tools = load_tools(root / "factory" / "tools.yaml")
        platform = platform_key()
    except ToolsListError as error:
        print(error)
        return 2
    results = check_all(for_machine(tools, root), platform, root, ci=is_ci(os.environ)) \
        + plugin_results(os.environ, ci=is_ci(os.environ))
    print(format_table(results))
    found = problems(results)
    leftover = leftover_lines(root) + record_lines(root) + factory_tests_lines(root)
    # Issue #340: the agent's own GitHub login. Not set up is fine; set up wrong fails.
    identity, identity_failed = agent_identity.doctor_report(root, Path.home(), os.environ,
                                                             ci=is_ci(os.environ))
    sandbox_note = codex_sandbox_lines(root, platform)
    for line in sandbox_note + codex_model_lines(root):
        print(line)
    notes = spec_lines(root) + override_login_lines(root, ci=is_ci(os.environ)) \
        + branch_cleanup_lines(root, ci=is_ci(os.environ)) \
        + leaves_lines(root, os.environ, ci=is_ci(os.environ))
    where_problem = where_lines(root) + ai_tool_lines(root)
    for line in notes + leftover + identity + where_problem:
        print(line)
    if found:
        print(f"\n{len(found)} problem(s). Follow the STATUS column, then run make doctor again.")
        return 1
    if leftover or identity_failed or where_problem:
        return 1
    print("\nAll tools are ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
