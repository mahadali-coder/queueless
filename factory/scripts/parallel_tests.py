"""How many workers run the factory's own tests (issue #388; docs/guides/the-gate.md, "Settings").

factory/tests/conftest.py switches pytest-xdist on with `-n auto` (`switch_on`, only when xdist
is installed and no -n, --tx or `-p no:xdist` was given) and answers xdist's question "how many
is auto" with `workers` below. The option is not in factory/pyproject.toml: in CI that file
comes from main, and a branch whose lock has no xdist yet would stop on an unknown `-n`.
A machine with spare cores runs the tests in parallel; a small or busy one runs them one after
another, exactly as before. The result is the same either way: only the time differs.

TEST_WORKERS in the environment wins: a number forces it (0 or 1: serial), `auto` or empty is
the rule below. Once the number is chosen the conftest sets TEST_WORKERS=0 for the rest of the
run, so a test that starts pytest itself (a project copy, the gate) runs it serially.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

SETTING = "TEST_WORKERS"
# xdist sets this in each of its workers. A test that starts pytest itself then runs serially:
# a nested run never fans out again.
WORKER_SIGN = "PYTEST_XDIST_WORKER"
# Below this many spare cores the start of the workers costs more than it saves.
MIN_SPARE = 4
# Measured on a 32-core machine (P9-S165): 8 workers 166 s, 16 124 s, 24 102 s, 32 104 s.
MAX_WORKERS = 24


class WorkersError(Exception):
    """TEST_WORKERS holds something that is not a number of workers."""


def workers(environ: Mapping[str, str], cpus: int, load: float) -> int:
    """The number of xdist workers; 0 runs the tests serially, in the one process."""
    if environ.get(WORKER_SIGN):
        return 0
    value = environ.get(SETTING, "").strip()
    if value and value != "auto":
        if not value.isdigit():
            raise WorkersError(f"{SETTING} is '{value}'; it must be a number of workers "
                               "(0 or 1: one after another) or auto")
        count = int(value)
        return 0 if count <= 1 else count
    spare = int(cpus - load)
    if spare < MIN_SPARE:
        return 0
    return min(spare, MAX_WORKERS)


def switch_on(option: Any, has_xdist: bool) -> None:
    """`-n auto` unless the command line chose already (-n, --tx) or xdist is not there."""
    if has_xdist and getattr(option, "numprocesses", None) is None and not getattr(
            option, "tx", None):
        option.numprocesses = "auto"


def cgroup_cpus(text: str) -> int | None:
    """The CPUs a cgroup v2 quota allows (`cpu.max`: "<quota> <period>" or "max <period>")."""
    words = text.split()
    if len(words) != 2 or words[0] == "max":
        return None
    try:
        quota, period = int(words[0]), int(words[1])
    except ValueError:
        return None
    return max(1, quota // period) if quota > 0 and period > 0 else None


def machine_cpus(cpu_max: Path = Path("/sys/fs/cgroup/cpu.max")) -> int:
    """The CPUs this process may use: a container's quota or `taskset` may give it fewer."""
    # The CPUs of this process's affinity on Linux, all of them on macOS (it has none); unlike
    # os.sched_getaffinity, it type-checks on every platform (issue #421).
    count = os.process_cpu_count() or 1
    try:
        quota = cgroup_cpus(cpu_max.read_text(encoding="utf-8"))
    except OSError:
        quota = None
    return min(count, quota) if quota else count


def machine_load() -> float:
    """The load of the last minute: cores that other work keeps busy."""
    try:
        return os.getloadavg()[0]
    except OSError:
        return 0.0
