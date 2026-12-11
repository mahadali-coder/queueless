"""Places the factory layer into another git repository: `factory/install`.

    factory/install --tool <tools> --repo <path> [--owner @<handle>] [--dry-run]
    factory/install --upgrade --repo <path> [--tool <tools>] [--dry-run]
    more options: --allow-dirty, --allow-dirty-starter, --allow-older
    python factory/scripts/install_repo.py machine-files [--check] [--tool <tool>]

It reads the starter it lives in (only the files git tracks), works out every file the target
should have, compares that list with the target and with `.factory/installed.json`, prints
one line per file, and only then writes: each file through a temporary file and a rename, the
record last. It never commits. Exit 0: done, no conflict. 1: done, with conflicts or hidden
files listed. 2: refused, nothing written.
"""
from __future__ import annotations

import argparse
import importlib
import os
import posixpath
import re
import secrets
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Literal

import context_files
import install_record
import marked_blocks
import stack_guess
from install_record import RECORD, Entry, Record

STARTER = Path(__file__).resolve().parents[2]
BUILT = ("claude-code", "codex", "opencode")
ROADMAP = ("copilot", "cursor")
TEMPLATES = "factory/install-templates"
WORKFLOW = ".github/workflows/factory-check.yml"
NIGHTLY = ".github/workflows/factory-nightly.yml"
SPEC_REVIEW = ".github/workflows/spec-review.yml"
SPEC_DRIFT = ".github/workflows/spec-drift.yml"
AGENTS = "AGENTS.md"
# The record key of the map block in AGENTS.md (plan 7d): a seed, written once, never compared.
MAP_KEY = "AGENTS.md#map"
CONFIG = ".factory/config.env"
LINK = "a link; the installer does not write through links"
INCLUDE = "include factory/factory.mk"
# A line of a makefile that includes factory.mk (`include`, `-include` or `sinclude`).
INCLUDES_FACTORY = re.compile(r"^\s*(?:-|s)?include\s+(?:\S+\s+)*(?:\./)?factory/factory\.mk\s*$",
                              re.MULTILINE)
FACTORY_TARGETS = ("setup", "doctor", "check", "readiness", "progress-check", "ai-tools-local",
                   "changelog-release", "start", "labels", "next")
# Seeds written from a template. One file per change and per step (issue #120): seeded
# folders, each with a README.
ENTRY_SEEDS = {"changelog.d/README.md": "changelog-entries-readme.md",
               "progress/steps/README.md": "steps-readme.md",
               # The project's own secret-scan allowlist (issue #124): the copied
               # factory/gitleaks.toml stays the factory's, so an upgrade never conflicts.
               ".factory/gitleaks.toml": "gitleaks-project.toml"}
STYLE_OF = {"AGENTS.md": "md", "CLAUDE.md": "md", "Makefile": "hash", ".gitignore": "hash",
            "CODEOWNERS": "hash"}

# The copied set (plan 7a, ruling 1): what factory/scripts needs to run, and no more.
COPIED_DIRS = ("factory/scripts/", "factory/validators/", ".githooks/", "factory/taskqueue/",
               "factory/next/", "factory/profiles/")
COPIED_FILES = ("factory/VERSION", "factory/CHANGELOG.md", "factory/factory.mk",
                "factory/pyproject.toml", "factory/uv.lock", "factory/.python-version",
                "factory/tools.yaml", "factory/gitleaks.toml", "factory/osv-scanner.toml",
                "factory/routing.yaml", "factory/ai-tools/setups.yaml",
                "factory/ai-tools/prices.yaml")
CODEOWNERS_PATHS = ("/factory/", "/.github/", "/.githooks/", "/.factory/config.env",
                    "/.factory/installed.json", "/.factory/gitleaks.toml",
                    "/.factory/gitleaks-baseline.json", "/AGENTS.md", "/Makefile", "/GNUmakefile",
                    "/makefile", "/CODEOWNERS")
# Codex: a Codex role's `sandbox_mode` is not applied, so its checkers run outside the session
# (plan 7b, rule F).
CODEX_LACKS = ("no checkers inside the session: run them with validate.sh ask <checker>, "
               "outside Codex; a new read-only Codex session answers, or --setup <key> picks "
               "a setup of another family, which is stronger")

Kind = Literal["copied", "generated", "block", "seed"]
Op = Literal["create", "update", "same", "conflict", "remove", "keep", "seed"]


class Refused(Exception):
    """The run is refused: exit 2, nothing written."""


@dataclass(frozen=True)
class Wanted:
    path: str
    kind: Kind
    content: bytes
    mode: int = 0o644
    style: str | None = None
    # A seed that is already there, made by `make context-files` (plan 7d): taken into the
    # record as it is, so a person who deletes it later does not get it back.
    adopt: bool = False


@dataclass
class Part:
    """What one part (the common part or a tool) wants: whole files, and lines for the
    shared blocks of `.gitignore` and `CODEOWNERS`."""
    files: list[Wanted] = field(default_factory=list)
    ignore: list[str] = field(default_factory=list)
    owners: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Action:
    path: str
    op: Op
    why: str = ""


@dataclass
class Plan:
    actions: list[Action]
    writes: dict[str, bytes]
    modes: dict[str, int]
    removes: list[str]
    record: Record
    notes: list[str]
    already: str = ""     # with --upgrade at the same version: that version
    hidden: list[str] = field(default_factory=list)   # written, but the project's ignore
    #                                                   rules hide them from git

    @property
    def conflicts(self) -> list[Action]:
        return [action for action in self.actions if action.op == "conflict"]

    @property
    def changes(self) -> bool:
        return bool(self.writes or self.removes)


# --- the starter ---------------------------------------------------------------------------------

def _git(folder: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True,
                          check=False, env=env)


def tracked(starter: Path) -> dict[str, int]:
    """Every file git tracks in the starter, with its mode (0o755 or 0o644)."""
    done = _git(starter, "ls-files", "-s", "-z")
    if done.returncode != 0:
        raise Refused(f"cannot list the files of the starter at {starter}")
    files: dict[str, int] = {}
    for item in done.stdout.split("\0"):
        if not item:
            continue
        meta, path = item.split("\t", 1)
        mode = meta.split()[0]
        if mode in ("100755", "100644"):
            files[path] = 0o755 if mode == "100755" else 0o644
    return files


def _read(starter: Path, path: str) -> bytes:
    return (starter / path).read_bytes()


def _copy(starter: Path, files: dict[str, int], paths: list[str]) -> list[Wanted]:
    return [Wanted(path, "copied", _read(starter, path), files[path]) for path in paths]


def _under(files: dict[str, int], folder: str) -> list[str]:
    return sorted(path for path in files if path.startswith(folder))


