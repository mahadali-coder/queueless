"""The gate's two spec steps, behind the SPEC_RULES setting (issue #347).

spec_ids: every acceptance point of the spec files is tied to a test (spec_ids.py).
spec_change: a product file changed and no spec file did. Only a warning, never a failure.
spec_match: the spec files equal the approved spec comment of the task file.
All three read only files and the git change list, so the gate runs them before any code of the
change runs. With SPEC_RULES not `on` both are `not_run`.
"""
from __future__ import annotations

import re
import subprocess
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

import product_paths
import spec_comment
import spec_ids
from spec_format import load_specs

OFF_WHY = "SPEC_RULES is off: run make specs-init"
DEFAULT_DIR = "docs/specs"


def rules_on(config: Mapping[str, str]) -> bool:
    return config.get("SPEC_RULES", "").strip() == "on"


def spec_dir(config: Mapping[str, str]) -> str:
    return config.get("SPEC_DIR", "").strip() or DEFAULT_DIR


def _result(step: str, result: str, detail: str, start: float, why: str = ""):
    from check import StepResult  # check.py imports this module: import it late
    return StepResult(step, result, detail, int((time.monotonic() - start) * 1000), why=why)


def _off(step: str, start: float):
    return _result(step, "not_run", "", start, why=OFF_WHY)


def ids_step(root: Path, config: Mapping[str, str]):
    start = time.monotonic()
    if not rules_on(config):
        return _off("spec_ids", start)
    found = spec_ids.problems(load_specs(root, spec_dir(config)),
                              spec_ids.test_tags(root, spec_ids.tracked_outside_factory(root)))
    if found:
        return _result("spec_ids", "fail", "\n".join(found), start)
    return _result("spec_ids", "pass", "", start)


def change_step(changed: Sequence[str], config: Mapping[str, str]):
    start = time.monotonic()
    if not rules_on(config):
        return _off("spec_change", start)
    folder = spec_dir(config).rstrip("/") + "/"
    product = [name for name in changed if product_paths.is_product(name)]
    if product and not any(name.startswith(folder) for name in changed):
        return _result("spec_change", "pass",
                       f"warning: spec_change: {product[0]} changed and nothing under "
                       f"{folder} did. If the behaviour changed, say so in the spec "
                       "(make specs-init explains).", start)
    return _result("spec_change", "pass", "", start)


_APPROVED = re.compile(r"## Approved spec comment \S+ \(.*\)")


def task_file_for(root: Path) -> Path | None:
    """`.factory/next/issue-<n>.md`, n being the number at the start of the branch name."""
    try:
        branch = subprocess.run(["git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD"],
                                capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    number = re.match(r"(\d+)-", branch)
    return root / ".factory" / "next" / f"issue-{number.group(1)}.md" if number else None


def approved_comment(task_file: Path) -> str | None:
    """The body of the block `Approved spec comment <id>` (next_task._block). None when the
    task file has no such block; CommentError when the block is there but cannot be read."""
    broken = spec_comment.CommentError("the task file's approved spec block is broken "
                                       "(no ```text fence, or the fence is never closed)")
    lines = task_file.read_text("utf-8").splitlines()
    for i, line in enumerate(lines):
        if _APPROVED.fullmatch(line):
            fence = lines[i + 2] if i + 2 < len(lines) else ""
            if not re.fullmatch(r"`{3,}text", fence):
                raise broken
            closing = fence[:-4]
            body = []
            for text in lines[i + 3:]:
                if text == closing:
                    return "\n".join(body) + "\n"
                body.append(text)
            raise broken
    return None


def _git_show(root: Path, base: str, name: str) -> str | None:
    done = subprocess.run(["git", "-C", str(root), "show", f"{base}:{name}"],
                          capture_output=True, text=True, check=False)
    return done.stdout if done.returncode == 0 else None


def match_step(root: Path, config: Mapping[str, str], task_file: Path | None, base: str = ""):
    start = time.monotonic()
    if not rules_on(config):
        return _off("spec_match", start)
    if task_file is None or not task_file.is_file():
        return _result("spec_match", "not_run", "", start, why="no task file for this branch")
    if not base:
        return _result("spec_match", "not_run", "", start,
                       why="no base to compare the spec files with")
    try:
        body = approved_comment(task_file)
    except spec_comment.CommentError as error:
        return _result("spec_match", "fail", str(error), start)
    if body is None:
        return _result("spec_match", "not_run", "", start,
                       why="no approved spec comment in the task file")
    try:
        changes = spec_comment.parse_comment(body)
    except spec_comment.CommentError as error:
        return _result("spec_match", "fail", str(error), start)
    head = {f.path: (root / f.path).read_text("utf-8") for f in load_specs(root, spec_dir(config))}
    for change in changes.files:
        if (root / change.path).is_file():
            head[change.path] = (root / change.path).read_text("utf-8")
    base_texts = {}
    tree = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "--name-only", base, "--",
                           spec_dir(config)], capture_output=True, text=True, check=False)
    names = {n for n in tree.stdout.splitlines()
             if n.endswith(".md") and Path(n).name != "README.md"}
    for name in names | set(head):
        text = _git_show(root, base, name)
        if text is not None:
            base_texts[name] = text
    found = spec_comment.mismatches(changes, base_texts, head)
    if found:
        return _result("spec_match", "fail", "\n".join(found), start)
    return _result("spec_match", "pass", "", start)
