"""The checker report when there is a second reviewer, and the friendly line of a project that
keeps everything on its own machines.

`make cross-check` saves its answers in `<the validate folder>/second/`. This file reads them
and writes the report `.factory/reports/<task>-validate.md`:

- both reviewers, when the first review is a review of the same change: two columns, where
  they differ, what both found, then every finding of each;
- the second reviewer alone, when `/validate` has not run for this change, and it says so;
- the first reviewer alone, as before, when there is no second review.

No winner: two verdicts are never merged into one, and nothing here says who is right.
"""
from __future__ import annotations

import json
import posixpath
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import reviewers
import validate
from checker_output import CheckerResult, Finding
from reviewers import Seat

FOLDER = "second"
SAME_LINES = 3      # two findings on one file are the same when their lines are this near
ALONE = {
    "missing": "`/validate` has not run for this change, so this report holds the second "
               "reviewer alone.",
    "stale": "The first review in this folder was made for another change, so this report "
             "holds the second reviewer alone. Run `/validate` to get the first one again.",
}
NO_WINNER = ("No winner: the two verdicts are not merged, and this report does not say who is "
             "right. A FAIL from either reviewer needs a fix, or an override that a person "
             "records.")
FRIENDLY = ("This project keeps everything on your own machines. So the spec and security "
            "checks ran on your local model, not on a top frontier model.")
NO_SUCH_FILE = "(no such file in this repository or in the change)"
NO_ANSWER = "no answer"
NOT_FINISHED = ("This second review is not finished: it was stopped before every checker was "
                "asked. {answered} of {total} checkers answered.")
Known = Callable[[str], bool]
Listed = list[tuple[str, Finding]]      # checker name, finding


@dataclass(frozen=True)
class Second:
    """One second review, as it was saved."""
    info: Mapping[str, object]
    results: list[CheckerResult]
    seat: Seat
    first_seat: Seat | None
    state: str                  # fresh | missing | stale: the first review, seen from here
    finished: bool              # False when the run ended before every checker was asked
    answered: int               # how many checkers gave a usable answer


@dataclass(frozen=True)
class Compared:
    both: list[tuple[str, Finding, Finding]]    # checker, the first's finding, the second's
    only_first: Listed
    only_second: Listed


def folder_of(folder: Path) -> Path:
    return folder / FOLDER


