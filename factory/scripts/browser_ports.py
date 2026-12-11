"""The two ports of the browser test: the backend's (API_PORT) and the frontend's (WEB_PORT).

Two gates can run on one machine at the same time (two worktrees, or several builds of one
project). So when a port is not set, the gate takes a free one: 8010 and 3010 when they are
free, otherwise the next free one above. A set port is used as it is; when it is busy, or is in
NEVER (common ports for dashboards and metrics, and the ports of make dev), the gate stops at
once with one plain line.

The frontend takes its port only after its build, minutes after the choice. So each chosen port
is also reserved: a lock file in a folder of the machine, held until the browser test ends. A
second gate counts a reserved port as busy. The lock goes when the process ends, even on a crash.
"""
from __future__ import annotations

import fcntl
import socket
import tempfile
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import IO

# The setting, its usual port, and its name in the note line.
SETTINGS = (("API_PORT", 8010, "API"), ("WEB_PORT", 3010, "web"))
# Never offered, and refused when set by hand: make dev (8000, 3000), the gateway for local
# models (4010), and common ports of other programs, for example dashboards and metrics
# (3001, 3333, 4000, 9090, 9100).
NEVER = frozenset({8000, 3000, 3001, 4000, 4010, 3333, 9090, 9100})
SEARCH = 200            # how many ports above the usual one are tried
LOCK_DIR = Path(tempfile.gettempdir()) / "factory-gate-ports"
HOST = "127.0.0.1"      # the servers of the browser test listen here only


class PortError(Exception):
    """A port cannot be used. The text is one plain line for the person."""


def is_free(port: int) -> bool:
    """True when a program could listen on HOST:port now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((HOST, port))
        except OSError:
            return False
    return True


def candidates(start: int) -> Iterator[int]:
    """The ports to try, from `start` upward, without the ports of NEVER."""
    return (port for port in range(start, min(start + SEARCH, 65536)) if port not in NEVER)


class Ports:
    """The chosen ports, with their reservations. Use it in a `with` block."""

    def __init__(self) -> None:
        self.chosen: dict[str, int] = {}
        self._locks: list[IO[str]] = []

    @property
    def api(self) -> int:
        return self.chosen["API_PORT"]

    @property
    def web(self) -> int:
        return self.chosen["WEB_PORT"]

    def env(self) -> str:
        """The settings for the command line: `API_PORT=8010 WEB_PORT=3010`."""
        return " ".join(f"{name}={port}" for name, port in self.chosen.items())

    def line(self) -> str:
        names = ", ".join(f"{label} {self.chosen[name]}" for name, _, label in SETTINGS)
        return f"note: browser test ports: {names}"

    def take(self, port: int, lock_dir: Path, free: Callable[[int], bool]) -> bool:
        """Reserves `port` when no other gate has it and nothing listens on it."""
        if port in self.chosen.values():
            return False
        path = lock_dir / f"{port}.lock"
        try:
            lock_dir.mkdir(parents=True, exist_ok=True)
            handle = open(path, "a", encoding="utf-8")  # noqa: SIM115
        except OSError as error:
            # For example a lock file that another user of the machine owns.
            raise PortError(f"browser test: cannot open the lock file {error.filename or path} "
                            f"({error.strerror}). Remove it, or give this user access to "
                            "it.") from None
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        if not free(port):
            handle.close()          # closing gives the lock back
            return False
        self._locks.append(handle)
        return True

    def release(self) -> None:
        for handle in self._locks:
            handle.close()
        self._locks.clear()

    def __enter__(self) -> Ports:
        return self

    def __exit__(self, *_: object) -> None:
        self.release()


def _setting(environ: Mapping[str, str], name: str) -> int | None:
    value = environ.get(name, "").strip()
    if not value:
        return None
    if not value.isdigit() or not 1 <= int(value) <= 65535:
        raise PortError(f"browser test: {name} must be a port number, from 1 to 65535.")
    return int(value)


def reserve(environ: Mapping[str, str], lock_dir: Path = LOCK_DIR,
            free: Callable[[int], bool] = is_free) -> Ports:
    """The two ports, reserved. Raises PortError with one plain line when one cannot be had."""
    ports = Ports()
    try:
        wanted = {name: _setting(environ, name) for name, _, _ in SETTINGS}
        # The set ports first, so a free search never takes a port that was asked for.
        for name, port in wanted.items():
            if port is not None:
                if port in NEVER:
                    raise PortError(f"browser test: port {port} ({name}) is not allowed: it is a "
                                    f"common port for other programs. Set {name} to another "
                                    f"port, or leave {name} unset to use a free one.")
                if not ports.take(port, lock_dir, free):
                    raise PortError(f"browser test: port {port} ({name}) is in use. Free it, set "
                                    f"{name} to another port, or leave {name} unset to use a "
                                    "free one.")
                ports.chosen[name] = port
        for name, usual, _ in SETTINGS:
            if wanted[name] is None:
                found = next((port for port in candidates(usual)
                              if ports.take(port, lock_dir, free)), None)
                if found is None:
                    raise PortError(f"browser test: no free port from {usual} to "
                                    f"{usual + SEARCH - 1} for {name}. Set {name} to a free port.")
                ports.chosen[name] = found
    except BaseException:
        ports.release()
        raise
    ports.chosen = {name: ports.chosen[name] for name, _, _ in SETTINGS}   # API first
    return ports
