"""make cross-check: a second reviewer reads the finished change and answers the same fixed
questions as the first one.

It runs only when a person asks. It only reads. Its answers are advice (rule R2): the exit code
does not depend on a verdict.

    make cross-check                the finished change, with the five checkers
    make cross-check FILE=<path>    one document: a spec, a plan, any text file

The reviewer is a setup of factory/ai-tools/setups.yaml, named in .factory/config.env:

    SECOND_REVIEWER=<setup key>
    SECOND_REVIEWER_MODEL=<model>       optional. A local setup: `coding` or `fast`
    SECOND_REVIEWER_SECONDS=<seconds>   optional: the time one question may take
    CODE_MAY_LEAVE=no                   optional: refuse a reviewer on a hosted model

Exit codes. 0: the review ran, whatever the verdicts are. 1: it could not run (no reviewer set,
the tool is missing or not signed in, the checks failed, the project may not send code out).
2: wrong arguments or broken settings.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import check
import checker_output
import events
import review_input
import reviewers
import second_report
import setups
import validate
import validators
from checker_output import CheckerResult
from reviewers import Call, Reviewer, Seat, Start
from setups import Setup

TIME_LIMIT = 600            # seconds for one question to the reviewer
TRIES = 2                   # a broken answer is asked for once more, and never a third time
LARGE_CHANGE = 4000         # lines; above this the person is told the reviewer may not read all
NO_ANSWER = "no usable answer"
NO_RULES = checker_output.NO_RULES
KEEP_IN_HOUSE = "no"        # the value of CODE_MAY_LEAVE that refuses a hosted reviewer
# What each checker is told to read. The same sentences as in factory/validators/validate.md,
# with the names of the material files. `in_copy` puts the folder of the material before them.
MESSAGES = {
    "spec": "Read `spec.md`, `specs.md` if it exists, and `change.diff`. Check the change "
            "against the spec.",
    "security": "Read `change.diff`, and `spec.md` if it exists. Check the change.",
    "test": "Read `change.diff`, and `spec.md` if it exists. Check the change.",
    "architecture": "Read `rules.md` and `change.diff`. Check the change against the rules.",
    "docs": "Read `docs.md` and `change.diff`. Check the change against the docs.",
}
# The folder of the copy that holds what is to be judged. Not a hidden name: a tool's search
# may skip those. A repository that has this name already is refused, so nothing of it is
# overwritten.
MATERIAL = "second-review-material"
MATERIAL_FILES = ("change.diff", "specs.md", "spec.md", "rules.md", "docs.md", "document.md")
SURROUNDINGS = ("This folder is a copy of the repository: you may read its other files to "
                "understand the {what}, but judge only the {what}.")
NOT_SENT = "Nothing was sent and no tool was started."
Which = Callable[[str], object]


class Stop(Exception):
    """The review ends here, with this exit code and this sentence for the person."""

    def __init__(self, code: int, text: str):
        super().__init__(text)
        self.code, self.text = code, text


@dataclass(frozen=True)
class Question:
    checker: str
    level: str                      # strongest | mid: from the prompt file
    body: str                       # the checker's prompt, unchanged
    rest: str                       # which files to read
    material: Mapping[str, str]     # file name -> text: what the reviewer may read


@dataclass(frozen=True)
class Answer:
    text: str           # "" when the tool gave none
    timed_out: bool


@dataclass(frozen=True)
class Chosen:
    setup: Setup
    reviewer: Reviewer
    seat: Seat
    limit: float


def in_copy(rest: str, what: str = "change") -> str:
    """The sentence for a reviewer that starts in a copy of the repository: the material is
    named in its folder, and one more sentence says what the other files are for."""
    for name in MATERIAL_FILES:
        rest = rest.replace(f"`{name}`", f"`{MATERIAL}/{name}`")
    return f"{rest} {SURROUNDINGS.format(what=what)}"


def tracked(root: Path) -> list[str]:
    """The files git tracks in this repository. Raises Stop when git cannot say."""
    try:
        done = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True,
                              check=False)
    except OSError:
        done = None
    if done is None or done.returncode != 0:
        raise Stop(1, "the clean copy of the repository could not be made: git could not "
                      f"list the tracked files. {NOT_SENT}")
    return [os.fsdecode(name) for name in done.stdout.split(b"\0") if name]


def stays_inside(link: Path, home: str) -> bool:
    """A link that names its target from where it stands, and whose target is in `home`."""
    if os.path.isabs(os.readlink(link)):
        return False
    return os.path.realpath(link).startswith(home + os.sep)


def fill(root: Path, work: Path) -> None:
    """Copy each tracked file as it is on disk now. A file that was deleted is left out."""
    home = os.path.realpath(root)
    for name in tracked(root):
        source, target = root / name, work / name
        # A folder on the way that is a link is not walked through: it could lead anywhere.
        if os.path.realpath(source.parent) != os.path.normpath(os.path.join(home, name, "..")):
            continue
        try:
            kind = source.lstat().st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(kind):
            # Copied as a link, never as the file behind it. One that leaves the repository
            # is left out.
            if stays_inside(source, home):
                target.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(os.readlink(source), target)
        elif stat.S_ISREG(kind):
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target, follow_symlinks=False)


@contextmanager
def clean_copy(root: Path) -> Iterator[Path]:
    """A throwaway copy of the repository for one run: the folder the reviewer starts in.

    It holds the files git tracks, as they are on disk now, with what is not committed yet.
    It holds nothing git ignores (a key file, the local file, the log) and no file git does
    not track. It has no .git folder, so the history and the settings of the real repository
    cannot be reached or written from it. It is removed when the run ends, however it ends.

    The honest limit: a tool's read-only mode stops writing, not reading. The copy decides
    where the reviewer starts and what is in front of it. It is not a wall around the rest of
    the machine: a tool that is told a path outside this folder can still read it.

    Raises Stop when the copy cannot be made. The real folder is never used in its place.
    """
    try:
        holder = tempfile.TemporaryDirectory(prefix="factory-review-")
    except OSError as error:
        raise _no_copy(error) from error
    with holder as tmp:
        work = Path(tmp) / "work"
        try:
            work.mkdir()
            fill(root, work)
        except OSError as error:
            raise _no_copy(error) from error
        if os.path.lexists(work / MATERIAL):
            raise Stop(1, "the clean copy of the repository could not be used: the "
                          f"repository has a file or folder named `{MATERIAL}`, and the "
                          f"reviewer's material goes there. {NOT_SENT}")
        yield work


def _no_copy(error: OSError) -> Stop:
    return Stop(1, "the clean copy of the repository could not be made "
                   f"({error.strerror or type(error).__name__}). {NOT_SENT}")


def ask(reviewer: Reviewer, question: Question, start: Start, environ: Mapping[str, str],
        limit: float, copy: Path | None = None) -> Answer:
    """One question, one program start.

    With `copy` (what `clean_copy` gave): the reviewer starts in that copy of the repository,
    and the material is in its folder MATERIAL. Without: in a throwaway folder that holds
    only the material; the scorecard asks so, its cases are made up.

    Either way the reviewer does not start in the repository. So no hook of the project runs,
    a tool whose read-only mode fails has nothing of ours to write to, and files that git
    ignores (a key file, the local file) are not in front of it.
    """
    if copy is None:
        with tempfile.TemporaryDirectory(prefix="factory-review-") as tmp:
            work = Path(tmp) / "work"
            return _ask(reviewer, question, start, environ, limit, work, work)
    try:
        return _ask(reviewer, question, start, environ, limit, copy, copy / MATERIAL)
    finally:
        # Nothing of this question stays for the next one: not its material, and not what
        # the tool wrote beside the copy (its answer, a home folder). So an answer is never
        # read as the next one's.
        for left in (copy / MATERIAL, *(path for path in copy.parent.iterdir() if path != copy)):
            if left.is_dir() and not left.is_symlink():
                shutil.rmtree(left, ignore_errors=True)
            else:
                left.unlink(missing_ok=True)


def _ask(reviewer: Reviewer, question: Question, start: Start, environ: Mapping[str, str],
         limit: float, work: Path, material: Path) -> Answer:
    material.mkdir()
    for name, text in question.material.items():
        (material / name).write_text(text, encoding="utf-8")
    call = Call(question.checker, question.level, question.body, question.rest, work,
                work.parent / "answer.txt")
    reviewer.set_up(call)
    done = start(reviewer.command(call), work, reviewer.environment(environ, call), limit)
    if done.code is None:
        return Answer("", True)
    # A tool that ended with an error has not answered, whatever it printed.
    return Answer(reviewer.read_answer(call, done).strip() if done.code == 0 else "", False)


def review(reviewer: Reviewer, question: Question, source: str | None, start: Start,
           environ: Mapping[str, str], limit: float,
           copy: Path | None = None) -> tuple[CheckerResult, int, bool]:
    """Ask until the answer has the fixed shape, TRIES times at most.

    Gives the result, how often the reviewer was asked, and whether it said anything at all.
    A reviewer that did not end in time is not asked again. Nothing is guessed: with no usable
    answer the result holds no verdict of the reviewer and no finding.
    """
    problem, heard, tries = "", False, 0
    for tries in range(1, TRIES + 1):
        answer = ask(reviewer, question, start, environ, limit, copy)
        if answer.timed_out:
            problem = f"no answer within {limit:g} seconds"
            break
        if not answer.text:
            problem = "the tool gave no answer"
            continue
        heard = True
        result = checker_output.parse(answer.text, question.checker, source)
        if result.valid:
            return result, tries, True
        problem = result.problem
    return (CheckerResult(question.checker, "WARN", (), 0, f"{NO_ANSWER}: {problem}", False),
            tries, heard)


def time_limit(config: Mapping[str, str]) -> float:
    text = config.get("SECOND_REVIEWER_SECONDS", "").strip()
    if not text:
        return float(TIME_LIMIT)
    try:
        seconds = float(text)
    except ValueError:
        seconds = 0.0
    if not 1 <= seconds <= 86400:
        raise Stop(2, "SECOND_REVIEWER_SECONDS in .factory/config.env must be a number of "
                      "seconds, 1 or more.")
    return seconds


def choose(key: str, model: str, config: Mapping[str, str], root: Path,
           environ: Mapping[str, str], which: Which, start: Start, factory: Path,
           sends_code: bool = True) -> Chosen:
    """The reviewer of the setup `key`, ready to be asked. Raises Stop when it may not or
    cannot run. Nothing of the project is sent by this function."""
    try:
        listed = setups.load(factory)
    except (ValueError, OSError) as error:
        raise Stop(2, str(error)) from error
    if key not in listed:
        raise Stop(2, f"`{key}` is not a setup. The setups that can review: "
                      f"{', '.join(can_review(listed))} (factory/ai-tools/setups.yaml).")
    setup = listed[key]
    limit = time_limit(config)
    try:
        named = reviewers.model_setting(setup, model)
        if sends_code and config.get("CODE_MAY_LEAVE", "").strip() == KEEP_IN_HOUSE \
                and setup.data_stays is False:
            raise Stop(1, "this project keeps its code on its own machines (CODE_MAY_LEAVE=no "
                          f"in .factory/config.env), and the reviewer `{key}` sends what it "
                          "reads to a hosted model. Nothing was sent. Name a local setup as "
                          "SECOND_REVIEWER, or change CODE_MAY_LEAVE.")
        reviewer = reviewers.load(setup, named, root, environ, factory)
    except reviewers.Broken as error:
        raise Stop(2, str(error)) from error
    except reviewers.NotReady as error:
        raise Stop(1, str(error)) from error
    if not which(reviewer.binary):
        raise Stop(1, f"`{reviewer.binary}` is not installed, and the reviewer `{key}` needs "
                      f"it. Run: ./install.sh --setup {key}")
    reason = reviewer.ready(start, environ)
    if reason:
        raise Stop(1, f"{reason} Sign in first: {reviewer.sign_in}")
    try:
        seat = reviewers.seat(setup, named, reviewers.local_values(root), config)
    except reviewers.Broken as error:
        raise Stop(2, str(error)) from error
    return Chosen(setup, reviewer, seat, limit)


def can_review(listed: Mapping[str, Setup]) -> list[str]:
    return [key for key, setup in listed.items() if setup.reviews]


def how_to(factory: Path) -> str:
    try:
        keys = ", ".join(can_review(setups.load(factory)))
    except (ValueError, OSError):
        keys = "see factory/ai-tools/setups.yaml"
    return ("no second reviewer is set. Add one line to .factory/config.env:\n"
            "  SECOND_REVIEWER=<setup key>\n"
            f"The setups that can review: {keys}.")


def first_state(folder: Path, base: str, change: str) -> str:
    """Is the first review in this folder a review of this very change?

    fresh: yes. missing: /validate has not run. stale: it ran for another change. The change
    is the same when it starts at the same point and has the same text; a commit of the same
    change does not make the review stale.
    """
    try:
        info = json.loads((folder / "input.json").read_text(encoding="utf-8"))
        saved = (folder / "change.diff").read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return "missing"
    if not isinstance(info, dict) or info.get("base") != base or saved != change:
        return "stale"
    return "fresh"


def save(root: Path, folder: Path, result: CheckerResult) -> None:
    validate.safe_write(root, folder / f"{result.validator}.json",
                        json.dumps(checker_output.to_dict(result), indent=2) + "\n")


def line(result: CheckerResult) -> str:
    if not result.valid:
        return f"  {result.validator:<12} {result.problem}"
    note = f"  ({result.problem})" if result.problem else ""
    return (f"  {result.validator:<12} {result.verdict:<4} "
            f"{len(result.findings)} finding(s){note}")


def write_event(root: Path, kind: str, key: str, result: CheckerResult, tries: int,
                environ: Mapping[str, str]) -> None:
    """One line per checker: the setup, the verdict and counts. Never a prompt, an answer, a
    finding's text or a model's name."""
    events.write_event(root, "cross_check_result", {
        "kind": kind, "setup": key, "checker": result.validator, "verdict": result.verdict,
        **validate.counts(result), "dropped": result.dropped, "valid": result.valid,
        "tries": tries}, events.with_ids(root, environ))


def change(root: Path, config: Mapping[str, str], name: str, given_spec: str | None,
           task_body: str, gate: validate.Gate, start: Start, which: Which,
           environ: Mapping[str, str], factory: Path) -> int:
    key = config.get("SECOND_REVIEWER", "").strip()
    if not key:
        raise Stop(1, how_to(factory))
    chosen = choose(key, config.get("SECOND_REVIEWER_MODEL", ""), config, root, environ, which,
                    start, factory)
    # The gate runs before anything is sent: the secret scan is one of its steps.
    code, reason = gate(root)
    if code != 0:
        raise Stop(1, "the gate failed, so nothing was sent and no tokens were spent. Fix it "
                      f"first: make check\n{reason}")
    try:
        spec = validate.find_spec(root, config.get("SPEC_DIR", "docs/specs"), given_spec,
                                  task_body)
        base, diff = validate.change_text(root, config.get("BASE_REF", "origin/main"))
        prompts = {prompt.name: prompt
                   for prompt in validators.load_all(factory / "factory" / "validators")}
    except (validate.ValidateError, validators.PromptError) as error:
        raise Stop(2, str(error)) from error
    if not diff.strip():
        raise Stop(1, "no change against the base. Nothing to review.")
    rules_name = config.get("ARCHITECTURE_RULES", "docs/guides/architecture-rules.md")
    rules_problem = ""
    try:
        rules = validate.read_rules(root, rules_name)    # None: the setting is empty
    except validate.ValidateError as error:
        rules, rules_problem = None, str(error)

    folder = validate.folder_of(root, name)
    state = first_state(folder, base, diff)
    with clean_copy(root) as copy:      # before anything is written down or said
        target = second_report.folder_of(folder)
        validate.check_place(root, target)      # never removes or writes through a link
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True)
        validate.safe_write(root, target / "change.diff", diff)
        info = {"task": name, "base": base, "head": validate._git(root, "rev-parse", "HEAD"),
                "spec": spec.source if spec else None, "rules": rules_name, "first": state,
                "seat": reviewers.seat_data(chosen.seat),
                "first_seat": None,
                # Not finished until the last checker is done: a run that is stopped halfway
                # (Ctrl-C) leaves this as it is, and the report says so.
                "finished": False, "answered": 0}
        if state == "fresh":
            saved = json.loads((folder / "input.json").read_text(encoding="utf-8"))
            seat = reviewers.first_seat(saved, root, factory)
            info["first_seat"] = reviewers.seat_data(seat) if seat else None
        validate.safe_write(root, target / "input.json", json.dumps(info, indent=2) + "\n")

        print(f"cross-check: the second reviewer is `{key}` ({chosen.reviewer.label}). It "
              "answers one checker after another; each may take up to "
              f"{chosen.limit:g} seconds.")
        lines = diff.count("\n")
        if lines > LARGE_CHANGE:
            print(f"note: the change is {lines} lines long. A reviewer may not read all of "
                  "it, and it will not say so. Its answer is shown as it comes.")
        spec_dir = config.get("SPEC_DIR", "docs/specs")
        specs = review_input.bundle(review_input.spec_files(root, spec_dir)) if spec else ""
        docs = review_input.bundle(review_input.docs_files(root, config, spec_dir))
        material = {"change.diff": diff, **({"spec.md": spec.text} if spec else {})}
        heard, answered = False, 0
        for checker in validators.NAMES:
            if checker == "spec" and spec is None:
                result, tries = checker_output.no_spec(), 0
            elif checker == "docs" and not docs:
                result, tries = checker_output.no_docs(), 0
            elif checker == "architecture" and rules is None:
                result = checker_output.not_run(checker, rules_problem) if rules_problem \
                    else checker_output.no_rules()
                tries = 0
            else:
                files = {"change.diff": diff, "rules.md": rules} if checker == "architecture" \
                    else {"change.diff": diff, "docs.md": docs} if checker == "docs" \
                    else {**material, **({"specs.md": specs} if checker == "spec" and specs
                                         else {})}
                question = Question(checker, prompts[checker].level, prompts[checker].body,
                                    in_copy(MESSAGES[checker]), files)
                source = f"{diff}\n{docs}" if checker == "docs" else diff
                result, tries, said = review(chosen.reviewer, question, source, start, environ,
                                             chosen.limit, copy)
                heard = heard or said
                answered += 1 if result.valid else 0
            save(root, target, result)
            info["answered"] = answered
            validate.safe_write(root, target / "input.json", json.dumps(info, indent=2) + "\n")
            write_event(root, "change", key, result, tries, environ)
            print(line(result))
        if not heard:
            shutil.rmtree(target)
            raise Stop(1, f"`{key}` gave no answer for any checker, so nothing was added to "
                          f"the report. Is {chosen.reviewer.label} signed in? Try: "
                          f"{chosen.reviewer.sign_in}")
        info["finished"] = True
        validate.safe_write(root, target / "input.json", json.dumps(info, indent=2) + "\n")
        return second_report.write(root, name, environ)


def main(argv: list[str] | None = None, config_file: Path | None = None,
         gate: validate.Gate = validate.run_gate, start: Start = reviewers.start,
         which: Which = shutil.which, environ: Mapping[str, str] | None = None,
         factory: Path = reviewers.FACTORY) -> int:
    parser = argparse.ArgumentParser(
        prog="make cross-check",
        description="A second reviewer reads the finished change, or one document. Advice only.")
    parser.add_argument("--root", default=None, help="the repository (default: this one)")
    parser.add_argument("--task", default=None, help="task number or name (default: the branch)")
    parser.add_argument("--spec", default=None, help="path of the spec file")
    parser.add_argument("--file", default=None,
                        help="review this one document, not the finished change")
    args = parser.parse_args(argv)      # a wrong argument ends here, with exit code 2
    environ = os.environ if environ is None else environ
    root = check.find_root(args.root)
    config = check.read_config(config_file or check.GATE / ".factory" / "config.env")
    task = args.task or environ.get("FACTORY_TASK_ID")
    try:
        if args.file is not None:
            # Not at the top of the file: document_review imports this module.
            import document_review
            return document_review.run(root, config, args.file, start, which, environ, factory)
        name = validate.task_name(task, environ, root)
        return change(root, config, name, args.spec, validate.task_body(task, root), gate,
                      start, which, environ, factory)
    except Stop as stop:
        print(f"cross-check: {stop.text}", file=sys.stderr)
        return stop.code
    except validate.ValidateError as error:     # a link in .factory/reports (#150)
        print(f"cross-check: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