def version_of(starter: Path) -> str:
    return (starter / "factory" / "VERSION").read_text(encoding="utf-8").strip()


def version_tuple(text: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", text)
    if not match:
        raise Refused(f"'{text}' is not a version of the form <major>.<minor>.<patch>")
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def starter_head(starter: Path) -> str:
    done = _git(starter, "rev-parse", "HEAD")
    if done.returncode != 0:
        raise Refused(f"cannot read the commit of the starter at {starter}")
    return done.stdout.strip()


Order = Literal["same", "newer", "older", "unknown", "none"]


def order_of(starter: Path, recorded: str, head: str) -> Order:
    """Where this starter's commit stands to the one in the record. `newer`: the recorded
    commit is an ancestor of this one. `unknown`: this starter does not have the recorded
    commit, or neither is an ancestor of the other. `none`: the record names no commit."""
    if not recorded:
        return "none"
    if recorded == head:
        return "same"
    if _git(starter, "cat-file", "-e", f"{recorded}^{{commit}}").returncode != 0:
        return "unknown"
    if _git(starter, "merge-base", "--is-ancestor", recorded, head).returncode == 0:
        return "newer"
    if _git(starter, "merge-base", "--is-ancestor", head, recorded).returncode == 0:
        return "older"
    return "unknown"


def _status(folder: Path, *args: str) -> list[str]:
    done = _git(folder, "status", "--porcelain", "-z", *args)
    if done.returncode != 0:
        raise Refused(f"cannot read git status in {folder}")
    return [item[3:] for item in done.stdout.split("\0") if len(item) > 3]


def dirty_starter(starter: Path) -> list[str]:
    """Factory-layer files of the starter that differ from its commit (staged or not)."""
    return _status(starter, "--untracked-files=no", "--", *sorted(sources(starter)))


def dirty_target(target: Path) -> list[str]:
    """Every change git sees in the target: edited, staged, new and not ignored."""
    return _status(target)


def _check_ignore(target: Path, paths: list[str], *more: str) -> list[str]:
    """The fields git check-ignore prints, NUL apart, for the paths the ignore rules hide."""
    done = subprocess.run(["git", "-C", str(target), "check-ignore", "--stdin", "-z", *more],
                          input="\0".join(paths) + "\0", capture_output=True, text=True,
                          check=False, env={key: value for key, value in os.environ.items()
                                            if not key.startswith("GIT_")})
    if done.returncode not in (0, 1):
        raise Refused(f"cannot ask git which files the project ignores: {done.stderr.strip()}")
    return done.stdout.split("\0")[:-1]


def hidden_paths(target: Path, paths: list[str]) -> list[str]:
    """The paths the project's ignore rules hide from git (a tracked file is never hidden)."""
    # A path under a link is a conflict already, and git refuses a path beyond a link.
    paths = [path for path in paths if not linked(target, path)]
    if not paths:
        return []
    return sorted(item for item in _check_ignore(target, paths) if item)


def ignored_folders(target: Path, paths: list[str]) -> dict[str, str]:
    """For each hidden path inside a folder the ignore rules exclude: the topmost such folder.
    Git cannot take back a file inside an excluded folder, so `!/<path>` alone fails there."""
    folders = sorted({"/".join(path.split("/")[:end]) + "/" for path in paths
                      for end in range(1, path.count("/") + 1)})
    if not folders:
        return {}
    # A query that ends in / is a folder to git, whether it exists or not.
    excluded = set(_check_ignore(target, folders))
    found = {}
    for path in paths:
        parts = path.split("/")
        for end in range(1, len(parts)):
            folder = "/".join(parts[:end]) + "/"
            if folder in excluded:
                found[path] = folder
                break
    return found


def ignore_rules(target: Path, paths: list[str]) -> dict[str, tuple[str, str, str]]:
    """For each path: the rule that hides it, as (pattern, ignore file, line number)."""
    fields = _check_ignore(target, paths, "-v") if paths else []
    return {fields[at + 3]: (fields[at + 2], fields[at], fields[at + 1])
            for at in range(0, len(fields) - 3, 4)}


def own_factory_files(target: Path) -> list[str]:
    """Files the project tracks under factory/, when they are not the factory layer (no
    factory/scripts/check.sh among them)."""
    if linked(target, "factory"):
        return []           # the link rule speaks for it: nothing is written through a link
    done = _git(target, "ls-files", "-z", "--", "factory/")
    files = sorted(item for item in done.stdout.split("\0") if item)
    return [] if "factory/scripts/check.sh" in files else files


def sources(starter: Path) -> set[str]:
    """Every starter path a copied or generated file comes from, for every built tool, and
    the installer's templates. A change to one of them is a change of the factory layer."""
    files = tracked(starter)
    found = {path for folder in COPIED_DIRS for path in _under(files, folder)}
    found |= {path for path in COPIED_FILES if path in files}
    for tool in BUILT:
        found |= set(_under(files, f"factory/ai-tools/{tool}/"))
    found |= set(_under(files, "factory/ai-tools/skills/"))     # the factory skill's source
    found |= set(_under(files, f"{TEMPLATES}/"))
    found |= {path for path in (".factory/local.env.example", "factory/ai-tools/claude-code.json",
                                "factory/install") if path in files}
    return found


def _template(starter: Path, name: str) -> str:
    return (starter / TEMPLATES / name).read_text(encoding="utf-8")


def _adapter(starter: Path, folder: str, module: str) -> ModuleType:
    """A generator of the starter that lives in its adapter folder, outside factory/scripts."""
    path = str(starter / "factory" / "ai-tools" / folder)
    if path not in sys.path:
        sys.path.insert(0, path)
    return importlib.import_module(module)


def _cc_generate(starter: Path) -> ModuleType:
    return _adapter(starter, "claude-code", "cc_generate")


def common_part(starter: Path, target: Path, owner: str) -> Part:
    files = tracked(starter)
    paths = [path for folder in COPIED_DIRS for path in _under(files, folder)]
    paths += [path for path in COPIED_FILES if path in files]
    part = Part(_copy(starter, files, paths))
    part.files += [
        Wanted("AGENTS.md", "block", _template(starter, "agents-block.md").encode(), style="md"),
        Wanted("Makefile", "block", b"include factory/factory.mk\n", style="hash"),
        Wanted(WORKFLOW, "generated", _template(starter, "factory-check.yml").encode()),
        Wanted(NIGHTLY, "generated", _template(starter, "factory-nightly.yml").encode()),
        Wanted(SPEC_REVIEW, "generated", _template(starter, "spec-review.yml").encode()),
        Wanted(SPEC_DRIFT, "generated", _template(starter, "spec-drift.yml").encode()),
        Wanted(CONFIG, "seed", stack_guess.config_text(
            stack_guess.guess(target), _template(starter, "config.env")).encode()),
        *(Wanted(path, "seed", _template(starter, name).encode())
          for path, name in ENTRY_SEEDS.items()),
    ]
    part.ignore = _template(starter, "gitignore-block.txt").splitlines()
    part.owners = list(CODEOWNERS_PATHS)
    return part


def claude_code_part(starter: Path) -> Part:
    files = tracked(starter)
    rendered = _cc_generate(starter).render(starter, by="factory/install")
    part = Part(_copy(starter, files, _under(files, "factory/ai-tools/claude-code/")))
    part.files += [Wanted(path, "generated", text.encode()) for path, text in rendered.items()]
    part.files.append(Wanted("CLAUDE.md", "block", b"@AGENTS.md\n", style="md"))
    part.ignore = [".claude/settings.local.json"]
    part.owners = ["/.claude/", "/CLAUDE.md"]
    return part


def codex_part(starter: Path) -> Part:
    files = tracked(starter)
    cx_generate = _adapter(starter, "codex", "cx_generate")
    rendered = cx_generate.render_committed(starter, by="factory/install")
    part = Part(_copy(starter, files, _under(files, "factory/ai-tools/codex/")))
    part.files += [Wanted(path, "generated", text.encode()) for path, text in rendered.items()]
    part.ignore = [".codex/hooks.json"]     # the hook file holds this machine's full path
    part.owners = ["/.agents/", "/.codex/"]
    return part


def opencode_part(starter: Path) -> Part:
    files = tracked(starter)
    cc_generate = _cc_generate(starter)
    paths = _under(files, "factory/ai-tools/opencode/") + [".factory/local.env.example"]
    part = Part(_copy(starter, files, paths))
    # OpenCode reads .claude/skills/ today: the same files the Claude Code part writes.
    part.files.append(Wanted(cc_generate.SKILL, "generated",
                             cc_generate.skill(starter, by="factory/install").encode()))
    part.files += [Wanted(path, "generated", text.encode()) for path, text
                   in cc_generate.factory_skill(starter, by="factory/install").items()]
    # The agent folder on its own line too: in local mode its files name the local models.
    part.ignore = [".opencode/", ".opencode/agents/", "opencode.json", ".factory/local.env"]
    part.owners = ["/.claude/"]
    return part


TOOL_PARTS: dict[str, Callable[[Path], Part]] = {
    "claude-code": claude_code_part, "codex": codex_part, "opencode": opencode_part}


def _unique(lines: list[str]) -> list[str]:
    seen: list[str] = []
    for line in lines:
        if line not in seen:
            seen.append(line)
    return seen


def large_repo_seeds(target: Path, block: str) -> list[Wanted]:
    """The map and the folder files of `context_files.plan` (plan 7d), as seeds. The map's
    content is the whole AGENTS.md text to start from: the target's text plus the map, or,
    with no AGENTS.md, the factory block plus the map, so the map follows the block's end
    line. A link at AGENTS.md, or a folder that is not a repository, gives no seeds."""
    if blocked(target, AGENTS):
        return []
    current = _read_target(target, AGENTS)
    text = (current.decode("utf-8", errors="surrogateescape") if current is not None
            else marked_blocks.with_block("", block, "md"))
    try:
        tracked = context_files.tracked_files(target)
    except context_files.NotARepository:
        return []
    chosen = context_files.chosen_folders(target, tracked)
    changes, _ = context_files.plan(target, text, tracked, chosen)
    found: list[Wanted] = []
    for change in changes:
        data = change.text.encode("utf-8", errors="surrogateescape")
        if change.kind == "map":
            found.append(Wanted(MAP_KEY, "seed", data, style="md"))
        elif _plain_key(target, change.path):
            found.append(Wanted(change.path, "seed", data))
    planned = {change.path for change in changes}
    in_git = set(tracked)
    for folder, _ in chosen[0]:
        path = f"{folder.rstrip('/')}/{AGENTS}"
        # Only a file git tracks: an untracked or ignored one stays the person's own business.
        if (path not in planned and path in in_git and _plain_key(target, path)
                and not blocked(target, path) and (target / path).is_file()):
            found.append(Wanted(path, "seed", b"", adopt=True))
    return found


def _plain_key(target: Path, path: str) -> bool:
    """Whether the path can be a key of the record. A folder name with `#` (such as `c#/`)
    would be read as a block of a file, so such a folder gets no context file here."""
    try:
        install_record.check_key(target, path)
    except install_record.RecordError:
        return False
    return "#" not in path


def wanted(starter: Path, target: Path, tools: tuple[str, ...], owner: str) -> list[Wanted]:
    """Every file, block and seed the target should have, each path once."""
    parts = [common_part(starter, target, owner), *(TOOL_PARTS[tool](starter) for tool in tools)]
    found: dict[str, Wanted] = {}
    for part in parts:
        for item in part.files:
            if item.path in found and found[item.path] != item:
                raise Refused(f"two parts of the factory want {item.path} with different "
                              "content")
            found[item.path] = item
    ignore = _unique([line for part in parts for line in part.ignore])
    found[".gitignore"] = Wanted(".gitignore", "block", "".join(
        f"{line}\n" for line in ignore).encode(), style="hash")
    if owner:
        place = codeowners_file(target)
        owners = _unique([f"/{place}" if line == "/CODEOWNERS" else line
                          for part in parts for line in part.owners])
        width = max(len(path) for path in owners) + 2
        text = "# Control files: a change to any of these needs the owner's approval.\n"
        text += "".join(f"{path.ljust(width)}{owner}\n" for path in owners)
        found[place] = Wanted(place, "block", text.encode(), style="hash")
    for item in large_repo_seeds(target, found[AGENTS].content.decode("utf-8")):
        found.setdefault(item.path, item)
    return [found[path] for path in sorted(found)]


# --- the target ----------------------------------------------------------------------------------

# GitHub reads the first of these that exists, and only that one.
CODEOWNERS_PLACES = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")


def codeowners_file(target: Path) -> str:
    """The CODEOWNERS file GitHub will read: the block goes there, so it is in force."""
    for place in CODEOWNERS_PLACES:
        if (target / place).exists() or (target / place).is_symlink():
            return place
    return "CODEOWNERS"

def parse_tools(text: str) -> tuple[str, ...]:
    names = [name.strip() for name in text.split(",") if name.strip()]
    if not names:
        raise Refused("--tool: name at least one tool: " + ", ".join(BUILT))
    for name in names:
        if name in ROADMAP:
            raise Refused(f"--tool {name}: Roadmap: not built yet. Built: {', '.join(BUILT)}")
        if name not in BUILT:
            raise Refused(f"--tool {name}: not a known tool. Known: {', '.join(BUILT)}; "
                          f"Roadmap: {', '.join(ROADMAP)}")
    return tuple(name for name in BUILT if name in names)


def _same_folder(one: Path, other: Path) -> bool:
    """One folder, whatever the spelling: on a disk without case (macOS) the typed name and the
    name git reports may differ in case (#385). A folder that cannot be read is not the same."""
    try:
        return one.samefile(other)
    except OSError:
        return False


def check_target(starter: Path, repo: str) -> Path:
    target = Path(repo).expanduser()
    if not target.is_dir():
        raise Refused(f"--repo {repo}: no such folder")
    target = target.resolve()
    top = _git(target, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise Refused(f"--repo {repo}: not a git repository")
    if not _same_folder(Path(top.stdout.strip()), target):
        raise Refused(f"--repo {repo}: a folder inside a repository; give its top folder, "
                      f"{top.stdout.strip()}")
    if _same_folder(target, starter):
        raise Refused(f"--repo {repo}: this is the starter itself")
    return target


def linked(target: Path, path: str) -> bool:
    """True when the path, or any folder above it inside the target, is a link."""
    current = target
    for part in Path(path).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def blocked(target: Path, path: str) -> str | None:
    """Why nothing may be written at `path`: a link on the way, a file where a folder is
    wanted, or something there that is not a regular file (a folder, a FIFO). None: free."""
    parts = Path(path).parts
    current = target
    for number, part in enumerate(parts):
        current = current / part
        if current.is_symlink():
            return LINK
        if number < len(parts) - 1 and current.exists() and not current.is_dir():
            return f"{Path(*parts[:number + 1]).as_posix()} is a file, not a folder"
    if current.exists() and not current.is_file():
        return "not a regular file; the installer does not replace it"
    return None


def _blocked_here_or_new(target: Path, path: str) -> str | None:
    why = blocked(target, path)
    if why:
        return why
    why = blocked(target, f"{path}.new")
    if why is None or why == LINK:
        return why
    if why.startswith("not a regular file"):
        return f"{path}.new is not a regular file; the installer does not replace it"
    return why


def _read_target(target: Path, path: str) -> bytes | None:
    full = target / path
    return full.read_bytes() if full.is_file() else None


def _mode(target: Path, path: str, default: int) -> int:
    full = target / path
    return full.stat().st_mode & 0o777 if full.is_file() else default


def _make_reads_first(target: Path) -> str | None:
    """A GNUmakefile or makefile: GNU make reads it before Makefile. The folder's exact names
    are read: on a disk without case (macOS), `makefile` also opens a lone `Makefile` (#386)."""
    try:
        names = set(os.listdir(target))
    except OSError:
        return None
    return next((name for name in ("GNUmakefile", "makefile")
                 if name in names and (target / name).is_file()), None)


def _makefile_clash(text: str) -> str | None:
    """A target that factory.mk defines, in the Makefile outside the factory block. Every
    name before the `:` of a rule line counts; an assignment (`:=`, `::=`, `?=`, `=`) does
    not, nor does a recipe line or a comment."""
    outside = marked_blocks.without_block(text, "hash")
    for line in outside.splitlines():
        if line.startswith("\t") or line.lstrip().startswith("#") or ":" not in line:
            continue
        before, _, after = line.partition(":")
        if "=" in before or after.startswith(("=", ":=", ":")):
            continue
        for name in before.split():
            if name in FACTORY_TARGETS:
                return name
    return None


class _Planner:
    """Decides each wanted path by the table of plan 7a, Task 2. The link check comes first."""

    def __init__(self, target: Path, old: Record | None) -> None:
        self.target = target
        self.old_files = dict(old.files) if old else {}
        # A `.new` the installer wrote stays known only while it is there (never read
        # through a link).
        self.new_files = {path: digest for path, digest in (old.new_files if old else {}).items()
                          if not linked(target, path) and (target / path).is_file()}
        self.files: dict[str, Entry] = {}
        self.actions: list[Action] = []
        self.writes: dict[str, bytes] = {}
        self.modes: dict[str, int] = {}
        self.notes: list[str] = []
        self.removes: list[str] = []
        self.steps: list[str] = []      # more lines for "Next, as a person"

    def act(self, path: str, op: Op, why: str = "") -> None:
        self.actions.append(Action(path, op, why))

    def write(self, path: str, data: bytes, mode: int, op: Op) -> None:
        self.writes[path] = data
        self.modes[path] = mode
        self.act(path, op)

    def keep_old(self, path: str) -> None:
        if path in self.old_files:
            self.files[path] = self.old_files[path]

    def beside(self, path: str, data: bytes, why: str) -> None:
        """A conflict. The new version goes to `<path>.new` when that name is free, holds the
        same, or holds a `.new` the installer wrote; else nothing is written for the path."""
        new = f"{path}.new"
        there = _read_target(self.target, new)
        if (there is not None and there != data
                and self.new_files.get(new) != install_record.sha256(there)):
            self.act(path, "conflict", f"{new} exists and is not ours; move it away")
            return
        if there != data:
            self.writes[new] = data
            self.modes[new] = 0o644
        self.new_files[new] = install_record.sha256(data)
        self.act(path, "conflict", f"{why}; the new version is in {new}")

    def resolved(self, path: str) -> None:
        """The file equals the new version: an old `.new` of ours is named once, then forgotten."""
        new = f"{path}.new"
        if self.new_files.pop(new, None) is not None:
            self.notes.append(f"- {new} is no longer needed: {path} equals it. Delete it")

    def _make_reads(self, first: str) -> None:
        self.act("Makefile", "conflict", f"make reads {first} before Makefile. Add "
                 f"'{INCLUDE}' to {first} yourself")

    def makefile_link(self) -> None:
        """The Makefile is a link (#123; Kubernetes: Makefile -> build/root/Makefile). It is
        never written through: the person adds the include line to the file it leads to, and
        a run that finds the line there has nothing left to do."""
        self.keep_old("Makefile")
        first = _make_reads_first(self.target)
        if first:
            self._make_reads(first)
            return
        real = (self.target / "Makefile").resolve()
        if not (real.is_relative_to(self.target) and real.is_file()):
            self.act("Makefile", "conflict", "a link that does not lead to a file inside the "
                     "repository; the installer does not write through links")
            self.steps.append(f"- add the line '{INCLUDE}' to the file that make reads; until "
                              "then, run the gate with factory/scripts/check.sh")
            return
        # The one read through a link, on purpose: only of a regular file that resolves inside
        # the repository, to see whether the person added the line. Nothing is written there.
        if INCLUDES_FACTORY.search(real.read_bytes().decode("utf-8", errors="surrogateescape")):
            self.act("Makefile", "same")
            return
        name = real.relative_to(self.target).as_posix()
        self.act("Makefile", "conflict", f"a link to {name}; the installer does not write "
                 f"through links. Add the line '{INCLUDE}' to {name} yourself")
        self.steps.append(f"- add the line '{INCLUDE}' to {name} (Makefile is a link to it); "
                          "until then, run the gate with factory/scripts/check.sh")

    def seed(self, item: Wanted, recorded: Entry | None, current: bytes | None) -> None:
        """Written once when missing; never compared, changed or put back."""
        if recorded is not None:
            self.files[item.path] = recorded
            if current is None:
                self.act(item.path, "seed", "kept out (removed by a person)")
            return
        if item.adopt:
            if current is not None:
                self.files[item.path] = Entry("seed", install_record.sha256(current))
            return
        if current is None:
            self.files[item.path] = Entry("seed", install_record.sha256(item.content))
            self.write(item.path, item.content, item.mode, "seed")

    def block(self, item: Wanted, recorded: Entry | None, current: bytes | None,
              start: str | None = None) -> bool:
        """Decides a marked block. `start`: the text to write the block into instead of the
        file's own (the file plus the map, plan 7d). True when the file is written."""
        assert item.style is not None
        text = current.decode("utf-8", errors="surrogateescape") if current is not None else ""
        try:
            block = marked_blocks.block_of(text, item.style)
        except marked_blocks.MarkerError as error:
            raise Refused(f"{item.path}: broken markers of the factory layer, {error}") from None
        new_block = item.content.decode("utf-8")
        entry = Entry("block", install_record.sha256(item.content))
        if block == new_block and start is None:
            self.files[item.path] = entry
            self.resolved(item.path)
            self.act(item.path, "same")
            return False
        if item.path == "Makefile" and block is None:
            first = _make_reads_first(self.target)
            if first:
                self._make_reads(first)
                return False
            clash = _makefile_clash(text)
            if clash:
                self.act("Makefile", "conflict", f"it already has a target '{clash}'. Rename "
                         "it, or include factory/factory.mk yourself")
                return False
        whole = marked_blocks.with_block(text if start is None else start, new_block, item.style)
        whole_bytes = whole.encode("utf-8", errors="surrogateescape")
        if block is None and recorded is not None:
            # A person removed the block, or the whole file, after an install: not put back.
            self.keep_old(item.path)
            self.beside(item.path, whole_bytes, "deleted since the last install" if current is None
                        else "the block of the factory layer was removed")
            return False
        if block is not None and block != new_block and (
                recorded is None or recorded.sha256 != install_record.sha256(block.encode())):
            self.keep_old(item.path)
            self.beside(item.path, whole_bytes, "the block of the factory layer was edited")
            return False
        self.files[item.path] = entry
        self.write(item.path, whole_bytes, _mode(self.target, item.path, 0o644),
                   "create" if current is None else "update")
        return True

    def agents(self, item: Wanted, map_item: Wanted | None) -> None:
        """AGENTS.md in one write: the map (a seed, plan 7d) and then the factory's block. A
        map a person removed is not put back: the record still names it."""
        recorded_map = self.old_files.get(MAP_KEY)
        if recorded_map is not None:
            self.files[MAP_KEY] = recorded_map
        why = _blocked_here_or_new(self.target, item.path)
        if why:
            self.keep_old(item.path)
            self.act(item.path, "conflict", why)
            return
        start = None
        if map_item is not None and recorded_map is not None:
            self.act(MAP_KEY, "seed", "kept out (removed by a person)")
        elif map_item is not None:
            start = map_item.content.decode("utf-8", errors="surrogateescape")
        current = _read_target(self.target, item.path)
        written = self.block(item, self.old_files.get(item.path), current, start)
        if start is not None and written:
            found = context_files.map_text(start) or ""
            self.files[MAP_KEY] = Entry("seed", install_record.sha256(
                found.encode("utf-8", errors="surrogateescape")))
            self.act(MAP_KEY, "seed")
        elif map_item is None and recorded_map is None and current is not None:
            # A map in markers that the installer did not write (make context-files, or merged
            # from a .new): taken into the record, so a later deletion is not undone.
            text = current.decode("utf-8", errors="surrogateescape")
            lines = text.splitlines()
            if context_files.MAP_BEGIN in lines and context_files.MAP_END in lines:
                found = context_files.map_text(text) or ""
                self.files[MAP_KEY] = Entry("seed", install_record.sha256(
                    found.encode("utf-8", errors="surrogateescape")))

    def owned(self, item: Wanted, recorded: Entry | None, current: bytes | None) -> None:
        entry = Entry(item.kind, install_record.sha256(item.content))
        if current == item.content:
            self.files[item.path] = entry
            self.resolved(item.path)
            # Only the executable bits and other-write count. git tracks only the executable
            # bit, and umask 002 gives 664, which stays silent; 666 or 777 is reset. Setuid and
            # setgid are outside the 0o777 mask on purpose.
            if (_mode(self.target, item.path, item.mode) ^ item.mode) & 0o113:
                self.writes[item.path] = item.content
                self.modes[item.path] = item.mode
                self.act(item.path, "update", "mode")
            else:
                self.act(item.path, "same")
            return
        if recorded is None and current is not None:
            self.beside(item.path, item.content, "a file of the project is in the way")
            return
        if recorded is not None and current is None:
            self.keep_old(item.path)
            self.beside(item.path, item.content, "deleted since the last install")
            return
        if recorded is not None and recorded.sha256 != install_record.sha256(current or b""):
            self.keep_old(item.path)
            self.beside(item.path, item.content, "edited since the last install")
            return
        self.files[item.path] = entry
        self.write(item.path, item.content, item.mode, "create" if current is None else "update")

    def drop(self, key: str, entry: Entry) -> None:
        """A path of the record that this version no longer writes. Never through a link."""
        why = blocked(self.target, key)
        if why:
            self.files[key] = entry
            self.act(key, "keep", "a link; the installer does not remove through links"
                     if why == LINK else why)
            return
        new = f"{key}.new"
        if self.new_files.pop(new, None) is not None:
            self.notes.append(f"- {new} is no longer needed: {key} is no longer part of the "
                              "factory. Delete it")
        current = _read_target(self.target, key)
        if current is None:
            return
        if entry.kind == "block":
            style = STYLE_OF.get(Path(key).name, "hash")
            text = current.decode("utf-8", errors="surrogateescape")
            try:
                block = marked_blocks.block_of(text, style)
            except marked_blocks.MarkerError as error:
                raise Refused(f"{key}: broken markers of the factory layer, {error}") from None
            if block is None:
                return
            if install_record.sha256(block.encode()) != entry.sha256:
                self.act(key, "keep", "no longer part of the factory; kept because it was edited")
                return
            rest = marked_blocks.without_block(text, style)
            if rest:
                self.write(key, rest.encode("utf-8", errors="surrogateescape"),
                           _mode(self.target, key, 0o644), "remove")
                self.actions[-1] = Action(key, "remove", "the block of the factory layer")
            else:
                self.removes.append(key)
                self.act(key, "remove", "the block of the factory layer, the only text in the file")
            return
        if install_record.sha256(current) != entry.sha256:
            self.act(key, "keep", "no longer part of the factory; kept because it was edited")
            return
        self.removes.append(key)
        self.act(key, "remove")

    def decide(self, item: Wanted) -> None:
        if item.path == "Makefile" and (self.target / "Makefile").is_symlink():
            self.makefile_link()
            return
        why = _blocked_here_or_new(self.target, item.path)
        if why:
            self.keep_old(item.path)
            self.act(item.path, "conflict", why)
            return
        recorded = self.old_files.get(item.path)
        current = _read_target(self.target, item.path)
        if item.kind == "seed":
            self.seed(item, recorded, current)
        elif item.kind == "block":
            self.block(item, recorded, current)
        else:
            self.owned(item, recorded, current)


def _check_order(old: Record, version: str, order: Order, head: str, upgrade: bool,
                 allow_older: bool) -> None:
    """Refuses a starter that would take the project back, or a plain run that would move it
    forward. The version and the starter commit are both compared: one version number names
    many contents until it is released."""
    have, new = version_tuple(old.version), version_tuple(version)
    back = "; use --allow-older only to go back on purpose (git is the undo)"
    if not allow_older:
        if new < have:
            raise Refused(f"installed {old.version}, this starter is {version}, which is older. "
                          "The installer never goes back" + back)
        if order == "older":
            raise Refused(f"installed from starter commit {old.starter_commit[:12]}; this "
                          f"starter ({head[:12]}) is older. The installer never goes back"
                          + back)
        if order == "unknown":
            raise Refused(f"installed from starter commit {old.starter_commit[:12]}, which this "
                          f"starter ({head[:12]}) does not know or does not come after: a "
                          "shallow clone, or another copy of the starter. Fetch its whole "
                          "history" + back)
    if upgrade:
        return
    if new > have:
        raise Refused(f"installed {old.version}, this starter is {version}: run with --upgrade")
    if order == "newer":
        raise Refused(f"installed from starter commit {old.starter_commit[:12]}; this starter "
                      f"({head[:12]}) is newer: run with --upgrade")
    if order == "none":
        raise Refused(f"{RECORD} names no starter commit (an earlier installer wrote it): run "
                      "with --upgrade once")


def plan(starter: Path, target: Path, tools: tuple[str, ...], owner: str,
         upgrade: bool = False, allow_older: bool = False) -> Plan:
    if linked(target, RECORD):
        raise Refused(f"{RECORD} is a link; the installer does not read through links")
    in_the_way = blocked(target, RECORD)
    if in_the_way:      # refused before anything is written, not found when the record is
        raise Refused(f"{RECORD}: {in_the_way}")
    try:
        old = install_record.load(target)
    except install_record.RecordError as error:
        raise Refused(str(error)) from None
    version = version_of(starter)
    head = starter_head(starter)
    if upgrade and old is None:
        raise Refused("not installed here; run without --upgrade")
    if old is None:
        own = own_factory_files(target)
        if own:
            raise Refused(f"factory/ already holds files of this project ({len(own)}, first: "
                          f"{own[0]}). The factory layer needs that folder: move yours first")
    order: Order = "none"
    if old is not None:
        order = order_of(starter, old.starter_commit, head)
        _check_order(old, version, order, head, upgrade, allow_older)
        tools = tuple(name for name in BUILT if name in (*old.tools, *tools))
        owner = owner or old.owner
    if not tools:
        raise Refused("--tool: name at least one tool: " + ", ".join(BUILT))
    planner = _Planner(target, old)
    items = wanted(starter, target, tools, owner)
    map_item = next((item for item in items if item.path == MAP_KEY), None)
    for item in items:
        if item.path == MAP_KEY:
            continue
        if item.path == AGENTS and item.kind == "block":
            planner.agents(item, map_item)
        else:
            planner.decide(item)
    # A plain run reaches here only at the recorded starter commit (or with --allow-older), so
    # what it drops is what the project itself made unneeded, such as a moved CODEOWNERS block.
    if old is not None:
        paths = {posixpath.normpath(item.path) for item in items}
        for key, entry in sorted(old.files.items()):
            # Seeds are never removed, and a key that names a block of a file belongs to
            # whoever wrote that block (plan 7d's map). Keys are compared in normal form.
            if (posixpath.normpath(key) not in paths and entry.kind != "seed"
                    and "#" not in key):
                planner.drop(key, entry)
            elif entry.kind == "seed" and key not in planner.files:
                # A seed that is not wanted now (its file is there, or a person removed it)
                # stays in the record, so it is never written again.
                planner.files[key] = entry
    record = Record(version, tools, owner, planner.files, planner.new_files, head)
    text = install_record.dump(record)
    writes, actions = planner.writes, planner.actions
    if old is None or install_record.dump(old) != text:
        writes[RECORD] = text.encode()
        planner.modes[RECORD] = 0o644
        actions.append(Action(RECORD, "create" if old is None else "update"))
    notes = planner.notes
    if upgrade and old is not None:
        notes = notes + changes_since(starter, old.version, version)
        if order != "same":
            notes = notes + unreleased(starter)
        notes = notes + new_settings(starter, target)
    # A key such as AGENTS.md#map names a block of a file: the file is what git sees.
    # Files taken in as they are (adopt) were never written, so they are not named.
    hidden = hidden_paths(target, sorted({install_record.file_part(item.path) for item in items
                                          if not item.adopt} | {RECORD}))
    if hidden:
        notes = notes + hidden_notes(target, hidden)
    notes = notes + next_steps(tools, owner, actions, planner.steps)
    result = Plan(actions, writes, planner.modes, planner.removes, record, notes, hidden=hidden)
    result.already = (version if upgrade and old is not None and old.version == version
                      and order == "same" else "")
    return result


def unreleased(starter: Path) -> list[str]:
    """The lines under `## Unreleased` of this starter's changelog: changes not in a version
    yet, which an upgrade between two commits of one version brings too."""
    try:
        text = (starter / "factory" / "CHANGELOG.md").read_text(encoding="utf-8")
    except OSError:
        return []
    _, found, rest = text.partition("## Unreleased\n")
    lines = rest.split("\n## ", 1)[0].strip().splitlines() if found else []
    folder = starter / "factory" / "changelog.d"
    if folder.is_dir():     # one file per change (issue #120), in the order of the file names
        lines += [path.read_text(encoding="utf-8").strip() for path in sorted(folder.iterdir())
                  if path.suffix == ".md" and path.name != "README.md" and path.is_file()]
    if not lines:
        return []
    return ["Not released yet, in this starter (factory/CHANGELOG.md):", "## Unreleased", *lines,
            ""]


def hidden_notes(target: Path, paths: list[str]) -> list[str]:
    """The ignore lines that make each hidden path seen by git again. A rule that names the
    file gets `!/<path>`. A rule that excludes a folder above it cannot be undone by that line,
    so the folder is taken back, everything in it ignored, and the factory's entries taken
    back (lines in .gitignore win over .git/info/exclude and the global ignore file)."""
    folders = ignored_folders(target, paths)
    files = [path for path in paths if path not in folders]
    lines: list[str] = []
    if files:
        lines += ["These files are hidden by the project's ignore rules, so git will not commit "
                  "them.", "Add an exception to .gitignore, outside the factory block, or change "
                  "the rule:", *(f"  !/{path}" for path in files), ""]
    under: dict[str, list[str]] = {}
    for path, folder in folders.items():
        under.setdefault(folder, []).append(path)
    rules = ignore_rules(target, sorted(under))
    for folder, inside in under.items():
        entries = sorted({folder + path[len(folder):].split("/")[0]
                          + ("/" if "/" in path[len(folder):] else "") for path in inside})
        pattern, source, number = rules.get(folder, ("?", "an ignore file", "?"))
        where = ("below that rule (or put the second line in place of the rule)"
                 if source == ".gitignore" else "(they win over the rule in that file)")
        lines += [f"The folder {folder} is ignored as a whole, by the rule `{pattern}` in "
                  f"{source} (line {number}). Git cannot take back a file inside an ignored "
                  "folder, so a line `!/<file>` alone does nothing.",
                  f"Add these lines to .gitignore, outside the factory block, {where}:",
                  f"  !/{folder}", f"  /{folder}*", *(f"  !/{entry}" for entry in entries), ""]
    return lines


def changes_since(starter: Path, installed: str, version: str) -> list[str]:
    """The sections of factory/CHANGELOG.md after the installed version, up to this one."""
    try:
        text = (starter / "factory" / "CHANGELOG.md").read_text(encoding="utf-8")
    except OSError:
        return []
    lines: list[str] = []
    keep = False
    for line in text.splitlines():
        heading = re.match(r"## (\d+\.\d+\.\d+) - ", line)
        if heading or line.startswith("## "):
            number = heading.group(1) if heading else ""
            keep = bool(number) and (version_tuple(installed) < version_tuple(number)
                                     <= version_tuple(version))
        if keep:
            lines.append(line)
    while lines and not lines[-1].strip():
        lines.pop()
    return [f"What changed since {installed} (factory/CHANGELOG.md):", *lines, ""] if lines else []


def _setting_names(text: str) -> set[str]:
    return {line.split("=", 1)[0].strip() for line in text.splitlines()
            if "=" in line and not line.lstrip().startswith("#")}


RECORDS_NOT_SET = (
    "STEP_RECORD and CHANGELOG_RECORD are not set, so they read as off: the progress check "
    "and the changelog rule of the product code no longer run. To keep them, add "
    "STEP_RECORD=on and CHANGELOG_RECORD=on.")


def new_settings(starter: Path, target: Path) -> list[str]:
    """Each setting of this version's template that the project's config.env lacks, with its
    comment. Printed only: the installer never writes into config.env after the seed."""
    config = target / CONFIG
    if linked(target, CONFIG) or not config.is_file():
        return []
    have = _setting_names(config.read_text(encoding="utf-8", errors="replace"))
    lines: list[str] = []
    comment: list[str] = []
    for line in _template(starter, "config.env").splitlines():
        if line.startswith("#"):
            comment.append(line)
            continue
        name = line.split("=", 1)[0].strip() if "=" in line else ""
        if name and name not in have:
            lines += [*comment, line]
        comment = []
    if not lines:
        return []
    # Issue #333: a missing record setting reads as off, so say what stops being checked.
    unset = not {"STEP_RECORD", "CHANGELOG_RECORD"} <= have
    return ["New settings: add them to .factory/config.env yourself", *lines, "",
            *([RECORDS_NOT_SET, ""] if unset else [])]


def next_steps(tools: tuple[str, ...], owner: str, actions: list[Action],
               more: list[str] | None = None) -> list[str]:
    lines = ["Next, as a person:",
             f"- fill in each command in {CONFIG} (the lines '# guess' are only guesses)",
             "- git config core.hooksPath .githooks",
             *(more or []),
             "- make setup",
             "- make doctor"]
    if "codex" in tools:
        lines.append("- make ai-tools-local (for Codex)")
    for tool in tools:
        if tool == "opencode":
            lines.append("- opencode: set OPENCODE_MODEL (frontier) or fill .factory/local.env "
                         "(local), then make ai-tools-local")
        if tool == "codex":
            lines.append(f"- codex has {CODEX_LACKS}")
            if "claude-code" not in tools:
                lines.append("- codex: for a reviewer of another family, run factory/install "
                             "again with --tool codex,claude-code: its reviewer is in the "
                             "claude-code adapter folder")
            lines.append("- codex: optional, a reviewer of another family: install and sign in "
                         "to a second setup (for example ./install.sh --setup claude-code)")
            lines.append("- codex: on its first start here, trust this folder and its hook in "
                         "the Codex TUI; Codex reads .codex/config.toml only in a trusted folder, "
                         "and until you trust the hook, the guard does not run; after make "
                         "ai-tools-local changes it (this release adds the patch guard), trust "
                         "it again in the TUI")
    if not owner:
        lines.append("- no CODEOWNERS block was written: run again with --owner @<handle>")
    if any(action.op == "conflict" for action in actions):
        lines.append("- merge or delete every .new file before you commit")
    lines.append("- review the changes with git status, then commit them yourself")
    return lines


# --- writing -------------------------------------------------------------------------------------

def write_file(target: Path, path: str, data: bytes, mode: int) -> None:
    """Write through a temporary file in the same folder, created exclusively, then rename it
    over the file. The temporary file is removed on any failure, so a temporary name never
    replaces a project file."""
    full = target / path
    why = blocked(target, path)
    if why:      # checked again: something may have changed since the plan
        raise OSError(f"{path}: {why}")
    full.parent.mkdir(parents=True, exist_ok=True)
    temp = full.parent / f".{full.name}.factory-{secrets.token_hex(8)}.tmp"
    handle = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.chmod(temp, mode)
        os.replace(temp, full)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def apply(target: Path, plan: Plan) -> None:
    for path in plan.removes:
        why = blocked(target, path)
        if why:      # checked again: something may have changed since the plan
            raise OSError(f"{path}: {why}")
        (target / path).unlink(missing_ok=True)
    for path, data in plan.writes.items():
        if path != RECORD:
            write_file(target, path, data, plan.modes.get(path, 0o644))
    if RECORD in plan.writes:
        write_file(target, RECORD, plan.writes[RECORD], 0o644)


def show(plan: Plan, dry_run: bool) -> None:
    """One line per file that changes or needs a person, then what a person does next."""
    before = "would " if dry_run else ""
    for action in plan.actions:
        if action.op == "same":
            continue
        why = f": {action.why}" if action.why else ""
        print(f"{before}{action.op} {action.path}{why}")
    for path in plan.hidden:
        print(f"hidden {path}: the project's ignore rules hide it from git")
    if not plan.changes and not plan.conflicts and not plan.hidden:
        print(f"already at {plan.already}" if plan.already else "nothing to change")
        return
    print()
    for line in plan.notes:
        print(line)


# --- machine files -------------------------------------------------------------------------------

GENERATORS = {"codex": "codex/cx_generate.py", "qwen-code": "qwen-code/qc_generate.py",
              "opencode": "opencode/oc_generate.py"}
NO_RECORD_TOOLS = ("codex", "qwen-code", "opencode")
# A tool outside the record (every tool, in the starter) that only runs on local models is
# skipped when there is no local file: OpenCode may be on a frontier model (OPENCODE_MODEL)
# and decides that itself.
LOCAL_ONLY = ("qwen-code",)


def _has_local_file(root: Path) -> bool:
    """Is there a local file to read? A wrong FACTORY_LOCAL_ENV counts as one: the generator
    then says what is wrong with it."""
    import local_models
    try:
        return local_models.path_of(root).is_file()
    except local_models.LocalError:
        return True


def machine_files(root: Path, check: bool, only: str | None = None) -> int:
    """The per-machine files of the tools in the record (never committed), and of every other
    tool whose generator is in the tree (all of them with no record, as the starter always did).
    With `only` (codex, qwen-code, opencode), the files of that one tool, whatever the record
    holds: `make next` writes the files of the person's tool alone (#383)."""
    if only is not None:
        if only not in GENERATORS:
            print(f"machine-files: --tool takes {', '.join(GENERATORS)}, not {only}",
                  file=sys.stderr)
            return 2
        return _generate(root, (only,), (only,), check)
    try:
        record = install_record.load(root)
    except install_record.RecordError as error:
        print(f"machine-files: {error}", file=sys.stderr)
        return 2
    recorded = () if record is None else tuple(record.tools)
    # A project made from the starter (./factory-setup) has a record and the starter's own
    # generators too: those run as well. An installer-made project has none outside its record.
    tools = recorded + tuple(tool for tool in NO_RECORD_TOOLS if tool not in recorded and (
        record is None or (root / "factory" / "ai-tools" / GENERATORS[tool]).is_file()))
    return _generate(root, tools, recorded, check)


def _generate(root: Path, tools: tuple[str, ...], recorded: tuple[str, ...], check: bool) -> int:
    env = {**os.environ, "PYTHONPATH": str(root / "factory" / "scripts")}
    for tool in tools:
        if tool not in GENERATORS:
            continue
        if tool not in recorded and tool in LOCAL_ONLY and not _has_local_file(root):
            print(f"machine-files: {tool} skipped: no .factory/local.env", file=sys.stderr)
            continue
        script = root / "factory" / "ai-tools" / GENERATORS[tool]
        done = subprocess.run([sys.executable, str(script), *(["--check"] if check else [])],
                              cwd=root, env=env, check=False)
        if done.returncode != 0:
            return 2
    return 0


# --- the command ---------------------------------------------------------------------------------

def main(argv: list[str] | None = None, starter: Path = STARTER) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["machine-files"]:
        parser = argparse.ArgumentParser(prog="machine-files")
        parser.add_argument("--check", action="store_true")
        parser.add_argument("--tool", default=None, help="only this tool's files")
        args = parser.parse_args(argv[1:])
        return machine_files(starter, args.check, args.tool)
    parser = argparse.ArgumentParser(prog="factory/install", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tool", default="", help="claude-code, codex, opencode; comma separated")
    parser.add_argument("--repo", required=True, help="the top folder of the target repository")
    parser.add_argument("--owner", default="", help="@<handle> for the CODEOWNERS block")
    parser.add_argument("--dry-run", action="store_true", help="show the changes; write nothing")
    parser.add_argument("--upgrade", action="store_true",
                        help="move an installed project to this starter's version")
    parser.add_argument("--allow-dirty", action="store_true",
                        help="run although the target has uncommitted changes")
    parser.add_argument("--allow-dirty-starter", action="store_true",
                        help="run although the starter's factory layer has uncommitted changes")
    parser.add_argument("--allow-older", action="store_true",
                        help="go back to this starter although it is older than the record")
    args = parser.parse_args(argv)
    try:
        if args.owner and (not args.owner.startswith("@") or len(args.owner.split()) != 1):
            raise Refused("--owner: give one handle, such as @your-name")
        tools = parse_tools(args.tool) if args.tool else ()
        target = check_target(starter, args.repo)
        changed = [] if args.allow_dirty_starter else dirty_starter(starter)
        if changed:
            raise Refused(f"the starter has uncommitted changes in the factory layer "
                          f"({len(changed)}, first: {changed[0]}). The record names the "
                          "starter's commit, and these changes are not in it: commit them, or "
                          "use --allow-dirty-starter")
        changed = [] if args.allow_dirty or args.dry_run else dirty_target(target)
        if changed:
            raise Refused(f"--repo {args.repo} has uncommitted changes ({len(changed)}, first: "
                          f"{changed[0]}). Start from a clean tree on a new branch, so git can "
                          "undo the install; or use --allow-dirty")
        result = plan(starter, target, tools, args.owner, upgrade=args.upgrade,
                      allow_older=args.allow_older)
    except Refused as error:
        print(f"install: {error}", file=sys.stderr)
        print("install: refused; nothing was written", file=sys.stderr)
        return 2
    show(result, args.dry_run)
    if not args.dry_run:
        try:
            apply(target, result)
        except OSError as error:
            print(f"install: stopped while writing: {error}", file=sys.stderr)
            print("install: some of the files above were written, the record was not. Fix the "
                  "cause, then run again: a second run finishes the work", file=sys.stderr)
            return 2
    return 1 if result.conflicts or result.hidden else 0


if __name__ == "__main__":
    sys.exit(main())
