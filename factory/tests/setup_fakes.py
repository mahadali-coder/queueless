"""Stand-ins for the tests of `factory-setup`: scripted answers, a fake command runner, and a
small starter repository (the builders `test_new_project.py` used first)."""
from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from setup import models_step

THIS = Path(__file__).resolve().parents[2]
# The files the Models stage reads (#365): the profiles, the setups and the tools list.
MODELS_FILES = ("factory/profiles/frontier.env", "factory/profiles/hybrid.env",
                "factory/profiles/local.env", "factory/ai-tools/setups.yaml", "factory/tools.yaml")
# The Models stage's answers in a frontier run: the mode, the harness and the review in CI
# (#371). The sign-in is checked, not asked (#404): FakeRun answers the tools' status commands.
MODELS = [0, 0, 0]
# The AI tools' own sign-in checks (#404): signed in, unless a test answers them.
SIGN_IN_CHECKS = (["claude", "auth", "status"], ["codex", "login", "status"])


def installed(program: str) -> str | None:
    """Every harness counts as installed: no test looks a tool up on PATH."""
    return f"/usr/bin/{program}"


def harness_installed(monkeypatch) -> None:
    """The Models stage's PATH lookup answered by `installed`. conftest.py applies it to every
    test_setup*.py test; a test that wants a missing harness sets models_step.which again."""
    monkeypatch.setattr(models_step, "which", installed)

REGISTRY = "backend/src/app/modules/registry.py"
PLACES = ("backend/src/app/modules/sample", "backend/tests/modules/sample",
          "frontend/app/(sample)", "frontend/components/sample", "frontend/tests/modules/sample",
          "frontend/tests/e2e/sample.spec.ts")


def write(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                           *args], capture_output=True, text=True, check=True)
    return done.stdout


MANIFEST = """# the example
name: sample
paths:
  - backend/src/app/modules/sample
  - backend/tests/modules/sample
  - frontend/app/(sample)
  - frontend/components/sample
  - frontend/tests/modules/sample
  - frontend/tests/e2e/sample.spec.ts
registry:
  file: backend/src/app/modules/registry.py
  lines:
    - "from app.modules.sample import routes as sample"
    - "        sample.router,"
backend_dependency_group: sample
frontend_packages: [lib-for-it]
settings: [SAMPLE_SETTING]
"""
REGISTRY_TEXT = '''"""The modules the app serves."""

from fastapi import APIRouter

# A module is one import line here and one line in the list below.
from app.modules.sample import routes as sample


def routers() -> list[APIRouter]:
    return [
        sample.router,
    ]
'''
PYPROJECT = '''[project]
name = "backend"
version = "0.0.0"

[dependency-groups]
dev = ["pytest"]
sample = [
    "one",
    "two[extra]",
]

[tool.uv]
package = false
'''
PACKAGE = '''{
  "name": "frontend",
  "private": true,
  "dependencies": {
    "next": "1",
    "lib-for-it": "2"
  }
}
'''
CHANGELOG = """# Changelog

One line per change under `Unreleased`.

## Unreleased

- The first line.
- The second line.
"""


