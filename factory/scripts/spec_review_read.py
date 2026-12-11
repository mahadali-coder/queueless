"""The read job of the CI spec review (issue #347): the spec and docs checkers on a pull request.

    uv run --frozen --project factory python factory/scripts/spec_review_read.py \\
        --base <sha> --head <sha> --author <login> [--pr N --base-ref B] [--pr-body-file F] \\
        [--approved-comment-file F] --out review.json
    uv run --frozen --project factory python factory/scripts/spec_review_read.py \\
        --whole-main --out findings.json

--whole-main is the weekly drift check (spec-drift.yml): main as it is, no diff, one checker
call per spec file and per docs file, into findings.json for drift_publish.py (drift_read.py).

It writes review.json and sets no status: the judge job turns review.json into one. The head
must be checked out in --root (default: here). The model comes from CHECKER_MODEL_URL,
CHECKER_MODEL_NAME and CHECKER_MODEL_KEY in the environment only (checker_model.py). The prompts
and the settings (SPEC_DIR, DOCS_PATHS) come from the tree this script is in, never from the
change. The checkers see only the change to product files, spec files and docs files, never the
factory's own code.

state  reviewed       each checker that had material answered
       too_large      the material passed MAX_INPUT_CHARS, even with only the relevant specs
       bot_deps_only  a bot changed only dependency files: no checker ran
       cannot_run     a bot changed other files, the model cannot be asked, or an answer broke
                      the contract
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path

import checker_model
import checker_output
import product_paths
import spec_ids
import validators
from config_file import read_config
from review_input import (
    bundle,
    changed_files,
    diff_of,
    docs_files,
    in_docs,
    is_dependency,
    link_in,
    no_change_reason,
    spec_files,
    spec_ids_of,
)
from spec_comment import CommentError, parse_comment
from spec_rules import spec_dir as spec_dir_of

GATE = Path(__file__).resolve().parents[2]
PROMPTS = GATE / "factory" / "validators"
MAX_INPUT_CHARS = 120_000
CHECKERS = (("spec", "Spec files"), ("docs", "Docs files"))
TOO_LARGE = ("the change, the spec files and the docs files are too large to review ({size} "
             "characters; the limit is {limit}, even with only the spec files the tests and the "
             "approved spec comment name, and only the docs files the change touches). A person "
             "reviews the change or approves an override.")
NARROWED_DOCS = ("docs: only the docs files the change touches were sent (all of DOCS_PATHS is "
                 "too large to send)")
NONE_NAMED = ("the change, the spec files and the docs files are too large to review (the limit "
              "is {limit} characters), and no changed test and no approved spec comment names a "
              "spec file. A person reviews the change or approves an override.")
BOT_OTHER = ("a bot made this change and it holds more than dependency files, so no checker "
             "ran: a person reviews the change or approves an override")
LINKED = ("{path} is a symbolic link, sits in a linked folder or leaves the repository: the "
          "read job never follows links, so no checker ran")
CALL_ERRORS = (OSError, ValueError, http.client.HTTPException)


def review(head: str, state: str, note: str, spec_change: str,
           findings: Sequence[dict] = ()) -> dict:
    return {"head": head, "findings": list(findings), "spec_change": spec_change,
            "state": state, "note": note}


def spec_change_state(changed: Sequence[str], spec_dir: str, pr_body: str,
                      approved_comment: str) -> str:
    folder = spec_dir.strip("/") + "/"
    if any(name.startswith(folder) for name in changed):
        return "ok"
    reason = no_change_reason(pr_body) or no_change_reason(approved_comment)
    if reason:
        return f"no-change:{reason}"
    return "missing" if any(product_paths.is_product(name) for name in changed) else "ok"


def relevant_specs(root: Path, spec_dir: str, specs: Mapping[str, str], changed: Sequence[str],
                   approved_comment: str) -> dict[str, str]:
    """The spec files whose ids the changed test files name, and those the approved spec
    comment lists. A comment that cannot be read lists none."""
    tests = [name for name in changed if not name.startswith("factory/")]
    named = set(spec_ids.test_tags(root, tests))
    listed: set[str] = set()
    if approved_comment.strip():
        try:
            listed = {change.path for change in parse_comment(approved_comment).files}
        except CommentError:
            pass
    holding = spec_ids_of(root, spec_dir)
    return {path: text for path, text in specs.items()
            if path in listed or holding.get(path, set()) & named}


def _size(diff: str, *groups: Mapping[str, str]) -> int:
    return len(diff) + sum(len(bundle(files)) for files in groups)


def read(root: Path, base: str, head: str, pr_body: str, author: str,
         call: checker_model.Call, *, approved_comment: str = "",
         config: Mapping[str, str] | None = None) -> dict:
    """review.json for the change base...head. `call` sends one text to the model."""
    config = read_config(GATE / ".factory" / "config.env") if config is None else config
    spec_dir = spec_dir_of(config)
    changed = changed_files(root, base, head)
    change = spec_change_state(changed, spec_dir, pr_body, approved_comment)
    if author.endswith("[bot]"):
        if changed and all(is_dependency(name) for name in changed):
            return review(head, "bot_deps_only",
                          "a bot changed only dependency files: no checker ran", change)
        return review(head, "cannot_run", BOT_OTHER, change)
    folder = spec_dir.strip("/") + "/"
    looked = [name for name in changed if product_paths.is_product(name)
              or name.startswith(folder) or in_docs(name, config, spec_dir)]
    if not looked:
        return review(head, "reviewed", "no product, spec or docs file changed: no checker ran",
                      change)
    if link := link_in(root, spec_dir, config):
        return review(head, "cannot_run", LINKED.format(path=link), change)
    diff = diff_of(root, base, head, looked)
    specs, docs = spec_files(root, spec_dir), docs_files(root, config, spec_dir)
    narrowed = False
    touched = {path: text for path, text in docs.items() if path in changed}
    if _size(diff, specs, docs) > MAX_INPUT_CHARS and _size(diff, specs, touched) \
            <= MAX_INPUT_CHARS:
        # #363: first the docs, to those the change touches (a new project's docs/guides alone
        # was four times the limit); every spec file stays.
        docs, narrowed = touched, True
    if _size(diff, specs, docs) > MAX_INPUT_CHARS:
        every = specs
        specs = relevant_specs(root, spec_dir, specs, changed, approved_comment)
        if _size(diff, specs, docs) > MAX_INPUT_CHARS:
            docs, narrowed = touched, True
        size = _size(diff, specs, docs)
        if size > MAX_INPUT_CHARS:
            return review(head, "too_large",
                          TOO_LARGE.format(size=size, limit=MAX_INPUT_CHARS), change)
        if every and not specs:
            return review(head, "too_large", NONE_NAMED.format(limit=MAX_INPUT_CHARS), change)
    material = {"spec": specs, "docs": docs}
    findings: list[dict] = []
    said: list[str] = []
    if narrowed:
        said.append(NARROWED_DOCS)
    for checker, heading in CHECKERS:
        if not material[checker]:
            if not (checker == "docs" and narrowed):
                said.append(f"{checker}: not asked, no {heading.lower()}")
            continue
        text = f"## Change\n\n{diff}\n\n## {heading}\n\n{bundle(material[checker])}"
        try:
            prompt = validators.load_prompt(PROMPTS / f"{checker}.md")
            answer = call(f"{prompt.body}\n\n{text}")
        except validators.PromptError as error:
            return review(head, "cannot_run", f"the {checker} prompt is broken: {error}", change)
        except checker_model.ModelError as error:     # its words never hold the key
            return review(head, "cannot_run",
                          f"the {checker} checker could not be asked: {error}", change)
        except CALL_ERRORS as error:
            return review(head, "cannot_run", f"the {checker} checker could not be reached "
                          f"({type(error).__name__})", change)
        result = checker_output.parse(answer, checker, text, quote=True)
        if not result.valid:
            return review(head, "cannot_run",
                          f"the {checker} checker's answer broke the contract: {result.problem}",
                          change)
        findings += [{"checker": checker, **asdict(finding)} for finding in result.findings]
        said.append(f"{checker}: {result.verdict}" + (f" ({result.problem})"
                                                      if result.problem else ""))
    return review(head, "reviewed", "; ".join(said), change, findings)


def _text(path: str | None) -> str:
    return Path(path).read_text("utf-8", errors="replace") if path else ""


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None,
         call: checker_model.Call | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--root", default=".", help="the repository, with the head checked out")
    parser.add_argument("--whole-main", action="store_true",
                        help="the drift check: main as it is, into findings.json")
    parser.add_argument("--base", help="the commit the pull request goes into")
    parser.add_argument("--head", help="the pull request's last commit")
    parser.add_argument("--author", help="the login of the pull request's author")
    parser.add_argument("--pr-body-file", default=None, help="a file with the PR description")
    parser.add_argument("--approved-comment-file", default=None,
                        help="a file with the approved spec comment of the issue the PR closes")
    parser.add_argument("--pr", type=int, default=None, help="the pull request's number")
    parser.add_argument("--base-ref", default=None, help="the branch the pull request goes into")
    parser.add_argument("--out", default="review.json", help="where to write review.json")
    args = parser.parse_args(argv)
    if not args.whole_main and not (args.base and args.head and args.author):
        parser.error("--base, --head and --author are needed (or --whole-main)")
    env = os.environ if environ is None else environ
    if call is None:
        try:
            call = checker_model.caller(env)
        except checker_model.ModelError as problem:
            call = checker_model.refusing(problem)  # a change that needs no call gets a state
    if args.whole_main:
        import drift_read  # it imports this module: only here, never at the top
        return drift_read.run(Path(args.root).resolve(), call, Path(args.out))
    try:
        out = read(Path(args.root).resolve(), args.base, args.head, _text(args.pr_body_file),
                   args.author, call, approved_comment=_text(args.approved_comment_file))
    except Exception as error:      # the type name only: a message may hold file text
        out = review(args.head, "cannot_run",
                     f"the review could not run ({type(error).__name__})", "ok")
    if args.pr is not None:     # the judge takes the review only for this PR and base
        out["pr"] = args.pr
    if args.base_ref is not None:
        out["base_ref"] = args.base_ref
    Path(args.out).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"spec review: {out['state']}, {len(out['findings'])} finding(s), spec change "
          f"{out['spec_change']}. {out['note']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
