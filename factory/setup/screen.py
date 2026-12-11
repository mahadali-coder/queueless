"""What `factory-setup` prints (#360): a person must see where one stage ends and the next
starts. A stage that runs gets a blank line and a marked title, and its own lines (questions
too, see ask.py) are indented. A long step's progress is one line that updates in place on a
terminal, and at most one new line a minute elsewhere (a log, a pipe).

The stage runner and the command runner use `stage`, `done`, `outcome` and `progress` when the
`say` they are given has them; a plain `say` (a test's list.append) gets the same words, one per
line, as before."""
from __future__ import annotations

import sys
import time
from collections.abc import Callable
from typing import TextIO

INDENT = "  "
PLAIN_PROGRESS_SECONDS = 60
CLEAR_LINE = "\r\x1b[K"


class Screen:
    def __init__(self, out: TextIO | None = None, tty: bool | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.out = out if out is not None else sys.stdout
        self.tty = self.out.isatty() if tty is None else tty
        self.clock = clock
        self.margin = ""
        self._open_progress = False          # a progress line waits for its end of line
        self._last_progress: float | None = None

    def _write(self, text: str) -> None:
        self.out.write(text)
        self.out.flush()

    def _end_progress(self) -> None:
        if self._open_progress:
            self._write("\n")
            self._open_progress = False

    def __call__(self, text: str) -> None:
        """An ordinary line (or several), in the margin of the stage that runs."""
        self._end_progress()
        for line in text.split("\n"):
            self._write(f"{self.margin}{line}\n" if line else "\n")

    def stage(self, title: str) -> None:
        self._end_progress()
        self._write(f"\n── {title} ──\n")
        self.margin = INDENT

    def done(self, line: str) -> None:
        """The stage's closing `✓` line, back at the left edge."""
        self._end_progress()
        self.margin = ""
        self._write(f"{line}\n")

    def outcome(self, line: str) -> None:
        """Stopped or Waiting, and what to do: set apart from the stage's lines."""
        self._end_progress()
        if self.margin:
            self._write("\n")
            self.margin = ""
        self._write(f"{line}\n")

    def progress(self, text: str) -> None:
        text = text.rstrip()           # its own indent stays, so it lines up with the gate's lines
        if self.tty:
            self._write(f"{CLEAR_LINE}{self.margin}{text}")
            self._open_progress = True
            return
        now = self.clock()
        if self._last_progress is None or now - self._last_progress >= PLAIN_PROGRESS_SECONDS:
            self._last_progress = now
            self(text)


def call(say: Callable[[str], None], name: str, text: str) -> None:
    """`say.<name>(text)` when `say` is a Screen (or has that method), else `say(text)`."""
    method = getattr(say, name, None)
    (method if callable(method) else say)(text)
