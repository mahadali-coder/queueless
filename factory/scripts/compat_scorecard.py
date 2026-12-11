"""make compat-scorecard: one table from the saved smoke-test results of every setup.

It starts no AI tool and spends nothing. It reads .factory/reports/compat-<setup>.json, which
`make compat TOOL=<setup>` writes, and says "not run" for a setup with no saved result.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

import compat_core

ROOT = Path(__file__).resolve().parents[2]
FILE = "factory/ai-tools/setups.yaml"
OUTPUT = ".factory/reports/compat-scorecard.md"
HEAD = ["Setup", "Tool and version", "Model", "Data stays", "Result", "pass", "not offered",
        "not tried", "fail", "Date"]
COUNTED = ("pass", "not offered", "not tried", "fail")
FIELDS = ("key", "tool", "model", "data_stays", "wired", "compat", "needs", "family", "reviews")
FAMILY = re.compile(r"[a-z][a-z0-9-]*")     # one word: `anthropic`, `openai`, `local`
NO_SMOKE_TEST = "none"                      # the `compat` value of a setup that only reviews
DATA_STAYS: dict[object, str] = {True: "yes", False: "no",
                                 "not-verified": "meant to (not verified)"}
UNREADABLE: dict[str, object] = {"unreadable": True}


def load(root: Path) -> dict[str, object]:
    try:
        data = yaml.safe_load((root / FILE).read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ValueError(f"{FILE} is not valid YAML ({str(error).splitlines()[0]})") from error
    if not isinstance(data, dict) or not isinstance(data.get("setups"), list):
        raise ValueError(f"{FILE} must hold a list `setups`")
    for number, setup in enumerate(data["setups"], start=1):
        missing = [name for name in FIELDS if not isinstance(setup, dict) or name not in setup]
        if missing:
            raise ValueError(f"{FILE}: setup {number} lacks the field {', '.join(missing)}")
        if not isinstance(setup["needs"], str) or not setup["needs"].strip():
            raise ValueError(f"{FILE}: setup {number}: needs must be the name of one tool in "
                             "factory/tools.yaml")
        if not isinstance(setup["family"], str) or not FAMILY.fullmatch(setup["family"]):
            raise ValueError(f"{FILE}: setup {number}: family must be one word in small "
                             "letters, for example anthropic, openai or local")
        if not isinstance(setup["reviews"], bool):
            raise ValueError(f"{FILE}: setup {number}: reviews must be true or false")
    return data


def read_result(root: Path, key: str) -> dict[str, object] | None:
    path = root / compat_core.result_file(key)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return UNREADABLE
    return data if isinstance(data, dict) else UNREADABLE


def row(setup: dict[str, object], result: dict[str, object] | None) -> list[str]:
    start = [f"`{setup['key']}`", str(setup["tool"]), str(setup["model"]),
             DATA_STAYS.get(setup["data_stays"], str(setup["data_stays"]))]
    if result is None:
        state = "no smoke test" if setup.get("compat") == NO_SMOKE_TEST else "not run"
        return [*start, state, "-", "-", "-", "-", "-"]
    if result is UNREADABLE:
        return [*start, "unreadable", "-", "-", "-", "-", "-"]
    checks = result.get("checks")
    found = [item.get("result") for item in checks if isinstance(item, dict)] if isinstance(
        checks, list) else []
    start[1] = str(result.get("version") or setup["tool"])
    return [*start, str(result.get("result", "not known")),
            *(str(found.count(name)) for name in COUNTED), str(result.get("date", "-"))]


def table(root: Path) -> str:
    setups = load(root)["setups"]
    assert isinstance(setups, list)
    lines = ["| " + " | ".join(HEAD) + " |", "|" + "---|" * len(HEAD)]
    lines += ["| " + " | ".join(row(setup, read_result(root, str(setup["key"])))) + " |"
              for setup in setups]
    note = ("\n`not offered`: the tool has no hook for that check. `not tried`: the model did "
            "not attempt the blocked action; run that setup again. Each row is the last saved run "
            "of that setup. Some setups were run more than once. Not a pass rate.")
    return "\n".join(lines) + "\n" + note + "\n"


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    try:
        text = table(root)
    except (OSError, ValueError) as error:
        print(f"compat-scorecard: {error}", file=sys.stderr)
        return 2
    print(text, end="")
    try:
        target = root / OUTPUT
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    except OSError as error:
        print(f"compat-scorecard: could not save {OUTPUT}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
