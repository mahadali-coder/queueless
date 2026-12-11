"""The usage collector: what the models of a session used, with an estimated cost.

Claude Code gives the session end hook the path of the session's record (`transcript_path`).
Each answer in it is a line with the model and its token counts. The helper agents of the
session write their own records next to it: <record without .jsonl>/subagents/agent-*.jsonl.
Of each line, the collector reads the model and the counts of an answer, and nothing else.

A resumed session ends once for each `claude -p` call, and its record grows. So the collector
keeps, per session, where it stopped in each file (.factory/log/usage-<session>, a line added
at each end) and counts only the answers after that. The `model_usage` lines of one run add
up to the run's use. The guide is docs/guides/events.md.

A local model has no price: its line names the role (coding, fast), says `cost_usd` 0 and
`prices_of` local. The router writes one per local attempt (`local_usage`). A direct Qwen Code
run has no hook that sees its counts (P4-S11), so a person adds its line from the tool's JSON:

    make usage-local ROLE=<coding|fast> FILE=<the output of qwen -p ... -o json>
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import TypeGuard

import yaml

import events
import local_models
import stop_loop

ROOT = Path(__file__).resolve().parents[2]
PRICES = Path(__file__).resolve().parents[1] / "ai-tools" / "prices.yaml"
LOCAL_PRICES = "local"       # `prices_of` of a local model's line: it has no API price
LIMIT = 200_000_000          # bytes to read from one file at one end; the hook has 60 seconds
COUNTS = ("calls", "input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens")
ONE_HOUR = "cache_write_1h_tokens"     # a part of cache_write_tokens; not in the event
# The record's name of a count -> ours
_FIELDS = {"input_tokens": "input_tokens", "output_tokens": "output_tokens",
           "cache_creation_input_tokens": "cache_write_tokens",
           "cache_read_input_tokens": "cache_read_tokens"}
_PRICE_KEYS = ("input", "output", "cache_write", "cache_read")
_STAND_IN = "<synthetic>"    # an answer the tool makes up itself, with no model call
_FILE_NAME = re.compile(r"[A-Za-z0-9_.-]{1,200}")

Sums = dict[str | None, dict[str, int]]     # model (None: a name that cannot be kept) -> sums


def _amount(value: object) -> TypeGuard[int | float]:
    """A price or a count: a number that is not a flag, not below 0."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def _count(value: object) -> TypeGuard[int]:
    """A token count in the record: a whole number, not below 0."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _label(model: object) -> str | None:
    if (isinstance(model, str) and 0 < len(model) <= events.LABEL_MAX
            and events.LABEL_CHARS.fullmatch(model)):
        return model
    return None


def _add(raw: bytes, sums: Sums, lost: dict[str | None, set[str]], seen: set[str]) -> None:
    """Count one line, if it is an answer. One answer can be written as several lines, one
    per block, each with the same message ID and the same counts: it counts once."""
    try:
        line = json.loads(raw)
    except (ValueError, RecursionError):     # bad JSON, bad bytes, or nested too deep
        return
    message = line.get("message") if isinstance(line, dict) else None
    if not isinstance(message, dict) or not isinstance(message.get("usage"), dict):
        return
    model = message.get("model")
    if model == _STAND_IN:
        return
    key = message.get("id") or line.get("requestId")
    if isinstance(key, str):
        if key in seen:
            return
        seen.add(key)
    name = _label(model)
    entry = sums.setdefault(name, dict.fromkeys((*COUNTS, ONE_HOUR), 0))
    entry["calls"] += 1
    counts = message["usage"]
    for theirs, ours in _FIELDS.items():
        value = counts.get(theirs)
        if _count(value):
            entry[ours] += value
        else:
            lost.setdefault(name, set()).add(ours)
    split = counts.get("cache_creation")
    one_hour = split.get("ephemeral_1h_input_tokens") if isinstance(split, dict) else None
    if _count(one_hour):
        entry[ONE_HOUR] += one_hour
    elif counts.get("cache_creation_input_tokens") != 0:
        lost.setdefault(name, set()).add(ONE_HOUR)     # which price is unknown


def _scan(path: Path, start: int, limit: int, seen: set[str]) -> tuple[Sums, int] | None:
    """The sums of the answers from byte `start` on, and the byte after the last whole line.
    A last line with no line end is still being written: the next end counts it."""
    sums: Sums = {}
    lost: dict[str | None, set[str]] = {}
    try:
        if not path.is_file():
            return None
        with path.open("rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            if size < start:
                start = 0           # a new file in the old one's place
            if size - start > limit:
                return None
            handle.seek(start)
            end = start
            for raw in handle:
                if not raw.endswith(b"\n"):
                    break
                end += len(raw)
                if b'"usage"' in raw:   # only an answer has counts; skip the rest unread
                    _add(raw, sums, lost, seen)
    except OSError:
        return None
    for name, keys in lost.items():
        for key in keys:
            sums[name].pop(key, None)       # a sum with a gap is not a sum: unknown
    return sums, end


def read_record(path: Path, limit_bytes: int = LIMIT) -> Sums | None:
    """Per model ID: calls, input_tokens, output_tokens, cache_write_tokens, cache_read_tokens
    and cache_write_1h_tokens. A count that one answer lacks is left out. None when the file
    is missing, cannot be read or is over the limit."""
    found = _scan(path, 0, limit_bytes, set())
    return None if found is None else found[0]


def _price_file(path: Path) -> dict[str, object]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError):
        return {}
    return raw if isinstance(raw, dict) else {}


def prices(path: Path) -> dict[str, dict[str, float]]:
    """Per model ID the US dollars per million tokens. A model with a price missing is left
    out: no price, no cost."""
    models = _price_file(path).get("models")
    found: dict[str, dict[str, float]] = {}
    if not isinstance(models, dict):
        return found
    for name, entry in models.items():
        if not isinstance(name, str) or not isinstance(entry, dict):
            continue
        price = {key: float(entry[key]) for key in (*_PRICE_KEYS, "cache_write_1h")
                 if _amount(entry.get(key))}
        if all(key in price for key in _PRICE_KEYS):
            found[name] = price
    return found


def read_on(path: Path) -> str | None:
    """The day the prices were read from the page, as the price file says."""
    day = _price_file(path).get("read_on")
    return _label(str(day)) if day is not None else None


def cost(counts: Mapping[str, int | None], price: Mapping[str, float] | None) -> float | None:
    """US dollars, rounded to four places. None without a price or with a count unknown."""
    found = {key: counts.get(key, 0 if key == ONE_HOUR else None) for key in (*COUNTS[1:],
                                                                              ONE_HOUR)}
    if price is None or not all(_amount(value) for value in found.values()):
        return None
    given: dict[str, float] = {key: float(value or 0) for key, value in found.items()}
    one_hour = given[ONE_HOUR]
    if one_hour > given["cache_write_tokens"] or (one_hour and "cache_write_1h" not in price):
        return None
    total = (given["input_tokens"] * price["input"] + given["output_tokens"] * price["output"]
             + (given["cache_write_tokens"] - one_hour) * price["cache_write"]
             + one_hour * price.get("cache_write_1h", 0)
             + given["cache_read_tokens"] * price["cache_read"])
    return round(total / 1_000_000, 4)


# --- where the last end stopped, per session

def _kept(root: Path, session: str) -> Path:
    return root / ".factory" / "log" / f"usage-{stop_loop.safe_id(session)}"


def _offsets(path: Path) -> dict[str, int]:
    """File name -> the byte the last end stopped at. The last line of a name counts."""
    found: dict[str, int] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return found
    for line in text.splitlines():
        parts = line.split(" ")
        if len(parts) == 2 and parts[0].isdigit() and _FILE_NAME.fullmatch(
                parts[1].removeprefix("subagents/")):
            found[parts[1]] = int(parts[0])
    return found


def _keep(root: Path, path: Path, moved: Mapping[str, int]) -> None:
    """Add a line per file that moved. The file is only added to, never rewritten."""
    if not moved:
        return
    try:
        if path.is_symlink() or not path.parent.resolve().is_relative_to(root.resolve()):
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "".join(f"{end} {name}\n" for name, end in moved.items()).encode("utf-8")
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, text)
        finally:
            os.close(fd)
    except OSError:
        pass


# --- the events

def _unknown(root: Path, environ: Mapping[str, str], reason: str) -> int:
    data: dict[str, object] = {"model": None, **dict.fromkeys(COUNTS), "cost_usd": None,
                               "estimate": True, "prices_of": None}
    events.write_event(root, "model_usage", data, environ, reason)
    return 1


def _merge(total: Sums, sums: Sums) -> None:
    for name, found in sums.items():
        if name not in total:
            total[name] = dict(found)
            continue
        entry = total[name]
        for key in set(entry) | set(found):
            if key in entry and key in found:
                entry[key] += found[key]
            else:
                entry.pop(key, None)        # unknown in one file: unknown in all


def _files(record: Path) -> list[tuple[str, Path]]:
    """The record and its helper agents' records, each with the name it is kept under."""
    found = [(record.name, record)]
    try:
        helpers = sorted((record.with_suffix("") / "subagents").glob("*.jsonl"))
    except OSError:
        helpers = []
    found += [(f"subagents/{path.name}", path) for path in helpers]
    return [(name, path) for name, path in found
            if _FILE_NAME.fullmatch(name.removeprefix("subagents/"))]


