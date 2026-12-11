"""Checks the parts of the product (backend, frontend, deploy) for one gate step.

The gate calls this at the end of its lint, type check and test commands. The parts to
check are named in PRODUCT_PARTS in .factory/config.env. A named part with a missing file
fails. It is never skipped.
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import shlex
import shutil
import sys
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from xml.etree import ElementTree

import browser_ports
import changelog_check
import check
import file_length
import install_repo
import product_paths

KNOWN_PARTS = ("backend", "frontend", "deploy")
STEPS = ("lint", "typecheck", "test")

Run = Callable[[str, Path], tuple[int, str]]

# Files that must exist before any command of a part runs.
MARKERS = {
    "backend": ("backend/pyproject.toml", "backend/uv.lock", "backend/ruff.toml",
                "backend/pyrightconfig.json"),
    "frontend": ("frontend/package.json", "frontend/pnpm-lock.yaml", "frontend/tsconfig.json",
                 "frontend/tsconfig.check.json", "frontend/eslint.config.mjs"),
    # The production kit. deploy.py is the deployer; the tests' conftest.py says what they are.
    "deploy": ("deploy/deploy.py", "deploy/tests/conftest.py"),
}

# pnpm loads the .pnpmfile.cjs of the folder on every command, `exec` too, and that file comes
# from the change. This setting on the command line stops it, whatever the change's own
# settings files say. Every pnpm command of this script starts with PNPM.
PNPM = "pnpm --config.ignore-pnpmfile=true --dir frontend"
# No package script runs at the install either. With no terminal (a commit hook, an agent),
# pnpm refuses to replace a node_modules that another store made, for example from another
# home folder (issue #44); the last setting says yes to that, so it reinstalls instead.
FRONTEND_INSTALL = (f"{PNPM} install --frozen-lockfile --ignore-scripts --ignore-pnpmfile "
                    "--config.confirm-modules-purge=false")
FRONTEND_COMMANDS = {
    # ESLint is told its settings file. Left to look by itself it takes eslint.config.js
    # first, a file a change could add; the gate brings eslint.config.mjs.
    "lint": f"{PNPM} exec eslint . --config eslint.config.mjs --max-warnings 0",
    # The gate's own settings file: it leaves out what a build of Next.js left in .next/.
    "typecheck": f"{PNPM} exec tsc --noEmit -p tsconfig.check.json",
    "test": f"{PNPM} exec vitest run --coverage",
}
# Only a full check runs the browser test. It starts both servers itself (see
# frontend/playwright.config.ts), on the ports that browser_ports.py chose: run_step puts
# API_PORT and WEB_PORT in front of the last command.
BROWSER_COMMANDS = [f"{PNPM} exec playwright install chromium",
                    f"{PNPM} exec playwright test"]
# After the browser test: the alert route must not pass the frontend's proxy. The built frontend
# is started and every spelling of /api/ops/alerts is tried against a fake backend. It takes the
# same two ports (the browser test's servers are stopped by then), and the script puts back the
# files that `next build` rewrites. `make proxy-check` runs the same script by hand.
PROXY_COMMAND = f"{PNPM} exec node tests/proxy-check.mjs"
# These commands get API_PORT and WEB_PORT in front of them.
PORT_COMMANDS = (BROWSER_COMMANDS[-1], PROXY_COMMAND)

# The coverage reports of the tests (both XML: diff-cover cannot read an XML and an lcov report
# together), and the product files that the rule of changed lines reads.
BACKEND_REPORT = "backend/coverage.xml"
FRONTEND_REPORT = "frontend/coverage/cobertura-coverage.xml"
DEPLOY_REPORT = "deploy/coverage.xml"
REPORTS = {"backend": BACKEND_REPORT, "frontend": FRONTEND_REPORT, "deploy": DEPLOY_REPORT}
# The kit's tests use the standard library and pytest only, so they run with the backend's
# packages (which have pytest-cov). The coverage settings file (`include`, no `source`) makes
# the report name the files from the top of the repository (deploy/deploy.py), as diff-cover
# needs; `--cov=deploy` would name it deploy.py.
DEPLOY_TEST = ("uv run --frozen --project backend pytest deploy/tests -q -p no:cacheprovider "
               f"--cov --cov-config=deploy/.coveragerc --cov-report=xml:{DEPLOY_REPORT}")
COVERAGE_MINIMUM = 80
NOT_RUN = "coverage of changed lines: not run, there is no base to compare to"
CHANGELOG_NOT_RUN = "the changelog rule: not run, there is no base to compare to"
# Issue #333: a changelog file per change is a setting, off on a project. Then the gate says so
# in its own `not run  changelog` line (check.changelog_record), not lint (issue #338).
# `make test` runs with no FACTORY_BASE (only the gate sets it), so the floor is skipped there.
NO_FLOOR = (f"note: the floor of {COVERAGE_MINIMUM} % of changed lines was not checked: "
            "FACTORY_BASE is not set. `make check` checks it; "
            "or run FACTORY_BASE=origin/main make test")
# A changed file with one of these endings, under the product paths (product_paths.py), must
# be in a coverage report.
SOURCE_KINDS = product_paths.SOURCE_KINDS

# `make api-client` runs this script too. The gate runs it with a folder, so it writes there.
API_CLIENT_SCRIPT = "factory/scripts/api_client.sh"
CONTRACT_FILES = (product_paths.API_DESCRIPTION, product_paths.API_CLIENT)


class ProductError(Exception):
    """The settings or the command line ask for something this script does not know."""


def parts(config: Mapping[str, str]) -> tuple[str, ...]:
    """The parts named in PRODUCT_PARTS, in order."""
    names = tuple(config.get("PRODUCT_PARTS", "").split())
    unknown = [name for name in names if name not in KNOWN_PARTS]
    if unknown:
        raise ProductError(f"PRODUCT_PARTS names unknown part(s): {', '.join(unknown)}. "
                           f"Known parts: {' '.join(KNOWN_PARTS)}")
    return names


def commands(part: str, step: str, gate: Path, base: str | None) -> list[str]:
    """The shell commands of one part for one step, each run from the top of the repository.

    `base` is None in a commit check, and "" when the whole history is checked.
    """
    if part == "frontend":
        if step not in FRONTEND_COMMANDS:
            raise ProductError(f"unknown step '{step}'. Known steps: {' '.join(STEPS)}")
        browser = [*BROWSER_COMMANDS, PROXY_COMMAND] if step == "test" and base is not None else []
        return [FRONTEND_INSTALL, FRONTEND_COMMANDS[step], *browser]
    tool = f'uv run --frozen --project "{gate}/factory"'
    if part == "deploy":
        # Lint and type check with the gate's factory tools and settings.
        settings = f'"{gate}/factory/pyproject.toml"'
        if step == "lint":
            return [f"{tool} ruff check --no-cache --config {settings} deploy"]
        if step == "typecheck":
            return [f"{tool} pyright -p {settings} deploy"]
        if step == "test":
            return [DEPLOY_TEST]
        raise ProductError(f"unknown step '{step}'. Known steps: {' '.join(STEPS)}")
    if step == "lint":
        return [f"{tool} ruff check --no-cache --config backend/ruff.toml backend"]
    if step == "typecheck":
        return ["uv sync --frozen --project backend",
                f"{tool} pyright -p backend/pyrightconfig.json "
                "--pythonpath backend/.venv/bin/python"]
    if step == "test":
        # --cov=app (a package, not a folder) keeps the file names in the report as they are
        # from the top of the repository, and lists a file that no test imports.
        return ["uv run --frozen --project backend pytest backend/tests -q --cov=app "
                f"--cov-report=xml:{BACKEND_REPORT}"]
    raise ProductError(f"unknown step '{step}'. Known steps: {' '.join(STEPS)}")


def run_step(step: str, root: Path, config: Mapping[str, str], gate: Path, base: str | None,
             run: Run = check.run_command, environ: Mapping[str, str] | None = None,
             lock_dir: Path | None = None) -> tuple[int, str]:
    """0 and "", or 2 and what failed: the part, the command and its output.

    When the browser test runs, its ports are chosen (and reserved) before any command, and
    the step's text starts with the line that names them.
    """
    named = parts(config)
    if "frontend" not in named or step != "test" or base is None:
        return _run_parts(step, root, config, gate, base, run, None)
    try:
        ports = browser_ports.reserve(os.environ if environ is None else environ,
                                      lock_dir or browser_ports.LOCK_DIR)
    except browser_ports.PortError as error:
        return 2, str(error)
    with ports:
        code, text = _run_parts(step, root, config, gate, base, run, ports)
    return code, "\n".join(line for line in (ports.line(), text) if line)


def _run_parts(step: str, root: Path, config: Mapping[str, str], gate: Path, base: str | None,
               run: Run, ports: browser_ports.Ports | None) -> tuple[int, str]:
    named = parts(config)
    for part in named:
        missing = [name for name in MARKERS.get(part, ()) if not (root / name).is_file()]
        if missing:
            return 2, f"{part}: missing file(s): {', '.join(missing)}"
        for command in commands(part, step, gate, base):
            if ports and command in PORT_COMMANDS:
                command = f"{ports.env()} {command}"
            code, output = run(command, root)
            if code != 0:
                return 2, f"{part}: $ {command}\n{output}\n(exit {code})"
    notes = ""
    if step == "test" and base is not None and named:
        code, notes = coverage_rule(root, gate, base, run, tuple(REPORTS[p] for p in named))
        if code != 0:
            return code, notes
        if {"backend", "frontend"} <= set(named):
            code, text = contract(root, gate, run)
            if code != 0:
                return code, text
    if step == "lint" and named:
        code, notes = file_length.report(root)
        if code != 0:
            return code, notes
        recorded = changelog_check.record_on(config)
        if base:
            # Same pattern as the file length rule: the module comes from the gate.
            if recorded:
                code, text = changelog_check.report(root, base)
                if code != 0:
                    return code, text
            setting = config.get("FACTORY_CHANGELOG_RULE", "")
            if setting == "required":
                try:
                    sources = install_repo.sources(root)
                except install_repo.Refused as error:
                    return 2, f"factory changelog: {error}"
                code, text = changelog_check.factory_report(root, base, setting, sources)
                if code != 0:
                    return code, text
        elif base == "" and recorded:
            notes = "\n".join(part for part in (notes, CHANGELOG_NOT_RUN) if part)
    return 0, notes


def coverage_rule(root: Path, gate: Path, base: str | None, run: Run,
                  reports: tuple[str, ...] = (BACKEND_REPORT, FRONTEND_REPORT),
                  ) -> tuple[int, str]:
    """At least 80% of the changed product lines must be covered by the tests.

    `diff-cover` of the gate compares the coverage reports with the lines that differ from
    `base` (a branch or a commit). A report that is missing fails the rule: a rule with
    nothing to read must never pass. Nothing runs in a commit check (`base` is None) or when
    the whole history is checked (`base` is empty): there is nothing to compare to.
    """
    if base is None:
        return 0, ""
    if base == "":
        return 0, NOT_RUN
    missing = [name for name in reports if not (root / name).is_file()]
    if missing:
        return 2, (f"coverage of changed lines: missing report(s): {', '.join(missing)}. "
                   "The tests did not write them.")
    # A shell runs the command, and each exclusion starts with the path of the top folder:
    # a `'` or a space in that path must stay text.
    include = " ".join(shlex.quote(pattern) for pattern in product_paths.COVER_INCLUDE)
    excluded = product_paths.cover_exclude(str(root.resolve()))
    exclude = " ".join(shlex.quote(pattern) for pattern in excluded)
    command = (f'uv run --frozen --project "{gate}/factory" diff-cover {" ".join(reports)} '
               f"--compare-branch {shlex.quote(base)} --fail-under {COVERAGE_MINIMUM} "
               f"--include {include} --exclude {exclude}")
    code, output = run(command, root)
    if code != 0:
        return 2, f"coverage of changed lines: $ {command}\n{output}\n(exit {code})"
    code, text = left_out(root, base, excluded)
    if code != 0:
        return code, text
    code, text = unknown_files(root, base, reports)
    if code != 0:
        return code, text
    return 0, "\n".join(line for line in output.splitlines()
                        if line.startswith(("Total:", "Missing:", "Coverage:", "No lines")))


def left_out(root: Path, base: str, excluded: tuple[str, ...]) -> tuple[int, str]:
    """0 and "", or 2 and every changed product file that an exclusion given to diff-cover
    would hide. diff-cover matches an exclusion with fnmatch on the base name or on the
    absolute path, as here. The patterns are written not to do this; this is the second guard.
    """
    changed, problem, _ = changelog_check.changed_files(root, base, deleted=False)
    if changed is None:
        return 2, f"coverage of changed lines: {problem}"
    top = root.resolve()
    lines = [f"coverage of changed lines: {name} is changed product code, and an exclusion of "
             "the rule would leave it out."
             for name in changed if product_paths.is_product(name) and any(
                 fnmatch.fnmatch(os.path.basename(name), pattern)
                 or fnmatch.fnmatch(os.path.abspath(top / name), pattern)
                 for pattern in excluded)]
    return (2 if lines else 0), "\n".join(lines)


def unknown_files(root: Path, base: str, reports: tuple[str, ...]) -> tuple[int, str]:
    """0 and "", or 2 and every changed product source file that is in no coverage report.

    diff-cover passes when the reports have never heard of a changed file: it has no line
    to judge. A coverage setting that leaves a file out, or a file outside what the tests
    measure, would so pass without one test. The reports list a file with no code line too
    (an empty `__init__.py`, a file of types only), so such a file does not fail here.
    """
    changed, problem, _ = changelog_check.changed_files(root, base, deleted=False)
    if changed is None:
        return 2, f"coverage of changed lines: {problem}"
    folders = {name.split("/", 1)[0] for name in reports}       # the named parts
    wanted = [name for name in changed
              if product_paths.is_product(name) and name.lower().endswith(SOURCE_KINDS)
              and name.split("/", 1)[0] in folders and (root / name).is_file()]
    if not wanted:
        return 0, ""
    known: set[str] = set()
    for name in reports:
        try:
            classes = ElementTree.parse(root / name).iter("class")
            known.update(found.get("filename", "") for found in classes)
        except (ElementTree.ParseError, OSError):
            return 2, f"coverage of changed lines: the report {name} cannot be read."
    lines = [f"coverage of changed lines: {name} is changed, and no coverage report knows "
             "it. A new file must be reached by the coverage settings."
             for name in wanted if name not in known]
    return (2 if lines else 0), "\n".join(lines)


def contract(root: Path, gate: Path, run: Run) -> tuple[int, str]:
    """Makes the API description and the client types again, and compares them with the files
    of the repository. Writes only into a throwaway folder, which it removes afterwards.

    The script comes from the gate (in CI, the checkout of main), so a change cannot edit it
    to pass. It runs in `root`, so the backend and the generator are those of the change.
    One limit stays: the backend code of the change prints the description itself. So this
    proves that the committed files are what this code makes, and not more.
    """
    folder = Path(tempfile.mkdtemp(prefix="api-contract-"))
    try:
        command = f'sh "{gate / API_CLIENT_SCRIPT}" "{folder}"'
        code, output = run(command, root)
        if code != 0:
            return 2, f"$ {command}\n{output}\n(exit {code})"
        for name in CONTRACT_FILES:
            committed, made = root / name, folder / name
            if (not committed.is_file() or not made.is_file()
                    or committed.read_bytes() != made.read_bytes()):
                return 2, f"The API contract is out of date: {name}. Run: make api-client"
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return 0, ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step")
    parser.add_argument("--root", default=None, help="the repository to check (default: this one)")
    args = parser.parse_args(argv)
    if args.step not in STEPS:
        print(f"unknown step '{args.step}'. Known steps: {' '.join(STEPS)}", file=sys.stderr)
        return 2
    gate = Path(os.environ.get("FACTORY_GATE") or check.GATE)
    config = check.read_config(gate / ".factory" / "config.env")
    try:
        code, text = run_step(args.step, check.find_root(args.root), config, gate,
                              os.environ.get("FACTORY_BASE"))
    except ProductError as error:
        print(error, file=sys.stderr)
        return 2
    for line in text.splitlines():
        # The gate shows the lines of a passing step that start with "warning:".
        not_run = code == 0 and line in (NOT_RUN, CHANGELOG_NOT_RUN)
        print(f"warning: {line}" if not_run else line, file=sys.stderr)
    if args.step == "test" and "FACTORY_BASE" not in os.environ:
        print(NO_FLOOR, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
