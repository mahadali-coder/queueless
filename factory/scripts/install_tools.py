"""Install what is missing from the tool list, then prepare .env and git hooks."""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from child_env import without_notes
from doctor import (
    change_command,
    check_needed,
    check_tool,
    failed_todo,
    for_machine,
    libraries_missing,
    node_by_hand,
    node_elsewhere,
    person_install,
)
from tools import Tool, ToolsListError, checked_by_installing, is_ci, load_tools, platform_key


def choose_ask(stdin, ask=input):
    """Ask a person only when there is a terminal. Otherwise every answer is "no" (a written
    "n": an empty answer would be the default of the question)."""
    if stdin.isatty():
        return ask
    return lambda question: "n"


# Enter means yes: set-up cannot go on with a tool below the factory's minimum (#408). The
# wording follows set-up's questions (#404).
REPLACE = "{name}: found {found}, wanted {wanted}. Replace it? [y/n, Enter = y] "
# The shells whose start file an installer (pnpm's) knows how to write to (#408).
START_FILE_SHELLS = ("bash", "zsh", "fish")
DEFAULT_SHELL = {"macos": "/bin/zsh", "linux": "/bin/bash"}


def installer_shell(environ: Mapping[str, str], platform: str) -> str:
    """The SHELL an install line runs with: the person's own when an installer knows its start
    file, so pnpm writes its PATH lines where that shell reads them (zsh: ~/.zshrc, bash:
    ~/.bashrc). With none, or another shell, the system's default login shell."""
    shell = environ.get("SHELL", "")
    if os.path.basename(shell) in START_FILE_SHELLS:
        return shell
    return DEFAULT_SHELL[platform]


# What a person adds to the start file of a shell pnpm does not know (review M6).
PNPM_LINES = 'export PNPM_HOME="$HOME/.local/share/pnpm"; export PATH="$PNPM_HOME:$PATH"'


def shell_note(tool: Tool, environ: Mapping[str, str], platform: str) -> str | None:
    """After pnpm is installed with a stand-in shell: the lines the person's own shell needs."""
    shell = environ.get("SHELL", "")
    if tool.name != "pnpm" or installer_shell(environ, platform) == shell:
        return None
    return (f"your shell ({shell or 'not set'}) is not one pnpm writes to, so it wrote "
            f"{DEFAULT_SHELL[platform]}'s start file. Add to your shell's own: {PNPM_LINES}")


# Lines of .env.example whose value works only inside Docker. `make dev` reads .env, so a new
# .env leaves them empty (telemetry off on a person's machine). Issue #258.
DOCKER_ONLY_KEYS = ("OTEL_EXPORTER_OTLP_ENDPOINT",)


def env_from_example(text: str) -> str:
    """The text of a new .env: the example, with the Docker-only values left empty."""
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        key = line.split("=", 1)[0]
        if "=" in line and key in DOCKER_ONLY_KEYS:
            lines[index] = f"{key}=" + ("\n" if line.endswith("\n") else "")
    return "".join(lines)


def ensure_env_file(root: Path) -> bool:
    """Create .env from .env.example. Never touch an existing .env."""
    target, example = root / ".env", root / ".env.example"
    if target.exists() or not example.is_file():
        return False
    target.write_text(env_from_example(example.read_text(encoding="utf-8")), encoding="utf-8")
    return True


def point_git_hooks(root: Path) -> bool:
    """Tell git to use .githooks/. Does nothing outside a git repository."""
    inside = subprocess.run(["git", "-C", str(root), "rev-parse", "--git-dir"],
                            capture_output=True, text=True)
    if inside.returncode != 0:
        return False
    done = subprocess.run(["git", "-C", str(root), "config", "core.hooksPath", ".githooks"],
                          capture_output=True, text=True)
    return done.returncode == 0


