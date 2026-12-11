"""The seams every path builds on (Ask, Run, Context) and the stage runner."""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from setup.run import open_log
from setup.screen import call


class Ask(Protocol):
    """The questions a person is asked. Tests answer them from a script."""

    def yes(self, question: str, default: bool) -> bool: ...

    def choose(self, question: str, options: list[str], default: int) -> int: ...

    def text(self, question: str, default: str | None,
             check: Callable[[str], str | None] | None = None) -> str: ...

    def secret(self, question: str) -> str:
        """A hidden answer (a token): never echoed, never logged."""
        ...

    def wait(self, what: str) -> None: ...


class Run(Protocol):
    """Runs one command. `interactive` gives the child the terminal and returns `(code, "")`.
    `env`, when given, is the child's whole environment (start from `os.environ` or
    `child_env()`), so a variable can be left out as well as set. `show` (a pattern) and
    `label` (what runs) ask for progress on screen while a long child runs: see setup/run.py.
    `quiet`: the output is returned but not logged (it may name the account). `timeout`: the
    seconds the child may take; a child that takes longer ends with 124."""

    def __call__(self, command: list[str], cwd: Path, *, env: dict[str, str] | None = None,
                 stdin: str | None = None, interactive: bool = False, show: str | None = None,
                 label: str | None = None, quiet: bool = False,
                 timeout: float | None = None) -> tuple[int, str]: ...


@dataclass
class Context:
    root: Path
    ask: Ask
    run: Run
    say: Callable[[str], None]
    values: dict[str, str]
    log: Path


@dataclass
class Stage:
    title: str
    done: Callable[[Context], bool]
    do: Callable[[Context], None]


class Stopped(Exception):
    """A stage cannot go on. The message says why, in plain words."""


class Waiting(Exception):
    """Something outside the script must finish first. Run the script again later."""


AGAIN = "Run ./factory-setup again to continue from here."


def minutes(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 60} min {whole % 60} s"


def log_line(ctx: Context, line: str) -> None:
    """One line of set-up's own in the log, beside the commands' output. Never stops set-up."""
    try:
        with open_log(ctx.log) as handle:
            handle.write(f"{line}\n")
    except OSError:
        pass


def total_line(ctx: Context, seconds: float, how: str) -> str:
    return f"Set-up took {minutes(seconds)} ({how}). The time of each stage is in {ctx.log}"


def run_stages(ctx: Context, stages: list[Stage],
               clock: Callable[[], float] = time.monotonic) -> int:
    """Run the stages in order and skip those already done. 0: all done; 1: waiting; 2: stopped.
    A Screen as `ctx.say` sets each stage apart (#360); a plain `say` gets the same words.
    Each stage's time goes to the log, and so does the total (#382); the whole path of
    `./factory-setup --new` says its total on screen too (main.py)."""
    begun = clock()

    def timed(title: str, since: float, how: str) -> None:
        log_line(ctx, f"set-up time: {title}: {clock() - since:.1f} s ({how})")

    def total(how: str) -> None:
        log_line(ctx, total_line(ctx, clock() - begun, how))

    for stage in stages:
        since = clock()
        try:
            if stage.done(ctx):
                timed(stage.title, since, "already done")
                call(ctx.say, "done", f"✓ {stage.title} (already done)")
                continue
            call(ctx.say, "stage", stage.title)
            stage.do(ctx)
        except Stopped as problem:
            timed(stage.title, since, "stopped")
            total("stopped")
            call(ctx.say, "outcome", f"Stopped: {problem}")
            call(ctx.say, "outcome", AGAIN)
            return 2
        except Waiting as problem:
            timed(stage.title, since, "waiting")
            total("waiting")
            call(ctx.say, "outcome", f"Waiting: {problem}")
            call(ctx.say, "outcome", AGAIN)
            return 1
        timed(stage.title, since, "done")
        call(ctx.say, "done", f"✓ {stage.title}")
    total("every stage done")
    return 0
