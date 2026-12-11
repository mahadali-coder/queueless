"""Read one checker's answer. A checker is a model, so its answer may be anything.

parse() never raises. An answer that breaks the contract becomes WARN with valid=False.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass

VERDICTS = ("PASS", "WARN", "FAIL")
SEVERITIES = ("high", "medium", "low")
QUOTING = ("security", "document", "docs")     # a finding of these must quote what it is about
# These may quote two places in one finding (a point and the code, a sentence and the code):
# their evidence is real when it is found whole, or when each of its lines is found.
SEVERAL = ("spec", "docs")


@dataclass(frozen=True)
class Finding:
    severity: str
    file: str
    line: int
    issue: str
    evidence: str


@dataclass(frozen=True)
class CheckerResult:
    validator: str
    verdict: str                    # PASS | WARN | FAIL
    findings: tuple[Finding, ...]
    dropped: int                    # findings thrown away: they quote nothing that is there
    problem: str                    # why the verdict is not the checker's own; "" when it is
    valid: bool                     # False when the answer broke the contract


def json_objects(text: str) -> list[dict]:
    """Every JSON object in the text, in order."""
    decoder = json.JSONDecoder()
    found: list[dict] = []
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text, index)
        except ValueError:
            continue
        if isinstance(value, dict):
            found.append(value)
    return found


def says_two_verdicts(objects: list[dict]) -> bool:
    """True when the objects with a verdict do not all say the same one. The reviewer may have
    repeated an object from the change; which one is its answer cannot be known."""
    return len({json.dumps(item["verdict"], sort_keys=True)
                for item in objects if "verdict" in item}) > 1


def extract_json(text: str) -> dict | None:
    """The first JSON object in the text that has a verdict; else the first JSON object."""
    objects = json_objects(text)
    return next((item for item in objects if "verdict" in item), objects[0] if objects else None)


def _invalid(expected: str, problem: str) -> CheckerResult:
    return CheckerResult(expected, "WARN", (), 0, problem, False)


def _finding(item: object) -> Finding | None:
    if not isinstance(item, dict):
        return None
    severity, issue = item.get("severity"), item.get("issue")
    file, line, evidence = item.get("file", ""), item.get("line", 0), item.get("evidence", "")
    if severity not in SEVERITIES or not isinstance(issue, str) or not issue.strip():
        return None
    if not isinstance(file, str) or not isinstance(evidence, str):
        return None
    if isinstance(line, bool) or not isinstance(line, int) or line < 0:
        return None
    return Finding(str(severity), file, line, issue.strip(), evidence)


def _squash(text: str) -> str:
    return " ".join(text.split())


def _quoted(evidence: str, source: str | None, diff: bool = True) -> bool:
    """True when the evidence is real: not empty, and found in the source when we have it.

    `diff`: the source is a change. False for a document: there a '-' at the start of a line
    is a list mark and part of the text.
    """
    wanted = _squash(evidence)
    if not wanted:
        return False
    if source is None:
        return True
    if not diff:
        return wanted in _squash(source)
    # A diff puts '+', '-' or a space before each line; try with and without them.
    bare = "\n".join(line[1:] if line[:1] in "+- " else line for line in source.splitlines())
    return wanted in _squash(source) or wanted in _squash(bare)


def _quoted_all(evidence: str, source: str | None, diff: bool, several: bool) -> bool:
    """_quoted, and for a checker of SEVERAL also true when each line of the evidence that
    holds a word is quoted on its own."""
    if _quoted(evidence, source, diff):
        return True
    lines = [line for line in evidence.splitlines() if line.strip()]
    return several and len(lines) > 1 and all(_quoted(line, source, diff) for line in lines)


def parse(text: str, expected: str, source: str | None = None,
          quote: bool | None = None) -> CheckerResult:
    """Read the answer of the checker `expected`. `source` is the change the checker saw; for
    the document review it is the document. `quote`: True holds every finding to the evidence
    rule (the CI spec review does so for the spec checker); None: only the QUOTING checkers."""
    quoting = expected in QUOTING if quote is None else quote
    if says_two_verdicts(json_objects(text)):
        return _invalid(expected, "the answer holds more than one verdict, and they differ")
    data = extract_json(text)
    if data is None:
        return _invalid(expected, "the answer holds no JSON object")
    missing = [key for key in ("validator", "verdict", "findings") if key not in data]
    if missing:
        return _invalid(expected, f"missing field(s): {', '.join(missing)}")
    if data["validator"] != expected:
        return _invalid(expected, f"the answer is from '{data['validator']}', not '{expected}'")
    if data["verdict"] not in VERDICTS:
        return _invalid(expected, f"verdict '{data['verdict']}' is not one of PASS, WARN, FAIL")
    if not isinstance(data["findings"], list):
        return _invalid(expected, "findings must be a list")
    findings: list[Finding] = []
    dropped = 0
    for item in data["findings"]:
        finding = _finding(item)
        if finding is None:
            return _invalid(expected, "a finding has a missing or wrong field")
        if quoting and not _quoted_all(finding.evidence, source, diff=expected != "document",
                                       several=expected in SEVERAL):
            dropped += 1
            continue
        findings.append(finding)
    verdict, problem = str(data["verdict"]), ""
    if verdict == "FAIL" and not findings:
        verdict = "WARN"
        problem = (("FAIL, but no finding quotes words that are in the document"
                    if expected == "document" else
                    "FAIL, but no finding quotes code that is in the change") if dropped
                   else "FAIL, but no finding was given")
    return CheckerResult(expected, verdict, tuple(findings), dropped, problem, True)


def no_spec() -> CheckerResult:
    """What the spec checker 'returns' when there is no spec to check against."""
    finding = Finding("low", "", 0, "no spec", "")
    return CheckerResult("spec", "WARN", (finding,), 0, "no spec", True)


NO_DOCS = "no docs files"


def no_docs() -> CheckerResult:
    """What the docs checker 'returns' when DOCS_PATHS names no file that is there: WARN and
    valid, with one low finding, so a missing README or guides folder is seen."""
    finding = Finding("low", "", 0, "no docs files (DOCS_PATHS)", "")
    return CheckerResult("docs", "WARN", (finding,), 0, NO_DOCS, True)


NO_RULES = "no rules file"


def no_rules() -> CheckerResult:
    """What the architecture checker 'returns' when ARCHITECTURE_RULES is empty: WARN and
    valid, with the one low finding its prompt asks for when there are no rules (issue #151)."""
    finding = Finding("low", "", 0, "no architecture rules", "")
    return CheckerResult("architecture", "WARN", (finding,), 0, NO_RULES, True)


def not_run(checker: str, reason: str = "this checker did not run") -> CheckerResult:
    """A checker that gave no answer: WARN and not valid, never a pass. `reason` is one
    sentence for a person."""
    return CheckerResult(checker, "WARN", (), 0, reason, False)


def to_dict(result: CheckerResult) -> dict:
    return asdict(result)


def from_dict(data: dict) -> CheckerResult:
    findings = tuple(Finding(**item) for item in data["findings"])
    return CheckerResult(data["validator"], data["verdict"], findings, int(data["dropped"]),
                         data["problem"], bool(data["valid"]))
