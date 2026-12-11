"""Run each checker prompt on the test cases and print defects caught and false alarms.

Advice only (rule R2): the exit code is 0 whatever the scores are.
Exit 2 only when the cases or the settings are broken, or the runner command could not run.

With --reviewer <setup key> the same cases go through that setup's reviewer driver, as
`make cross-check` would ask it. These are real runs of that tool, on the person's own sign-in:
it says how many and asks yes or no first. Exit 1: the reviewer could not run, or there was no
terminal to ask on and no --yes.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

import check
import checker_output
import cross_check
import eval_cases
import eval_score
import reviewers
import validators
from cross_check import Chosen, Question, Stop, Which
from reviewers import Start

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ("LOCAL_LLM_BASE_URL", "LOCAL_LLM_MODEL", "LOCAL_LLM_API_KEY",
            "LOCAL_LLM_EXTRA_BODY", "EVAL_RUNNER_CMD", "EVAL_MODEL_LABEL")
Ask = Callable[[str, str], str]     # (checker prompt, case text) -> the model's answer

NO_RUNNER = """eval-checkers: no model is set, so nothing was run. This is not an error.
To run the checker tests, set one of these in .env or in the shell:
  LOCAL_LLM_BASE_URL and LOCAL_LLM_MODEL   any endpoint that speaks the OpenAI chat format
  EVAL_RUNNER_CMD                          a command that reads $EVAL_CASES and writes $EVAL_ANSWERS
