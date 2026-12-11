"""The production kit's files name no project, person, host or model (plan 8d, Task 5).

The rules hold for the starter only: in a project made with `make new-project`, whose
deploy/service.yaml names its own service, the test is skipped, so the project's own handle
or address never turns its gate red.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SERVICE = "deploy/service.yaml"
FOLDERS = ("deploy", "backend/src/app/core", "backend/src/app/api")
FILES = (".github/workflows/watch.yml", "docs/guides/production.md",
         "docs/guides/observability.md", "docs/guides/for-another-project.md")
# The demo project's name, built so that this file does not hold it.
DEMO = re.compile("l" "una", re.I)
# A handle: an @ that does not follow a letter, digit, dot, `+` or `]` (so no e-mail address,
# no image@sha256 and no regular expression of one), then a name. Python decorators are left
# out by the line rule below.
HANDLE = re.compile(r"(?<![\w.@+\]])@(?!<owner>)[A-Za-z0-9][\w-]*")
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
ALLOWED_ADDRESSES = {"127.0.0.1", "0.0.0.0"}
# Model families, as patterns: none may appear in the kit. Only the roles `coding` and `fast`.
MODELS = tuple(re.compile(pattern, re.I) for pattern in (
    r"\bqwen\d", r"\bllama\b", r"\bgemma\d?\b", r"\bmistral\b", r"\bdeepseek\b", r"\bgpt-\w",
    r"\bglm-\d", r"\bclaude-(opus|sonnet|haiku)-\d"))
SKIPPED_FOLDERS = {"node_modules", "__pycache__", ".pytest_cache", ".ruff_cache"}


def service_name(root: Path) -> str | None:
    path = root / SERVICE
    if not path.is_file():
        return None
    found = re.search(r"^service:\s*([^\s#]+)", path.read_text(), re.M)
    return found.group(1) if found else None


def kit_files(root: Path) -> list[Path]:
    files = [root / name for name in FILES if (root / name).is_file()]
    for folder in FOLDERS:
        if (root / folder).is_dir():
            files += [path for path in sorted((root / folder).rglob("*"))
                      if path.is_file() and not SKIPPED_FOLDERS & set(path.parts)
                      and path.name != "coverage.xml"]
    return files


def kit_problems(root: Path) -> list[str] | None:
    """None when the rules are off (a made project); else one line per problem."""
    if service_name(root) != "app":
        return None
    problems = []
    for path in kit_files(root):
        name = path.relative_to(root).as_posix()
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            where = f"{name}:{number}"
            if DEMO.search(line):
                problems.append(f"{where}: names the demo project")
            if not (path.suffix == ".py" and line.lstrip().startswith("@")):
                problems += [f"{where}: a handle {m}" for m in HANDLE.findall(line)]
            problems += [f"{where}: an address {a}" for a in IPV4.findall(line)
                         if a not in ALLOWED_ADDRESSES]
            problems += [f"{where}: a model name" for model in MODELS if model.search(line)]
    return problems


def test_kit_files_name_no_project_or_person():
    problems = kit_problems(ROOT)
    if problems is None:
        pytest.skip("a made project: deploy/service.yaml names its own service")
    assert kit_files(ROOT), "no kit file found"
    assert problems == []


def test_kit_names_skip_in_a_made_project(tmp_path):
    bad = "owner " + "@some" + "one at 192.0.2.7 on " + "Lu" + "na\n"
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "notes.md").write_text(bad)
    (tmp_path / SERVICE).write_text("service: demo-shop\n")
    assert kit_problems(tmp_path) is None
    (tmp_path / SERVICE).write_text("service: app   # new_project writes the name here\n")
    problems = kit_problems(tmp_path)
    assert problems is not None and len(problems) == 3, problems


def test_kit_rules_allow_what_the_kit_needs(tmp_path):
    (tmp_path / "deploy").mkdir()
    (tmp_path / SERVICE).write_text("service: app\nowner: \"@<owner>\"\n")
    (tmp_path / "deploy" / "a.py").write_text(
        "@decorator\ndef f():\n    return 'x@example.test', '127.0.0.1', '0.0.0.0'\n")
    (tmp_path / "deploy" / "b.Dockerfile").write_text("FROM python:3.13-slim@sha256:ab\n")
    assert kit_problems(tmp_path) == []