def _why(path: Path, start: int) -> str:
    try:
        if path.is_file() and path.stat().st_size - start > LIMIT:
            return f"The session's record has more than {LIMIT} bytes to read; it is not read."
    except OSError:
        pass
    return "The session's record could not be read."


def _split_unknown(sums: Mapping[str, int]) -> bool:
    """Cache writes, but the record did not say which of them were kept for an hour."""
    return ONE_HOUR not in sums and bool(sums.get("cache_write_tokens"))


def _reasons(name: str | None, sums: Mapping[str, int], price: object, day: str | None,
             estimate: float | None, unread: int) -> str | None:
    why = []
    if name is None:
        why.append("The record named a model that is not a short label; it is not copied.")
    missing = [key for key in COUNTS[1:] if key not in sums]
    if missing:
        why.append("The record did not give " + ", ".join(missing) + " for every answer.")
    if price is None:
        why.append(f"cost_usd and prices_of are null: {name or 'the model'} has no price "
                   "in factory/ai-tools/prices.yaml.")
    elif estimate is None and not missing and _split_unknown(sums):
        why.append("cost_usd is null: the record does not say which cache writes were kept "
                   "for an hour, and those cost more.")
    elif estimate is None:
        why.append("cost_usd is null: a count it needs is not known.")
    if price is not None and day is None:
        why.append("prices_of is null: the price file gives no read_on day.")
    if unread:
        why.append(f"{unread} record(s) of helper agents could not be read and are not "
                   "counted.")
    return " ".join(why) or None


