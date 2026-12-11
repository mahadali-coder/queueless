"""A made-up factory, a stand-in reviewer and a small change, for the tests of the second review.

No test here starts an AI tool and none uses the network. The "tool" is the class Tool: it
stands where the core would start a program, looks at the command and the folder, and gives a
planned answer.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import reviewers
from gate_helpers import git

REAL = Path(__file__).resolve().parents[2]
SPEC = "# Feature\n\n## Acceptance points\n\n- [ ] It works.\n"
RULES = "# Architecture rules\n\n1. No file outside `src/` imports `secrets`.\n"
LOCAL_ENV = ("LOCAL_BASE_URL=http://marker-host.example:8000/v1\n"
             "LOCAL_CODING_MODEL=marker-coding-model\nLOCAL_FAST_MODEL=marker-fast-model\n")
CHECKERS = ("spec", "security", "test", "architecture", "docs")
MATERIAL = "second-review-material"     # the folder of the copy that holds what is to be judged
# A reviewer driver as short as one can be. Its command holds the prompt, so a test can read
# what the tool was asked. `stand-in login status` says whether it is signed in.
STAND_IN = '''import reviewers


def reviewer(setup, model, root, environ):
    def ready(start, environ):
        done = start(["stand-in", "login", "status"], root, environ, 30)
        return None if done.code == 0 else "The stand-in is not signed in."

    return reviewers.Reviewer(
        key=setup.key, label=setup.tool, binary="stand-in", sign_in="stand-in login",
        command=lambda call: ["stand-in", "--read-only", call.checker, call.prompt],
        read_answer=lambda call, done: done.out, ready=ready)
'''


def make_factory(tmp_path: Path) -> Path:
    """A copy of the real prompts and the real list of setups, with stand-in drivers."""
    top = tmp_path / "the-factory"
    shutil.copytree(REAL / "factory" / "validators", top / "factory" / "validators")
    (top / "factory" / "ai-tools").mkdir()
    shutil.copyfile(REAL / "factory" / "ai-tools" / "setups.yaml",
                    top / "factory" / "ai-tools" / "setups.yaml")
    for name in reviewers.FILES.values():
        path = top / "factory" / "ai-tools" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(STAND_IN, encoding="utf-8")
    return top


def branch(repo: Path) -> None:
    """A spec and a rules file on main, then a feature branch with one changed file."""
    (repo / "docs" / "specs").mkdir(parents=True)
    (repo / "docs" / "specs" / "a.md").write_text(SPEC)
    (repo / "docs" / "guides").mkdir(parents=True)
    (repo / "docs" / "guides" / "architecture-rules.md").write_text(RULES)
    (repo / ".gitignore").write_text(".factory/\n.env\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Spec and rules", "-m", "Step: P1-S1")
    git(repo, "checkout", "-q", "-b", "feature/login")
    (repo / "a.txt").write_text('API_KEY = "abc"\n')


def settings(tmp_path: Path, **values: str) -> Path:
    """A settings file of a project. SECOND_REVIEWER is `codex` unless the test says otherwise."""
    lines = {"BASE_REF": "main", "SPEC_DIR": "docs/specs", "SECOND_REVIEWER": "codex", **values}
    path = tmp_path / "config.env"
    path.write_text("".join(f"{key}={value}\n" for key, value in lines.items()))
    return path


def finding(issue: str = "a key in the code", file: str = "a.txt", line: int = 1,
            severity: str = "high", evidence: str = 'API_KEY = "abc"') -> dict:
    return {"severity": severity, "file": file, "line": line, "issue": issue,
            "evidence": evidence}


def answer(checker: str, verdict: str = "PASS", findings: tuple | list = ()) -> str:
    return json.dumps({"validator": checker, "verdict": verdict, "findings": list(findings)})


def look(work: Path) -> dict:
    """What is in front of a tool that starts in `work`, read before the folder goes.

    `files`: the material, name -> text. It is in the folder MATERIAL of a copy of the
    repository, or, for the scorecard, the folder itself. `copy`: every other file, path ->
    text. `links`: every symlink, path -> where it points. `top`: the names at the top.
    """
    material = work / MATERIAL
    holds = material if material.is_dir() else work
    files = {path.name: path.read_text(encoding="utf-8")
             for path in sorted(holds.iterdir()) if path.is_file()}
    copy, links = {}, {}
    for folder, folders, names in os.walk(work):        # a link to a folder is not followed
        for name in (*folders, *names):
            path = Path(folder) / name
            inside = path.relative_to(work).as_posix()
            if path.is_symlink():
                links[inside] = os.readlink(path)
            elif path.is_file() and path.parent != holds:
                copy[inside] = path.read_text(encoding="utf-8", errors="replace")
    return {"files": files, "copy": copy, "links": links, "top": sorted(os.listdir(work))}


def snapshot(folder: Path, *left_out: str) -> dict[str, bytes]:
    """Every file under `folder` and its bytes (for a link: where it points), but for the
    folders named in `left_out`."""
    found = {}
    for here, folders, names in os.walk(folder):
        for name in (*folders, *names):
            path = Path(here) / name
            inside = path.relative_to(folder).as_posix()
            if any(inside == out or inside.startswith(out + "/") for out in left_out):
                continue
            if path.is_symlink():
                found[inside] = os.readlink(path).encode()
            elif path.is_file():
                found[inside] = path.read_bytes()
    return found


class Tool:
    """Stands where a program would be started. Nothing is started.

    `answers`: checker name -> what the tool prints, one entry for each time it is asked. A
    text is a good run that prints it; a `reviewers.Done` is used as it is. A checker that is
    not planned for answers PASS with no finding.
    """

    def __init__(self, signed_in: bool = True, **answers: list):
        self.signed_in = signed_in
        self.answers = {name: list(planned) for name, planned in answers.items()}
        self.calls: list[dict] = []         # one entry for each question to a checker

    def __call__(self, argv, cwd, env, limit):
        if argv[:3] == ["stand-in", "login", "status"]:
            return reviewers.Done(0 if self.signed_in else 1, "", "")
        assert argv[:2] == ["stand-in", "--read-only"], argv
        checker = argv[2]
        work = Path(cwd)
        self.calls.append({
            "checker": checker, "argv": list(argv), "prompt": argv[3], "work": work,
            "env": dict(env), "limit": limit, **look(work)})
        planned = self.answers.get(checker)
        reply = planned.pop(0) if planned else answer(checker)
        return reply if isinstance(reply, reviewers.Done) else reviewers.Done(0, reply, "")

    def asked(self) -> list[str]:
        return [call["checker"] for call in self.calls]


def on_path(name: str) -> str | None:
    return f"/usr/bin/{name}"


def passing(root: Path) -> tuple[int, str]:
    return 0, ""


def failing(root: Path) -> tuple[int, str]:
    return 2, "== test failed ==\nbroken-thing"


def events(repo: Path, name: str = "cross_check_result") -> list[dict]:
    log = repo / ".factory" / "log" / "events.jsonl"
    if not log.is_file():
        return []
    found = [json.loads(line) for line in log.read_text().splitlines()]
    return [event for event in found if event["event"] == name]
