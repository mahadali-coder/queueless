"""Claude Code adapter: a runner for the checker tests. Each checker runs as its own agent.

Used through `make eval-checkers-claude`. The contract is in docs/guides/checkers.md:
read the CSV named in EVAL_CASES; write one JSON object per line to the file named in
EVAL_ANSWERS: {"row_id": "...", "output": "..."}. Spends model tokens.
"""
from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

import cc_compat
import cc_generate

import compat_core
import validators

ROOT = Path(__file__).resolve().parents[3]
BUDGET = "0.25"                 # US dollars for one call; the tool stops above it
TIME_LIMIT = 300                # seconds for one call
EMPTY_LIMIT = 3
NO_HOOKS = '{"disableAllHooks": true}'     # the settings of one call: no hook of the person runs
FENCE = re.compile(r"\A```[A-Za-z]*\n(.*?)\n?```\s*\Z", re.S)
Models = dict[str, dict[str, float]]      # model ID -> its token counts, from `modelUsage`
Ask = Callable[[Path, str, str], tuple[str, float | None, Models]]
COUNTS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens",
          "costUSD")


def strip_fence(text: str) -> str:
    """The text inside a code fence that wraps the whole answer. Other text is left as it is."""
    found = FENCE.match(text.strip())
    return found.group(1).strip() if found else text


def model_counts(usage: object) -> Models:
    """The full model IDs of one call and their token counts. Nothing else is kept."""
    found: Models = {}
    if isinstance(usage, dict):
        for name, entry in usage.items():
            if isinstance(entry, dict):
                found[str(name)] = {key: entry[key] for key in COUNTS
                                    if isinstance(entry.get(key), int | float)
                                    and not isinstance(entry.get(key), bool)}
    return found


def command(agent: str, text: str, settings: str = NO_HOOKS,
            budget: str | None = None) -> list[str]:
    """One headless call of an agent. The agent file says which tools it has: for a checker,
    tools that read. `settings` is a settings file or its text."""
    return ["claude", "-p", text, "--agent", agent, "--output-format", "json",
            "--no-session-persistence", "--max-budget-usd",
            cc_compat.run_budget(BUDGET) if budget is None else budget, "--settings", settings]


def read_answer(stdout: str) -> tuple[str, float | None, Models]:
    """What one call printed: the answer, the tool's cost estimate and the models that worked
    on it. ("", None, {}) when it is not the JSON the tool prints."""
    try:
        data = json.loads(stdout)
    except ValueError:
        return "", None, {}
    if not isinstance(data, dict):
        return "", None, {}
    return (strip_fence(str(data.get("result") or "")), cc_compat.parse_cost(stdout),
            model_counts(data.get("modelUsage")))


def ask_claude(work: Path, agent: str, text: str,
               run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
               ) -> tuple[str, float | None, Models]:
    """One headless call: the answer, the tool's cost estimate and the models that worked on it.
    ("", None, {}) when it failed."""
    try:
        done = run(command(agent, text), cwd=work, capture_output=True, text=True,
                   timeout=TIME_LIMIT, check=False)
    except (subprocess.TimeoutExpired, OSError):
        return "", None, {}
    if done.returncode != 0:
        if compat_core.stopped_by_budget(done.stdout):     # the cost of a stopped call counts
            print("claude runner: a call was stopped by the run budget.", file=sys.stderr)
            return "", cc_compat.parse_cost(done.stdout), {}
        return "", None, {}
    return read_answer(done.stdout)


def summary(rows: list[tuple[str, Models]]) -> str:
    """Per checker: each model, the rows it worked on and its output tokens."""
    per: dict[str, dict[str, list[float]]] = {}
    for checker, models in rows:
        for name, counts in models.items():
            entry = per.setdefault(checker, {}).setdefault(name, [0, 0])
            entry[0] += 1
            entry[1] += counts.get("outputTokens", 0)
    return "\n".join(f"  {checker}: " + "; ".join(
        f"{name} {int(rows_n)} rows, {int(tokens)} output tokens"
        for name, (rows_n, tokens) in sorted(per[checker].items(), key=lambda item: -item[1][1]))
        for checker in validators.NAMES if checker in per)


def agent_prompts(root: Path) -> dict[str, str]:
    """Checker name -> the prompt in its committed agent file."""
    prompts = {}
    for name in validators.NAMES:
        path = root / ".claude" / "agents" / f"{cc_generate.agent_name(name)}.md"
        prompts[name] = validators.split_front_matter(path.read_text(encoding="utf-8"))[1]
    return prompts


def main(environ: Mapping[str, str] | None = None, ask: Ask | None = ask_claude,
         root: Path = ROOT) -> int:
    environ = os.environ if environ is None else environ
    cases, answers = environ.get("EVAL_CASES"), environ.get("EVAL_ANSWERS")
    if not cases or not answers or ask is None:
        print("claude runner: run it through: make eval-checkers-claude", file=sys.stderr)
        return 2
    try:
        prompts = agent_prompts(root)
        with open(cases, newline="", encoding="utf-8") as source:
            rows = list(csv.DictReader(source))
    except (OSError, validators.PromptError) as error:
        print(f"claude runner: {error}. Run: make ai-tools", file=sys.stderr)
        return 2
    for row in rows:
        if row["prompt"].strip() != prompts.get(row["checker"], "").strip():
            print(f"claude runner: the prompt of the checker '{row['checker']}' is not the one "
                  "in its agent file. This runner tests the committed agent files, so --prompts "
                  "does not work with it. If you changed a prompt, run: make ai-tools",
                  file=sys.stderr)
            return 2
    side_path = Path(answers).with_suffix(".models.jsonl")
    total, unknown, empty, seen = 0.0, 0, 0, []
    with tempfile.TemporaryDirectory(prefix="factory-eval-") as tmp:
        work = Path(tmp)
        shutil.copytree(root / ".claude" / "agents", work / ".claude" / "agents")
        with (open(answers, "w", encoding="utf-8") as out,
              open(side_path, "w", encoding="utf-8") as side):
            for row in rows:
                output, cost, models = ask(work, cc_generate.agent_name(row["checker"]),
                                           row["input"])
                out.write(json.dumps({"row_id": row["row_id"], "output": output}) + "\n")
                out.flush()
                side.write(json.dumps({"row_id": row["row_id"], "checker": row["checker"],
                                       "models": models}) + "\n")
                side.flush()
                seen.append((row["checker"], models))
                if cost is None:
                    unknown += 1
                else:
                    total += cost
                empty = 0 if output else empty + 1
                print(f"  {row['row_id']}: {'answer' if output else 'no answer'}", file=sys.stderr)
                if empty >= EMPTY_LIMIT:
                    print("claude runner: three calls in a row gave no answer. Stopped, so that "
                          "no more is spent. Try one call by hand; see docs/guides/checkers.md.",
                          file=sys.stderr)
                    return 2
    if any(models for _, models in seen):
        print("claude runner: models per checker (rows and output tokens):\n" + summary(seen),
              file=sys.stderr)
    note = f"; {unknown} calls gave no cost" if unknown else ""
    print(f"claude runner: {len(rows)} calls. Cost (an estimate by the tool; not billed on a "
          f"subscription): {total:.2f} US dollars{note}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
