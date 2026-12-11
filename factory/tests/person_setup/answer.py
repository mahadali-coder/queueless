#!/usr/bin/env python3
"""Runs a command on a terminal (a pty) and answers its questions as a person who presses
Enter: every question gets its default, except the installer's sudo question, which gets `y`
(an empty machine needs its system packages). With --keep-kit the production kit question gets
`y` too. A yes/no question at the end of the screen that is not in KNOWN stops the run (exit
126), so that a person looks at a new question before the job answers it. A question is a
last line with no line end, ending in `?`, `]` or `:`, that stays for a moment. What the screen
showed goes to a file, with the answers.

Usage: answer.py [--keep-kit] <screen file> <seconds at most> <command> [<word> ...]
The exit code is the command's; 124 when it ran past the time, 125 after too many questions,
126 on an unknown yes/no question (the command is stopped then).
Standard library only: it runs with the machine's python3 (issue #422, run.sh).
"""
from __future__ import annotations

import os
import pty
import re
import select
import signal
import sys
import time

QUIET = 1.5            # seconds a last line stays unfinished before it counts as a question
MOST_ANSWERS = 200     # a question asked again and again ends the run
ENTER = b"\n"
YES = b"y\n"
KIT = "Will you deploy this app to a server you run?"
# The yes/no questions of this path (factory-setup, install.sh, set-up), and the answer of a
# person who presses Enter. KIT is answered by --keep-kit.
KNOWN = {
    "Run ./install.sh now?": ENTER,
    "Install these with sudo?": YES,
    "Install these?": YES,
    KIT: ENTER,
    "Are you signed in to Claude Code?": ENTER,
    "as a private repository?": ENTER,
}
ANSI = re.compile(r"\x1b(\[[0-9;?]*[A-Za-z]|[()][A-Za-z0-9]|\][^\x07]*\x07)")
TAIL = re.compile(r"\s*(\([^()]*\))?\s*\[y/n, Enter = [yn]\]\s*")


def is_question(last_line: str) -> bool:
    """A prompt ends in `?`, `]` or `:` (and a space); a progress bar or a half-written line does
    not, so it never gets a stray Enter that a later question would read."""
    return last_line.rstrip().endswith(("?", "]", ":"))


def answer_for(last_line: str, recent: str, keep_kit: bool) -> bytes | None:
    """The answer, or None for a yes/no question that is not known. `recent` is the screen
    since the last answer: a long question is written over more than one line."""
    if "[y/n" not in last_line:
        return ENTER
    window = ANSI.sub("", recent).replace("\r", "").replace("\n", "")[-400:]
    for key, answer in KNOWN.items():
        at = window.rfind(key)
        # Only the question at the end of the screen: after the key, at most a note in
        # brackets and the hint. A known phrase printed earlier answers nothing.
        if at >= 0 and TAIL.fullmatch(window[at + len(key):]):
            return YES if key == KIT and keep_kit else answer
    return None


def stop(pid: int, screen, note: bytes, code: int) -> int:
    os.kill(pid, signal.SIGTERM)
    screen.write(b"\n[answer.py: " + note + b"]\n")
    sys.stdout.buffer.write(b"\n[answer.py: " + note + b"]\n")
    sys.stdout.buffer.flush()
    os.waitpid(pid, 0)
    return code


def main(argv: list[str]) -> int:
    keep_kit = argv[:1] == ["--keep-kit"]
    if keep_kit:
        argv = argv[1:]
    screen_path, most, command = argv[0], float(argv[1]), argv[2:]
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp(command[0], command)
    end = time.monotonic() + most
    last = b""
    recent = b""
    quiet_since = time.monotonic()
    answers = 0
    with open(screen_path, "wb") as screen:
        while True:
            if time.monotonic() > end:
                return stop(pid, screen, b"stopped, past the time", 124)
            ready, _, _ = select.select([fd], [], [], 0.2)
            if ready:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    data = b""
                if not data:
                    break
                screen.write(data)
                screen.flush()
                sys.stdout.buffer.write(data)
                sys.stdout.buffer.flush()
                last = (last + data).rsplit(b"\n", 1)[-1][-500:]
                recent = (recent + data)[-4000:]
                quiet_since = time.monotonic()
                continue
            line = last.decode("utf-8", "replace").strip()
            if is_question(line) and time.monotonic() - quiet_since > QUIET:
                reply = answer_for(line, recent.decode("utf-8", "replace"), keep_kit)
                if reply is None:
                    return stop(pid, screen, b"stopped, a yes/no question answer.py does not "
                                b"know; add it to KNOWN with a person's answer", 126)
                answers += 1
                if answers > MOST_ANSWERS:
                    return stop(pid, screen, b"stopped, too many questions", 125)
                screen.write(b"[answer.py answers: " + reply.strip() + b"]")
                os.write(fd, reply)
                last = b""
                recent = b""
                quiet_since = time.monotonic()
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
