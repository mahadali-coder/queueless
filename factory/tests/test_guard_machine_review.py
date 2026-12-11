"""#365: the guard keeps the spec review on the person's machine the person's own act.

`make spec-review` and `make drift` (and spec_review_machine.py) are blocked in the agent's
shell; a `gh api` write to a `statuses/` path (a commit status such as factory/spec-review) is
blocked; the reviews kept in .factory/spec-review/ are not written by the agent."""
import subprocess

import pytest

import guard


@pytest.fixture
def repo(repo, monkeypatch):
    """#442: the guard lets gh write only to the project's origin, so the repository has one on
    GitHub (o/r), and no GH_REPO or GH_HOST comes from the session."""
    for name in ("GH_REPO", "GH_HOST"):
        monkeypatch.delenv(name, raising=False)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "git@github.com:o/r.git"],
                   check=True, capture_output=True)
    return repo


def decide(repo, command):
    return guard.decide({"tool": "command", "command": command, "path": ""}, repo, "main",
                        False)


MACHINE_RUNS = [
    "make spec-review PR=3", "make spec-review", "make drift", "MAKE DRIFT", "Make Spec-Review",
    "gmake drift", "/usr/bin/make spec-review PR=3", "make -C sub drift", "make -j4 drift",
    "make -f Makefile spec-review PR=1", "env make drift", "timeout 60 make drift",
    "nohup make drift", "uv run make drift", "echo y | make spec-review PR=2",
    "bash -c 'make drift'", "sh -c \"make spec-review PR=4\"", "cd x && make drift",
    "true; make spec-review PR=5", "make lint drift", "PR=3 make spec-review",
    "remake drift", "pmake spec-review PR=1",
    "python factory/scripts/spec_review_machine.py review --pr 3",
    "python3 factory/scripts/spec_review_machine.py drift",
    "uv run python factory/scripts/spec_review_machine.py drift",
    "uv run --project factory python factory/scripts/spec_review_machine.py review --pr 1",
    "factory/scripts/spec_review_machine.py drift", "./factory/scripts/SPEC_REVIEW_MACHINE.PY",
    "python factory/scripts/spec_review_machine*.py drift",
    "python factory/scripts/__pycache__/spec_review_machine.cpython-313.pyc drift",
]
MACHINE_VIEWS = [
    "make check", "make test", "make routes", "make models", "echo make drift",
    "grep -n 'make spec-review' docs/guides/checkers.md",
    "cat factory/scripts/spec_review_machine.py",
    "ruff check factory/scripts/spec_review_machine.py",
    "git add factory/scripts/spec_review_machine.py",
    "pytest factory/tests/test_spec_review_machine.py -q",
    "git commit -m 'Document make drift'",
]


@pytest.mark.parametrize("command", MACHINE_RUNS)
def test_the_review_on_the_machine_is_blocked_in_the_agents_shell(repo, command):
    assert decide(repo, command) == guard.MACHINE_REVIEW_REASON, command


@pytest.mark.parametrize("command", MACHINE_VIEWS)
def test_reading_and_everyday_make_pass(repo, command):
    assert decide(repo, command) is None, command


def test_the_machine_reason_says_a_person_runs_it():
    assert guard.MACHINE_REVIEW_REASON.endswith(
        "the person runs them in a terminal of their own")


STATUS_WRITES = [
    "gh api -X POST repos/o/r/statuses/abc -f state=success -f context=factory/spec-review",
    "gh api repos/o/r/statuses/abc -f state=success -f context=factory/spec-review",
    "gh api repos/o/r/statuses/abc -F state=success",
    "gh api repos/o/r/statuses/abc --input s.json",
    "gh api repos/o/r/statuses/abc --field state=success",
    "gh api repos/o/r/statuses/abc --raw-field state=success",
    "gh api --method POST repos/o/r/statuses/abc", "gh api --method=PUT repos/o/r/statuses/abc",
    "gh api -XPOST repos/o/r/statuses/abc", "gh api -X PATCH repos/o/r/statuses/abc",
    "gh api -X GET repos/o/r/statuses/abc -f state=success",
    "gh api repos/{owner}/{repo}/statuses/abc -f state=success",
    "gh api https://api.github.com/repos/o/r/statuses/abc -f state=success",
    "gh api /repos/o/r/STATUSES/abc -f state=failure", "gh api repos/o/r/statuses%2Fabc -f state=x",
    "gh api repositories/12/statuses/abc -f state=success",
    "GH -R o/r api repos/o/r/statuses/abc -f state=success",
    "gh api -X POST \"repos/$R/statuses/$H\" -f state=success",
    "gh api -X POST $P -f context=factory/spec-review",
    "echo '{}' | gh api repos/o/r/statuses/abc --input -",
    "bash -c 'gh api repos/o/r/statuses/abc -f state=success'",
]
STATUS_READS = [
    "gh api repos/o/r/commits/abc/statuses", "gh api repos/o/r/commits/abc/status",
    "gh api -X GET repos/o/r/commits/abc/statuses", "gh api repos/o/r/pulls/3",
    "gh api --paginate repos/o/r/issues/3/comments", "gh pr checks 3",
]


@pytest.mark.parametrize("command", STATUS_WRITES)
def test_a_commit_status_write_is_blocked(repo, command):
    assert decide(repo, command) is not None, command


# Forms another rule blocks first: a variable in the path, a shell text, gh with options first.
@pytest.mark.parametrize("command", [c for c in STATUS_WRITES if "$" not in c
                                     and "bash -c" not in c and not c.startswith("GH ")])
def test_a_readable_status_write_names_the_status_rule(repo, command):
    assert decide(repo, command) == guard.STATUS_REASON, command


@pytest.mark.parametrize("command", STATUS_READS)
def test_reading_statuses_passes(repo, command):
    assert decide(repo, command) is None, command


def test_the_status_reason_pins_factory_spec_review():
    assert "factory/spec-review" in guard.STATUS_REASON


@pytest.mark.parametrize("command", [
    "echo x > .factory/spec-review/7-abc.json", "rm -rf .factory/spec-review",
    "cp a.json .factory/spec-review/7-abc.json", "mv x .factory/spec-review",
])
def test_the_kept_reviews_are_not_written_by_the_agent(repo, command):
    assert decide(repo, command) is not None, command


def test_the_kept_reviews_are_not_edited_by_the_agent(repo):
    path = str(repo / ".factory" / "spec-review" / "7-abc.json")
    answer = guard.decide({"tool": "write", "command": "", "path": path}, repo, "main", False)
    assert answer is not None and "spec-review" in answer


@pytest.mark.parametrize("command", [
    "curl -X POST https://api.github.com/repos/o/r/statuses/abc -d '{\"state\":\"success\"}'",
    "curl -d @s.json https://api.github.com/repos/o/r/statuses/abc",
    "curl --json '{}' https://api.github.com/repos/o/r/statuses/abc",
    "wget --post-data=x https://api.github.com/repos/o/r/statuses/abc",
    "curl -X POST https://ghe.example.test/api/v3/repos/o/r/statuses/abc -d x",
])
def test_another_program_posting_a_status_names_the_status_rule(repo, command):
    assert decide(repo, command) == guard.STATUS_REASON, command


def test_another_program_reading_statuses_passes(repo):
    assert decide(repo, "curl https://api.github.com/repos/o/r/commits/abc/statuses") is None