EVAL Framework (optional): {state}. See docs/guides/checkers.md."""
SILENT = 3      # a reviewer that has never answered is stopped after this many questions


def read_settings(root: Path, environ: Mapping[str, str]) -> dict[str, str]:
    """The shell wins over .env."""
    from_file = check.read_config(root / ".env")
    return {name: environ.get(name) or from_file.get(name, "") for name in SETTINGS}


def build_rows(cases: list[eval_cases.Case], prompts: Mapping[str, validators.Prompt],
               rules: str, repeats: int, heldout: bool) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for case in cases:
        if case.heldout != heldout:
            continue
        text = eval_cases.case_input(case, rules)
        for checker in eval_cases.checkers_for(case):
            body = prompts[checker].body
            for repeat in range(1, repeats + 1):
                rows.append({"row_id": f"{case.id}|{checker}|{repeat}", "case": case.id,
                             "kind": case.kind, "checker": checker, "prompt": body,
                             "input": text, "document": f"{body}\n\n{text}"})
    return rows


def write_csv(rows: list[dict[str, str]], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]), quoting=csv.QUOTE_ALL)
        writer.writeheader()
        writer.writerows(rows)


def extra_body(text: str) -> dict:
    """LOCAL_LLM_EXTRA_BODY: a JSON object whose fields are sent with every call."""
    if not text.strip():
        return {}
    try:
        value = json.loads(text)
    except ValueError as error:
        raise ValueError(f"LOCAL_LLM_EXTRA_BODY is not valid JSON: {error}") from error
    if not isinstance(value, dict):
        raise ValueError("LOCAL_LLM_EXTRA_BODY must be a JSON object, for example "
                         '{"temperature": 0}')
    return value


def endpoint_ask(base_url: str, model: str, key: str, extra: str = "") -> Ask:
    """The built-in runner: one call per row to an OpenAI-format chat endpoint.

    `extra` is the text of LOCAL_LLM_EXTRA_BODY. It may set fields the server knows,
    such as a temperature. It cannot change the model or the messages.
    """
    url = base_url.rstrip("/") + "/chat/completions"
    more = extra_body(extra)

    def ask(prompt: str, text: str) -> str:
        body = json.dumps({"max_tokens": 1500, **more, "model": model, "messages": [
            {"role": "system", "content": prompt}, {"role": "user", "content": text}]}).encode()
        request = urllib.request.Request(url, data=body, headers={
            "Content-Type": "application/json", "Authorization": f"Bearer {key or 'none'}"})
        with urllib.request.urlopen(request, timeout=180) as response:
            data = json.load(response)
        return str(data["choices"][0]["message"]["content"])
    return ask


def pick_reviewer(key: str, root: Path, environ: Mapping[str, str], which: Which,
                  start: Start) -> Chosen:
    """The reviewer of this setup, ready to be asked. Raises Stop when it cannot run.

    The cases are made up, so CODE_MAY_LEAVE does not stop a hosted reviewer here. The model
    setting of the slot is used when the slot names this very setup.
    """
    config = check.read_config(root / ".factory" / "config.env")
    same = config.get("SECOND_REVIEWER", "").strip() == key
    model = config.get("SECOND_REVIEWER_MODEL", "") if same else ""
    return cross_check.choose(key, model, config, root, environ, which, start, root,
                              sends_code=False)


def reviewer_ask(chosen: Chosen, cases: list[eval_cases.Case],
                 prompts: Mapping[str, validators.Prompt], rules: str, start: Start,
                 environ: Mapping[str, str]) -> Ask:
    """Ask a case as `make cross-check` asks a change: the same sentence and the same files.
    The folder is a throwaway one that holds only those files, not a copy of this repository:
    the cases are made-up changes. One try for each row: a broken answer is counted, not asked
    for again."""
    checker_of = {prompt.body: prompt for prompt in prompts.values()}
    case_of = {eval_cases.case_input(case, rules): case for case in cases}
    heard, silent = False, 0

    def ask(body: str, text: str) -> str:
        nonlocal heard, silent
        prompt, case = checker_of[body], case_of[text]
        files = {"change.diff": case.change, "rules.md": rules} \
            if prompt.name == "architecture" else {"change.diff": case.change,
                                                   **({"docs.md": case.docs} if case.docs
                                                      else {})} \
            if prompt.name == "docs" else {"change.diff": case.change, "spec.md": case.spec}
        question = Question(prompt.name, prompt.level, body, cross_check.MESSAGES[prompt.name],
                            files)
        answer = cross_check.ask(chosen.reviewer, question, start, environ, chosen.limit)
        heard = heard or bool(answer.text)
        silent = 0 if answer.text else silent + 1
        if not heard and silent >= SILENT:
            raise Stop(1, f"`{chosen.setup.key}` gave no answer {SILENT} times in a row, so "
                          f"the run was stopped. No scores. Is {chosen.reviewer.label} signed "
                          f"in? Try: {chosen.reviewer.sign_in}")
        return answer.text
    return ask


def agreed(chosen: Chosen, runs: int, yes: bool, terminal: bool,
           reply: Callable[[str], str]) -> bool | None:
    """True: run. False: the person said no. None: nobody could be asked."""
    key = chosen.setup.key
    print(f"eval-checkers: this makes {runs} runs of `{key}` ({chosen.reviewer.label}), on "
          f"your own sign-in. Each may take up to {chosen.limit:g} seconds. What it costs is "
          "not known before the run.")
    if yes:
        return True
    if not terminal:
        return None
    try:
        said = reply("Run them? [y/n, Enter = n] ")
    except EOFError:
        said = ""
    return said.strip().lower() in ("y", "yes")


def run_ask(rows: list[dict[str, str]], ask: Ask, answers: Path) -> None:
    with answers.open("w", encoding="utf-8") as out:
        for number, row in enumerate(rows, 1):
            try:
                output = ask(row["prompt"], row["input"])
            except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
                output = ""      # counted as invalid; the run goes on
                print(f"  {row['row_id']}: no answer ({type(error).__name__})", file=sys.stderr)
            out.write(json.dumps({"row_id": row["row_id"], "output": output}) + "\n")
            if number % 12 == 0 or number == len(rows):
                print(f"  {number}/{len(rows)} calls done", file=sys.stderr)


def run_command(command: str, cases_csv: Path, answers: Path, root: Path) -> int:
    env = {**os.environ, "EVAL_CASES": str(cases_csv), "EVAL_ANSWERS": str(answers)}
    return subprocess.run(command, shell=True, cwd=root, env=env, check=False).returncode


def read_answers(path: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    if not path.is_file():
        return found
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            found[str(item.get("row_id"))] = str(item.get("output") or "")
    return found


def score_rows(rows: list[dict[str, str]], answers: Mapping[str, str]) -> list[dict]:
    scored: list[dict] = []
    for row in rows:
        result = checker_output.parse(answers.get(row["row_id"], ""), row["checker"], row["input"])
        scored.append({"checker": row["checker"], "kind": row["kind"], "verdict": result.verdict,
                       "findings": len(result.findings), "valid": result.valid})
    return scored


def store_reviewer(card: dict, key: str, folder: Path, suffix: str, save: bool) -> int:
    """A reviewer's scorecard is a file of its own, next to the first reviewer's. The baseline
    belongs to the first reviewer's prompts and is not compared here."""
    card["reviewer"] = key
    if save:
        (folder / f"scorecard-{key}{suffix}.json").write_text(json.dumps(card, indent=2) + "\n",
                                                             encoding="utf-8")
        print(f"Stored: factory/evals/checkers/scorecard-{key}{suffix}.json")
    try:
        first = json.loads((folder / f"scorecard{suffix}.json").read_text(encoding="utf-8"))
        table = eval_score.render(first)
    except (OSError, ValueError, KeyError, TypeError):
        return 0
    print(f"\nBeside it, the scorecard that is stored for the first reviewer "
          f"({first.get('date', 'no date')}):\n{table}")
    return 0


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None,
         ask: Ask | None = None, root: Path = ROOT, start: Start = reviewers.start,
         which: Which = shutil.which, reply: Callable[[str], str] = input,
         terminal: bool | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--heldout", action="store_true",
                        help="run the held-out cases (never while changing a prompt)")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--prompts", default=None,
                        help="another folder of prompt files; the result is compared, not saved")
    parser.add_argument("--save-baseline", action="store_true",
                        help="store this run as the baseline that later runs are compared with")
    parser.add_argument("--reviewer", default=None, metavar="SETUP",
                        help="run the cases through this setup's reviewer driver (real runs)")
    parser.add_argument("--yes", action="store_true",
                        help="with --reviewer: do not ask before the runs")
    args = parser.parse_args(argv)
    environ = os.environ if environ is None else environ
    settings = read_settings(root, environ)

    chosen: Chosen | None = None
    if args.reviewer:
        if args.save_baseline:
            print("eval-checkers: --save-baseline is not for a --reviewer run. The baseline is "
                  "what the first reviewer's prompts are compared with.", file=sys.stderr)
            return 2
        try:
            chosen = pick_reviewer(args.reviewer, root, environ, which, start)
        except Stop as stop:
            print(f"eval-checkers: {stop.text}", file=sys.stderr)
            return stop.code
        runner, model = "reviewer", reviewers.describe(chosen.seat)
    elif ask is not None:
        runner, model = "test", "none"
    elif settings["EVAL_RUNNER_CMD"]:
        runner, model = "command", settings["EVAL_MODEL_LABEL"] or "not recorded"
    elif settings["LOCAL_LLM_BASE_URL"] and settings["LOCAL_LLM_MODEL"]:
        runner, model = "endpoint", settings["LOCAL_LLM_MODEL"]
        try:
            ask = endpoint_ask(settings["LOCAL_LLM_BASE_URL"], model,
                               settings["LOCAL_LLM_API_KEY"], settings["LOCAL_LLM_EXTRA_BODY"])
        except ValueError as error:
            print(f"eval-checkers: {error}", file=sys.stderr)
            return 2
    else:
        state = "installed" if shutil.which("evalframework-offline") else "not installed"
        print(NO_RUNNER.format(state=state))
        return 0

    folder = root / "factory" / "evals" / "checkers"
    prompt_dir = Path(args.prompts) if args.prompts else root / "factory" / "validators"
    try:
        cases = eval_cases.load_cases(folder / "cases")
        prompts = {prompt.name: prompt for prompt in validators.load_all(prompt_dir)}
        rules = (folder / "architecture-rules.md").read_text(encoding="utf-8")
    except (eval_cases.CaseError, validators.PromptError, OSError) as error:
        print(f"eval-checkers: {error}", file=sys.stderr)
        return 2
    problems = eval_cases.check_layout(cases)
    if problems:
        for problem in problems:
            print(f"eval-checkers: {problem}", file=sys.stderr)
        return 2

    rows = build_rows(cases, prompts, rules, args.repeats, args.heldout)
    if chosen is not None:
        go = agreed(chosen, len(rows), args.yes,
                    sys.stdin.isatty() if terminal is None else terminal, reply)
        if go is None:
            print("eval-checkers: there is no terminal to ask on, so nothing was run. To run "
                  f"without the question: make eval-checkers REVIEWER={args.reviewer} "
                  "EVAL_ARGS=--yes", file=sys.stderr)
            return 1
        if not go:
            print("Nothing was run.")
            return 0
        ask = reviewer_ask(chosen, cases, prompts, rules, start, environ)
    work = root / ".factory" / "eval"
    work.mkdir(parents=True, exist_ok=True)
    name = "heldout" if args.heldout else "tuning"
    # One set of files for each set, so a run of one set never deletes the other's answers.
    cases_csv, answers = work / "cases.csv", work / f"answers-{name}.jsonl"
    write_csv(rows, cases_csv)
    answers.unlink(missing_ok=True)
    answers.with_suffix(".models.jsonl").unlink(missing_ok=True)   # an optional file of a runner
    print(f"eval-checkers: {len(rows)} calls, runner {runner}", file=sys.stderr)
    if ask is not None:
        try:
            run_ask(rows, ask, answers)
        except Stop as stop:
            print(f"eval-checkers: {stop.text}", file=sys.stderr)
            return stop.code
    else:
        code = run_command(settings["EVAL_RUNNER_CMD"], cases_csv, answers, root)
        if code != 0:
            print(f"eval-checkers: the runner command failed (exit {code}). No scores.",
                  file=sys.stderr)
            return 2

    card = {"set": name, "repeats": args.repeats, "runner": runner, "model": model,
            "date": datetime.now(UTC).strftime("%Y-%m-%d"),
            "prompts": eval_score.prompt_hashes(prompt_dir),
            "scores": eval_score.score(score_rows(rows, read_answers(answers)))}
    print(eval_score.render(card))
    suffix = "" if name == "tuning" else "-heldout"
    if chosen is not None:
        return store_reviewer(card, args.reviewer, folder, suffix, save=not args.prompts)
    baseline = folder / f"baseline{suffix}.json"
    text = json.dumps(card, indent=2) + "\n"
    if baseline.is_file():
        for warning in eval_score.compare(json.loads(baseline.read_text(encoding="utf-8")), card):
            print(f"WARNING: {warning}")
    elif not args.save_baseline:
        print("No baseline yet. To store this run as the baseline: "
              "make eval-checkers EVAL_ARGS=--save-baseline")
    if not args.prompts:
        (folder / f"scorecard{suffix}.json").write_text(text, encoding="utf-8")
        if args.save_baseline:
            baseline.write_text(text, encoding="utf-8")
    return 0     # a score never fails anything


if __name__ == "__main__":
    sys.exit(main())
