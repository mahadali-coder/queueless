"""Guessed commands for `.factory/config.env`, from the top-level files of a repository.

Only files at the top are read, never a subfolder, so the time does not grow with the
project. A guess is never a setting: it is written as a comment above an empty setting, and
a person writes the command.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

LOCK_FILES = ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "uv.lock", "poetry.lock",
              "Pipfile.lock", "requirements.txt", "go.mod", "Cargo.lock")
SCRIPT_SETTINGS = (("lint", "LINT_CMD"), ("typecheck", "TYPECHECK_CMD"), ("test", "TEST_CMD"))


@dataclass(frozen=True)
class Guess:
    setting: str
    command: str
    because: str


def _top_file(target: Path, name: str) -> bool:
    path = target / name
    return path.is_file() and not path.is_symlink()


def _package_scripts(target: Path) -> dict[str, object]:
    try:
        data = json.loads((target / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    scripts = data.get("scripts") if isinstance(data, dict) else None
    return scripts if isinstance(scripts, dict) else {}


def guess(target: Path) -> list[Guess]:
    found: list[Guess] = []
    if _top_file(target, "package.json"):
        runner = ("pnpm" if _top_file(target, "pnpm-lock.yaml")
                  else "yarn" if _top_file(target, "yarn.lock") else "npm")
        scripts = _package_scripts(target)
        for script, setting in SCRIPT_SETTINGS:
            if script in scripts:
                found.append(Guess(setting, f"{runner} run {script}",
                                   f"package.json has a {script} script"))
    if _top_file(target, "pyproject.toml"):
        for setting, command in (("LINT_CMD", "ruff check ."), ("TYPECHECK_CMD", "pyright"),
                                 ("TEST_CMD", "pytest")):
            found.append(Guess(setting, command, "pyproject.toml"))
    if _top_file(target, "go.mod"):
        for setting, command in (("LINT_CMD", "go vet ./..."), ("TYPECHECK_CMD", "go build ./..."),
                                 ("TEST_CMD", "go test ./...")):
            found.append(Guess(setting, command, "go.mod"))
    if _top_file(target, "Cargo.toml"):
        for setting, command in (("LINT_CMD", "cargo clippy -- -D warnings"),
                                 ("TYPECHECK_CMD", "cargo check"), ("TEST_CMD", "cargo test")):
            found.append(Guess(setting, command, "Cargo.toml"))
    locks = [name for name in LOCK_FILES if _top_file(target, name)]
    if locks:
        flags = " ".join(f"--lockfile {name}" for name in locks)
        found.append(Guess("DEP_AUDIT_CMD", f"osv-scanner scan source {flags}",
                           "lock files: " + ", ".join(locks)))
    return found


def config_text(guesses: list[Guess], template: str) -> str:
    """The template with each guess as a comment above its empty setting."""
    out: list[str] = []
    for line in template.splitlines(keepends=True):
        name, sep, value = line.rstrip("\n").partition("=")
        if sep and not name.startswith("#") and not value:
            for item in guesses:
                if item.setting == name:
                    out.append(f"# guess ({item.because}): {item.setting}={item.command}\n")
        out.append(line)
    return "".join(out)
