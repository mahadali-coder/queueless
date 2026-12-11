"""Turn checker test results into scores, and compare a scorecard with the baseline.

Standard library only: pr_notices.py imports this file in CI, where there is no uv.
The scores are advice. Nothing here returns a failure because of a score.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

PROMPTS = ("spec", "security", "test", "architecture", "docs")
FIELDS = ("defect_runs", "caught", "clean_runs", "false_alarms", "invalid")


def score(rows: list[dict]) -> dict[str, dict[str, int]]:
    scores: dict[str, dict[str, int]] = {name: {field: 0 for field in FIELDS}
                                         for name in PROMPTS}
    for row in rows:
        entry = scores[row["checker"]]
        valid = bool(row["valid"])
        found = valid and row["verdict"] != "PASS" and int(row["findings"]) > 0
        if not valid:
            entry["invalid"] += 1
        if row["kind"] == "clean":
            entry["clean_runs"] += 1
            entry["false_alarms"] += int(found)
        else:
            entry["defect_runs"] += 1
            entry["caught"] += int(found)
    return scores


def _share(part: int, whole: int) -> str:
    return f"{part}/{whole}" if whole else "no-runs"     # unknown is never written as zero


def _lower(was: tuple[int, int], now: tuple[int, int]) -> bool:
    """True when the share 'now' is smaller than the share 'was'. No runs: no answer."""
    return was[1] > 0 and now[1] > 0 and now[0] * was[1] < was[0] * now[1]


def compare(baseline: dict, current: dict) -> list[str]:
    """Warnings for the owner to judge. An empty list when nothing got worse."""
    if baseline.get("set") != current.get("set"):
        return []
    warnings: list[str] = []
    for name in PROMPTS:
        was, now = baseline.get("scores", {}).get(name), current.get("scores", {}).get(name)
        if not was or not now:
            continue
        caught = (was["caught"], was["defect_runs"]), (now["caught"], now["defect_runs"])
        alarms = ((was["false_alarms"], was["clean_runs"]),
                  (now["false_alarms"], now["clean_runs"]))
        invalid = ((was["invalid"], was["defect_runs"] + was["clean_runs"]),
                   (now["invalid"], now["defect_runs"] + now["clean_runs"]))
        if _lower(*caught):
            warnings.append(f"{name}: defects caught fell from {_share(*caught[0])} "
                            f"to {_share(*caught[1])}")
        if _lower(alarms[1], alarms[0]):
            warnings.append(f"{name}: false alarms rose from {_share(*alarms[0])} "
                            f"to {_share(*alarms[1])}")
        if _lower(invalid[1], invalid[0]):
            warnings.append(f"{name}: invalid answers rose from {_share(*invalid[0])} "
                            f"to {_share(*invalid[1])}")
    return warnings


def render(card: dict) -> str:
    lines = [f"Checker tests: {card['set']} set, {card['repeats']} repeats, "
             f"runner {card['runner']}, model {card['model']}",
             f"{'checker':<14}{'caught':<10}{'false-alarms':<14}invalid"]
    for name in PROMPTS:
        entry = card["scores"].get(name)
        if entry is None:       # a scorecard from before this checker was added
            continue
        lines.append(f"{name:<14}{_share(entry['caught'], entry['defect_runs']):<10}"
                     f"{_share(entry['false_alarms'], entry['clean_runs']):<14}{entry['invalid']}")
    lines.append("A smoke test on a few cases, not a measurement.")
    return "\n".join(lines)


def prompt_hashes(folder: Path) -> dict[str, str]:
    return {name: hashlib.sha256((folder / f"{name}.md").read_bytes()).hexdigest()
            for name in PROMPTS}
