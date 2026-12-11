"""The real questions: plain text on the terminal. A yes/no question is `[y/n, Enter = y]` and a
numbered list `Number [1-3, Enter = 1]` (#404): lowercase, the default said in words."""
from __future__ import annotations

import getpass
from collections.abc import Callable

try:        # line editing in input(): the arrow keys move instead of printing ^[[C (#404)
    import readline  # noqa: F401
except ImportError:         # a Python built without it: plain input, as before
    pass


def yes_no_hint(default: bool) -> str:
    """The hint after a yes/no question, as every prompt of set-up and make says it."""
    return f"[y/n, Enter = {'y' if default else 'n'}]"


class TerminalAsk:
    """`margin` gives the indent of the stage that runs (setup/screen.py), so a question lines up
    with the stage's other lines."""

    def __init__(self, margin: Callable[[], str] = lambda: ""):
        self.margin = margin

    def yes(self, question: str, default: bool) -> bool:
        while True:
            answer = input(f"{self.margin()}{question} {yes_no_hint(default)} ").strip().lower()
            if not answer:
                return default
            if answer in ("y", "yes"):
                return True
            if answer in ("n", "no"):
                return False
            print(f"{self.margin()}Please answer y or n.")

    def choose(self, question: str, options: list[str], default: int) -> int:
        print(f"{self.margin()}{question}")
        for number, option in enumerate(options, 1):
            print(f"{self.margin()}  {number}. {option}")
        while True:
            answer = input(f"{self.margin()}Number [1-{len(options)}, Enter = {default + 1}]: "
                           ).strip()
            if not answer:
                return default
            if answer.isdigit() and 1 <= int(answer) <= len(options):
                return int(answer) - 1
            print(f"{self.margin()}Please type a number from 1 to {len(options)}.")

    def text(self, question: str, default: str | None,
             check: Callable[[str], str | None] | None = None) -> str:
        suffix = f" [{default}]" if default else ""
        while True:
            answer = input(f"{self.margin()}{question}{suffix}: ").strip() or (default or "")
            problem = check(answer) if check else None
            if problem is None:
                return answer
            print(f"{self.margin()}{problem}")

    def secret(self, question: str) -> str:
        """Asked with echo off; the answer is never printed."""
        return getpass.getpass(f"{self.margin()}{question}: ").strip()

    def wait(self, what: str) -> None:
        lines = [*what.split("\n"), "Press Enter when it is done. "]
        input("\n".join(f"{self.margin()}{line}" if line else "" for line in lines))
