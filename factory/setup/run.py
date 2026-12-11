"""The real command runner. A child's output goes to the log, not to the screen.

A long child (the first push's gate, the CI wait) can show its progress: with `show`, the lines
that match that pattern go to the screen as they come, and nothing else does (a child's output
may hold a secret). With `show` or `label`, a step that runs longer than BEAT_SECONDS gets one
line "still running: <step>, <m> min" every BEAT_SECONDS; a Screen shows it as one line that
updates in place (#360). The gate's own progress line ("running  <step> (...)", at most one every
30 s, #386) takes that place: it shows as the same updating line, and the step goes on."""
from __future__ import annotations

import os
import queue
import re
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

from setup.screen import call

BEAT_SECONDS = 30
TICK_SECONDS = 1.0
# A gate line "start    <step>": the step that runs from now on.
STARTED = re.compile(r"start +(\S+)")
# The gate's progress line while a step runs (check.py, FACTORY_PROGRESS=1): the step goes on.
RUNNING = re.compile(r"running +\S+ .*")


def default_log(project: str) -> Path:
    return Path.home() / ".cache" / "factory-setup" / f"{project}.log"


def open_log(log: Path) -> TextIO:
    """The log, opened for adding. Child output can be sensitive: the folder is for its owner
    only, and so is the file."""
    log.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    return os.fdopen(descriptor, "a", encoding="utf-8")


class LoggedRun:
    def __init__(self, log: Path, say: Callable[[str], None] = print,
                 clock: Callable[[], float] = time.monotonic):
        self.log = log
        self.say = say
        self.clock = clock

    def _write(self, command: list[str], output: str) -> None:
        with open_log(self.log) as handle:
            # The command's words only: its input may hold a secret and is never logged.
            handle.write(f"$ {' '.join(command)}\n{output}")

    def __call__(self, command: list[str], cwd: Path, *, env: dict[str, str] | None = None,
                 stdin: str | None = None, interactive: bool = False, show: str | None = None,
                 label: str | None = None, quiet: bool = False,
                 timeout: float | None = None) -> tuple[int, str]:
        child_env = dict(env) if env is not None else None
        if (show or label) and not interactive:
            return self._watch(command, cwd, child_env, stdin, show, label or command[0])
        try:
            if interactive:
                code = subprocess.run(command, cwd=cwd, env=child_env, check=False).returncode
                self._write(command, "")
                return code, ""
            done = subprocess.run(command, cwd=cwd, env=child_env, input=stdin, check=False,
                                  capture_output=True, text=True, errors="replace",
                                  timeout=timeout)
        except OSError as problem:
            return 127, f"cannot run {command[0]}: {problem}\n"
        except subprocess.TimeoutExpired:
            self._write(command, f"(stopped after {timeout:g} s)\n")
            return 124, ""
        output = done.stdout + done.stderr
        self._write(command, "(output not logged)\n" if quiet else output)
        return done.returncode, output

    def _watch(self, command: list[str], cwd: Path, env: dict[str, str] | None,
               stdin: str | None, show: str | None, label: str) -> tuple[int, str]:
        """Each line goes to the log as it comes; a line that matches `show` to the screen too."""
        pattern = re.compile(show) if show else None
        try:
            child = subprocess.Popen(
                command, cwd=cwd, env=env, text=True, errors="replace",
                stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        except OSError as problem:
            return 127, f"cannot run {command[0]}: {problem}\n"
        lines: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=_feed, args=(child, stdin, lines), daemon=True).start()
        output: list[str] = []
        step, started = label, self.clock()
        last = started
        with open_log(self.log) as handle:
            handle.write(f"$ {' '.join(command)}\n")
            handle.flush()
            while (line := _next(lines)) is not None:
                if line:
                    output.append(line)
                    handle.write(line)
                    handle.flush()
                    bare = line.rstrip("\r\n")
                    if pattern is not None and pattern.fullmatch(bare):
                        last = self.clock()
                        if RUNNING.fullmatch(bare):
                            call(self.say, "progress", f"  {bare}")
                            continue
                        self.say(f"  {bare}")
                        found = STARTED.fullmatch(bare)
                        step = found.group(1) if found else label
                        started = last
                        continue
                now = self.clock()
                if now - last >= BEAT_SECONDS:
                    waited = int(now - started)
                    call(self.say, "progress",
                         f"  still running: {step}, {waited // 60} min {waited % 60} s")
                    last = now
        return child.wait(), "".join(output)


def _feed(child: subprocess.Popen[str], stdin: str | None,
          lines: queue.Queue[str | None]) -> None:
    """Hand the child its input, then every line it prints; None at its end."""
    if stdin is not None and child.stdin is not None:
        try:
            child.stdin.write(stdin)
            child.stdin.close()
        except OSError:
            pass
    if child.stdout is not None:
        for line in child.stdout:
            lines.put(line)
    lines.put(None)


def _next(lines: queue.Queue[str | None]) -> str | None:
    """The next line, "" when none came within TICK_SECONDS, None at the child's end."""
    try:
        return lines.get(timeout=TICK_SECONDS)
    except queue.Empty:
        return ""