def make_project(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    write(root / REGISTRY, REGISTRY_TEXT)
    write(root / PLACES[0] / "__init__.py")
    write(root / PLACES[0] / "routes.py", "router = None\n")
    write(root / PLACES[1] / "test_one.py")
    write(root / PLACES[2] / "sample" / "page.tsx")
    write(root / PLACES[3] / "a.ts")
    write(root / PLACES[4] / "a.test.ts")
    write(root / PLACES[5])
    write(root / "backend/pyproject.toml", PYPROJECT)
    write(root / "frontend/package.json", PACKAGE)
    write(root / ".env.example", "# a note\nAPP_ENV=\nSAMPLE_SETTING=\nLOG_LEVEL=\n")
    write(root / "examples/sample/manifest.yaml", MANIFEST)
    write(root / "examples/sample/README.md", "About it.\n")
    write(root / "examples/README.md", "The examples.\n")
    write(root / "CHANGELOG.md", CHANGELOG)
    write(root / "README.md", "# factory-starter\n\nA starter.\n")
    write(root / "progress/step-index.txt", "P1-S1\n# a note\nP3-S9\nP10-S2a\n")
    write(root / "progress/PROGRESS.md", "# Progress record\n")
    # As the starter's own: .factory/local.env is per machine (the Models stage writes AI_TOOL)
    write(root / ".gitignore", "node_modules/\n.factory/local.env\n")
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Start")
    return root


def models_files(root: Path) -> None:
    """Copy the Models stage's files of this starter into `root` (not committed)."""
    for relative in MODELS_FILES:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(THIS / relative, target)


def make_starter(tmp_path: Path) -> Path:
    """A small starter clone: real git, one example module, one commit."""
    return make_project(tmp_path, "starter")


class ScriptedAsk:
    """Answers the questions in order. A question with no answer left fails the test, and so
    does an answer of the wrong kind; `finished()` fails when answers are left over."""

    def __init__(self, answers: list[object]):
        self.answers = list(answers)
        self.questions: list[str] = []
        self.options: list[str] = []

    def _next(self, kind: str, question: str) -> object:
        self.questions.append(question)
        assert self.answers, f"unexpected {kind} question: {question!r}"
        return self.answers.pop(0)

    def yes(self, question: str, default: bool) -> bool:
        answer = self._next("yes/no", question)
        assert isinstance(answer, bool), f"{question!r} got {answer!r}"
        return answer

    def choose(self, question: str, options: list[str], default: int) -> int:
        self.options = list(options)
        answer = self._next("choice", question)
        assert isinstance(answer, int) and not isinstance(answer, bool), f"{question!r}: {answer!r}"
        return answer

    def text(self, question: str, default: str | None,
             check: Callable[[str], str | None] | None = None) -> str:
        answer = self._next("text", question)
        assert isinstance(answer, str), f"{question!r} got {answer!r}"
        if check is not None:
            assert check(answer) is None, f"{question!r}: {answer!r} fails its own check"
        return answer

    def secret(self, question: str) -> str:
        answer = self._next("secret", question)
        assert isinstance(answer, str), f"{question!r} got {answer!r}"
        return answer

    def wait(self, what: str) -> None:
        self._next("wait", what)

    def finished(self) -> None:
        assert not self.answers, f"answers left over: {self.answers!r}"


class FakeRun:
    """Answers commands by their leading words; a list answers in turn (the last one repeats).
    Every call is recorded in `calls`. A `git` command nobody matched runs for real, so the
    tests use real git."""

    def __init__(self, answers: dict[tuple[str, ...], tuple[int, str] | list[tuple[int, str]]]
                 | None = None):
        self.answers = dict(answers or {})
        self.calls: list[dict[str, object]] = []

    def __call__(self, command: list[str], cwd: Path, *, env: dict[str, str] | None = None,
                 stdin: str | None = None, interactive: bool = False, show: str | None = None,
                 label: str | None = None, quiet: bool = False,
                 timeout: float | None = None) -> tuple[int, str]:
        self.calls.append({"command": list(command), "cwd": cwd, "env": env, "stdin": stdin,
                           "interactive": interactive, "show": show, "label": label,
                           "quiet": quiet, "timeout": timeout})
        for words in sorted(self.answers, key=len, reverse=True):
            if tuple(command[:len(words)]) == words:
                answer = self.answers[words]
                if isinstance(answer, list):
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                return (answer[0], "") if interactive else answer
        if command == ["make", "check"]:
            return 0, ""        # the gate before the first push (#386) passes unless answered
        if command in SIGN_IN_CHECKS:
            return 0, ""        # signed in to the AI tool (#404) unless answered
        if command[:1] == ["git"]:
            done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False,
                                  input=stdin)
            return done.returncode, done.stdout + done.stderr
        raise AssertionError(f"unexpected command: {command!r}")


class Calls:
    """A stand-in for the commands: it records them and answers 0, or the code of a chosen one."""

    def __init__(self, fail: str | None = None):
        self.seen: list[list[str]] = []
        self.fail = fail

    def __call__(self, command: list[str], cwd: Path) -> int:
        self.seen.append(command)
        assert cwd.is_dir()
        return 2 if self.fail and " ".join(command).startswith(self.fail) else 0

    def words(self) -> list[str]:
        return [" ".join(command) for command in self.seen]