def load(folder: Path) -> Second | None:
    """The second review of this validate folder, or None when there is none to show."""
    target = folder_of(folder)
    try:
        info = json.loads((target / "input.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    seat = reviewers.seat_from(info.get("seat")) if isinstance(info, dict) else None
    if seat is None or info.get("first") not in ("fresh", *ALONE):
        return None
    # A review saved before the mark existed has no "finished": it is read as finished.
    answered = info.get("answered")
    return Second(info, validate.load_results(target), seat,
                  reviewers.seat_from(info.get("first_seat")), str(info["first"]),
                  info.get("finished", True) is not False,
                  answered if isinstance(answered, int) and not isinstance(answered, bool) else 0)


def unfinished(second: Second) -> list[str]:
    """The sentence that says a second review did not end, or nothing when it did."""
    if second.finished:
        return []
    return [NOT_FINISHED.format(answered=second.answered, total=len(validate.NAMES))]


# --- the same finding, or not ---------------------------------------------------------------

def plain(file: str) -> str:
    """A path as a finding names it, in one form: `./src/a.py` and `src/a.py` are one file."""
    return posixpath.normpath(file.strip()) if file.strip() else ""


def pair_path(file: str) -> str:
    """The path as used to pair findings: a leading `a/` or `b/` (the mark of a diff) is
    dropped. The limit: a real folder named `a` or `b` at the top is read as that mark too."""
    path = plain(file)
    return path[2:] if path[:2] in ("a/", "b/") else path


def same_finding(checker_a: str, a: Finding, checker_b: str, b: Finding) -> bool:
    """The rule of the report: the same checker, the same file, lines at most SAME_LINES apart.
    `a/src/x.py` and `src/x.py` are the same file.

    A finding with no file or with no single line (line 0) is never the same as another: when
    unsure, both are shown.
    """
    if checker_a != checker_b or not plain(a.file) or pair_path(a.file) != pair_path(b.file):
        return False
    return a.line > 0 and b.line > 0 and abs(a.line - b.line) <= SAME_LINES


def compare(first: list[CheckerResult], second: list[CheckerResult]) -> Compared:
    """Pair the findings of two reviewers. One finding is paired with one finding at most:
    the nearest one."""
    both: list[tuple[str, Finding, Finding]] = []
    only_first: Listed = []
    only_second: Listed = []
    theirs = {result.validator: list(result.findings) for result in second}
    for result in first:
        mine, other = list(result.findings), theirs.pop(result.validator, [])
        pairs = sorted((abs(a.line - b.line), i, j) for i, a in enumerate(mine)
                       for j, b in enumerate(other)
                       if same_finding(result.validator, a, result.validator, b))
        used_first: set[int] = set()
        used_second: dict[int, int] = {}
        for _, i, j in pairs:
            if i not in used_first and j not in used_second:
                used_first.add(i)
                used_second[j] = i
        both += [(result.validator, mine[i], other[j]) for j, i in sorted(used_second.items(),
                                                                         key=lambda item: item[1])]
        only_first += [(result.validator, item) for i, item in enumerate(mine)
                       if i not in used_first]
        only_second += [(result.validator, item) for j, item in enumerate(other)
                        if j not in used_second]
    for name, left in theirs.items():
        only_second += [(name, item) for item in left]
    return Compared(both, only_first, only_second)


# --- lines of the report ----------------------------------------------------------------------

def known_files(root: Path, change: str) -> Known:
    """Is this a file of the repository, or one the change names (a deleted file is gone from
    the disk)? A reviewer can name a file that is nowhere; the report marks such a finding."""
    named = {plain(name.rstrip("\t")) for name in re.findall(r"^(?:---|\+\+\+) [ab]/(.+)$",
                                                             change, re.MULTILINE)}
    top = root.resolve()

    def known(file: str) -> bool:
        if plain(file) in named:
            return True
        try:
            path = (top / file).resolve()
        except (OSError, ValueError):
            return False
        return top in path.parents and path.is_file()
    return known


def flat(text: str) -> str:
    """One line: a finding's words cannot start a heading or a table row of the report."""
    return " ".join(text.split())


def place(finding: Finding, known: Known) -> str:
    if not finding.file:
        return ""
    mark = "" if known(finding.file) else f" {NO_SUCH_FILE}"
    return f"`{flat(finding.file)}:{finding.line}`{mark} "


def entry(finding: Finding, known: Known, lead: str = "- ", checker: str = "") -> list[str]:
    """One finding: severity, place, the issue in one line, and the quote under it."""
    where = f"{checker}: " if checker else ""
    lines = [f"{lead}**{finding.severity}** {place(finding, known)}{where}{flat(finding.issue)}"]
    pad = " " * (len(lead) + 4)
    return lines + [f"{pad}{line}" for line in finding.evidence.splitlines()]


def verdict(result: CheckerResult) -> str:
    return result.verdict if result.valid else NO_ANSWER


def table(results: list[CheckerResult]) -> list[str]:
    lines = ["| Checker | Verdict | High | Medium | Low | Dropped | Note |",
             "|---|---|---|---|---|---|---|"]
    for result in results:
        count = validate.counts(result)
        lines.append(f"| {result.validator} | {result.verdict} | {count['high']} | "
                     f"{count['medium']} | {count['low']} | {result.dropped} | "
                     f"{flat(result.problem)} |")
    return lines


def all_findings(heading: str, results: list[CheckerResult], known: Known) -> list[str]:
    """One reviewer's verdicts and every finding, checker by checker."""
    lines = ["", f"## {heading}", "", *table(results)]
    for result in results:
        lines += ["", f"### {result.validator}", ""]
        if not result.findings:
            lines.append("No findings.")
        for finding in result.findings:
            lines += entry(finding, known)
    return lines


def columns(first: list[CheckerResult], second: list[CheckerResult]) -> list[str]:
    lines = ["| Checker | First | Second | Same? |", "|---|---|---|---|"]
    theirs = {result.validator: result for result in second}
    for mine in first:
        other = theirs.get(mine.validator)
        if other is None:
            continue
        if not (mine.valid and other.valid):
            same = "-"          # one of them gave no answer: there is nothing to compare
        else:
            same = "same" if mine.verdict == other.verdict else "differs"
        lines.append(f"| {mine.validator} | {verdict(mine)} | {verdict(other)} | {same} |")
    return lines


def no_frontier(first_seat: Seat | None, second_seat: Seat | None) -> bool:
    """True when no reviewer of the spec and security checkers is on a frontier model: every
    seat that was taken is a local one."""
    seats = [seat for seat in (first_seat, second_seat) if seat is not None]
    return bool(seats) and all(seat.local for seat in seats)


def top(name: str, info: Mapping[str, object], notes: list[str]) -> list[str]:
    lines = [f"# Checker report: {name}", "",
             "Advice for the author and the reviewer. It does not block a merge.",
             "A FAIL needs a fix, or an override that a person records.", ""]
    for note in notes:
        lines += [note, ""]
    return [*lines, f"- Change: from `{str(info.get('base', ''))[:12]}` to the files on disk",
            f"- Spec: {info.get('spec') or 'none found'}"]


def both_text(name: str, info: Mapping[str, object], first: list[CheckerResult], second: Second,
              compared: Compared, known: Known) -> str:
    notes = [f"> {FRIENDLY}"] if no_frontier(second.first_seat, second.seat) else []
    notes += unfinished(second)
    lines = [*top(name, info, notes), "", "## Reviewers", ""]
    if second.first_seat is not None:
        lines.append(f"- First: {reviewers.describe(second.first_seat)}")
    lines.append(f"- Second: {reviewers.describe(second.seat)}")
    if second.first_seat is not None:
        lines += ["", reviewers.relation(second.first_seat, second.seat)]
    lines += ["", *columns(first, second.results), "", NO_WINNER]

    lines += ["", "## Where they differ", "", "Each finding that only one reviewer raised."]
    if not compared.only_first and not compared.only_second:
        lines += ["", "Nothing: no finding was raised by one reviewer only."]
    for heading, listed in (("Only the first reviewer", compared.only_first),
                            ("Only the second reviewer", compared.only_second)):
        if listed:
            lines += ["", f"### {heading}", ""]
        for checker, finding in listed:
            lines += entry(finding, known, checker=checker)

    lines += ["", "## Found by both", "",
              f"The same checker, the same file, lines at most {SAME_LINES} apart."]
    if not compared.both:
        lines += ["", "Nothing: no finding was raised by both."]
    for checker, mine, other in compared.both:
        lines += ["", f"- {checker}, {place(mine, known).strip()}"]
        lines += entry(mine, known, lead="  - First: ")
        lines += entry(other, known, lead="  - Second: ")

    lines += all_findings("First reviewer", first, known)
    lines += all_findings("Second reviewer", second.results, known)
    return "\n".join(lines) + "\n"


def alone_text(name: str, second: Second, known: Known) -> str:
    notes = [ALONE.get(second.state, ALONE["missing"])]
    if no_frontier(None, second.seat):
        notes.insert(0, f"> {FRIENDLY}")
    notes += unfinished(second)
    lines = [*top(name, second.info, notes), "",
             f"- Second: {reviewers.describe(second.seat)}"]
    return "\n".join([*lines, *all_findings("Second reviewer", second.results, known)]) + "\n"


def only_second_line(key: str, compared: Compared) -> str:
    return f"second reviewer `{key}`: {len(compared.only_second)} finding(s) only it raised"


def with_first(root: Path, name: str, info: Mapping[str, object],
               results: list[CheckerResult]) -> tuple[str, list[str]]:
    """The report and the summary lines when /validate has answers of its own for this folder.

    The second review is set beside them only when it was made for the same change. With no
    such second review this is the report as it always was, plus the friendly line when the
    first reviewer is a local setup.
    """
    folder = validate.folder_of(root, name)
    second = load(folder)
    lines = validate.summary(name, results)
    if second is None or second.state != "fresh":
        seat = reviewers.first_seat(info, root)
        local = no_frontier(seat, None)
        text = validate.report_text(name, info, results, [f"> {FRIENDLY}"] if local else [])
        return text, [*lines, *([FRIENDLY] if local else [])]
    known = known_files(root, _change(folder_of(folder)))
    compared = compare(results, second.results)
    lines.append(only_second_line(second.seat.setup, compared))
    if no_frontier(second.first_seat, second.seat):
        lines.append(FRIENDLY)
    lines += unfinished(second)
    return both_text(name, info, results, second, compared, known), lines


def _change(folder: Path) -> str:
    try:
        return (folder / "change.diff").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def write(root: Path, name: str, environ: Mapping[str, str]) -> int:
    """After a cross-check: write the report with the second review in it, and print the
    summary. 0 always: a verdict never changes an exit code. 2 when the report file is a link."""
    folder = validate.folder_of(root, name)
    second = load(folder)
    if second is None:
        return validate.report(root, name, environ)
    first = None
    if second.state == "fresh":
        try:
            first = json.loads((folder / "input.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            first = None
    if isinstance(first, dict):
        text, lines = with_first(root, name, first, validate.load_results(folder))
    else:
        known = known_files(root, _change(folder_of(folder)))
        text = alone_text(name, second, known)
        lines = [f"cross-check {name}: the second reviewer alone (`{second.seat.setup}`). "
                 f"Advice only; see .factory/reports/{name}-validate.md",
                 *validate.summary(name, second.results)[1:]]
        if no_frontier(None, second.seat):
            lines.append(FRIENDLY)
        lines += unfinished(second)
    target = validate.report_file(root, name)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        validate.safe_write(root, target, text)     # never through a link (#150)
    except validate.ValidateError as error:
        print(f"cross-check: {error}", file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    return 0
