"""make cross-check FILE=<path>: one reviewer reads one document and answers six fixed questions.

The factory's form of "please review this spec". The questions are in
factory/validators/document.md. The reviewer is the setup named as SECOND_REVIEWER. The gate
does not run: it is about code. Before the document is sent, the secret scan reads that one
file. The document is never changed.

The report is a file of its own: .factory/reports/<document name>-review.md.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import check
import cross_check
import reviewers
import validate
import validators
from checker_output import CheckerResult
from cross_check import Question, Stop, Which
from reviewers import Start

DOCUMENT_FILE = "document.md"       # the document's name in the reviewer's folder
SPEC_FILE = "spec.md"
DOCUMENT_MESSAGE = (f"Read `{DOCUMENT_FILE}`. It is not a plan, so leave out the question "
                    "Trace.")
PLAN_MESSAGE = (f"Read `{DOCUMENT_FILE}`. It is a plan, and `{SPEC_FILE}` is its spec. Read "
                "the spec for the question Trace.")
NO_SPEC_MESSAGE = (f"Read `{DOCUMENT_FILE}`. It is a plan, but no spec was found for it, so "
                   "leave out the question Trace.")
ONE_REVIEWER = "One reviewer: the tool that wrote the document has not reviewed it."
NOT_CHANGED = "The document was not changed."
# The same sentences for a reviewer that starts in a copy of the repository.
def in_copy(rest: str) -> str:
    return cross_check.in_copy(rest, "document")


PLAN_WORD = re.compile(r"\bplans?\b", re.IGNORECASE)
# A path to a Markdown file, in backticks or as the target of a link.
LINK = re.compile(r"`([^`\s]+\.md)`|\]\(([^)\s#]+\.md)(?:#[^)]*)?\)")
SCAN_LINES = ("RuleID:", "File:", "Line:")      # what is shown of a scanner's finding


@dataclass(frozen=True)
class Document:
    shown: str          # the path as the person knows it
    name: str           # a safe name for the report file
    text: str
    plan: bool
    spec: str | None    # the path of the spec the plan links, when one was found
    spec_text: str


def safe_name(stem: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-.") or "document"


def through_link(home: Path, path: Path) -> bool:
    """Is the file itself, or a folder on the way to it from the repository, a link?

    A link that git tracks can point at a file git ignores, such as .env: read through it,
    that file would go to the reviewer as the document or as the spec.
    """
    try:
        parts = path.relative_to(home).parts
    except ValueError:
        return path.is_symlink()
    here = home
    for part in parts:
        here = here / part
        if here.is_symlink():
            return True
    return False


def read_text(path: Path, shown: str) -> str:
    if not path.is_file():
        raise Stop(2, f"{shown} is not a file. Give the path of one document: "
                      "make cross-check FILE=<path>")
    try:
        data = path.read_bytes()
        text = data.decode("utf-8")
    except (OSError, ValueError) as error:
        raise Stop(2, f"{shown} is not a text file, so it cannot be reviewed.") from error
    if "\0" in text:
        raise Stop(2, f"{shown} is not a text file, so it cannot be reviewed.")
    if not text.strip():
        raise Stop(2, f"{shown} is empty. Nothing to review.")
    return text


def is_plan(path: Path, text: str) -> bool:
    """A plan: a folder of its path is named plan or plans, or its file name or its first
    heading holds the word."""
    if any(part.lower() in ("plan", "plans") for part in path.parts[:-1]):
        return True
    heading = next((line for line in text.splitlines() if line.startswith("#")), "")
    return bool(PLAN_WORD.search(path.stem.replace("-", " ").replace("_", " "))
                or PLAN_WORD.search(heading))


def linked_spec(root: Path, path: Path, text: str, spec_dir: str) -> tuple[str, str] | None:
    """The spec a plan links: its path in the repository and its text, or None.

    A link on a line that starts with the word Spec comes first; then any link to a file of
    the spec folder. A link that leaves the repository is not followed.
    """
    home = root.resolve()
    folder = (home / spec_dir).resolve()
    named: list[Path] = []
    others: list[Path] = []
    for line in text.splitlines():
        for match in LINK.finditer(line):
            target = match.group(1) or match.group(2)
            found = [Path(os.path.normpath(base / target))
                     for base in (home, path.resolve().parent)]
            found = [one for one in found
                     if one.is_relative_to(home) and not through_link(home, one)
                     and one.is_file() and one != path.resolve()]
            if not found:
                continue
            if line.lstrip(" *->#").lower().startswith("spec"):
                named.append(found[0])
            others.extend(one for one in found if one.is_relative_to(folder))
    for one in named + others:
        try:
            return one.relative_to(home).as_posix(), one.read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
    return None


def read(root: Path, given: str, spec_dir: str) -> Document:
    path = Path(given)
    path = path if path.is_absolute() else root / path
    try:
        shown = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        shown = given
    plain = Path(os.path.normpath(path.absolute()))
    if through_link(root.absolute(), plain):
        raise Stop(2, f"{shown} is a link, or lies behind one. Give the path of the file "
                      "itself: make cross-check FILE=<path>")
    text = read_text(path, shown)
    plan = is_plan(Path(shown), text)
    spec = linked_spec(root, path, text, spec_dir) if plan else None
    return Document(shown, safe_name(path.stem), text, plan, spec[0] if spec else None,
                    spec[1] if spec else "")


def scan(config: Mapping[str, str], material: Mapping[str, str]) -> None:
    """The secret scan, on what is about to be sent and on nothing else."""
    scanner = config.get("SECRET_SCAN_CMD", "").strip()
    if not scanner:
        raise Stop(1, "SECRET_SCAN_CMD is empty in .factory/config.env, so the document "
                      "cannot be scanned for secrets. Nothing was sent.")
    code, output = check.scan_texts(scanner, material)
    if code != 0:
        seen = [line.strip() for line in output.splitlines()
                if line.strip().startswith(SCAN_LINES)]
        raise Stop(1, "the secret scan found something in what would be sent. Nothing was "
                      "sent and no tokens were spent. Take the secret out first.\n"
                      + "\n".join(seen))


def scan_copy(config: Mapping[str, str], copy: Path) -> None:
    """The secret scan on the whole clean copy: the reviewer can read every file of it, also a
    tracked file with a change that is not committed yet. The settings are the gate's."""
    scanner = config.get("SECRET_SCAN_CMD", "").strip()
    for found in copy.rglob(".gitleaksignore"):
        found.unlink()
    code, output = check.run_command(f"{scanner} dir . {check.scan_flags()}", copy)
    if code != 0:
        seen = [line.strip() for line in output.splitlines()
                if line.strip().startswith(SCAN_LINES)]
        raise Stop(1, "the secret scan found something in a file the reviewer could read. "
                      "Nothing was sent and no tokens were spent. Take the secret out first.\n"
                      + "\n".join(seen))


