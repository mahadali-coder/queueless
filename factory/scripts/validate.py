"""The tool-neutral part of /validate.

prepare: run the gate, find the spec, save the change.
collect: read one checker's answer and save it in a fixed form.
report:  write the report and one event.
The result is advice for the author and the reviewer. It never blocks (rule R2).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import check
import checker_output
import events
import machine_record
import setups
from checker_output import SEVERITIES, CheckerResult
from validators import NAMES

if TYPE_CHECKING:
    from reviewers import Start

HERE = Path(__file__).resolve().parent
SPEC_HEADING = "## Acceptance points"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"    # git's name for "no files at all"
Gate = Callable[[Path], tuple[int, str]]


class ValidateError(Exception):
    """Something a person must fix before the checkers can run."""


def read_rules(root: Path, name: str) -> str | None:
    """The architecture rules that ARCHITECTURE_RULES names. None when the setting is empty:
    the project has no rules, and the checker's result is a valid WARN (issue #151). A file
    that is named but cannot be read raises ValidateError: the checker did not run."""
    if not name.strip():
        return None
    try:
        return (root / name).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ValidateError(f"the rules file {name} (ARCHITECTURE_RULES) does not exist") \
            from None
    except (OSError, ValueError) as error:
        raise ValidateError(f"the rules file {name} (ARCHITECTURE_RULES) cannot be read: "
                            f"{error}") from None


@dataclass(frozen=True)
class Spec:
    source: str     # where it was found, in words
    text: str


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          errors="replace", check=False)
    return done.stdout.strip() if done.returncode == 0 else ""


def task_name(given: str | None, environ: Mapping[str, str], root: Path) -> str:
    raw = (given or environ.get("FACTORY_TASK_ID") or _git(root, "branch", "--show-current")
           or "no-task")
    return re.sub(r"[^A-Za-z0-9_-]+", "-", raw).strip("-") or "no-task"


def folder_of(root: Path, name: str) -> Path:
    return root / ".factory" / "reports" / f"{name}-validate"


def report_file(root: Path, name: str) -> Path:
    return root / ".factory" / "reports" / f"{name}-validate.md"


def check_place(root: Path, path: Path) -> None:
    """Refuse a place to write or remove that is, or lies behind, a symbolic link, or whose
    real place is not under <root>/.factory/reports. In Claude Code `collect` and `report`
    run with no person (#150), so a link the agent made must not carry their text into a
    control file such as a git hook."""
    reports = Path(os.path.realpath(root)) / ".factory" / "reports"
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        parts = ()
    place = root
    for part in parts:
        place = place / part
        if place.is_symlink():
            raise ValidateError(f"{place.relative_to(root).as_posix()} is a symbolic link. "
                                "Nothing is written through a link: remove it and run again.")
    real = Path(os.path.realpath(path))
    if not parts or (real != reports and reports not in real.parents):
        raise ValidateError(f"{path} is not in .factory/reports. Nothing is written there.")


def refuses_links[**Step](step: Callable[Step, int]) -> Callable[Step, int]:
    """A step that met a link (check_place) says so and exits 2."""
    def run(*args: Step.args, **kwargs: Step.kwargs) -> int:
        try:
            return step(*args, **kwargs)
        except ValidateError as error:
            print(f"validate: {error}", file=sys.stderr)
            return 2
    run.__doc__ = step.__doc__
    return run


def safe_write(root: Path, path: Path, text: str) -> None:
    """Write a file of /validate as a new file, then put it in place (os.replace). So it never
    writes through a link (check_place, O_NOFOLLOW) nor into a second name of another file
    (a hard link): the old entry is replaced, its file is not touched."""
    check_place(root, path)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def section(text: str, heading: str) -> str:
    """The lines under one '## ' heading, up to the next one."""
    lines: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.strip() == heading:
            inside = True
        elif inside and line.startswith("## "):
            break
        elif inside:
            lines.append(line)
    return "\n".join(lines)


def spec_from_task(root: Path, spec_dir: str, body: str) -> Spec | None:
    """The spec a task names in its '## Spec' section, or the task itself."""
    part = section(body, "## Spec")
    top = root.resolve()
    for match in re.finditer(r"[\w./-]+\.md", part):
        text = match.group(0)
        tries = [text]
        if spec_dir in text:
            tries.append(text[text.index(spec_dir):])     # a full link to the file on the code host
        for name in tries:
            path = (top / name.lstrip("/")).resolve()
            if path.is_file() and top in path.parents:
                rel = path.relative_to(top).as_posix()
                return Spec(f"{rel} (linked from the task)", path.read_text(encoding="utf-8"))
    if "this issue is the spec" in part.lower() and SPEC_HEADING in body:
        return Spec("the task itself", body)
    return None


def newest_spec(root: Path, spec_dir: str) -> Spec | None:
    folder = root / spec_dir
    files = [path for path in sorted(folder.glob("*.md")) if path.name != "README.md"]
    if not files:
        return None

    def when(path: Path) -> tuple[int, float]:
        stamp = _git(root, "log", "-1", "--format=%ct", "--", str(path))
        changed = _git(root, "status", "--porcelain", "--", str(path))
        if changed or not stamp:
            return 1, path.stat().st_mtime      # being worked on now: newer than any commit
        return 0, float(stamp)

    best = max(files, key=lambda path: (when(path), path.name))
    rel = best.relative_to(root).as_posix()
    return Spec(f"{rel} (newest in {spec_dir})", best.read_text(encoding="utf-8"))


def find_spec(root: Path, spec_dir: str, given: str | None, task_body: str) -> Spec | None:
    """Three ways, in this order: the path given, the task's link, the newest file."""
    if given:
        path = root / given
        if not path.is_file():
            raise ValidateError(f"spec not found: {given}")
        return Spec(f"{given} (given)", path.read_text(encoding="utf-8"))
    if task_body:
        found = spec_from_task(root, spec_dir, task_body)
        if found:
            return found
    return newest_spec(root, spec_dir)


def change_text(root: Path, base_ref: str) -> tuple[str, str]:
    """The point where the branch left the base, and the diff from there to the files on disk."""
    if base_ref:
        base = _git(root, "merge-base", base_ref, "HEAD")
        if not base:
            raise ValidateError(
                f"cannot find '{base_ref}' in this repository. Run: git fetch origin, "
                "or, in a new repository, push the default branch first (see the install guide)")
    else:
        base = EMPTY_TREE
    done = subprocess.run(["git", "-C", str(root), "diff", base], capture_output=True, text=True,
                          errors="replace", check=False)
    return base, done.stdout


def _save(folder: Path, result: CheckerResult) -> None:
    """`folder` is folder_of(root, name), so its third parent is the root."""
    safe_write(folder.parents[2], folder / f"{result.validator}.json",
               json.dumps(checker_output.to_dict(result), indent=2) + "\n")


def builder(root: Path, environ: Mapping[str, str],
            known: Collection[str]) -> tuple[str, str]:
    """The setup that builds and does the first review, and where that came from.

    FACTORY_SETUP when the shell names one ("shell"), else the setup this machine was last set
    up for ("record", the installer's record), else the default ("default"). Only a setup of
    the list is taken. A record that cannot be read is passed over.
    """
    named = environ.get("FACTORY_SETUP", "").strip()
    if named in known:
        return named, "shell"
    try:
        record = machine_record.load(root)
    except machine_record.RecordError:
        record = None
    recorded = [key for key in record.setups if key in known] if record else []
    return (recorded[-1], "record") if recorded else (setups.DEFAULT, "default")


def first_setup(root: Path, environ: Mapping[str, str], known: Collection[str]) -> str:
    """The setup that does this review: the first reviewer. A label in a report."""
    return builder(root, environ, known)[0]


def checker_vendor(root: Path, config: Mapping[str, str], environ: Mapping[str, str],
                   factory: Path) -> tuple[str, tuple[str, ...]]:
    """The setup named by CHECKER_VENDOR and the checkers it runs, or ("", ()) when it is off.

    Fail closed: a value that is no setup, a setup that cannot review, a builder that was only
    defaulted, or a builder of the same model family raises ValidateError.
    """
    import routing
    try:
        table = routing.load(factory / routing.FILE)
    except routing.RoutingError as error:
        raise ValidateError(str(error)) from error
    setting, kinds = table.checker_vendor
    value = config.get(setting or "CHECKER_VENDOR", "").strip()
    if not value:
        return "", ()
    if not setting:
        raise ValidateError(f"CHECKER_VENDOR is set, but {routing.FILE} has no checker_vendor "
                            "line. Upgrade the factory, or leave the setting empty.")
    shown = value[:40]
    try:
        listed = setups.load(factory)
    except (ValueError, OSError) as error:
        raise ValidateError(str(error)) from error
    if value not in listed:
        raise ValidateError(f"{setting}={shown} is no setup of factory/ai-tools/setups.yaml")
    vendor = listed[value]
    if not vendor.reviews:
        raise ValidateError(f"{setting}={shown} cannot review (reviews: false)")
    other_family(root, environ, listed, value, f"{setting}={shown}", config=config)
    return value, tuple(kind.removesuffix("-check") for kind in kinds)


def other_family(root: Path, environ: Mapping[str, str], listed: Mapping[str, setups.Setup],
                 key: str, named: str, saved: object = None,
                 config: Mapping[str, str] | None = None) -> None:
    """Raise ValidateError unless the setup `key` is of another model family than the builder.

    Fail closed: a FACTORY_SETUP that is no setup, or a builder that is only the default (no
    FACTORY_SETUP, no record of this machine), is refused, since either could be of the same
    family. `named`: how the setup is shown in the message. `saved`: the builder `prepare`
    saved in input.json (`ask` passes it): then the shell and the record are not read again,
    and a saved builder that is missing, defaulted or no setup is refused. `config`: the values
    of .factory/config.env; a `by-model` setup takes its family from OPENCODE_MODEL there, and
    without it is refused.
    """
    import reviewers  # here: reviewers loads drivers, which a plain prepare does not need
    if saved is None:
        shell = environ.get("FACTORY_SETUP", "").strip()
        if shell and shell not in listed:
            raise ValidateError(f"FACTORY_SETUP={shell[:40]} is no setup of "
                                "factory/ai-tools/setups.yaml; set it to the setup you build "
                                "with")
        first_key, source = builder(root, environ, tuple(listed))
    else:
        first_key, source = _saved_builder(saved, listed)
    if source == "default":
        raise ValidateError(f"{named}: the tool you build with is not known; set "
                            "FACTORY_SETUP or run ./install.sh --setup <key>")
    local = reviewers.local_values(root)
    try:
        first = reviewers.seat(listed[first_key], "", local, config)
        second = reviewers.seat(listed[key], reviewers.model_setting(listed[key], ""), local,
                                config)
    except reviewers.Broken as error:
        raise ValidateError(str(error)) from error
    if first.family == second.family:
        raise ValidateError(f"{named} is the same family as the builder ({first_key}); "
                            "choose a setup of another family")


def _saved_builder(saved: object, listed: Mapping[str, setups.Setup]) -> tuple[str, str]:
    """The builder of input.json, or ("", "default") when it is not a usable one."""
    if isinstance(saved, dict):
        key, source = saved.get("setup"), saved.get("source")
        if key in listed and source in ("shell", "record"):
            return str(key), str(source)
    return "", "default"


def known_setups(factory: Path) -> tuple[str, ...]:
    try:
        return tuple(setups.needs(factory))
    except (ValueError, OSError):
        return (setups.DEFAULT,)


@refuses_links
def prepare(root: Path, config: Mapping[str, str], name: str, given_spec: str | None,
            task_body: str, gate: Gate, environ: Mapping[str, str],
            factory: Path = check.GATE) -> int:
    try:
        vendor, asked = checker_vendor(root, config, environ, factory)
    except ValidateError as error:
        print(f"validate: {error}", file=sys.stderr)
        return 2
    folder = folder_of(root, name)
    check_place(root, folder)
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    code, reason = gate(root)
    if code != 0:
        safe_write(root, report_file(root, name),
                   f"# Checker report: {name}\n\nThe gate failed, so no checker ran and no AI "
                   "tokens were spent.\n\nFix the gate first: `make check`.\n")
        events.write_event(root, "validate_result",
                           {"gate": "fail", "spec_found": False, "checkers": {}},
                           events.with_ids(root, environ))
        print("validate: the gate failed. No checker ran. Fix it first: make check",
              file=sys.stderr)
        print(reason, file=sys.stderr)
        return 2
    spec_dir = config.get("SPEC_DIR", "docs/specs")
    try:
        spec = find_spec(root, spec_dir, given_spec, task_body)
        base, change = change_text(root, config.get("BASE_REF", "origin/main"))
    except ValidateError as error:
        print(f"validate: {error}", file=sys.stderr)
        return 2
    if not change.strip():
        print("validate: no change against the base. Nothing to check.", file=sys.stderr)
        return 2
    safe_write(root, folder / "change.diff", change)
    run = list(NAMES)
    if spec is None:
        _save(folder, checker_output.no_spec())
        run.remove("spec")
    else:
        safe_write(root, folder / "spec.md", spec.text)
    write_material(root, folder, config, spec_dir, specs=spec is not None)
    if not (folder / "docs.md").is_file():
        _save(folder, checker_output.no_docs())
        run.remove("docs")
    asked = tuple(checker for checker in asked if checker in run)
    run = [checker for checker in run if checker not in asked]
    rules = config.get("ARCHITECTURE_RULES", "docs/guides/architecture-rules.md")
    built = builder(root, environ, known_setups(factory))
    info = {"task": name, "base": base, "head": _git(root, "rev-parse", "HEAD"),
            "spec": spec.source if spec else None, "rules": rules, "run": run,
            "first_setup": built[0], "builder": {"setup": built[0], "source": built[1]}}
    if asked:
        info["ask"] = {checker: vendor for checker in asked}
    safe_write(root, folder / "input.json", json.dumps(info, indent=2) + "\n")
    print(f"validate: {name}")
    print(f"folder: {folder.relative_to(root).as_posix()}")
    print(f"spec: {spec.source if spec else 'none found'}")
    print(f"rules: {rules}")
    print(f"run: {' '.join(run)}")
    for checker in asked:
        print(f"ask: {checker} by {vendor}")
    new = _git(root, "ls-files", "--others", "--exclude-standard")
    if new:
        print(f"note: {len(new.splitlines())} new file(s) are not tracked by git and are not in "
              "the change. Run git add first if they belong to it.")
    return 0


def write_material(root: Path, folder: Path, config: Mapping[str, str], spec_dir: str,
                   specs: bool = True) -> None:
    """specs.md (every spec file, for the spec checker) and docs.md (the files DOCS_PATHS
    names, for the docs checker), each only when it has a file."""
    import review_input
    if specs and (found := review_input.spec_files(root, spec_dir)):
        safe_write(root, folder / "specs.md", review_input.bundle(found))
    if docs := review_input.docs_files(root, config, spec_dir):
        safe_write(root, folder / "docs.md", review_input.bundle(docs))


def material_of(folder: Path, checker: str) -> str:
    """What a checker's quotes are looked for in: the change, and for the docs checker the
    docs too."""
    text = (folder / "change.diff").read_text(encoding="utf-8", errors="replace")
    docs = folder / "docs.md"
    if checker == "docs" and docs.is_file():
        text += "\n" + docs.read_text(encoding="utf-8", errors="replace")
    return text


@refuses_links
def collect(root: Path, name: str, checker: str, file: Path | None) -> int:
    if checker not in NAMES:
        print(f"validate: '{checker}' is not a checker. Use one of: {', '.join(NAMES)}",
              file=sys.stderr)
        return 2
    folder = folder_of(root, name)
    change = folder / "change.diff"
    if not change.is_file():
        print("validate: nothing prepared. Run: factory/scripts/validate.sh prepare",
              file=sys.stderr)
        return 2
    source = file or folder / f"{checker}.raw.txt"
    if source.is_file():
        text = source.read_text(encoding="utf-8", errors="replace")
    else:
        text = sys.stdin.read()
    result = checker_output.parse(text, checker, material_of(folder, checker))
    _save(folder, result)
    note = f" ({result.problem})" if result.problem else ""
    print(f"collected {checker}: {result.verdict}, {len(result.findings)} finding(s), "
          f"{result.dropped} dropped{note}")
    return 0


@refuses_links
def ask(root: Path, config: Mapping[str, str], name: str, checker: str, setup: str | None,
        environ: Mapping[str, str], factory: Path = check.GATE, start: Start | None = None,
        which: Callable[[str], str | None] = shutil.which) -> int:
    """Hand one checker's question to a setup's read-only reviewer, as make cross-check does.

    The setup is `setup`, else the one of the checker's `ask:` line, else the builder that
    `prepare` saved (issue #435: the builder's own family by default). A checker on an `ask:`
    line (CHECKER_VENDOR) must be answered by another family than the builder. Before it is
    asked, the reviewer's read-only mode is checked; when that fails, the checker is saved as
    unanswered, with the reviewer and the reason. It answers on the tool's
    own default model (a local setup: the coding role); SECOND_REVIEWER_MODEL belongs to the
    second reviewer and is not read. Exit 0: an answer was collected. Exit 1: the checker did
    not run, or gave no usable answer; it is saved as not valid, never as a pass. Exit 2: a
    wrong call.
    """
    # Here: cross_check and reviewers import this file.
    import cross_check
    import reviewers
    import validators
    if checker not in NAMES:
        print(f"validate: '{checker}' is not a checker. Use one of: {', '.join(NAMES)}",
              file=sys.stderr)
        return 2
    folder = folder_of(root, name)
    try:
        info = json.loads((folder / "input.json").read_text(encoding="utf-8"))
        diff = (folder / "change.diff").read_text(encoding="utf-8")
    except (OSError, ValueError):
        print("validate: nothing prepared. Run: factory/scripts/validate.sh prepare",
              file=sys.stderr)
        return 2
    lines = info.get("ask") if isinstance(info.get("ask"), dict) else {}
    try:
        listed = setups.load(factory)
    except (ValueError, OSError) as error:
        print(f"validate: {error}", file=sys.stderr)
        return 2
    vendor = lines.get(checker)
    key = setup or vendor
    default = not key
    if default:
        # A missing or null builder is "missing", and is refused as not known.
        key, source = _saved_builder(info.get("builder") or "missing", listed)
        if source == "default":
            print(f"validate: the tool you build with is not known, so {checker} has no "
                  "reviewer. Set FACTORY_SETUP and run prepare again, or name one: ask "
                  f"{checker} --setup <key>", file=sys.stderr)
            return 2
        if not listed[key].reviews:
            print(f"validate: the builder `{key}` cannot review (reviews: false). Name a setup "
                  f"that can: ask {checker} --setup <key>", file=sys.stderr)
            return 2
    if not isinstance(key, str) or key not in listed:
        print(f"validate: `{str(key)[:40]}` is not a setup of factory/ai-tools/setups.yaml",
              file=sys.stderr)
        return 2
    if vendor:
        try:
            # The family rule of CHECKER_VENDOR. A missing or null builder is "missing": None
            # would make other_family read the shell.
            other_family(root, environ, listed, key, f"`{key}`",
                         info.get("builder") or "missing", config=config)
        except ValidateError as error:
            print(f"validate: {error}", file=sys.stderr)
            return 2

    def not_run(reason: str) -> int:
        _save(folder, checker_output.not_run(checker, reason))
        print(f"validate: {checker} did not run: {reason}", file=sys.stderr)
        return 1

    rules: str | None = None
    if checker == "architecture":
        # As in cross-check, and as the prompt asks of a checker in the session: with an empty
        # ARCHITECTURE_RULES the result is WARN and valid, and no tool is asked (issue #151).
        try:
            rules = read_rules(root, str(info.get("rules") or ""))
        except ValidateError as error:
            return not_run(str(error))
        if rules is None:
            _save(folder, checker_output.no_rules())
            print(f"validate: architecture: {checker_output.NO_RULES} (ARCHITECTURE_RULES is "
                  "empty). Saved as WARN, with no tool asked.")
            return 0

    starter = reviewers.start if start is None else start
    try:
        chosen = cross_check.choose(key, "", config, root, environ, which, starter, factory)
        prompt = {item.name: item for item in
                  validators.load_all(factory / "factory" / "validators")}[checker]
    except cross_check.Stop as stop:
        return not_run(stop.text)
    except validators.PromptError as error:
        return not_run(str(error))
    reason = chosen.reviewer.isolated(starter, environ)
    if reason:
        return not_run(f"unanswered: the reviewer `{key}` ({chosen.reviewer.label}) could not "
                       f"start read-only: {reason}")
    if checker == "architecture" and rules is not None:
        files = {"change.diff": diff, "rules.md": rules}
    else:
        wanted = {"docs": ("docs.md",), "spec": ("spec.md", "specs.md")}.get(checker,
                                                                              ("spec.md",))
        files = {"change.diff": diff, **{part: (folder / part).read_text(encoding="utf-8")
                                         for part in wanted if (folder / part).is_file()}}
    question = cross_check.Question(checker, prompt.level, prompt.body,
                                    cross_check.in_copy(cross_check.MESSAGES[checker]), files)
    print(f"ask: {checker} by `{key}` ({chosen.reviewer.label}); it may take up to "
          f"{chosen.limit:g} seconds.")
    if default:
        print("ask: this is the setup you build with. A setup of another family is a stronger "
              f"reviewer when you have one: ask {checker} --setup <key>")
    raw = folder / f"{checker}.raw.txt"
    raw.unlink(missing_ok=True)
    try:
        with cross_check.clean_copy(root) as copy:
            for _ in range(cross_check.TRIES):
                answer = cross_check.ask(chosen.reviewer, question, starter, environ,
                                         chosen.limit, copy)
                if answer.timed_out:
                    return not_run(f"no answer within {chosen.limit:g} seconds")
                if not answer.text:
                    continue
                safe_write(root, raw, answer.text + "\n")
                if collect(root, name, checker, None) != 0:
                    return not_run("its answer could not be saved")
                if json.loads((folder / f"{checker}.json").read_text(encoding="utf-8"))["valid"]:
                    return 0
    except cross_check.Stop as stop:
        return not_run(stop.text)
    if not raw.is_file():
        return not_run("the tool gave no answer")
    return 1


def load_results(folder: Path) -> list[CheckerResult]:
    results: list[CheckerResult] = []
    for checker in NAMES:
        path = folder / f"{checker}.json"
        try:
            results.append(checker_output.from_dict(json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, ValueError, KeyError, TypeError):
            results.append(checker_output.not_run(checker))
    return results


def counts(result: CheckerResult) -> dict[str, int]:
    return {level: sum(1 for finding in result.findings if finding.severity == level)
            for level in SEVERITIES}


def summary(name: str, results: list[CheckerResult]) -> list[str]:
    """Six lines: one heading and one line per checker."""
    lines = [f"validate {name}: gate pass. Advice only; see .factory/reports/{name}-validate.md"]
    for result in results:
        note = f"  ({result.problem})" if result.problem else ""
        lines.append(f"{result.validator:<12} {result.verdict:<4} "
                     f"{len(result.findings)} finding(s){note}")
    return lines


def report_text(name: str, info: Mapping[str, object], results: list[CheckerResult],
                notes: Sequence[str] = ()) -> str:
    """The report of one reviewer. `notes`: lines for the top, each a paragraph of its own."""
    lines = [f"# Checker report: {name}", "",
             "Advice for the author and the reviewer. It does not block a merge.",
             "A FAIL needs a fix, or an override that a person records.", ""]
    for note in notes:
        lines += [note, ""]
    lines += [f"- Change: from `{str(info.get('base', ''))[:12]}` to the files on disk",
              f"- Spec: {info.get('spec') or 'none found'}", "",
              "| Checker | Verdict | High | Medium | Low | Dropped | Note |",
              "|---|---|---|---|---|---|---|"]
    for result in results:
        count = counts(result)
        lines.append(f"| {result.validator} | {result.verdict} | {count['high']} | "
                     f"{count['medium']} | {count['low']} | {result.dropped} | {result.problem} |")
    for result in results:
        lines += ["", f"## {result.validator}", ""]
        if not result.findings:
            lines.append("No findings.")
        for finding in result.findings:
            place = f"`{finding.file}:{finding.line}` " if finding.file else ""
            lines.append(f"- **{finding.severity}** {place}{finding.issue}")
            lines += [f"      {line}" for line in finding.evidence.splitlines()]
    return "\n".join(lines) + "\n"


def asked_relations(root: Path, info: Mapping[str, object],
                    factory: Path) -> dict[str, str]:
    """Checker -> how its setup stands to the builder (one line of reviewers.relation). Never
    a model name."""
    import reviewers  # here: reviewers imports drivers
    lines = info.get("ask")
    if not isinstance(lines, dict) or not lines:
        return {}
    try:
        listed = setups.load(factory)
    except (ValueError, OSError):
        return {}
    first = reviewers.first_seat(info, root, factory)
    local = reviewers.local_values(root)
    config = reviewers.project_config(root)
    found: dict[str, str] = {}
    for checker, key in lines.items():
        setup = listed.get(key) if isinstance(key, str) else None
        if setup is None or first is None:
            continue
        try:
            second = reviewers.seat(setup, reviewers.model_setting(setup, ""), local, config)
        except reviewers.Broken:
            continue
        found[str(checker)] = reviewers.relation(first, second)
    return found


@refuses_links
def report(root: Path, name: str, environ: Mapping[str, str],
           factory: Path = check.GATE) -> int:
    folder = folder_of(root, name)
    try:
        info = json.loads((folder / "input.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("validate: nothing prepared. Run: factory/scripts/validate.sh prepare",
              file=sys.stderr)
        return 2
    results = load_results(folder)
    # Here and not at the top: second_report imports this file.
    import second_report
    # A second review of the same change (make cross-check) is set beside this one.
    text, lines = second_report.with_first(root, name, info, results)
    safe_write(root, report_file(root, name), text)
    events.write_event(root, "validate_result", {
        "gate": "pass", "spec_found": info.get("spec") is not None,
        "checkers": {result.validator: {"verdict": result.verdict, **counts(result),
                                        "dropped": result.dropped, "valid": result.valid}
                     for result in results},
        **({"asked": asked} if (asked := asked_relations(root, info, factory)) else {})},
        events.with_ids(root, environ))
    for line in lines:
        print(line)
    return 0     # whatever the verdicts are: a checker never blocks


def run_gate(root: Path) -> tuple[int, str]:
    done = subprocess.run([str(HERE / "check.sh"), "--full"], cwd=root, capture_output=True,
                          text=True, errors="replace", check=False)
    return done.returncode, done.stderr.strip()


def task_body(task: str | None, root: Path) -> str:
    """The text of the task, when the task is an issue number and gh is here."""
    number = (task or "").lstrip("#")
    if not number.isdigit() or not shutil.which("gh"):
        return ""
    try:
        done = subprocess.run(["gh", "issue", "view", number, "--json", "body", "--jq", ".body"],
                              cwd=root, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout if done.returncode == 0 else ""


def main(argv: list[str] | None = None, config_file: Path | None = None,
         gate: Gate = run_gate) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=None, help="the repository (default: this one)")
    parser.add_argument("--task", default=None, help="task number or name (default: the branch)")
    commands = parser.add_subparsers(dest="command", required=True)
    first = commands.add_parser("prepare", help="run the gate, find the spec, save the change")
    first.add_argument("--spec", default=None, help="path of the spec file")
    second = commands.add_parser("collect", help="read one checker's answer")
    second.add_argument("checker")
    second.add_argument("--file", default=None, help="file with the answer")
    commands.add_parser("report", help="write the report and the event")
    third = commands.add_parser("ask", help="ask one checker of a setup's read-only reviewer")
    third.add_argument("checker")
    third.add_argument("--setup", default=None,
                       help="the setup key (default: its ask: line, else the builder's setup)")
    args = parser.parse_args(argv)

    root = check.find_root(args.root)
    task = args.task or os.environ.get("FACTORY_TASK_ID")
    name = task_name(task, os.environ, root)
    if args.command == "prepare":
        config = check.read_config(config_file or check.GATE / ".factory" / "config.env")
        return prepare(root, config, name, args.spec, task_body(task, root), gate, os.environ)
    if args.command == "collect":
        return collect(root, name, args.checker, Path(args.file) if args.file else None)
    if args.command == "ask":
        config = check.read_config(config_file or check.GATE / ".factory" / "config.env")
        return ask(root, config, name, args.checker, args.setup, os.environ)
    return report(root, name, os.environ)


if __name__ == "__main__":
    sys.exit(main())