def run_setup(tools: list[Tool], platform: str, root: Path, *, ci: bool,
              ask=input, out=print, environ: Mapping[str, str] | None = None) -> int:
    environ = os.environ if environ is None else environ
    left_wrong = False
    by_hand: list[tuple[Tool, str]] = []
    for tool in tools:
        result = check_needed(tool, platform, root, ci=ci)
        if result.state == "ok":
            out(f"ok        {tool.name}")
            continue
        if result.state == "skipped":
            out(f"skipped   {tool.name} ({result.action})")
            continue
        if libraries_missing(result):
            # Downloaded, but it cannot start. The installer asks for the system packages;
            # `make doctor` gives the command to a person.
            out(f"note      {tool.name}: its system packages are missing. See make doctor.")
            continue
        if tool.base:
            # Setup cannot install this one. Keep going and list it at the end.
            if result.state == "wrong":
                out(f"WRONG     {tool.name}: found {result.found}, wanted {result.wanted}. "
                    "A package from your system may be too old: use the official "
                    "install page or command below.")
            else:
                out(f"MISSING   {tool.name}: {result.action}")
            # A tool at a wrong version is changed the way it was installed (#408).
            change = (change_command(tool, platform, environ)
                      if result.state == "wrong" else person_install(tool, platform))
            by_hand.append((tool, change or failed_todo(tool, platform, environ)))
            continue
        if (advice := node_by_hand(tool)):
            # The install command would fail on this machine. Say what works instead.
            label = "WRONG    " if result.state == "wrong" else "MISSING  "
            found = f"found {result.found}, wanted {result.wanted}. " if result.state == "wrong" \
                else ""
            out(f"{label} {tool.name}: {found}{advice}.")
            by_hand.append((tool, advice))
            continue
        # A group whose check is its own install command (the pnpm packages) is installed
        # here like any tool. For the other groups an out-of-date lock file is a person's job.
        by_install = checked_by_installing(tool, platform)
        if tool.kind == "library-group" and not by_install:
            out(f"WRONG     {tool.name}: {result.found}. {result.action}")
            return 1
        if result.state == "wrong" and not by_install:
            if ci:
                out(f"WRONG     {tool.name}: found {result.found}, wanted {result.wanted}. "
                    "Not replaced: no questions are asked in CI.")
                return 1
            try:
                answer = ask(REPLACE.format(name=tool.name, found=result.found,
                                            wanted=result.wanted)).strip().lower()
            except EOFError:
                answer = "n"
            if answer not in ("", "y", "yes"):
                out(f"skipped   {tool.name} (left at {result.found})")
                left_wrong = True
                continue
        out(f"install   {tool.name}")
        env = {**without_notes(environ), "TOOL_CHECKSUM": tool.checksum.get(platform, ""),
               "SHELL": installer_shell(environ, platform)}
        done = subprocess.run(tool.install[platform], shell=True, cwd=root, env=env, check=False)
        after = check_tool(tool, platform, root)
        if done.returncode != 0 or (after.state != "ok" and not libraries_missing(after)):
            out(f"FAILED    {tool.name}: the install command did not give {result.wanted}")
            if (elsewhere := node_elsewhere(tool, environ)):
                out(f"note      {elsewhere}")
            return 1
        if (note := shell_note(tool, environ, platform)):
            out(f"note      {note}")

    if ensure_env_file(root):
        out("created   .env from .env.example")
    if not point_git_hooks(root):
        out("note      not a git repository, so git hooks were not set")
    if by_hand:
        out("")
        out("Install these yourself, then run make setup again:")
        for tool, text in by_hand:
            out(f"  {tool.name}: {text}")
        if any(tool.install[platform].startswith("npm ") for tool, _ in by_hand):
            out("Open a new terminal first: npm is not found in the terminal that ran "
                "make setup.")
        return 1
    if left_wrong:
        out("Setup finished, but some tools are at the wrong version. Run make doctor.")
        return 1
    out("Setup finished. Next: make doctor")
    return 0


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[2]
    try:
        tools = load_tools(root / "factory" / "tools.yaml")
        platform = platform_key()
    except ToolsListError as error:
        print(error)
        return 2
    return run_setup(for_machine(tools, root), platform, root, ci=is_ci(os.environ),
                     ask=choose_ask(sys.stdin))


if __name__ == "__main__":
    sys.exit(main())