def flat(text: str) -> str:
    """One line: a finding's words cannot start a heading or a table row of the report."""
    return " ".join(text.split())


def trace_line(document: Document) -> str:
    if not document.plan:
        return "- Trace: not asked. The document is not a plan."
    if document.spec is None:
        return ("- Trace: no spec found. The plan links no spec file of this repository, so "
                "no step was traced. The other questions were asked.")
    return f"- Trace: against `{document.spec}`"


def text_of(document: Document, who: str, result: CheckerResult) -> str:
    count = validate.counts(result)
    lines = [f"# Document review: {document.shown}", "",
             f"- Reviewer: {who}", f"- {ONE_REVIEWER}", trace_line(document),
             f"- Advice only. {NOT_CHANGED}", ""]
    if not result.valid:
        return "\n".join(lines + [f"The reviewer gave {result.problem}.", ""])
    lines += ["| Verdict | High | Medium | Low | Dropped |", "|---|---|---|---|---|",
              f"| {result.verdict} | {count['high']} | {count['medium']} | {count['low']} | "
              f"{result.dropped} |", ""]
    if result.problem:
        lines += [f"Note: {flat(result.problem)}", ""]
    if result.dropped:
        lines += [f"{result.dropped} finding(s) were dropped: they quote nothing that is in "
                  "the document.", ""]
    lines += ["## Findings", ""]
    if not result.findings:
        lines.append("None.")
    for finding in result.findings:
        where = f"line {finding.line}: " if finding.line else ""
        lines.append(f"- **{finding.severity}** {where}{flat(finding.issue)}")
        lines += [f"      {quote}" for quote in finding.evidence.splitlines()]
    return "\n".join(lines) + "\n"


def run(root: Path, config: Mapping[str, str], given: str, start: Start, which: Which,
        environ: Mapping[str, str], factory: Path) -> int:
    document = read(root, given, config.get("SPEC_DIR", "docs/specs"))
    key = config.get("SECOND_REVIEWER", "").strip()
    if not key:
        raise Stop(1, cross_check.how_to(factory))
    chosen = cross_check.choose(key, config.get("SECOND_REVIEWER_MODEL", ""), config, root,
                                environ, which, start, factory)
    try:
        prompt = validators.load_document(factory / "factory" / "validators")
    except validators.PromptError as error:
        raise Stop(2, str(error)) from error
    material = {DOCUMENT_FILE: document.text}
    rest = DOCUMENT_MESSAGE
    if document.plan:
        rest = NO_SPEC_MESSAGE if document.spec is None else PLAN_MESSAGE
    if document.spec is not None:
        material[SPEC_FILE] = document.spec_text
    scan(config, material)

    # The reviewer starts in a clean copy of the repository, so it can look at what the
    # document speaks of. The document itself is in the folder of the material, as it was read
    # above: also when git does not track it yet.
    with cross_check.clean_copy(root) as copy:
        scan_copy(config, copy)
        print(f"cross-check: `{key}` ({chosen.reviewer.label}) reads {document.shown}. It may "
              f"take up to {chosen.limit:g} seconds.")
        lines = document.text.count("\n")
        if lines > cross_check.LARGE_CHANGE:
            print(f"note: the document is {lines} lines long. A reviewer may not read all of "
                  "it, and it will not say so. Its answer is shown as it comes.")
        question = Question(validators.DOCUMENT, prompt.level, prompt.body, in_copy(rest),
                            material)
        result, tries, heard = cross_check.review(chosen.reviewer, question, document.text,
                                                  start, environ, chosen.limit, copy)
    if not heard:
        raise Stop(1, f"`{key}` gave no answer, so no report was written. Is "
                      f"{chosen.reviewer.label} signed in? Try: {chosen.reviewer.sign_in}")
    cross_check.write_event(root, "document", key, result, tries, environ)
    report = root / ".factory" / "reports" / f"{document.name}-review.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(text_of(document, reviewers.describe(chosen.seat), result),
                      encoding="utf-8")
    said = (f"{result.verdict}, {len(result.findings)} finding(s)" if result.valid
            else result.problem)
    print(f"cross-check {document.shown}: {said}. Advice only; see "
          f".factory/reports/{document.name}-review.md")
    print(NOT_CHANGED)
    return 0
