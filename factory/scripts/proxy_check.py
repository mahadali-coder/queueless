"""make proxy-check: builds the frontend and proves that /api/ops/alerts is not forwarded.

The ports come from browser_ports.reserve (WEB_PORT for `next start`, API_PORT for the fake
backend), as the browser test does. Never a port the machine keeps for other programs. The gate
runs frontend/tests/proxy-check.mjs itself, with the ports it has reserved (product_check.py).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import browser_ports

ROOT = Path(__file__).resolve().parents[2]
COMMAND = ["pnpm", "--config.ignore-pnpmfile=true", "--dir", "frontend", "exec", "node",
           "tests/proxy-check.mjs"]


def main() -> int:
    try:
        ports = browser_ports.reserve(os.environ)
    except browser_ports.PortError as error:
        print(error, file=sys.stderr)
        return 2
    with ports:
        print(ports.line())
        env = {**os.environ, "API_PORT": str(ports.api), "WEB_PORT": str(ports.web)}
        return subprocess.run(COMMAND, cwd=ROOT, env=env, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