def collect(root: Path, record: Path | None, environ: Mapping[str, str]) -> int:
    """Write one model_usage event per model of the answers since the last end. With no
    record, one event says so. The number of events written."""
    if record is None or not record.is_absolute():
        return _unknown(root, environ, "The AI tool gave no path to the session's record.")
    session = environ.get("FACTORY_SESSION_ID") or ""
    kept = _kept(root, session)
    offsets = _offsets(kept) if session else {}
    total: Sums = {}
    seen: set[str] = set()
    moved: dict[str, int] = {}
    unread = 0
    for number, (name, path) in enumerate(_files(record)):
        start = offsets.get(name, 0)
        found = _scan(path, start, LIMIT, seen)
        if found is None and number == 0:
            return _unknown(root, environ, _why(path, start))
        if found is None:
            unread += 1
            continue
        _merge(total, found[0])
        if found[1] != start:
            moved[name] = found[1]
    price_list = prices(PRICES)
    day = read_on(PRICES)
    for name, sums in sorted(total.items(), key=lambda item: item[0] or ""):
        price = price_list.get(name) if name else None
        # cost() takes an absent hour split as none; here it is unknown: no cost, no guess.
        estimate = None if _split_unknown(sums) else cost(sums, price)
        data = {"model": name, **{key: sums.get(key) for key in COUNTS}, "cost_usd": estimate,
                "estimate": True, "prices_of": day if price is not None else None}
        events.write_event(root, "model_usage", data, environ,
                           _reasons(name, sums, price, day, estimate, unread))
    if session:
        _keep(root, kept, moved)
    return len(total)


# --- the work of local models

def local_usage(root: Path, role: str, input_tokens: int | None, output_tokens: int | None,
                environ: Mapping[str, str]) -> bool:
    """Write one `model_usage` line for one session of a local role. Its cost is 0: no API
    price; the machine is in the infrastructure cost. Nothing when no count came back."""
    if role not in local_models.ROLES or (input_tokens is None and output_tokens is None):
        return False
    data = {"model": role, "calls": 1, "input_tokens": input_tokens,
            "output_tokens": output_tokens, "cost_usd": 0, "estimate": False,
            "prices_of": LOCAL_PRICES}
    events.write_event(root, "model_usage", data, environ,
                       None if None not in data.values()
                       else "The tool's output did not give every token count.")
    return True


def qwen_counts(output: str) -> tuple[int | None, int | None]:
    """The input and output tokens of `qwen -p ... -o json`: the `usage` of its `result`
    event. None for a count it does not give."""
    try:
        found = json.loads(output)
    except (ValueError, RecursionError):
        return None, None
    result = next((item for item in found if isinstance(item, dict)
                   and item.get("type") == "result"), None) if isinstance(found, list) else None
    counts = result.get("usage") if isinstance(result, dict) else None
    if not isinstance(counts, dict):
        return None, None
    pair = (counts.get("input_tokens"), counts.get("output_tokens"))
    return (pair[0] if _count(pair[0]) else None, pair[1] if _count(pair[1]) else None)


def main(argv: list[str] | None = None, root: Path = ROOT,
         environ: Mapping[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="usage.py", description="Write a model_usage line.")
    sub = parser.add_subparsers(dest="command", required=True)
    local = sub.add_parser("local", help="one model_usage line from a Qwen Code JSON output")
    local.add_argument("--role", required=True)
    local.add_argument("--file", required=True)
    args = parser.parse_args(argv)
    environ = os.environ if environ is None else environ
    if args.role not in local_models.ROLES:
        print("usage-local: ROLE must be one of: " + ", ".join(local_models.ROLES) + ".",
              file=sys.stderr)
        return 2
    try:
        text = Path(args.file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        print("usage-local: FILE cannot be read; give the file that qwen -p ... -o json "
              "wrote.", file=sys.stderr)
        return 2
    counts = qwen_counts(text)
    env = {**events.with_ids(root, environ), "FACTORY_ACTOR": events.actor(environ)}
    if not local_usage(root, args.role, *counts, env):
        print("usage-local: FILE gives no token counts; nothing is written.", file=sys.stderr)
        return 1
    print(f"usage-local: one model_usage line for {args.role}: {counts[0]} input and "
          f"{counts[1]} output tokens.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
