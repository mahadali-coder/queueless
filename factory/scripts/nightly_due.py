"""Is the nightly complete stage due? Read by factory-nightly.yml before any setup, so only the
standard library and the gate's own reader of .factory/config.env (config_file.py).

Due with COMPLETE_STAGE=nightly and GATE_PARTS, or with no GATE_PARTS when the changed stage may
leave the factory's own tests out (FACTORY_TESTS, issue #331): the complete stage runs them.
Prints `run=yes` for $GITHUB_OUTPUT, or the line that says it is not set.
"""
from __future__ import annotations

import sys
from collections.abc import Mapping
from pathlib import Path

import config_file
import factory_tests

NOT_SET = "nightly complete stage: not set"


def due(config: Mapping[str, str]) -> bool:
    parts = bool(config.get("GATE_PARTS", "").split())
    if parts:
        return config.get("COMPLETE_STAGE", "") == "nightly"
    return factory_tests.may_leave_out(config)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    path = Path(args[0] if args else ".factory/config.env")
    print("run=yes" if due(config_file.read_config(path)) else NOT_SET)
    return 0


if __name__ == "__main__":
    sys.exit(main())
