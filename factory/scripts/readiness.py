"""Score a repository out of 100 and give a reason for every lost point. Advice only.

  readiness.py [--repo <folder>] [--run-tests]

It reads the repository and prints one line per check. It writes no file there and runs no git
command that writes. The one thing that can leave files is the test run (coverage reports,
caches), and that runs only for the repository this script belongs to, or for another
repository when `--run-tests` is given: running its tests runs its code. The test command is
`make test` in the starter, and TEST_CMD of .factory/config.env in a project the installer set
up (PRODUCT_PARTS empty). See docs/guides/readiness.md.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
import time
import tomllib
import urllib.parse
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

import readiness_size
from check import read_config
from child_env import child_env

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
Result = Literal["pass", "fail", "unknown"]
AREAS = ("Setup works", "Tests can be trusted", "Rules are written", "Docs exist", "Safety")
AREA_POINTS = 20
TABLE = (
    ("Setup works", "CI install check green"), ("Setup works", ".env.example exists"),
    ("Setup works", "Lock files exist"),
    ("Tests can be trusted", "Tests exist"), ("Tests can be trusted", "Tests pass"),
    ("Tests can be trusted", "Unit tests within the limit"),
    ("Tests can be trusted", "Changed-line coverage is reported"),
    ("Tests can be trusted", "Coverage has not fallen over ten runs"),
    ("Tests can be trusted", "The gate has parts at this size"),
    ("Tests can be trusted", "Full gate within its time limit"),
    ("Rules are written", "AGENTS.md under its target"), ("Rules are written", "Guides exist"),
    ("Rules are written", "Lint and format settings exist"),
    ("Rules are written", "Map names every top folder"),
    ("Rules are written", "Folder context files are short"),
    ("Docs exist", "Architecture"), ("Docs exist", "Developer guide"),
    ("Docs exist", "User guide"),
    ("Safety", "Secret scan and package audit required"),
    ("Safety", "Control files have an owner"), ("Safety", "Branch protection is on"),
)
# The `name:` of the workflow file .github/workflows/setup-check.yml of this starter.
INSTALL_WORKFLOW_NAME = "setup-check"
OWN = ("REPO", "RUN_TESTS")   # the settings of this script, not for its children
GH_TIMEOUT_SECONDS = 10
TEST_TIMEOUT_SECONDS = 1800
NOT_RAN_CODES = (124, 126, 127)
NOT_RUN = ("not run: pass --run-tests to run the tests of this repository "
           "(that runs its code)")
NO_TEST_COMMAND = ("this repository has no known test command (it needs "
                   "factory/scripts/product_check.py and a Makefile with a test: target, or "
                   "TEST_CMD in .factory/config.env with PRODUCT_PARTS empty).")
EMPTY_TEST_CMD = ("TEST_CMD in .factory/config.env is empty, so there is no test command to run "
                  "(PRODUCT_PARTS is empty, so TEST_CMD is the test command).")
AGENTS_MAX_LINES = 150
DOC_MIN_LINES = 10
TEST_FILES = ("test_*.py", "*_test.py", "*.test.ts", "*.test.tsx", "*.spec.ts", "*.spec.tsx",
              # A project the installer set up may be plain JavaScript or Go.
              "*.test.js", "*.test.jsx", "*.test.mjs", "*.test.cjs", "*.spec.js", "*.spec.jsx",
              "*.spec.mjs", "*.spec.cjs", "*.test.mts", "*.test.cts", "*.spec.mts", "*.spec.cts",
              "test.js", "test.*.js", "*_test.go")
# Settings and set-up files that `test.*.js` or a test folder would match.
NOT_TEST_FILES = ("test.config.*", "test.setup.*", "__init__.py", "conftest.py")
# Any source file in one of these folders is a test (Jest's __tests__/, mocha's test/).
TEST_FOLDERS = {"__tests__", "test", "tests"}
TEST_SOURCE_KINDS = (".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".go")
PYTHON_LOCKS = ("uv.lock", "poetry.lock")
NODE_LOCKS = ("pnpm-lock.yaml", "package-lock.json", "yarn.lock")
GO_LOCKS = ("go.sum", "go.work.sum")
OTHER_LOCKS = ("Cargo.lock", "Gemfile.lock", "composer.lock", "bun.lock", "bun.lockb",
               "npm-shrinkwrap.json")
LINT_FILES = ("ruff.toml", ".ruff.toml", "eslint.config.*", ".eslintrc*", "biome.json",
              "biome.jsonc", ".prettierrc*", ".golangci.yml", ".golangci.yaml", ".golangci.toml",
              ".golangci.json", "golangci.yaml", "golangci.yml", "golangci.toml", "golangci.json")
# Folders that hold the factory's own files or other people's code: no check counts them.
# factory/ is the factory's only at the top: pkg/factory/ is a project folder. The others are
# skipped at any depth, as test discovery always did.
SKIP_FOLDERS = {"node_modules", ".venv", "vendor"}
# The templates in docs/template/ have no `<fill in` marker. A copy that was not written over
# keeps the note on top and one instruction line under each heading. Those lines are the marker.
COPY_NOTE = "Copy this file to"
DOCS = {"Architecture": "docs/architecture.md", "Developer guide": "docs/developer-guide.md",
        "User guide": "docs/user-guide.md"}


@dataclass(frozen=True)
class Check:
    area: str
    name: str
    result: Result
    reason: str


@dataclass(frozen=True)
class Tools:
    """What touches the outside. Tests replace both."""
    gh: Callable[[list[str]], tuple[int, str] | None]
    run_tests: Callable[[Path], tuple[int, float] | None]
    tests_allowed: bool = True


class Unknown(Exception):
    """The check cannot say. The message is the reason."""


# --- the real commands

def run_command(command: list[str], cwd: Path, timeout: float | None = None) -> tuple[int, float]:
    """Run a command as a list of arguments (no shell). Its exit code and its seconds."""
    start = time.perf_counter()
    try:
        done = subprocess.run(command, cwd=cwd, check=False, capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=timeout,
                              env=child_env(OWN, drop_git=True))
        code = done.returncode
    except subprocess.TimeoutExpired:
        code = 124
    except OSError:
        code = 127
    return code, time.perf_counter() - start


def test_command(repo: Path) -> tuple[list[str], str] | str:
    """The command that runs the tests and the name a reason gives it, or why there is none.
    The starter: `make test`. A project the installer set up (no PRODUCT_PARTS): TEST_CMD of
    .factory/config.env, read as the gate reads it and run by /bin/sh as the gate runs it."""
    makefile = repo / "Makefile"
    if (repo / "factory/scripts/product_check.py").is_file() and makefile.is_file():
        try:
            if re.search(r"^test:", makefile.read_text(encoding="utf-8"), re.MULTILINE):
                return ["make", "test"], "make test"
        except (OSError, UnicodeDecodeError):
            pass
    path = repo / ".factory/config.env"
    try:
        config = read_config(path) if path.is_file() else None
    except (OSError, UnicodeDecodeError):
        config = None
    if config is None or config.get("PRODUCT_PARTS", "").split():
        return NO_TEST_COMMAND
    command = config.get("TEST_CMD", "")
    if not command:
        return EMPTY_TEST_CMD
    return ["/bin/sh", "-c", command], "TEST_CMD"


def real_run_tests(repo: Path) -> tuple[int, float] | None:
    """The tests of the repository, by the command `test_command` finds. None without one."""
    known = test_command(repo)
    if isinstance(known, str):
        return None
    return run_command(known[0], repo, TEST_TIMEOUT_SECONDS)


def real_gh(repo: Path) -> Callable[[list[str]], tuple[int, str] | None]:
    """`gh` run in the scored repository, with a timeout. None when it is not installed."""
    def gh(args: list[str]) -> tuple[int, str] | None:
        env = {**child_env(OWN, drop_git=True), "GH_PROMPT_DISABLED": "1",
               "GH_NO_UPDATE_NOTIFIER": "1"}
        try:
            done = subprocess.run(["gh", *args], cwd=repo, check=False, capture_output=True,
                                  text=True, stdin=subprocess.DEVNULL, timeout=GH_TIMEOUT_SECONDS,
                                  env=env)
        except FileNotFoundError:
            return None
        except subprocess.TimeoutExpired:
            return 124, "timed out"
        except OSError:
            return 127, "could not be started"
        return done.returncode, done.stdout + done.stderr
    return gh


def tools_for(repo: Path, run_tests: bool, base: Tools | None = None) -> Tools:
    """The tests of another repository run only when asked: that runs its code."""
    base = base or Tools(gh=real_gh(repo), run_tests=real_run_tests)
    return replace(base, tests_allowed=run_tests or _same_folder(repo, DEFAULT_ROOT))


def _same_folder(one: Path, other: Path) -> bool:
    """One folder, whatever the spelling: on a disk without case (macOS) the typed name and the
    name on disk may differ in case (#385). A folder that cannot be read is not the same."""
    try:
        return one.samefile(other)
    except OSError:
        return False


# --- what a check can ask

@dataclass
class Context:
    repo: Path
    tools: Tools
    _tracked: list[str] | None = None
    _config: dict[str, str] | None | bool = False
    _info: tuple[str, str] | Unknown | None = None
    _tests: tuple[int, float] | None | bool = False
    _texts: dict[str, str | None] = field(default_factory=dict)

    @property
    def tracked(self) -> list[str]:
        if self._tracked is None:
            done = subprocess.run(["git", "--no-optional-locks", "-C", str(self.repo),
                                   "ls-files", "-z"], capture_output=True, check=False,
                                  env=child_env(OWN, drop_git=True))
            self._tracked = sorted(p for p in done.stdout.decode("utf-8", "replace").split("\0")
                                   if p)
        return self._tracked

    @property
    def config(self) -> dict[str, str] | None:
        """The settings of the scored repository, None when it has no settings file."""
        if self._config is False:
            path = self.repo / ".factory/config.env"
            try:
                self._config = read_config(path) if path.is_file() else None
            except (OSError, UnicodeDecodeError):
                self._config = None
        return self._config  # type: ignore[return-value]

    def text(self, rel: str) -> str | None:
        if rel not in self._texts:
            try:
                self._texts[rel] = (self.repo / rel).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                self._texts[rel] = None
        return self._texts[rel]

    def gh(self, args: list[str]) -> tuple[int, str]:
        try:
            answer = self.tools.gh(args)
        except Exception:  # noqa: BLE001 - gh trouble is never a crash
            raise Unknown("gh could not be run.") from None
        if answer is None:
            raise Unknown("gh is not installed, so this cannot be asked.")
        return answer

    def gh_json(self, args: list[str], what: str) -> object:
        code, text = self.gh(args)
        if code != 0:
            raise Unknown(f"gh could not answer ({what}): no rights, no network, or no remote.")
        try:
            return json.loads(text)
        except ValueError:
            raise Unknown(f"gh gave an answer that cannot be read ({what}).") from None

    def remote(self) -> tuple[str, str]:
        """Owner/repository and default branch, from the remote, by gh."""
        if self._info is None:
            try:
                data = self.gh_json(["repo", "view", "--json", "nameWithOwner,defaultBranchRef"],
                                    "the repository")
                if not isinstance(data, dict):
                    raise Unknown("gh gave an answer that cannot be read (the repository).")
                ref = data.get("defaultBranchRef")
                name = data.get("nameWithOwner")
                branch = ref.get("name") if isinstance(ref, dict) else None
                if not (isinstance(name, str) and re.fullmatch(r"[\w.-]+/[\w.-]+", name)
                        and isinstance(branch, str) and branch):
                    raise Unknown("gh did not name the repository and its default branch.")
                self._info = (name, branch)
            except Unknown as error:
                self._info = error
        if isinstance(self._info, Unknown):
            raise self._info
        return self._info

    def tests(self) -> tuple[int, float] | None:
        if self._tests is False:
            self._tests = self.tools.run_tests(self.repo)
        return self._tests  # type: ignore[return-value]


CheckFn = Callable[[Path, Context], tuple[Result, str]]


def need_config(ctx: Context) -> dict[str, str] | tuple[Result, str]:
    if ctx.config is None:
        return "fail", "there is no .factory/config.env in this repository."
    return ctx.config


# --- Setup works

def workflow_file(ctx: Context) -> str:
    folder = ctx.repo / ".github/workflows"
    for path in sorted(folder.glob("*.y*ml")) if folder.is_dir() else []:
        text = ctx.text(f".github/workflows/{path.name}") or ""
        found = re.search(r"^name:\s*[\"']?([^\"'#\n]+?)[\"']?\s*(?:#.*)?$", text, re.MULTILINE)
        if found and found.group(1) == INSTALL_WORKFLOW_NAME:
            return path.name
    raise Unknown(f"no such workflow: no file in .github/workflows is named "
                  f"{INSTALL_WORKFLOW_NAME}.")


def ci_install(repo: Path, ctx: Context) -> tuple[Result, str]:
    workflow = workflow_file(ctx)
    _, branch = ctx.remote()
    runs = ctx.gh_json(["run", "list", "--workflow", workflow, "--branch", branch, "--limit",
                        "1", "--json", "databaseId,status,conclusion"], "the latest run")
    if not isinstance(runs, list) or not runs:
        raise Unknown(f"no {INSTALL_WORKFLOW_NAME} run on {branch} could be found.")
    run = runs[0]
    if not isinstance(run, dict) or run.get("status") != "completed":
        raise Unknown(f"the latest {INSTALL_WORKFLOW_NAME} run on {branch} has not finished.")
    detail = ctx.gh_json(["run", "view", str(run.get("databaseId")), "--json", "jobs"], "the jobs")
    jobs = detail.get("jobs") if isinstance(detail, dict) else None
    if not isinstance(jobs, list):
        raise Unknown("gh gave an answer that cannot be read (the jobs).")
    ran = [j for j in jobs if isinstance(j, dict) and j.get("conclusion") != "skipped"]
    bad = sorted(str(j.get("name")) for j in ran if j.get("conclusion") != "success")
    if bad:
        return "fail", (f"the latest {INSTALL_WORKFLOW_NAME} run on {branch} did not succeed in: "
                        f"{', '.join(bad)}.")
    if run.get("conclusion") != "success" or not ran:
        return "fail", (f"the latest {INSTALL_WORKFLOW_NAME} run on {branch} ended "
                        f"{run.get('conclusion') or 'without a result'}.")
    return "pass", ""


def env_example(repo: Path, ctx: Context) -> tuple[Result, str]:
    if (repo / ".env.example").is_file():
        return "pass", ""
    return "fail", "there is no .env.example that lists the settings a new machine needs."


def has_dependencies(path: str, text: str) -> bool:
    if path.endswith("package.json"):
        data = json.loads(text)
        return any(isinstance(data.get(k), dict) and data[k]
                   for k in ("dependencies", "devDependencies"))
    data = tomllib.loads(text)
    project = data.get("project", {})
    if project.get("dependencies"):
        return True
    groups = data.get("dependency-groups", {})
    return any(isinstance(v, list) and v for v in groups.values())


def own_paths(ctx: Context) -> list[str]:
    """The tracked paths that belong to the project, not to the factory or to vendored code."""
    return [p for p in ctx.tracked
            if not p.startswith("factory/") and not SKIP_FOLDERS & set(p.split("/")[:-1])]


def lock_files(repo: Path, ctx: Context) -> tuple[Result, str]:
    paths = own_paths(ctx)
    tracked = set(paths)
    problems: list[str] = []
    for path in paths:
        base = path.rsplit("/", 1)[-1]
        if base not in ("pyproject.toml", "package.json"):
            continue
        folder = path[: -len(base)]
        locks = PYTHON_LOCKS if base == "pyproject.toml" else NODE_LOCKS
        text = ctx.text(path)
        try:
            if text is None:
                raise ValueError("unreadable")
            needs = has_dependencies(path, text)
        except (ValueError, AttributeError):
            problems.append(f"{path} cannot be read, so its lock file cannot be checked")
            continue
        if needs and not any(folder + lock in tracked for lock in locks):
            problems.append(f"{path} has dependencies but none of {', '.join(locks)} is "
                            f"tracked beside it")
    if problems:
        return "fail", "; ".join(problems) + "."
    known = PYTHON_LOCKS + NODE_LOCKS + GO_LOCKS + OTHER_LOCKS
    if not any(p.rsplit("/", 1)[-1] in known for p in tracked):
        return "fail", ("no lock file is tracked outside factory/ (uv.lock, poetry.lock, "
                        "pnpm-lock.yaml, go.sum, Cargo.lock and so on).")
    return "pass", ""


# --- Tests can be trusted

def is_test_file(path: str) -> bool:
    """A tracked path that is a test, judged by its name or by its folder."""
    folders, name = path.split("/")[:-1], path.rsplit("/", 1)[-1]
    if any(fnmatch.fnmatch(name, pat) for pat in NOT_TEST_FILES):
        return False
    if TEST_FOLDERS & set(folders) and name.lower().endswith(TEST_SOURCE_KINDS):
        return True
    return any(fnmatch.fnmatch(name, pat) for pat in TEST_FILES)


def test_paths(ctx: Context) -> list[str]:
    return [p for p in own_paths(ctx) if is_test_file(p)]


def tests_exist(repo: Path, ctx: Context) -> tuple[Result, str]:
    if test_paths(ctx):
        return "pass", ""
    return "fail", ("no test file is tracked outside factory/ (test_*.py, *.test.ts, "
                    "*.spec.ts, *.test.js, test.js, *_test.go and the like, or a source file in a "
                    "test/, tests/ or __tests__/ folder).")


def test_run(ctx: Context) -> tuple[int, float]:
    """The one run of the tests, or the reason it cannot be had."""
    if not test_paths(ctx):
        raise Failure("no test exists, so there is nothing to run.")
    if not ctx.tools.tests_allowed:
        raise Unknown(NOT_RUN)
    ran = ctx.tests()
    if ran is None:
        known = test_command(ctx.repo)
        raise Unknown(known if isinstance(known, str) else NO_TEST_COMMAND)
    return ran


def command_name(ctx: Context) -> str:
    """How a reason names the test command: `make test`, `TEST_CMD`, or the test run."""
    known = test_command(ctx.repo)
    return "the test run" if isinstance(known, str) else known[1]


class Failure(Exception):
    """The check fails. The message is the reason."""


def finished_run(ctx: Context) -> tuple[int, float]:
    """The run of the tests, if it ran to its end. Both checks that need the run ask here.
    124: our timeout. 126, 127: the command could not be started. A failing test is any other
    code."""
    code, seconds = test_run(ctx)
    if code in NOT_RAN_CODES:
        raise Unknown(f"the test run did not finish (exit code {code}: timed out or "
                      f"{command_name(ctx)} could not be started).")
    return code, seconds


def tests_pass(repo: Path, ctx: Context) -> tuple[Result, str]:
    code, _ = finished_run(ctx)
    if code == 0:
        return "pass", ""
    return "fail", f"{command_name(ctx)} ended with exit code {code}."


def tests_within_limit(repo: Path, ctx: Context) -> tuple[Result, str]:
    if not test_paths(ctx):
        raise Failure("no test exists, so there is nothing to time.")
    if not ctx.tools.tests_allowed:
        raise Unknown(NOT_RUN)
    raw = (ctx.config or {}).get("UNIT_TEST_LIMIT_SECONDS", "")
    try:
        limit = float(raw)
    except ValueError:
        limit = 0.0
    if limit <= 0:
        raise Unknown("no limit is set: UNIT_TEST_LIMIT_SECONDS in .factory/config.env must be "
                      "a number of seconds above 0.")
    code, seconds = finished_run(ctx)
    if code != 0:
        # A run that failed may have stopped early: its time is not the time of the tests.
        raise Unknown(f"the tests failed ({command_name(ctx)} ended with exit code {code}), so "
                      "the run is not timed.")
    if seconds <= limit:
        return "pass", ""
    rounded = -(-int(seconds) // 10) * 10
    return "fail", (f"the tests took about {rounded} seconds, more than the limit of "
                    f"{raw} seconds in .factory/config.env.")


def coverage_reported(repo: Path, ctx: Context) -> tuple[Result, str]:
    config = need_config(ctx)
    if isinstance(config, tuple):
        return config
    steps = config.get("REQUIRED_STEPS", "lint typecheck test secret_scan dep_audit").split()
    if not config.get("PRODUCT_PARTS", "").split():
        return "fail", "PRODUCT_PARTS in .factory/config.env names no part, so no coverage is read."
    if "test" not in steps:
        return "fail", "REQUIRED_STEPS in .factory/config.env does not hold test."
    return "pass", ""


def coverage_history(repo: Path, ctx: Context) -> tuple[Result, str]:
    return "unknown", "no stored runs yet (Phase 4)"


# --- Rules are written

def agents_file(repo: Path, ctx: Context) -> tuple[Result, str]:
    text = ctx.text("AGENTS.md")
    if text is None:
        return "fail", "there is no AGENTS.md at the top, where agents look for the rules."
    lines = text.count("\n") + (0 if text.endswith("\n") or not text else 1)
    if not text.strip():
        return "fail", "AGENTS.md is empty."
    if lines > AGENTS_MAX_LINES:
        return "fail", f"AGENTS.md has {lines} lines; the target is at most {AGENTS_MAX_LINES}."
    return "pass", ""


def guides_exist(repo: Path, ctx: Context) -> tuple[Result, str]:
    for path in ctx.tracked:
        if re.fullmatch(r"docs/guides/[^/]+\.md", path) and (ctx.text(path) or "").strip():
            return "pass", ""
    return "fail", "docs/guides/ holds no .md file with text in it."


def lint_settings(repo: Path, ctx: Context) -> tuple[Result, str]:
    for path in own_paths(ctx):
        base = path.rsplit("/", 1)[-1]
        if any(fnmatch.fnmatch(base, pat) for pat in LINT_FILES):
            return "pass", ""
        if base == "pyproject.toml":
            try:
                if "ruff" in tomllib.loads(ctx.text(path) or "").get("tool", {}):
                    return "pass", ""
            except tomllib.TOMLDecodeError:
                continue
    return "fail", ("no lint or format settings are tracked outside factory/ (ruff.toml, "
                    "[tool.ruff], eslint.config.*, .eslintrc*, biome.json, .prettierrc*, "
                    "golangci settings: .golangci.yml or golangci.yaml and the like).")


# --- Docs exist

def unfilled_lines(template: str) -> list[str]:
    """The lines of a template that a person writes over: every line that is not a heading."""
    return [x.strip() for x in template.splitlines() if x.strip() and not x.startswith("#")]


def quote(line: str, width: int = 50) -> str:
    """A short line whole; a long one cut at a word with a dots sign."""
    if len(line) <= width:
        return line
    cut = line[:width]
    if line[width] != " ":
        cut = cut.rsplit(" ", 1)[0]
    return cut + "…"


def doc_check(name: str) -> CheckFn:
    rel = DOCS[name]

    def check(repo: Path, ctx: Context) -> tuple[Result, str]:
        text = ctx.text(rel)
        if text is None:
            return "fail", f"{rel} does not exist; start it from docs/template/{Path(rel).name}."
        template = ctx.text(f"docs/template/{Path(rel).name}")
        if template is None:
            try:
                template = (DEFAULT_ROOT / "docs/template" / Path(rel).name).read_text(
                    encoding="utf-8")
            except OSError:
                template = ""
        lines = [x.strip() for x in text.splitlines() if x.strip()]
        left = [x for x in unfilled_lines(template) if x in lines]
        if left:
            return "fail", (f"{rel} is not filled in: it still holds the template line "
                            f"'{quote(left[0])}'.")
        if len(lines) <= DOC_MIN_LINES:
            return "fail", (f"{rel} has only {len(lines)} lines that are not empty; it needs "
                            f"more than {DOC_MIN_LINES}.")
        return "pass", ""
    return check


# --- Safety

def required_scans(repo: Path, ctx: Context) -> tuple[Result, str]:
    config = need_config(ctx)
    if isinstance(config, tuple):
        return config
    steps = config.get("REQUIRED_STEPS", "lint typecheck test secret_scan dep_audit").split()
    missing = [s for s in ("secret_scan", "dep_audit") if s not in steps]
    if missing:
        return "fail", ("REQUIRED_STEPS in .factory/config.env does not hold "
                        f"{' or '.join(missing)}.")
    return "pass", ""


def owner_entries(ctx: Context) -> dict[str, list[str]]:
    for where in ("CODEOWNERS", "docs/CODEOWNERS", ".github/CODEOWNERS"):
        text = ctx.text(where)
        if text is None:
            continue
        found: dict[str, list[str]] = {}
        for line in text.splitlines():
            words = line.split("#", 1)[0].split()
            if len(words) >= 2:
                found.setdefault(words[0].strip("/"), words[1:])
        return found
    raise Failure("there is no CODEOWNERS file at the top, in docs/ or in .github/.")


def control_owners(repo: Path, ctx: Context) -> tuple[Result, str]:
    entries = owner_entries(ctx)
    wanted = [("/.github/", ".github")]
    if any(p.startswith("factory/") for p in ctx.tracked) or (repo / "factory").is_dir():
        wanted.append(("/factory/", "factory"))
    if (repo / ".factory/config.env").is_file():
        wanted.append(("/.factory/config.env", ".factory/config.env"))
    missing = [shown for shown, key in wanted if key not in entries]
    if missing:
        return "fail", f"CODEOWNERS has no line with an owner for {', '.join(missing)}."
    return "pass", ""


def branch_protection(repo: Path, ctx: Context) -> tuple[Result, str]:
    name, branch = ctx.remote()
    code, text = ctx.gh(["api", f"repos/{name}/branches/{urllib.parse.quote(branch, safe='/')}"
                                f"/protection"])
    if code == 0:
        return "pass", ""
    if re.search(r"\bHTTP 404\b", text):
        return "fail", f"the branch {branch} is not protected: a person can merge a red change."
    first = one_line(text.strip().splitlines()[0][:120]) if text.strip() else "no answer"
    raise Unknown(f"gh could not say whether the branch is protected ({first}).")


CHECKS: dict[str, CheckFn] = {
    "CI install check green": ci_install, ".env.example exists": env_example,
    "Lock files exist": lock_files, "Tests exist": tests_exist, "Tests pass": tests_pass,
    "Unit tests within the limit": tests_within_limit,
    "Changed-line coverage is reported": coverage_reported,
    "Coverage has not fallen over ten runs": coverage_history,
    "AGENTS.md under its target": agents_file, "Guides exist": guides_exist,
    "Lint and format settings exist": lint_settings,
    "Map names every top folder": readiness_size.map_names_every_folder,
    "Folder context files are short": readiness_size.context_files_short,
    "The gate has parts at this size": readiness_size.gate_has_parts,
    "Full gate within its time limit": readiness_size.gate_time_within_limit,
    **{name: doc_check(name) for name in DOCS},
    "Secret scan and package audit required": required_scans,
    "Control files have an owner": control_owners, "Branch protection is on": branch_protection,
}


def checks(repo: Path, tools: Tools) -> list[Check]:
    """Every check of the table, in order. A check that raises does not stop the others."""
    ctx = Context(repo, tools)
    found: list[Check] = []
    for area, name in TABLE:
        try:
            result, reason = CHECKS[name](repo, ctx)
        except Unknown as error:
            result, reason = "unknown", str(error)
        except Failure as error:
            result, reason = "fail", str(error)
        except Exception as error:  # noqa: BLE001 - one check must not lose the others
            result, reason = "unknown", f"the check itself failed: {type(error).__name__}"
        found.append(Check(area, name, result, reason))
    return found


# --- the score

def area_points(checks_of_area: Sequence[Check]) -> tuple[float, int]:
    known = [c for c in checks_of_area if c.result != "unknown"]
    if not known:
        return 0.0, 0
    return AREA_POINTS * sum(c.result == "pass" for c in known) / len(known), AREA_POINTS


def score(checks: Sequence[Check]) -> tuple[float, int]:
    """Points and "out of". An area's 20 points are shared by its checks that are not unknown."""
    points, total = 0.0, 0
    for area in AREAS:
        got, out_of = area_points([c for c in checks if c.area == area])
        points, total = points + got, total + out_of
    return points, total


def shown(points: float) -> int:
    return int(points + 0.5)


def one_line(text: str) -> str:
    return " ".join(text.split())


def report(checks: Sequence[Check]) -> str:
    by_area: dict[str, list[Check]] = defaultdict(list)
    for check in checks:
        by_area[check.area].append(check)
    lines: list[str] = []
    for area in AREAS:
        if area not in by_area:
            continue
        got, out_of = area_points(by_area[area])
        lines.append(f"{area}: {shown(got)} of {out_of}" if out_of
                     else f"{area}: unknown (nothing could be read)")
        for check in by_area[area]:
            line = f"  {check.result:<7} {check.name}"
            # A pass shows its reason only when it is a share (the gate parts check).
            if check.result != "pass" or check.reason.startswith(("share:", "median:")):
                line += f": {one_line(check.reason)}"
            lines.append(line)
    points, total = score(checks)
    lines.append(f"Readiness: {shown(points)} out of {total}" if total
                 else "Readiness: unknown (nothing could be read)")
    return "\n".join(lines)


# --- the program

def main(argv: Sequence[str] | None = None, tools: Tools | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score a repository. Advice only.")
    parser.add_argument("--repo", default=str(DEFAULT_ROOT), help="the folder to score")
    parser.add_argument("--run-tests", action="store_true",
                        help="also run the tests of another repository (that runs its code)")
    args = parser.parse_args(argv)
    repo = Path(args.repo)
    if not repo.is_dir():
        print(f"readiness: {args.repo} is not a folder.", file=sys.stderr)
        return 2
    try:
        inside = subprocess.run(["git", "--no-optional-locks", "-C", str(repo), "rev-parse",
                                 "--is-inside-work-tree"], capture_output=True, text=True,
                                check=False, env=child_env(OWN, drop_git=True)).stdout.strip()
    except OSError:
        inside = ""
    if inside != "true":
        print(f"readiness: {args.repo} is not a git work tree.", file=sys.stderr)
        return 2
    print(report(checks(repo, tools_for(repo, args.run_tests, tools))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
