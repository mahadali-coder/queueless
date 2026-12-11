"""The material of the spec and docs checkers: the spec files, the docs files, the change.

Shared by /validate, make cross-check and the CI read job (spec_review_read.py). The docs are
the files that DOCS_PATHS names (a file, or a folder: its .md, .rst and .txt files), never a
file under SPEC_DIR.
"""
from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from fnmatch import fnmatch
from pathlib import Path

from spec_format import load_specs

DEFAULT_DOCS = "README.md docs/guides"
DOCS_KINDS = (".md", ".rst", ".txt")
DEPENDENCY_FILES = ("uv.lock", "pyproject.toml", "package.json", "package-lock.json",
                    "pnpm-lock.yaml", "yarn.lock")
_NO_CHANGE = re.compile(r"No spec change:(.*)")


def docs_paths(config: Mapping[str, str]) -> list[str]:
    return (config.get("DOCS_PATHS", "").strip() or DEFAULT_DOCS).split()


def _under(path: str, folder: str) -> bool:
    folder = folder.strip("/")
    return path == folder or path.startswith(folder + "/")


def in_docs(path: str, config: Mapping[str, str], spec_dir: str) -> bool:
    return not _under(path, spec_dir) and any(_under(path, entry) for entry in docs_paths(config))


def _bad(top: Path, path: Path) -> bool:
    """True when path, or a folder between top and it, is a link, or it leaves top."""
    step = top
    for part in path.relative_to(top).parts:
        step = step / part
        if step.is_symlink():
            return True
    return path.resolve() != top and top not in path.resolve().parents


def link_in(root: Path, spec_dir: str, config: Mapping[str, str]) -> str | None:
    """The repo-relative path of the first link, or of a path that leaves the repository,
    among the spec and docs files and their folders. None when there is none."""
    top = root.resolve()
    entries = [(spec_dir, (".md",)), *((entry, DOCS_KINDS) for entry in docs_paths(config))]
    for entry, kinds in entries:
        place = top / entry.strip("/")
        if not place.exists() and not place.is_symlink():
            continue
        if _bad(top, place):
            return entry.strip("/")
        for folder, dirs, files in os.walk(place, followlinks=False):
            read = dirs + [name for name in files if Path(name).suffix in kinds]
            for name in sorted(read):
                path = Path(folder) / name
                if _bad(top, path):
                    return path.relative_to(top).as_posix()
    return None


def docs_files(root: Path, config: Mapping[str, str], spec_dir: str) -> dict[str, str]:
    """Path -> text of each docs file on disk, in a fixed order. A link is never followed."""
    top = root.resolve()
    found: dict[str, str] = {}
    for entry in docs_paths(config):
        place = (top / entry).resolve()
        if not place.exists() or _bad(top, top / entry.strip("/")):
            continue
        files = [place] if place.is_file() else sorted(
            p for p in place.rglob("*") if p.is_file() and p.suffix in DOCS_KINDS)
        for path in files:
            if _bad(top, path):
                continue        # a link is never followed
            name = path.relative_to(top).as_posix()
            if not _under(name, spec_dir) and name not in found:
                found[name] = path.read_text("utf-8", errors="replace")
    return found


def spec_files(root: Path, spec_dir: str) -> dict[str, str]:
    """Path -> text of each spec file. A link is never followed."""
    top = root.resolve()
    return {spec.path: (root / spec.path).read_text("utf-8", errors="replace")
            for spec in load_specs(root, spec_dir) if not _bad(top, top / spec.path)}


def spec_ids_of(root: Path, spec_dir: str) -> dict[str, set[str]]:
    """Path -> the point ids each spec file holds."""
    return {spec.path: {point.id for point in spec.points} for spec in load_specs(root, spec_dir)}


def bundle(files: Mapping[str, str]) -> str:
    """Several files as one text: a `### <path>` line before each."""
    return "".join(f"### {name}\n\n{text.rstrip()}\n\n" for name, text in files.items())


def is_dependency(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return (name in DEPENDENCY_FILES or fnmatch(name, "requirements*.txt")
            or path.startswith(".github/workflows/") or path == ".github/dependabot.yml")


def no_change_reason(text: str) -> str | None:
    """The reason of a `No spec change: <reason>` line, or None when there is no such line
    with a reason."""
    for line in text.replace("\r\n", "\n").split("\n"):
        found = _NO_CHANGE.fullmatch(line.strip())
        if found and found.group(1).strip():
            return found.group(1).strip()
    return None


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          errors="replace", check=True).stdout


def changed_files(root: Path, base: str, head: str) -> list[str]:
    """The files the change touches, from the point where head left base."""
    return [name for name in _git(root, "diff", "--name-only", f"{base}...{head}").splitlines()
            if name]


def diff_of(root: Path, base: str, head: str, paths: Sequence[str]) -> str:
    if not paths:
        return ""
    # The change's .gitattributes cannot hide content (`-diff`) or run a driver.
    return _git(root, "diff", "--text", "--no-ext-diff", "--no-textconv", f"{base}...{head}",
                "--", *paths)
