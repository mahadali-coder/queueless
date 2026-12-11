"""Notices for a pull request. Advice for the reviewer: this script always exits 0.

It runs in CI with plain python3, so it uses the standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import eval_score

Note = tuple[str, str, str]      # notice | warning, title, message


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          errors="replace", check=False)
    if done.returncode != 0:
        raise RuntimeError(done.stderr.strip() or f"git {args[0]} failed")
    return done.stdout


def changed_files(root: Path, start: str) -> list[str]:
    return [line for line in _git(root, "diff", "--name-only", start, "HEAD").splitlines() if line]


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def scorecard_notice(root: Path, base: str) -> list[Note]:
    """A notice when a prompt changed and the checker tests were not run again;
    a warning for each score in the committed scorecard that is below the baseline."""
    start = _git(root, "merge-base", base, "HEAD").strip()
    changed = changed_files(root, start)
    folder = root / "factory" / "evals" / "checkers"
    card, baseline = _read_json(folder / "scorecard.json"), _read_json(folder / "baseline.json")
    notes: list[Note] = []
    prompt_changed = any(path.startswith("factory/validators/") and path.endswith(".md")
                         for path in changed)
    if prompt_changed:
        try:
            now = eval_score.prompt_hashes(root / "factory" / "validators")
        except OSError:
            now = None
        if card is None or card.get("prompts") != now:
            notes.append(("notice", "A checker prompt changed",
                          "A checker prompt changed, but the checker tests were not run again "
                          "with it. Run: make eval-checkers, and commit the new scorecard."))
    if card and baseline:
        notes += [("warning", "A checker score is lower", warning)
                  for warning in eval_score.compare(baseline, card)]
    return notes


def emit(notes: list[Note]) -> None:
    for level, title, message in notes:
        print(f"::{level} title={title}::{message}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and notes:
        try:
            with open(summary, "a", encoding="utf-8") as out:
                out.write("".join(f"- **{title}**: {message}\n" for _, title, message in notes))
        except OSError:
            pass


def collect(root: Path, base: str) -> list[Note]:
    # Issue #347: a spec changes with its code in one pull request, so the change of acceptance
    # points together with code is no longer a notice.
    return scorecard_notice(root, base)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--root", default=".")
    args = parser.parse_args(argv)
    try:
        notes = collect(Path(args.root).resolve(), args.base)
    except Exception as error:      # advice only: nothing here may fail a job
        notes = [("notice", "Notices could not be made", str(error).splitlines()[0][:200]
                  if str(error) else type(error).__name__)]
    emit(notes)
    if not notes:
        print("No notices.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
