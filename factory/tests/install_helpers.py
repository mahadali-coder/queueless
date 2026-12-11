"""Helpers of the installer tests: a sample target repository and one run of the installer."""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import install_repo

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "factory" / "tests" / "fixtures" / "install" / "plain-project"
OWNER = "@example-owner"
GIT_ENV = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.test",
           "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.test"}


QUIET_GIT = ("-c", "maintenance.auto=false", "-c", "gc.auto=0")


def git(folder: Path, *args: str) -> str:
    # Every GIT_* variable is dropped, conftest.py's settings too, so git's background
    # maintenance is switched off here again (#386): a clone right after a commit must not
    # meet objects that are being packed.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    done = subprocess.run(["git", "-C", str(folder), *QUIET_GIT, *args], capture_output=True,
                          text=True, check=True, env={**env, **GIT_ENV})
    return done.stdout


def folds_case(folder: Path) -> bool:
    """True when this disk reads a name in another case as the same file (the default on
    macOS). A test that needs `makefile` beside `Makefile` cannot run there (issue #386)."""
    probe = folder / "CaseProbe"
    probe.write_text("")
    try:
        return (folder / "caseprobe").exists()
    finally:
        probe.unlink()


def plain_project(tmp_path: Path, name: str = "target") -> Path:
    """The fixture as a new git repository with one commit."""
    target = tmp_path / name
    shutil.copytree(FIXTURE, target)
    git(target, "init", "-q", "-b", "main")
    git(target, "add", "-A")
    git(target, "commit", "-q", "-m", "The sample project\n\nStep: P0-S1")
    return target


def install(target: Path, *more: str, tools: str | None = "claude-code",
            owner: str | None = OWNER, starter: Path = ROOT,
            checks: bool = False) -> tuple[int, str, str]:
    """Run the installer in this process. Gives the exit code, the output and the errors.

    Most tests edit the target between runs and run from this starter while it is being
    changed, so the two clean-tree checks are off unless `checks` is True."""
    args = ["--repo", str(target)]
    if not checks:
        args += ["--allow-dirty", "--allow-dirty-starter"]
    if tools is not None:
        args += ["--tool", tools]
    if owner is not None:
        args += ["--owner", owner]
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = install_repo.main([*args, *more], starter=starter)
    return code, out.getvalue(), err.getvalue()


def snapshot(folder: Path) -> dict[str, tuple[bytes, int, int]]:
    """Every file outside .git: its bytes, its modification time and its mode."""
    found = {}
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        if relative.parts[0] == ".git" or not path.is_file() or path.is_symlink():
            continue
        info = path.stat()
        found[relative.as_posix()] = (path.read_bytes(), info.st_mtime_ns, info.st_mode)
    return found


def newer_starter(tmp: Path, version: str, change: Callable[[Path], None],
                  base: Path = ROOT, related: bool = True) -> Path:
    """A copy of this starter's factory layer at `version`, with `change` applied, committed
    as a child of the commit of `base` (a shared clone), so the installer sees it as newer.
    With `related=False` it is a new repository with no shared history. The copy holds what
    the installer reads: the tracked files under factory/ (without its tests and evals),
    .githooks/ and .factory/local.env.example. A version other than this one gets its own
    changelog section."""
    starter = tmp / f"starter-{version}-{len(list(tmp.glob('starter-*')))}"
    if related:
        git(tmp, "clone", "-q", "--shared", "--no-checkout", str(base), str(starter))
    names = git(ROOT, "ls-files", "-z").split("\0")
    for name in names:
        if not name or not (name.startswith(("factory/", ".githooks/"))
                            or name == ".factory/local.env.example"):
            continue
        if name.startswith(("factory/tests/", "factory/evals/")):
            continue
        source = ROOT / name
        if source.is_file() and not source.is_symlink():
            (starter / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, starter / name)
    now = (ROOT / "factory/VERSION").read_text(encoding="utf-8").strip()
    if version != now:
        (starter / "factory/VERSION").write_text(f"{version}\n", encoding="utf-8")
        log = starter / "factory/CHANGELOG.md"
        text = log.read_text(encoding="utf-8")
        head, rest = text.split("## Unreleased\n", 1)
        released = rest[rest.index("\n## "):] if "\n## " in rest else ""
        log.write_text(f"{head}## Unreleased\n\n## {version} - 2026-10-20\n\n"
                       f"- The changes of {version}.\n{released}", encoding="utf-8")
    change(starter)
    if not related:
        git(starter, "init", "-q", "-b", "main")
    git(starter, "add", "-A")
    git(starter, "commit", "-q", "-m", f"starter {version}")
    return starter
